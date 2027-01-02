import asyncio
import shutil
from datetime import datetime, timedelta, timezone

import pytest

from backend.intel.detector import Box, summarize
from backend.intel.models import ModelError
from backend.intel.config import load_intel_settings
from backend.intel.pipeline import MAX_ATTEMPTS, Pipeline
from backend.intel.notify import NotifyError
from backend.intel.risk import Category, Zone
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


class Detector:
    def __init__(self):
        self.label, self.error, self.lying = "person", None, False

    def look(self, frames, find_lying):
        assert len(frames) == 12 and all(f[:2] == b"\xff\xd8" for f in frames)
        if self.error:
            raise self.error
        return summarize([[Box(self.label, 0.9, 0, 0, 10, 10)]] * len(frames),
                         [self.lying and find_lying] * 4)


class Vision:
    def __init__(self):
        self.calls, self.error = 0, None

    async def describe(self, frames):
        self.calls += 1
        assert len(frames) == 6
        if self.error:
            raise self.error
        return person_scene()


class Phone:
    def __init__(self):
        self.sent, self.down = [], False

    async def send(self, title, message, priority):
        if self.down:
            raise NotifyError("down")
        self.sent.append((title, message, priority))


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
                        Detector(), Vision(), Faces(), lambda: ["Front Door"], Phone())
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


def test_no_person_means_no_closer_look(make):
    pipe = make()
    pipe._detector.label = "cat"
    asyncio.run(pipe.run_once())
    assert only(pipe).category == "animal" and pipe._vision.calls == 0


def test_works_without_a_second_model(make):
    pipe = make()
    pipe._vision = None
    asyncio.run(pipe.run_once())
    assert (only(pipe).category, only(pipe).summary) == ("unknown_person", "1 person.")


@pytest.mark.parametrize("error", [VisionUnavailable("down"), VisionFailed("down")])
def test_outage_still_ranks_the_clip(make, error):
    pipe = make()
    pipe._vision.error = error
    asyncio.run(pipe.run_once())
    event = only(pipe)
    assert (event.status, event.category) == ("done", "unknown_person")
    assert event.reasons[-1] == "no closer look: down" and pipe.last_error == "down"


def test_missing_detector_keeps_clips_waiting(make):
    pipe = make(keys=("a", "b"))
    pipe._detector.error = ModelError("no download")
    for _ in range(MAX_ATTEMPTS + 1):
        asyncio.run(pipe.run_once())
    assert len(pipe.store.pending()) == 2 and pipe.last_error == "no download"


def test_unreadable_clip_ends_up_in_front_of_a_human(make, tmp_path):
    pipe = make()
    pipe._source.clip = tmp_path / "broken.mp4"
    pipe._source.clip.write_bytes(b"not a video")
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


def test_daily_limit_only_skips_the_closer_look(make):
    pipe = make(keys=("a", "b", "c"), INTEL_DAILY_CLIP_LIMIT="2")
    asyncio.run(pipe.run_once())
    assert pipe._vision.calls == 2 and not pipe.store.pending()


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


def test_fall_reaches_the_phone_before_the_closer_look_and_only_once(make):
    pipe = make()
    pipe.store.set_care("Front Door", "room", NOON)
    pipe._detector.lying = True
    order = []

    async def describe(frames):
        order.append(len(pipe.care.notifier.sent))
        return person_scene()

    pipe._vision.describe = describe
    asyncio.run(pipe.run_once())
    pipe.store.requeue(only(pipe).id)
    asyncio.run(pipe.run_once())
    assert order == [1, 1]
    ((title, message, priority),) = pipe.care.notifier.sent
    assert (title, priority) == ("Possible fall", 5) and "Front Door" in message
    assert (only(pipe).category, only(pipe).risk) == ("possible_fall", 3)


def test_lying_down_is_ignored_on_other_cameras(make):
    pipe = make()
    pipe._detector.lying = True
    asyncio.run(pipe.run_once())
    assert only(pipe).category == "unknown_person" and not pipe.care.notifier.sent


def test_way_out_at_night(make):
    pipe = make(INTEL_NIGHT_HOURS="0-23", INTEL_TIMEZONE="UTC")
    pipe._context = lambda event: (Zone.ENTRY, True)
    pipe.store.add_face("Ana", b"1234")
    pipe.store.set_care("Front Door", "way_out", NOON)
    asyncio.run(pipe.run_once())
    assert (only(pipe).category, only(pipe).risk) == ("known_person", 2)
    ((title, message, _),) = pipe.care.notifier.sent
    assert title == "Someone at the way out at night" and "Ana" not in message


def test_only_a_clear_person_counts_as_seen(make):
    pipe = make()
    pipe.store.set_care("Front Door", "room", NOON)
    pipe._detector.label = "cat"
    asyncio.run(pipe.run_once())
    assert pipe.store.last_seen() is None
    pipe._detector.label = "person"
    pipe.store.requeue(only(pipe).id)
    asyncio.run(pipe.run_once())
    assert abs(pipe.store.last_seen() - NOON) < timedelta(seconds=1)
