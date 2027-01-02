import pytest

from backend.intel.detector import Box, summarize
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
