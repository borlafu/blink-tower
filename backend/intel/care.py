"""Alerts for looking after someone: falls, no activity, and going out at night.

A help for family, not an emergency alarm. Blink only records short clips when
something moves, so a fall can go unseen, and alerts come minutes later.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from enum import StrEnum
from typing import Optional

from .config import IntelSettings
from .notify import Notifier, NotifyError
from .risk import is_night
from .store import Event, Store

RECENT_ALERTS = 5
# How long clips may go unchecked before the family is told.
BLIND_AFTER = timedelta(hours=1)
_STEP = timedelta(minutes=15)

URGENT, HIGH = 5, 4


class Watch(StrEnum):
    ROOM = "room"  # Falls, and whether anyone is up and about.
    WAY_OUT = "way_out"  # The same, plus anyone there at night.


def daytime_between(start: datetime, end: datetime, settings: IntelSettings) -> timedelta:
    """Time from ``start`` to ``end``, leaving out the night hours."""

    awake = timedelta()
    while start < end:
        step = min(_STEP, end - start)
        if not is_night(settings.to_local(start), settings.night_hours):
            awake += step
        start += step
    return awake


class Care:
    def __init__(
        self, settings: IntelSettings, store: Store, notifier: Optional[Notifier]
    ) -> None:
        self.notifier = notifier
        self.problem: Optional[str] = None  # Why the last phone alert failed.
        self._settings = settings
        self._store = store
        self._checked_at: Optional[datetime] = None  # Every clip had been looked at.
        self._blind_since: Optional[datetime] = None

    def _time(self, moment: datetime) -> str:
        return self._settings.to_local(moment).strftime("%d %b, %H:%M")

    async def _alert(self, key: str, title: str, message: str, priority: int) -> None:
        send = self.notifier is not None
        if self._store.add_alert(key, title, message, priority, send):
            await self._flush()

    async def _flush(self) -> None:
        """Send what is waiting. Whatever fails stays queued for the next check."""

        if self.notifier is None:
            return
        for alert in self._store.waiting_alerts():
            try:
                await self.notifier.send(
                    alert["title"], alert["message"], alert["priority"]
                )
            except NotifyError as exc:
                self.problem = str(exc)
                return
            self._store.alert_sent(alert["id"])
        self.problem = None

    async def fall(self, event: Event) -> None:
        await self._alert(
            f"fall:{event.id}",
            "Possible fall",
            f"{event.camera}, {self._time(event.recorded_at)}: someone is lying down "
            "and may have fallen. Call or check on them now.",
            URGENT,
        )

    async def way_out(self, event: Event) -> None:
        await self._alert(
            f"way_out:{event.id}",
            "Someone at the way out at night",
            f"{event.camera}, {self._time(event.recorded_at)}: someone was there "
            "during night hours.",
            HIGH,
        )

    def all_checked(self, now: datetime) -> None:
        self._checked_at = now

    async def check(self, started: datetime, now: datetime) -> None:
        """Look for what did not happen, after the round of clips begun at ``started``."""

        since = self._store.nobody_since()
        if since is not None:
            await self._check_blind(started, now)
            await self._check_quiet(since, now)
        await self._flush()

    async def _check_blind(self, started: datetime, now: datetime) -> None:
        if self._checked_at is not None and self._checked_at >= started:
            self._blind_since = None
            return
        if self._blind_since is None:
            self._blind_since = self._checked_at or started
        if now - self._blind_since >= BLIND_AFTER:
            await self._alert(
                f"blind:{self._blind_since.timestamp()}",
                "Care alerts are not working",
                "Some clips have not been checked since "
                f"{self._time(self._blind_since)}, so a fall could go unnoticed. "
                "Open Blink Tower to see why.",
                HIGH,
            )

    async def _check_quiet(self, since: datetime, now: datetime) -> None:
        settings = self._settings
        if is_night(settings.to_local(now), settings.night_hours):
            return
        quiet = daytime_between(since, now, settings)
        if quiet >= timedelta(hours=settings.care_quiet_hours):
            await self._alert(
                f"quiet:{since.timestamp()}",
                "Nobody seen for a while",
                f"No care camera has seen anyone since {self._time(since)}. They "
                "may be out or asleep, or a camera may be off. Check on them.",
                HIGH,
            )
