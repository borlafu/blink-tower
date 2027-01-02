"""Settings for clip analysis, read from the environment.

Separate from ``backend.config`` because all of it is optional: with
``INTEL_ENABLED`` unset the app behaves exactly as it did before. When it is on,
clips are only looked at on this machine unless ``INTEL_PROVIDER`` says otherwise.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, tzinfo
from pathlib import Path
from typing import Mapping, Optional
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..config import PROJECT_ROOT, ConfigError

# The "-instruct" build matters: thinking builds can ignore the output format.
DEFAULT_MODELS = {
    "detector": "yolox-s",  # Built in; INTEL_MODEL does not change it.
    "ollama": "qwen3-vl:4b-instruct",
    "claude": "claude-opus-5-6",
    "claude-plan": "sonnet",  # Whatever Sonnet the installed Claude Code offers.
}
DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_POLL_SECONDS = 60.0
MIN_POLL_SECONDS = 30.0  # Below this Blink starts throttling the account.
DEFAULT_LOOKBACK_HOURS = 24.0
DEFAULT_RETENTION_DAYS = 30.0
# Claude costs money or plan allowance; local clips cost nothing.
DEFAULT_CLAUDE_DAILY_CLIP_LIMIT = 100
DEFAULT_FRAMES_PER_CLIP = 6
# OpenCV's published same-person threshold is 0.363. Calling a stranger family is
# the expensive mistake here, so the default is stricter.
DEFAULT_FACE_THRESHOLD = 0.45
DEFAULT_NIGHT_HOURS = (22, 7)
DEFAULT_CARE_QUIET_HOURS = 4.0

_TRUE = frozenset({"1", "true", "yes", "on"})


@dataclass(frozen=True)
class IntelSettings:
    enabled: bool
    data_dir: Path
    clips_dir: Optional[Path]  # A local folder of clips; None means ask Blink.
    provider: str  # A key of DEFAULT_MODELS.
    model: str
    ollama_url: str
    poll_seconds: float
    lookback_hours: float
    retention_days: float
    daily_clip_limit: Optional[int]  # None means no limit.
    frames_per_clip: int
    face_threshold: float
    night_hours: tuple[int, int]  # (start, end) local hours; may wrap midnight.
    timezone: Optional[tzinfo]  # None means the machine's own timezone.
    care_quiet_hours: float  # Daytime hours without seeing anyone before an alert.
    notify_url: Optional[str]  # An ntfy topic; None means no phone alerts.
    notify_token: Optional[str]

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


def _provider_and_model(env: Mapping[str, str]) -> tuple[str, str]:
    provider = env.get("INTEL_PROVIDER", "").strip().lower() or "detector"
    if provider not in DEFAULT_MODELS:
        raise ConfigError(f"INTEL_PROVIDER must be one of: {', '.join(DEFAULT_MODELS)}.")
    if provider == "detector":
        return provider, DEFAULT_MODELS[provider]
    model = env.get("INTEL_MODEL", "").strip() or DEFAULT_MODELS[provider]
    # Ollama also serves models that run on its own cloud; those are not local.
    if provider == "ollama" and model.lower().endswith("cloud"):
        raise ConfigError(
            f"INTEL_MODEL {model!r} runs on Ollama's cloud, so frames would leave "
            "your network. Pick a model that runs locally."
        )
    return provider, model


def _notify_url(raw: str) -> Optional[str]:
    url = raw.strip()
    if not url:
        return None
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc or not parts.path.strip("/"):
        # The address works like a password, so it is not repeated here.
        raise ConfigError("INTEL_NOTIFY_URL must look like https://ntfy.sh/your-topic.")
    return url


def load_intel_settings(env: Mapping[str, str] = os.environ) -> IntelSettings:
    clips_dir = env.get("INTEL_CLIPS_DIR", "").strip()
    data_dir = env.get("INTEL_DATA_DIR", "").strip()
    provider, model = _provider_and_model(env)
    limit: Optional[int] = None
    if provider.startswith("claude") or env.get("INTEL_DAILY_CLIP_LIMIT", "").strip():
        limit = int(
            _number(env, "INTEL_DAILY_CLIP_LIMIT", DEFAULT_CLAUDE_DAILY_CLIP_LIMIT, 0)
        )
    return IntelSettings(
        enabled=env.get("INTEL_ENABLED", "").strip().lower() in _TRUE,
        data_dir=Path(data_dir) if data_dir else PROJECT_ROOT / "intel_data",
        clips_dir=Path(clips_dir).expanduser() if clips_dir else None,
        provider=provider,
        model=model,
        ollama_url=env.get("INTEL_OLLAMA_URL", "").strip() or DEFAULT_OLLAMA_URL,
        poll_seconds=_number(
            env, "INTEL_POLL_SECONDS", DEFAULT_POLL_SECONDS, MIN_POLL_SECONDS
        ),
        lookback_hours=_number(env, "INTEL_LOOKBACK_HOURS", DEFAULT_LOOKBACK_HOURS, 0),
        retention_days=_number(env, "INTEL_RETENTION_DAYS", DEFAULT_RETENTION_DAYS, 1),
        daily_clip_limit=limit,
        frames_per_clip=int(
            _number(env, "INTEL_FRAMES_PER_CLIP", DEFAULT_FRAMES_PER_CLIP, 1)
        ),
        face_threshold=_number(
            env, "INTEL_FACE_THRESHOLD", DEFAULT_FACE_THRESHOLD, 0.2
        ),
        night_hours=_night_hours(env.get("INTEL_NIGHT_HOURS", "")),
        timezone=_timezone(env.get("INTEL_TIMEZONE", "")),
        care_quiet_hours=_number(
            env, "INTEL_CARE_QUIET_HOURS", DEFAULT_CARE_QUIET_HOURS, 1
        ),
        notify_url=_notify_url(env.get("INTEL_NOTIFY_URL", "")),
        notify_token=env.get("INTEL_NOTIFY_TOKEN", "").strip() or None,
    )
