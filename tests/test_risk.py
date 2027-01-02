from datetime import datetime

import pytest

from backend.intel.risk import Category, Risk, Zone, assess, corrected, is_night
from backend.intel.scene import Behaviour, Confidence, Person, PersonRole, SceneReport


def scene(*roles, behaviours=(), animals=(), vehicles=(), confidence=Confidence.HIGH):
    return SceneReport(
        people=[Person(role=role, evidence="") for role in roles],
        animals=list(animals),
        vehicles=list(vehicles),
        behaviours=list(behaviours),
        confidence=confidence,
        summary="",
    )


UNCLEAR, MAIL, COURIER = PersonRole.UNCLEAR, PersonRole.MAIL_CARRIER, PersonRole.DELIVERY


@pytest.mark.parametrize(
    "report, known, zone, night, category, risk",
    [
        (scene(), [], Zone.ENTRY, False, Category.NO_SUBJECT, Risk.INFO),
        (scene(animals=["cat"]), [], Zone.PRIVATE, True, Category.ANIMAL, Risk.LOW),
        (scene(UNCLEAR), ["Ana"], Zone.PRIVATE, True, Category.KNOWN_PERSON, Risk.LOW),
        (scene(UNCLEAR), [], Zone.ENTRY, False, Category.UNKNOWN_PERSON, Risk.MEDIUM),
        (scene(UNCLEAR), [], Zone.ENTRY, True, Category.UNKNOWN_PERSON, Risk.HIGH),
        (scene(UNCLEAR), [], Zone.PRIVATE, False, Category.UNKNOWN_PERSON, Risk.HIGH),
        (scene(UNCLEAR), [], Zone.STREET, False, Category.UNKNOWN_PERSON, Risk.LOW),
        (scene(MAIL), [], Zone.ENTRY, False, Category.MAIL_CARRIER, Risk.LOW),
        # A uniform is not a pass at night or inside the house.
        (scene(COURIER), [], Zone.ENTRY, True, Category.DELIVERY, Risk.MEDIUM),
        (scene(COURIER), [], Zone.PRIVATE, False, Category.DELIVERY, Risk.HIGH),
        # One family member does not vouch for the stranger next to them.
        (scene(UNCLEAR, UNCLEAR), ["Ana"], Zone.ENTRY, False,
         Category.UNKNOWN_PERSON, Risk.MEDIUM),
        # Ana receiving a parcel.
        (scene(UNCLEAR, COURIER), ["Ana"], Zone.ENTRY, False, Category.DELIVERY, Risk.LOW),
        # A stranger with a dog is a stranger.
        (scene(UNCLEAR, animals=["dog"]), [], Zone.ENTRY, False,
         Category.UNKNOWN_PERSON, Risk.MEDIUM),
        (scene(COURIER, behaviours=[Behaviour.TAKING_PACKAGE]), [], Zone.ENTRY, False,
         Category.DELIVERY, Risk.MEDIUM),
        (scene(MAIL, behaviours=[Behaviour.FORCING_ENTRY]), [], Zone.ENTRY, False,
         Category.MAIL_CARRIER, Risk.HIGH),
        (scene(UNCLEAR, behaviours=[Behaviour.WEAPON]), ["Ana"], Zone.ENTRY, False,
         Category.KNOWN_PERSON, Risk.HIGH),
        # Ana on the floor is not a harmless known person.
        (scene(UNCLEAR, behaviours=[Behaviour.FALLEN]), ["Ana"], Zone.ENTRY, False,
         Category.POSSIBLE_FALL, Risk.HIGH),
        (scene(animals=["cat"], confidence=Confidence.LOW), [], Zone.ENTRY, True,
         Category.ANIMAL, Risk.MEDIUM),
    ],
)
def test_assess(report, known, zone, night, category, risk):
    result = assess(report, known, zone, night)
    assert (result.category, result.risk) == (category, risk)
    assert result.reasons


@pytest.mark.parametrize(
    "zone, night, place",
    [
        (Zone.PRIVATE, False, "in a private zone"),
        (Zone.ENTRY, True, "at an entrance at night"),
        (Zone.STREET, False, "on a street camera by day"),
    ],
)
def test_stranger_reasons_say_where(zone, night, place):
    assert assess(scene(UNCLEAR), [], zone, night).reasons == (
        "a person was not recognised", place)
    assert corrected(Category.UNKNOWN_PERSON, zone, night).reasons == (
        "corrected by you", place)


@pytest.mark.parametrize(
    "hour, hours, expected",
    [(23, (22, 7), True), (6, (22, 7), True), (7, (22, 7), False), (12, (22, 7), False),
     (2, (1, 5), True), (5, (1, 5), False)],
)
def test_is_night(hour, hours, expected):
    assert is_night(datetime(2026, 1, 1, hour), hours) is expected


@pytest.mark.parametrize("night, risk", [(True, Risk.MEDIUM), (False, Risk.LOW)])
def test_known_person_at_the_way_out(night, risk):
    result = assess(scene(UNCLEAR), ["Ana"], Zone.ENTRY, night, way_out=True)
    assert (result.category, result.risk) == (Category.KNOWN_PERSON, risk)
