"""Background worker: find new clips, analyse them one at a time, rank them."""

from __future__ import annotations

import asyncio
import contextlib
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Optional, Protocol, Sequence

from ..blink_client import BlinkError
from .config import IntelSettings
from .faces import FaceError, FaceMatcher
from .frames import FrameError, extract_frames
from .risk import Category, Zone, assess, corrected, is_night, unanalyzed
from .scene import SceneReport
from .sources import (
    BlinkSource,
    ClipRef,
    ClipSource,
    FolderSource,
    SourceError,
    canonical_camera,
)
from .store import Event, Store
from .vision import ClaudeVision, VisionFailed, VisionUnavailable

MAX_ATTEMPTS = 3


class Vision(Protocol):
    async def describe(self, frames: Sequence[bytes]) -> SceneReport: ...


class Pipeline:
    def __init__(
        self,
        settings: IntelSettings,
        store: Store,
        source: ClipSource,
        vision: Vision,
        faces: FaceMatcher,
        camera_names: Callable[[], list[str]],
    ) -> None:
        self.settings = settings
        self.store = store
        self.faces = faces
        self._source = source
        self._vision = vision
        self._camera_names = camera_names
        self._clips_dir = settings.data_dir / "clips"
        self._clips_dir.mkdir(parents=True, exist_ok=True)
        self._task: Optional[asyncio.Task] = None
        self._wake = asyncio.Event()
        self.last_error: Optional[str] = None
        self.last_checked: Optional[datetime] = None

    # Lifecycle

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
        self.store.close()

    def wake(self) -> None:
        """Check again now instead of waiting for the next poll."""

        self._wake.set()

    async def _loop(self) -> None:
        while True:
            self._wake.clear()
            try:
                await self.run_once()
            except Exception as exc:  # noqa: BLE001 - the worker must survive
                self.last_error = f"Clip analysis hit an unexpected error: {exc}"
                print(f"[blink-tower] {self.last_error}")
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._wake.wait(), self.settings.poll_seconds)

    # Files

    def clip_path(self, event_id: int) -> Path:
        return self._clips_dir / f"{event_id}.mp4"

    def thumb_path(self, event_id: int) -> Path:
        return self._clips_dir / f"{event_id}.jpg"

    # Work

    async def run_once(self) -> None:
        """One poll: queue new clips, then work through the queue."""

        now = datetime.now(timezone.utc)
        self._expire(now)
        since = now - timedelta(
            hours=min(self.settings.lookback_hours, self.settings.retention_days * 24)
        )
        error: Optional[str] = None
        refs: dict[str, ClipRef] = {}
        try:
            refs = {ref.key: ref for ref in await self._source.list_clips(since)}
            known = self._camera_names()
            for ref in refs.values():
                camera = canonical_camera(ref.camera, known)
                self.store.add_clip(ref.key, camera, ref.recorded_at)
            self.last_checked = now
        except (SourceError, BlinkError) as exc:
            error = str(exc)

        for event in self.store.pending():
            try:
                if not await self._process(event, refs.get(event.clip_key), since):
                    break
            except VisionUnavailable as exc:
                error = str(exc)  # Affects every clip; try again next poll.
                break
            except SourceError as exc:
                error = str(exc)
        self.last_error = error

    def _expire(self, now: datetime) -> None:
        cutoff = now - timedelta(days=self.settings.retention_days)
        for event_id in self.store.delete_before(cutoff):
            self.clip_path(event_id).unlink(missing_ok=True)
            self.thumb_path(event_id).unlink(missing_ok=True)

    def _today(self) -> str:
        return self.settings.to_local(datetime.now(timezone.utc)).date().isoformat()

    def clips_sent_today(self) -> int:
        return self.store.clips_sent(self._today())

    def _context(self, event: Event) -> tuple[Zone, bool]:
        zone = self.store.zones().get(event.camera, Zone.ENTRY)
        local = self.settings.to_local(event.recorded_at)
        return zone, is_night(local, self.settings.night_hours)

    async def _process(
        self, event: Event, ref: Optional[ClipRef], since: datetime
    ) -> bool:
        """Analyse one clip. Returns False once today's limit is used up."""

        clip = self.clip_path(event.id)
        if not clip.exists():
            if ref is None:
                if event.recorded_at < since:
                    self._fail(event, "the clip could not be fetched in time")
                return True
            partial = clip.with_suffix(".part")
            try:
                await self._source.fetch(ref, partial)
                partial.replace(clip)
            finally:
                partial.unlink(missing_ok=True)

        if self.clips_sent_today() >= self.settings.daily_clip_limit:
            return False

        gallery = self.store.faces()
        try:
            frames = await extract_frames(
                clip, self.settings.frames_per_clip, with_faces=bool(gallery)
            )
            self.thumb_path(event.id).write_bytes(frames.scene[len(frames.scene) // 2])
            self.store.count_sent(self._today())
            scene = await self._vision.describe(frames.scene)
        except (FrameError, VisionFailed) as exc:
            if self.store.add_attempt(event.id) >= MAX_ATTEMPTS:
                self._fail(event, str(exc))
            return True

        face_problem: Optional[str] = None
        matched: set[int] = set()
        if gallery:
            try:
                matched = await asyncio.to_thread(
                    self.faces.match, frames.faces, gallery
                )
            except FaceError as exc:
                face_problem = f"faces were not checked: {exc}"
        names = [p["name"] for p in self.store.people() if p["id"] in matched]

        zone, night = self._context(event)
        result = assess(scene, names, zone, night)
        if face_problem:
            result = type(result)(
                result.category, result.risk, (*result.reasons, face_problem)
            )
        # The person may have labelled the clip while it was being analysed.
        current = self.store.event(event.id)
        if current is not None and current.status == "pending":
            self.store.save_result(event.id, "done", result, scene.summary, names)
        return True

    def _fail(self, event: Event, reason: str) -> None:
        self.store.save_result(event.id, "failed", unanalyzed(reason), None, [])

    def correct(self, event: Event, category: Category) -> None:
        zone, night = self._context(event)
        self.store.correct(event.id, corrected(category, zone, night))


def build_pipeline(settings: IntelSettings, client: Any) -> Pipeline:
    settings.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    source: ClipSource = (
        FolderSource(settings.clips_dir, settings.timezone)
        if settings.clips_dir
        else BlinkSource(client)
    )
    return Pipeline(
        settings=settings,
        store=Store(settings.data_dir / "intel.db"),
        source=source,
        vision=ClaudeVision(settings.model),
        faces=FaceMatcher(settings.data_dir / "models", settings.face_threshold),
        camera_names=client.camera_names,
    )
