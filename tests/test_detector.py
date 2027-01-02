import numpy as np
import cv2
import pytest

from backend.intel.detector import Box, Detector, summarize
from backend.intel.scene import Confidence, Person, PersonRole


def box(label, score=0.9, x=0.0):
    return Box(label, score, x, 0, 100, 100)


@pytest.mark.parametrize("frames, people, animals, vehicles, confidence, summary", [
    ([[], []], 0, [], [], "high", "Nothing recognised."),
    ([[box("person")], [box("person"), box("person", x=300)]], 2, [], [], "high", "2 people."),
    # A faint person still counts, but as unsure.
    ([[box("person", 0.35)], []], 1, [], [], "low", "Possibly a person."),
    ([[box("cat", 0.35)], []], 0, [], [], "high", "Nothing recognised."),
    # A parked car is scenery, even when its label flickers.
    ([[box("car")], [box("truck")], [box("car")]], 0, [], [], "high", "Nothing recognised."),
    ([[box("car", x=i * 90)] for i in range(4)], 0, [], ["car"], "high", "A moving car."),
    ([[box("dog"), box("car")]] * 3, 0, ["dog"], [], "high", "1 dog."),
])
def test_summarize(frames, people, animals, vehicles, confidence, summary):
    report = summarize(frames).report
    assert (len(report.people), report.animals, report.vehicles) == (people, animals, vehicles)
    assert (report.confidence.value, report.summary) == (confidence, summary)


def test_closer_look_cannot_make_a_clear_person_vanish():
    sure, unsure = summarize([[box("person")]]), summarize([[box("person", 0.35)]])
    empty = summarize([[]]).report
    assert len(sure.merge(empty).people) == 1
    assert unsure.merge(empty).people == []
    courier = empty.model_copy(
        update={"people": [Person(role=PersonRole.DELIVERY, evidence="parcel")]})
    assert sure.merge(courier) is courier
    assert unsure.report.confidence is Confidence.LOW


UPRIGHT = Box("person", 0.9, 0, 0, 40, 100)
FLAT = Box("person", 0.35, 0, 0, 100, 40)


@pytest.mark.parametrize("seen, turned, lying", [
    ([UPRIGHT] * 12, None, False),
    ([UPRIGHT] * 10 + [FLAT] * 2, None, True),
    ([UPRIGHT] * 11 + [FLAT], None, False),  # Could be a misread.
    ([FLAT] * 8 + [UPRIGHT] * 4, None, False),  # Back on their feet.
    # Missed in the normal picture, found once it is turned.
    ([None] * 12, UPRIGHT, True),
    ([None] * 12, FLAT, False),  # A standing person, turned.
    ([None] * 12, Box("person", 0.4, 0, 0, 40, 100), False),
])
def test_lying(tmp_path, seen, turned, lying):
    detector, normal = Detector(tmp_path), iter(seen)

    def detect(image):
        found = next(normal) if image.shape[1] > image.shape[0] else turned
        return [found] if found else []

    detector._detect = detect
    frame = cv2.imencode(".jpg", np.zeros((90, 160, 3), np.uint8))[1].tobytes()
    sighting = detector.look([frame] * 12, find_lying=True)
    assert sighting.lying is lying
    if lying:
        assert sighting.report.people and sighting.report.confidence is Confidence.HIGH
