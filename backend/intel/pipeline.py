"""Background worker: find new clips, analyse them one at a time, rank them."""

from __future__ import annotations

import asyncio
import contextlib
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Optional, Protocol, Sequence

from ..blink_client import BlinkError
from .claude_plan_vision import ClaudePlanVision
from .care import Care, Watch
from .config import IntelSettings
from .detector import Detector, Sighting
from .faces import FaceMatcher
from .frames import FrameError, face_frames, scene_frames
from .risk import Category, Zone, assess, corrected, is_night, unanalyzed
from .models import ModelError
from .notify import Notifier
from .ollama_vision import OllamaVision
from .scene import Behaviour, Confidence, SceneReport
from .sources import (
    BlinkSource,
    ClipRef,
    ClipSource,
    FolderSource,
    SourceError,
    canonical_camera,
)
from .store import Event, Store
from .vision import VisionFailed, VisionUnavailable

MAX_ATTEMPTS = 3
DETECTOR_FRAMES = 12  # About 20 seconds of work on a Raspberry Pi 4.


class SceneDetector(Protocol):
    def look(self, frames: Sequence[bytes], find_lying: bool) -> Sighting: ...


class Vision(Protocol):
    async def describe(self, frames: Sequence[bytes]) -> SceneReport: ...


class Pipeline:
    def __init__(
        self,
        settings: IntelSettings,
        store: Store,
        source: ClipSource,
        detector: SceneDetector,
        vision: Optional[Vision],
        faces: FaceMatcher,
        camera_names: Callable[[], list[str]],
        notifier: Optional[Notifier] = None,
    ) -> None:
        self.settings = settings
        self.store = store
        self.faces = faces
        self.care = Care(settings, store, notifier)
        self._source = source
        self._detector = detector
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
            started = datetime.now(timezone.utc)
            try:
                await self.run_once()
            except Exception as exc:  # noqa: BLE001 - the worker must survive
                self.last_error = f"Clip analysis hit an unexpected error: {exc}"
                print(f"[blink-tower] {self.last_error}")
            try:
                # Runs even when the check above failed: that is worth an alert too.
                await self.care.check(started, datetime.now(timezone.utc))
            except Exception as exc:  # noqa: BLE001 - the worker must survive
                print(f"[blink-tower] Care alerts hit an unexpected error: {exc}")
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
        unchecked = False  # Whether some clip could not be looked at.
        refs: dict[str, ClipRef] = {}
        try:
            refs = {ref.key: ref for ref in await self._source.list_clips(since)}
            known = self._camera_names()
            for ref in refs.values():
                camera = canonical_camera(ref.camera, known)
                self.store.add_clip(ref.key, camera, ref.recorded_at)
            self.last_checked = now
        except (SourceError, BlinkError) as exc:
            error, unchecked = str(exc), True

        for event in self.store.pending():
            try:
                problem = await self._process(event, refs.get(event.clip_key), since)
                error = problem or error
            except ModelError as exc:
                # Affects every clip; try again next poll.
                error, unchecked = str(exc), True
                break
            except SourceError as exc:
                error, unchecked = str(exc), True
        if not unchecked:
            self.care.all_checked(datetime.now(timezone.utc))
        self.last_error = error

    def _expire(self, now: datetime) -> None:
        cutoff = now - timedelta(days=self.settings.retention_days)
        for event_id in self.store.delete_before(cutoff):
            self.clip_path(event_id).unlink(missing_ok=True)
            self.thumb_path(event_id).unlink(missing_ok=True)
        self.store.delete_alerts_before(cutoff)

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
    ) -> Optional[str]:
        """Analyse one clip. Returns a problem to show, if it was only partial."""

        clip = self.clip_path(event.id)
        if not clip.exists():
            if ref is None:
                if event.recorded_at < since:
                    self._fail(event, "the clip could not be fetched in time")
                return None
            partial = clip.with_suffix(".part")
            try:
                await self._source.fetch(ref, partial)
                partial.replace(clip)
            finally:
                partial.unlink(missing_ok=True)

        watch = self.store.care().get(event.camera)
        try:
            frames = await scene_frames(clip, DETECTOR_FRAMES)
            self.thumb_path(event.id).write_bytes(frames[len(frames) // 2])
            sighting = await asyncio.to_thread(
                self._detector.look, frames, watch is not None
            )
            if sighting.lying:
                # Before the slower steps: minutes matter here.
                await self.care.fall(event)
                self.thumb_path(event.id).write_bytes(frames[-1])
            matched = await self._match_faces(clip, sighting)
        except FrameError as exc:
            if self.store.add_attempt(event.id) >= MAX_ATTEMPTS:
                self._fail(event, str(exc))
            return None

        scene, problem = sighting.report, None
        if sighting.report.people and self._vision is not None:
            # Worth a closer look: what are they wearing and doing?
            try:
                scene = sighting.merge(await self._describe(frames))
            except (VisionFailed, VisionUnavailable) as exc:
                # A plain ranking now beats a detailed one later.
                problem = str(exc)
        names = [p["name"] for p in self.store.people() if p["id"] in matched]

        if sighting.lying and Behaviour.FALLEN not in scene.behaviours:
            scene = scene.model_copy(
                update={"behaviours": [Behaviour.FALLEN, *scene.behaviours]}
            )
        zone, night = self._context(event)
        way_out = watch == Watch.WAY_OUT
        result = assess(scene, names, zone, night, way_out)
        if watch is not None:
            if Behaviour.FALLEN in scene.behaviours:
                await self.care.fall(event)  # Sent once, even if seen twice.
            if names or (scene.people and scene.confidence is not Confidence.LOW):
                self.store.saw_person(event.camera, event.recorded_at)
                if way_out and night:
                    await self.care.way_out(event)
        if problem:
            result = replace(
                result, reasons=(*result.reasons, f"no closer look: {problem}")
            )
        # The person may have labelled the clip while it was being analysed.
        current = self.store.event(event.id)
        if current is not None and current.status == "pending":
            self.store.save_result(event.id, "done", result, scene.summary, names)
        return problem

    async def _match_faces(self, clip: Path, sighting: Sighting) -> set[int]:
        gallery = self.store.faces()
        if not gallery or not sighting.report.people:
            return set()
        frames = await face_frames(clip)
        return await asyncio.to_thread(self.faces.match, frames, gallery)

    async def _describe(self, frames: Sequence[bytes]) -> SceneReport:
        limit = self.settings.daily_clip_limit
        if limit is not None and self.clips_sent_today() >= limit:
            raise VisionUnavailable(f"today's limit of {limit} clips is used up")
        count = min(self.settings.frames_per_clip, len(frames))
        chosen = [frames[i * len(frames) // count] for i in range(count)]
        self.store.count_sent(self._today())
        return await self._vision.describe(chosen)

    def _fail(self, event: Event, reason: str) -> None:
        self.store.save_result(event.id, "failed", unanalyzed(reason), None, [])

    def correct(self, event: Event, category: Category) -> None:
        zone, night = self._context(event)
        self.store.correct(event.id, corrected(category, zone, night))


def build_vision(settings: IntelSettings) -> Optional[Vision]:
    if settings.provider == "claude":
        # Imported only on request, so the default never loads a cloud client.
        from .claude_vision import ClaudeVision

        return ClaudeVision(settings.model)
    if settings.provider == "claude-plan":
        return ClaudePlanVision(settings.model)
    if settings.provider == "ollama":
        return OllamaVision(settings.model, settings.ollama_url)
    return None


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
        detector=Detector(settings.data_dir / "models"),
        vision=build_vision(settings),
        faces=FaceMatcher(settings.data_dir / "models", settings.face_threshold),
        camera_names=client.camera_names,
        notifier=(
            Notifier(settings.notify_url, settings.notify_token)
            if settings.notify_url
            else None
        ),
    )
