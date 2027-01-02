"""Turns what was seen in a clip into a category and a risk level.

Pure rules, on purpose. The vision model only reports what is visible; it never
picks the risk level. That keeps every ranking explainable (each one carries its
reasons) and means text held up to a camera cannot talk its way to "low".
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import IntEnum, StrEnum
from typing import Optional, Sequence

from .scene import Behaviour, Confidence, PersonRole, SceneReport


class Risk(IntEnum):
    INFO = 0
    LOW = 1
    MEDIUM = 2
    HIGH = 3


class Category(StrEnum):
    NO_SUBJECT = "no_subject"
    ANIMAL = "animal"
    VEHICLE = "vehicle"
    KNOWN_PERSON = "known_person"
    MAIL_CARRIER = "mail_carrier"
    DELIVERY = "delivery"
    SERVICE_WORKER = "service_worker"
    UNKNOWN_PERSON = "unknown_person"
    POSSIBLE_FALL = "possible_fall"
    UNANALYZED = "unanalyzed"


class Zone(StrEnum):
    """What a camera looks at, which decides how odd a stranger there is."""

    ENTRY = "entry"  # Front door, porch: strangers turn up legitimately.
    PRIVATE = "private"  # Indoors, back garden: nobody unknown belongs here.
    STREET = "street"  # Mostly public space: passers-by are normal.


SEVERE = {
    Behaviour.FORCING_ENTRY: "someone is trying to force their way in",
    Behaviour.CLIMBING: "someone is climbing a fence, wall or window",
    Behaviour.WEAPON: "a possible weapon is visible",
    Behaviour.TAMPERING: "someone is interfering with the camera",
}
SUSPICIOUS = {
    Behaviour.TRYING_HANDLE: "someone tried a door or window handle",
    Behaviour.LOITERING: "someone is lingering",
    Behaviour.PEERING: "someone is looking in through a window or door",
    Behaviour.TAKING_PACKAGE: "someone is taking a package away",
    Behaviour.FACE_COVERED: "someone is hiding their face",
}
ROLE_CATEGORY = {
    PersonRole.MAIL_CARRIER: (Category.MAIL_CARRIER, "looks like a mail carrier"),
    PersonRole.DELIVERY: (Category.DELIVERY, "looks like a delivery courier"),
    PersonRole.SERVICE: (Category.SERVICE_WORKER, "looks like a service worker"),
}


@dataclass(frozen=True)
class Assessment:
    category: Category
    risk: Risk
    reasons: tuple[str, ...]


def is_night(local_time: datetime, night_hours: tuple[int, int]) -> bool:
    start, end = night_hours
    if start <= end:
        return start <= local_time.hour < end
    return local_time.hour >= start or local_time.hour < end


def _unknown_person_risk(zone: Zone, night: bool) -> Risk:
    if zone is Zone.PRIVATE:
        return Risk.HIGH
    if zone is Zone.STREET:
        return Risk.MEDIUM if night else Risk.LOW
    return Risk.HIGH if night else Risk.MEDIUM


def _place(zone: Zone, night: bool) -> str:
    """Where and when a stranger was seen: the other half of why they rank so."""

    if zone is Zone.PRIVATE:
        return "in a private zone"
    where = "on a street camera" if zone is Zone.STREET else "at an entrance"
    return f"{where} {'at night' if night else 'by day'}"


def assess(
    scene: SceneReport,
    known_people: Sequence[str],
    zone: Zone,
    night: bool,
    way_out: bool = False,
) -> Assessment:
    """Rank one clip. ``known_people`` are names matched by local face matching.

    ``way_out`` marks a door that someone in care should not use alone at night.
    """

    reasons: list[str] = []
    # A matched face is proof of a person even if the scene report missed them.
    working = [p.role for p in scene.people if p.role in ROLE_CATEGORY]
    plain = len(scene.people) - len(working)
    strangers = max(0, plain - len(known_people))

    if strangers:
        category, risk = Category.UNKNOWN_PERSON, _unknown_person_risk(zone, night)
        reasons.append(
            "a person was not recognised"
            if strangers == 1
            else f"{strangers} people were not recognised"
        )
        reasons.append(_place(zone, night))
        if known_people:
            reasons.append(f"{', '.join(known_people)} also present")
    elif working:
        category, reason = ROLE_CATEGORY[working[0]]
        risk = Risk.LOW
        reasons.append(reason)
        # A uniform is easy to fake, so it only earns trust where and when
        # such a visit makes sense.
        if zone is Zone.PRIVATE:
            risk = Risk.HIGH
            reasons.append("but this is a private area")
        elif night:
            risk = Risk.MEDIUM
            reasons.append("but it is night")
    elif known_people:
        category, risk = Category.KNOWN_PERSON, Risk.LOW
        reasons.append(f"recognised {', '.join(known_people)}")
        if way_out and night:
            risk = Risk.MEDIUM
            reasons.append("but they are at the way out at night")
    elif scene.animals:
        category, risk = Category.ANIMAL, Risk.LOW
        reasons.append(f"only animals: {', '.join(scene.animals)}")
    elif scene.vehicles:
        category, risk = Category.VEHICLE, Risk.LOW
        reasons.append(f"only vehicles: {', '.join(scene.vehicles)}")
    else:
        category, risk = Category.NO_SUBJECT, Risk.INFO
        reasons.append("nothing of interest visible")

    behaviours = dict.fromkeys(scene.behaviours)
    severe = [SEVERE[b] for b in behaviours if b in SEVERE]
    suspicious = [SUSPICIOUS[b] for b in behaviours if b in SUSPICIOUS]
    if severe:
        risk = Risk.HIGH
        reasons = severe + reasons
    if suspicious and category is not Category.KNOWN_PERSON:
        risk = Risk(min(risk + 1, Risk.HIGH))
        reasons = suspicious + reasons
    if Behaviour.FALLEN in behaviours:
        category, risk = Category.POSSIBLE_FALL, Risk.HIGH
        reasons = ["someone is lying down and may have fallen", *reasons]

    if scene.confidence is Confidence.LOW and risk < Risk.MEDIUM:
        risk = Risk.MEDIUM
        reasons.append("the picture was too unclear to be sure")

    return Assessment(category, risk, tuple(reasons))


def unanalyzed(reason: str) -> Assessment:
    """A clip nobody looked at is not a safe clip: ask a human to check it."""

    return Assessment(Category.UNANALYZED, Risk.MEDIUM, (reason,))


# Risk given to a clip once a person has said what it shows.
_CORRECTED_RISK: dict[Category, Optional[Risk]] = {
    Category.NO_SUBJECT: Risk.INFO,
    Category.ANIMAL: Risk.LOW,
    Category.VEHICLE: Risk.LOW,
    Category.KNOWN_PERSON: Risk.LOW,
    Category.MAIL_CARRIER: Risk.LOW,
    Category.DELIVERY: Risk.LOW,
    Category.SERVICE_WORKER: Risk.LOW,
    Category.POSSIBLE_FALL: Risk.HIGH,
    Category.UNKNOWN_PERSON: None,  # Depends on where and when.
}


def corrected(category: Category, zone: Zone, night: bool) -> Assessment:
    risk = _CORRECTED_RISK[category]
    reasons = ("corrected by you",)
    if risk is None:
        risk = _unknown_person_risk(zone, night)
        reasons += (_place(zone, night),)
    return Assessment(category, risk, reasons)
