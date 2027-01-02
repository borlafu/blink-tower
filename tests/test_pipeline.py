import asyncio
import shutil
from datetime import datetime, timedelta, timezone

import pytest

from backend.intel.config import load_intel_settings
from backend.intel.pipeline import MAX_ATTEMPTS, Pipeline
from backend.intel.risk import Category
from backend.intel.scene import SceneReport
from backend.intel.sources import ClipRef, SourceError
from backend.intel.store import Store
from backend.intel.vision import VisionFailed, VisionUnavailable

NOON = datetime.now(timezone.utc) - timedelta(hours=1)


def person_scene():
    return SceneReport.model_validate({
        "people": [{"role": "unclear", "evidence": ""}], "animals": [], "vehicles": [],
        "behaviours": [], "confidence": "high", "summary": "A person at the door."})


class Source:
    def __init__(self, clip, keys):
        self.clip, self.keys, self.broken = clip, keys, set()

    async def list_clips(self, since):
        return [ClipRef(k, "front_door", NOON, None) for k in self.keys]

    async def fetch(self, ref, target):
        if ref.key in self.broken:
            raise SourceError("busy")
        shutil.copyfile(self.clip, target)


class Vision:
    def __init__(self):
        self.calls, self.error = 0, None

    async def describe(self, frames):
        self.calls += 1
        assert frames and all(f[:2] == b"\xff\xd8" for f in frames)
        if self.error:
            raise self.error
        return person_scene()


class Faces:
    def match(self, frames, gallery):
        assert len(frames) > 2
        return set(gallery)


@pytest.fixture
def make(tmp_path, clip):
    def build(keys=("a",), **env):
        settings = load_intel_settings(
            {"INTEL_DATA_DIR": str(tmp_path), "INTEL_NIGHT_HOURS": "0-0", **env})
        return Pipeline(settings, Store(tmp_path / "t.db"), Source(clip, list(keys)),
                        Vision(), Faces(), lambda: ["Front Door"])
    return build


def only(pipe):
    (event,) = pipe.store.events(True, 10)
    return event


def test_clip_becomes_a_ranked_event_once(make):
    pipe = make()
    asyncio.run(pipe.run_once())
    asyncio.run(pipe.run_once())
    event = only(pipe)
    assert (event.camera, event.status, event.category) == (
        "Front Door", "done", "unknown_person")
    assert pipe._vision.calls == 1
    assert pipe.clip_path(event.id).exists() and pipe.thumb_path(event.id).exists()


def test_enrolled_face_lowers_risk_until_removed(make):
    pipe = make()
    pipe.store.add_face("Ana", b"1234")
    asyncio.run(pipe.run_once())
    assert only(pipe).people == ["Ana"] and only(pipe).category == "known_person"
    assert pipe.store.delete_person(pipe.store.people()[0]["id"])
    assert pipe.store.faces() == {}


def test_outage_keeps_the_clip_waiting(make):
    pipe = make(keys=("a", "b"))
    pipe._vision.error = VisionUnavailable("down")
    for _ in range(MAX_ATTEMPTS + 1):
        asyncio.run(pipe.run_once())
    assert pipe.last_error == "down"
    assert len(pipe.store.pending()) == 2
    pipe._vision.error = None
    asyncio.run(pipe.run_once())
    assert not pipe.store.pending() and pipe.last_error is None


def test_unreadable_clip_ends_up_in_front_of_a_human(make):
    pipe = make()
    pipe._vision.error = VisionFailed("no report")
    for _ in range(MAX_ATTEMPTS):
        asyncio.run(pipe.run_once())
    event = only(pipe)
    assert (event.status, event.category, event.risk) == ("failed", "unanalyzed", 2)


def test_one_unavailable_clip_does_not_block_others(make):
    pipe = make(keys=("a", "b"))
    pipe._source.broken = {"a"}
    asyncio.run(pipe.run_once())
    assert [e.clip_key for e in pipe.store.pending()] == ["a"]
    assert pipe.last_error == "busy"


def test_daily_limit(make):
    pipe = make(keys=("a", "b", "c"), INTEL_DAILY_CLIP_LIMIT="2")
    asyncio.run(pipe.run_once())
    assert pipe._vision.calls == 2 and len(pipe.store.pending()) == 1


def test_expiry_removes_files(make):
    pipe = make()
    asyncio.run(pipe.run_once())
    event = only(pipe)
    pipe._expire(datetime.now(timezone.utc) + timedelta(days=31))
    assert pipe.store.event(event.id) is None
    assert not pipe.clip_path(event.id).exists()


def test_correction(make):
    pipe = make()
    asyncio.run(pipe.run_once())
    pipe.correct(only(pipe), Category.MAIL_CARRIER)
    assert (only(pipe).category, only(pipe).risk) == ("mail_carrier", 1)
