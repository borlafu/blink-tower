"""Settings for clip analysis, read from the environment.

Separate from ``backend.config`` because all of it is optional: with
``INTEL_ENABLED`` unset the app behaves exactly as it did before, and no image
ever leaves the machine for analysis.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, tzinfo
from pathlib import Path
from typing import Mapping, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..config import PROJECT_ROOT, ConfigError

DEFAULT_MODEL = "claude-opus-5-6"
DEFAULT_POLL_SECONDS = 60.0
MIN_POLL_SECONDS = 30.0  # Below this Blink starts throttling the account.
DEFAULT_LOOKBACK_HOURS = 24.0
DEFAULT_RETENTION_DAYS = 30.0
DEFAULT_DAILY_CLIP_LIMIT = 100
DEFAULT_FRAMES_PER_CLIP = 6
# OpenCV's published same-person threshold is 0.363. Calling a stranger family is
# the expensive mistake here, so the default is stricter.
DEFAULT_FACE_THRESHOLD = 0.45
DEFAULT_NIGHT_HOURS = (22, 7)

_TRUE = frozenset({"1", "true", "yes", "on"})


@dataclass(frozen=True)
class IntelSettings:
    enabled: bool
    data_dir: Path
    clips_dir: Optional[Path]  # A local folder of clips; None means ask Blink.
    model: str
    poll_seconds: float
    lookback_hours: float
    retention_days: float
    daily_clip_limit: int
    frames_per_clip: int
    face_threshold: float
    night_hours: tuple[int, int]  # (start, end) local hours; may wrap midnight.
    timezone: Optional[tzinfo]  # None means the machine's own timezone.

    def to_local(self, moment: datetime) -> datetime:
        return moment.astimezone(self.timezone)


def _number(env: Mapping[str, str], name: str, default: float, minimum: float) -> float:
    raw = env.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise ConfigError(f"Environment variable {name!r} must be a number.") from exc
    if not value >= minimum:
        raise ConfigError(f"Environment variable {name!r} must be at least {minimum:g}.")
    return value


def _night_hours(raw: str) -> tuple[int, int]:
    if not raw.strip():
        return DEFAULT_NIGHT_HOURS
    try:
        start, end = (int(part) for part in raw.split("-"))
    except ValueError as exc:
        raise ConfigError("INTEL_NIGHT_HOURS must look like 22-7.") from exc
    if not (0 <= start <= 23 and 0 <= end <= 23):
        raise ConfigError("INTEL_NIGHT_HOURS must use hours from 0 to 23.")
    return start, end


def _timezone(name: str) -> Optional[tzinfo]:
    if not name.strip():
        return None
    try:
        return ZoneInfo(name.strip())
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ConfigError(f"INTEL_TIMEZONE {name!r} is not a known timezone.") from exc


def load_intel_settings(env: Mapping[str, str] = os.environ) -> IntelSettings:
    clips_dir = env.get("INTEL_CLIPS_DIR", "").strip()
    data_dir = env.get("INTEL_DATA_DIR", "").strip()
    return IntelSettings(
        enabled=env.get("INTEL_ENABLED", "").strip().lower() in _TRUE,
        data_dir=Path(data_dir) if data_dir else PROJECT_ROOT / "intel_data",
        clips_dir=Path(clips_dir).expanduser() if clips_dir else None,
        model=env.get("INTEL_MODEL", "").strip() or DEFAULT_MODEL,
        poll_seconds=_number(
            env, "INTEL_POLL_SECONDS", DEFAULT_POLL_SECONDS, MIN_POLL_SECONDS
        ),
        lookback_hours=_number(env, "INTEL_LOOKBACK_HOURS", DEFAULT_LOOKBACK_HOURS, 0),
        retention_days=_number(env, "INTEL_RETENTION_DAYS", DEFAULT_RETENTION_DAYS, 1),
        daily_clip_limit=int(
            _number(env, "INTEL_DAILY_CLIP_LIMIT", DEFAULT_DAILY_CLIP_LIMIT, 0)
        ),
        frames_per_clip=int(
            _number(env, "INTEL_FRAMES_PER_CLIP", DEFAULT_FRAMES_PER_CLIP, 1)
        ),
        face_threshold=_number(
            env, "INTEL_FACE_THRESHOLD", DEFAULT_FACE_THRESHOLD, 0.2
        ),
        night_hours=_night_hours(env.get("INTEL_NIGHT_HOURS", "")),
        timezone=_timezone(env.get("INTEL_TIMEZONE", "")),
    )
