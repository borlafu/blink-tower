"""What the vision model is allowed to report about a clip."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class PersonRole(StrEnum):
    MAIL_CARRIER = "mail_carrier"
    DELIVERY = "delivery_courier"
    SERVICE = "service_worker"
    UNCLEAR = "unclear"


class Behaviour(StrEnum):
    DELIVERING_PACKAGE = "delivering_package"
    TAKING_PACKAGE = "taking_package"
    PASSING_BY = "passing_by"
    AT_DOOR = "at_door"
    LOITERING = "loitering"
    PEERING = "looking_into_windows_or_doors"
    TRYING_HANDLE = "trying_door_or_window_handle"
    FACE_COVERED = "deliberately_hiding_face"
    CLIMBING = "climbing_fence_wall_or_window"
    FORCING_ENTRY = "forcing_entry"
    WEAPON = "weapon_visible"
    TAMPERING = "tampering_with_camera"
    FALLEN = "fallen"


class Confidence(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Person(_Strict):
    role: PersonRole
    evidence: str


class SceneReport(_Strict):
    people: list[Person]
    animals: list[str]
    vehicles: list[str]
    behaviours: list[Behaviour]
    confidence: Confidence
    summary: str
