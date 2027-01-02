import asyncio
import os
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from backend.intel.sources import (
    BlinkSource, FolderSource, SourceError, canonical_camera, parse_clip_path,
)

NOW = datetime.now(timezone.utc).replace(microsecond=0)
DAY_AGO = NOW - timedelta(days=1)


def test_paths(tmp_path):
    madrid = ZoneInfo("Europe/Madrid")
    sync = tmp_path / "blink/26-04/26-04-28/04-38-40_garage_001.mp4"
    assert parse_clip_path(sync, madrid) == (
        "garage", datetime(2026, 4, 28, 4, 38, 40, tzinfo=timezone.utc))
    export = tmp_path / "2026-04-27_21-38-40_back_door.mp4"
    assert parse_clip_path(export, madrid) == (
        "back_door", datetime(2026, 4, 27, 19, 38, 40, tzinfo=timezone.utc))
    other = tmp_path / "99-99-99_x.mp4"
    other.write_bytes(b"x")
    assert parse_clip_path(other, None)[0] == "99-99-99_x"


def test_folder_skips_unfinished_empty_and_linked_files(tmp_path):
    old = time.time() - 60
    for name, data in [("ok.mp4", b"x"), ("empty.mp4", b""), ("note.txt", b"x")]:
        (tmp_path / name).write_bytes(data)
        os.utime(tmp_path / name, (old, old))
    (tmp_path / "writing.mp4").write_bytes(b"x")
    (tmp_path / "link.mp4").symlink_to(tmp_path / "ok.mp4")
    source = FolderSource(tmp_path, None)
    clips = asyncio.run(source.list_clips(DAY_AGO))
    assert [clip.key for clip in clips] == ["folder:ok.mp4"]
    with pytest.raises(SourceError):
        asyncio.run(FolderSource(tmp_path / "gone", None).list_clips(DAY_AGO))


class FakeItem:
    id, name, created_at = 7, "Garage", NOW

    def __init__(self):
        self.manifest = None

    def url(self, manifest_id):
        self.manifest = manifest_id

    async def prepare_download(self, blink):
        return {"ok": True}

    async def download_video(self, blink, target):
        with open(target, "wb") as out:
            out.write(b"usb")
        return True


def test_blink_lists_and_fetches_both_kinds(tmp_path):
    item = FakeItem()

    async def manifest():
        return True

    async def metadata(since):
        base = {"device_name": "Door", "created_at": NOW.isoformat(), "media": "/a.mp4"}
        return [
            {**base, "id": 1},
            {**base, "id": 2, "deleted": True},
            {**base, "id": 3, "created_at": "2020-01-01T00:00:00+00:00"},
            {**base, "id": 4, "media": ".evil.example/a.mp4"},
        ]

    class Response:
        status = 200

        async def read(self):
            return b"cloud"

        def release(self):
            pass

    async def get(address):
        return Response()

    sync = SimpleNamespace(
        local_storage=True, sync_id=5, update_local_storage_manifest=manifest,
        _local_storage={"manifest": [item], "last_manifest_id": 42},
    )
    blink = SimpleNamespace(
        get_videos_metadata=metadata, do_http_get=get, sync={"Home": sync})
    source = BlinkSource(SimpleNamespace(session=blink))

    async def go():
        clips = {c.key: c for c in await source.list_clips(DAY_AGO)}
        assert set(clips) == {"cloud:1", "cloud:4", f"sync:5:7:{int(NOW.timestamp())}"}
        target = tmp_path / "x"
        await source.fetch(clips.pop("cloud:1"), target)
        assert target.read_bytes() == b"cloud"
        with pytest.raises(SourceError):
            await source.fetch(clips.pop("cloud:4"), target)
        await source.fetch(clips.popitem()[1], target)
        assert target.read_bytes() == b"usb" and item.manifest == 42

    asyncio.run(go())


def test_canonical_camera():
    assert canonical_camera("back_door", ["Back Door", "Garage"]) == "Back Door"
    assert canonical_camera("attic", ["Garage"]) == "attic"
