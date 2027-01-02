"""HTTP routes for clip analysis, all under /api/intel.

They sit behind the same access gate and CSRF rule as the rest of the API
(``backend/access.py``).
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from .care import RECENT_ALERTS, Watch
from .faces import FaceError
from .models import ModelError
from .notify import NotifyError
from .pipeline import Pipeline
from .risk import Category, Risk, Zone
from .store import Event

MAX_PHOTO_BYTES = 10 * 1024 * 1024
MAX_NAME_LENGTH = 60
NO_STORE = {"Cache-Control": "no-store"}

router = APIRouter(prefix="/api/intel")


class IntelError(RuntimeError):
    def __init__(self, message: str, status: int) -> None:
        super().__init__(message)
        self.status = status


def _ok(data=None) -> dict:
    return {"success": True, "data": data, "error": None}


def get_pipeline(request: Request) -> Pipeline:
    pipeline = request.app.state.intel
    if pipeline is None:
        raise IntelError("Clip analysis is off. Set INTEL_ENABLED=1 to use it.", 409)
    return pipeline


def get_event(event_id: int, pipeline: Pipeline = Depends(get_pipeline)) -> Event:
    event = pipeline.store.event(event_id)
    if event is None:
        raise IntelError("That event no longer exists.", 404)
    return event


def _event_json(event: Event, pipeline: Pipeline) -> dict:
    return {
        "id": event.id,
        "camera": event.camera,
        "recorded_at": event.recorded_at.isoformat(),
        "status": event.status,
        "category": event.category,
        "risk": Risk(event.risk).name.lower() if event.risk is not None else None,
        "reasons": event.reasons,
        "summary": event.summary,
        "people": event.people,
        "reviewed": event.reviewed,
        "has_clip": pipeline.clip_path(event.id).exists(),
        "has_thumb": pipeline.thumb_path(event.id).exists(),
    }


def _care_json(pipeline: Pipeline) -> dict:
    last_seen = pipeline.store.last_seen()
    return {
        "cameras": pipeline.store.care(),
        "last_seen": last_seen.isoformat() if last_seen else None,
        "quiet_hours": pipeline.settings.care_quiet_hours,
        "phone": pipeline.care.notifier is not None,
        "problem": pipeline.care.problem,
        "alerts": [
            {
                "title": alert["title"],
                "message": alert["message"],
                "at": datetime.fromtimestamp(
                    alert["created_at"], timezone.utc
                ).isoformat(),
                "waiting": bool(alert["waiting"]),
            }
            for alert in pipeline.store.recent_alerts(RECENT_ALERTS)
        ],
    }


@router.get("/status")
async def status(request: Request) -> dict:
    pipeline: Optional[Pipeline] = request.app.state.intel
    if pipeline is None:
        return _ok({"enabled": False})
    settings = pipeline.settings
    return _ok(
        {
            "enabled": True,
            "provider": settings.provider,
            "model": settings.model,
            "source": "folder" if settings.clips_dir else "blink",
            "pending": len(pipeline.store.pending()),
            "sent_today": pipeline.clips_sent_today(),
            "daily_limit": settings.daily_clip_limit,
            "last_checked": (
                pipeline.last_checked.isoformat() if pipeline.last_checked else None
            ),
            "error": pipeline.last_error,
            "zones": pipeline.store.zones(),
            "care": _care_json(pipeline),
        }
    )


@router.get("/events")
async def events(
    include_reviewed: bool = False,
    limit: int = Query(50, ge=1, le=200),
    pipeline: Pipeline = Depends(get_pipeline),
) -> dict:
    found = pipeline.store.events(include_reviewed, limit)
    return _ok([_event_json(event, pipeline) for event in found])


class EventPatch(BaseModel):
    reviewed: Optional[bool] = None
    category: Optional[Category] = None


@router.patch("/events/{event_id}")
async def update_event(
    patch: EventPatch,
    event: Event = Depends(get_event),
    pipeline: Pipeline = Depends(get_pipeline),
) -> dict:
    if patch.category is Category.UNANALYZED:
        raise IntelError("Pick what the clip shows.", 422)
    if patch.category is not None:
        pipeline.correct(event, patch.category)
    if patch.reviewed is not None:
        pipeline.store.set_reviewed(event.id, patch.reviewed)
    return _ok(_event_json(get_event(event.id, pipeline), pipeline))


@router.post("/events/{event_id}/retry")
async def retry_event(
    event: Event = Depends(get_event), pipeline: Pipeline = Depends(get_pipeline)
) -> dict:
    pipeline.store.requeue(event.id)
    pipeline.wake()
    return _ok()


@router.get("/events/{event_id}/clip")
async def event_clip(
    event: Event = Depends(get_event), pipeline: Pipeline = Depends(get_pipeline)
) -> FileResponse:
    path = pipeline.clip_path(event.id)
    if not path.exists():
        raise IntelError("The clip has not been fetched.", 404)
    return FileResponse(path, media_type="video/mp4", headers=NO_STORE)


@router.get("/events/{event_id}/thumb")
async def event_thumb(
    event: Event = Depends(get_event), pipeline: Pipeline = Depends(get_pipeline)
) -> FileResponse:
    path = pipeline.thumb_path(event.id)
    if not path.exists():
        raise IntelError("There is no preview yet.", 404)
    return FileResponse(path, media_type="image/jpeg", headers=NO_STORE)


@router.get("/people")
async def people(pipeline: Pipeline = Depends(get_pipeline)) -> dict:
    return _ok(pipeline.store.people())


@router.post("/people/photo")
async def add_photo(
    request: Request, name: str, pipeline: Pipeline = Depends(get_pipeline)
) -> dict:
    """Learn a face. The body is the image itself; it is not kept."""

    name = " ".join(name.split())
    if not 0 < len(name) <= MAX_NAME_LENGTH:
        raise IntelError(f"Use a name of 1 to {MAX_NAME_LENGTH} characters.", 422)
    photo = bytearray()
    async for chunk in request.stream():
        photo += chunk
        if len(photo) > MAX_PHOTO_BYTES:
            raise IntelError("That photo is larger than 10 MB.", 413)
    try:
        template = await asyncio.to_thread(pipeline.faces.enrol, bytes(photo))
    except FaceError as exc:
        raise IntelError(str(exc), 422) from exc
    except ModelError as exc:
        raise IntelError(str(exc), 503) from exc
    pipeline.store.add_face(name, template)
    return _ok(pipeline.store.people())


@router.delete("/people/{person_id}")
async def delete_person(
    person_id: int, pipeline: Pipeline = Depends(get_pipeline)
) -> dict:
    if not pipeline.store.delete_person(person_id):
        raise IntelError("That person is not enrolled.", 404)
    return _ok(pipeline.store.people())


class ZoneBody(BaseModel):
    camera: str
    zone: Zone


@router.put("/zones")
async def set_zone(body: ZoneBody, pipeline: Pipeline = Depends(get_pipeline)) -> dict:
    pipeline.store.set_zone(body.camera, body.zone)
    return _ok(pipeline.store.zones())


class CareBody(BaseModel):
    camera: str
    watch: Optional[Watch]


@router.put("/care")
async def set_care(body: CareBody, pipeline: Pipeline = Depends(get_pipeline)) -> dict:
    watch = body.watch.value if body.watch else None
    pipeline.store.set_care(body.camera, watch, datetime.now(timezone.utc))
    return _ok(_care_json(pipeline))


@router.post("/care/test")
async def test_alert(pipeline: Pipeline = Depends(get_pipeline)) -> dict:
    """Send a harmless alert, so that people find out now if it does not arrive."""

    if pipeline.care.notifier is None:
        raise IntelError("Set INTEL_NOTIFY_URL first, then restart Blink Tower.", 409)
    try:
        await pipeline.care.notifier.send(
            "Blink Tower test", "Care alerts will arrive like this one.", 3
        )
    except NotifyError as exc:
        raise IntelError(str(exc), 502) from exc
    return _ok()
