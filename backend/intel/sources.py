"""Where motion clips come from.

``FolderSource`` reads MP4 files from a local folder, such as the one a Raspberry
Pi posing as the sync module's USB drive fills. Nothing is fetched from Blink.

``BlinkSource`` uses the account session: cloud clips (Blink subscription) and
clips on a sync module's USB drive. Blink has no local API, so even the USB clips
are relayed through Blink's servers on this path.
"""

from __future__ import annotations

import asyncio
import re
import shutil
import time
from dataclasses import dataclass
from datetime import datetime, timezone, tzinfo
from pathlib import Path
from typing import Any, Optional, Protocol

from blinkpy.helpers.util import to_alphanumeric

# A file still being written keeps changing; wait until it has been quiet.
SETTLE_SECONDS = 10
MAX_CLIP_BYTES = 200 * 1024 * 1024

# Sync module layout: 26-04-28/04-38-40_garage_001.mp4, in UTC.
_SYNC_DAY = re.compile(r"^(\d{2})-(\d{2})-(\d{2})$")
_SYNC_FILE = re.compile(r"^(\d{2})-(\d{2})-(\d{2})_(.+?)(?:_\d+)?$")
# BlinkPi export layout: 2026-04-27_21-38-40_garage.mp4, in local time.
_EXPORT_FILE = re.compile(r"^(\d{4}-\d{2}-\d{2})_(\d{2}-\d{2}-\d{2})_(.+)$")


class SourceError(RuntimeError):
    """Clips could not be listed or fetched right now."""


@dataclass(frozen=True)
class ClipRef:
    key: str
    camera: str
    recorded_at: datetime
    handle: Any  # Whatever the source needs to fetch the clip.


class ClipSource(Protocol):
    async def list_clips(self, since: datetime) -> list[ClipRef]: ...

    async def fetch(self, clip: ClipRef, target: Path) -> None: ...


def parse_clip_path(path: Path, local_tz: Optional[tzinfo]) -> tuple[str, datetime]:
    """Camera name and recording time from a clip's path."""

    export = _EXPORT_FILE.match(path.stem)
    day = _SYNC_DAY.match(path.parent.name)
    sync = _SYNC_FILE.match(path.stem)
    try:
        if export:
            moment = datetime.strptime(
                f"{export[1]} {export[2]}", "%Y-%m-%d %H-%M-%S"
            )
            moment = (
                moment.replace(tzinfo=local_tz) if local_tz else moment.astimezone()
            )
            return export[3], moment.astimezone(timezone.utc)
        if day and sync:
            year, month, date = (int(part) for part in day.groups())
            hour, minute, second = (int(sync[i]) for i in (1, 2, 3))
            return sync[4], datetime(
                2000 + year, month, date, hour, minute, second, tzinfo=timezone.utc
            )
    except ValueError:
        pass  # Looked like a date but was not one.
    return path.stem, datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)


class FolderSource:
    def __init__(self, root: Path, local_tz: Optional[tzinfo]) -> None:
        self._root = root
        self._local_tz = local_tz

    async def list_clips(self, since: datetime) -> list[ClipRef]:
        return await asyncio.to_thread(self._scan, since)

    def _scan(self, since: datetime) -> list[ClipRef]:
        if not self._root.is_dir():
            raise SourceError(f"The clips folder {self._root} is not available.")
        clips = []
        now = time.time()
        try:
            for path in self._root.rglob("*"):
                if path.suffix.lower() != ".mp4" or path.is_symlink():
                    continue
                stat = path.stat()
                if not 0 < stat.st_size <= MAX_CLIP_BYTES:
                    continue
                if now - stat.st_mtime < SETTLE_SECONDS:
                    continue
                camera, recorded_at = parse_clip_path(path, self._local_tz)
                if recorded_at >= since:
                    key = f"folder:{path.relative_to(self._root)}"
                    clips.append(ClipRef(key, camera, recorded_at, path))
        except OSError as exc:
            raise SourceError(f"Could not read the clips folder: {exc}") from exc
        return clips

    async def fetch(self, clip: ClipRef, target: Path) -> None:
        try:
            await asyncio.to_thread(shutil.copyfile, clip.handle, target)
        except OSError as exc:
            raise SourceError(f"Could not copy the clip: {exc}") from exc


def _parse_time(raw: str) -> datetime:
    moment = datetime.fromisoformat(raw)
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


class BlinkSource:
    def __init__(self, client: Any) -> None:
        self._client = client  # backend.blink_client.BlinkClient

    async def list_clips(self, since: datetime) -> list[ClipRef]:
        blink = self._client.session
        try:
            clips = await self._cloud_clips(blink, since)
            for sync in list(blink.sync.values()):
                clips += await self._sync_module_clips(sync, since)
        except Exception as exc:  # blinkpy raises many unrelated types
            raise SourceError(f"Blink did not return the clip list: {exc}") from exc
        return clips

    async def _cloud_clips(self, blink: Any, since: datetime) -> list[ClipRef]:
        clips = []
        for entry in await blink.get_videos_metadata(since=since.isoformat()):
            if entry.get("deleted") or not entry.get("media"):
                continue
            recorded_at = _parse_time(entry["created_at"])
            # Blink filters on update time, so older clips can show up.
            if recorded_at >= since:
                key = f"cloud:{entry.get('id') or entry['media']}"
                clips.append(
                    ClipRef(key, entry["device_name"], recorded_at, entry["media"])
                )
        return clips

    async def _sync_module_clips(self, sync: Any, since: datetime) -> list[ClipRef]:
        if not sync.local_storage or not await sync.update_local_storage_manifest():
            return []
        # blinkpy has no public accessor for the manifest.
        storage = sync._local_storage
        clips = []
        for item in storage["manifest"]:
            recorded_at = item.created_at
            if recorded_at.tzinfo is None:
                recorded_at = recorded_at.replace(tzinfo=timezone.utc)
            if recorded_at >= since:
                # Ids restart when the drive is formatted, so the time is needed.
                key = f"sync:{sync.sync_id}:{item.id}:{int(recorded_at.timestamp())}"
                handle = (item, storage["last_manifest_id"])
                clips.append(ClipRef(key, item.name, recorded_at, handle))
        return clips

    async def fetch(self, clip: ClipRef, target: Path) -> None:
        blink = self._client.session
        try:
            if isinstance(clip.handle, str):
                await self._fetch_cloud(blink, clip.handle, target)
            else:
                item, manifest_id = clip.handle
                item.url(manifest_id)  # Points the item at the current manifest.
                if not await item.prepare_download(blink):
                    raise SourceError("The sync module did not send the clip.")
                if not await item.download_video(blink, str(target)):
                    raise SourceError("The clip could not be downloaded.")
        except SourceError:
            raise
        except Exception as exc:
            raise SourceError(f"Blink did not return the clip: {exc}") from exc

    async def _fetch_cloud(self, blink: Any, address: str, target: Path) -> None:
        # The account token is sent along, so never leave Blink's own host.
        if not address.startswith("/"):
            raise SourceError("Blink returned an unexpected clip address.")
        response = await blink.do_http_get(address)
        if response is None:
            raise SourceError("Blink did not answer.")
        try:
            if response.status != 200:
                raise SourceError(f"Blink answered with status {response.status}.")
            target.write_bytes(await response.read())
        finally:
            response.release()


def canonical_camera(raw: str, known: list[str]) -> str:
    """Map a file-system camera name back to the one shown in the app."""

    wanted = to_alphanumeric(raw).replace("_", "").lower()
    for name in known:
        if to_alphanumeric(name).replace("_", "").lower() == wanted:
            return name
    return raw
