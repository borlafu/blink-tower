"""SQLite storage for events, enrolled people and camera zones."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, Sequence

from .risk import Assessment, Zone

_SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    clip_key TEXT NOT NULL UNIQUE,
    camera TEXT NOT NULL,
    recorded_at REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0,
    analyzed_at REAL,
    category TEXT,
    risk INTEGER,
    reasons TEXT NOT NULL DEFAULT '[]',
    summary TEXT,
    people TEXT NOT NULL DEFAULT '[]',
    reviewed INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS events_by_time ON events (recorded_at);
CREATE TABLE IF NOT EXISTS people (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE
);
CREATE TABLE IF NOT EXISTS faces (
    id INTEGER PRIMARY KEY,
    person_id INTEGER NOT NULL REFERENCES people (id) ON DELETE CASCADE,
    template BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS zones (camera TEXT PRIMARY KEY, zone TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS care (
    camera TEXT PRIMARY KEY,
    watch TEXT NOT NULL,
    since REAL NOT NULL,
    last_seen REAL
);
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY,
    key TEXT NOT NULL UNIQUE,
    created_at REAL NOT NULL,
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    priority INTEGER NOT NULL,
    waiting INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS usage (day TEXT PRIMARY KEY, clips INTEGER NOT NULL);
"""


@dataclass(frozen=True)
class Event:
    id: int
    clip_key: str
    camera: str
    recorded_at: datetime
    status: str  # pending, done or failed
    attempts: int
    category: Optional[str]
    risk: Optional[int]
    reasons: list[str]
    summary: Optional[str]
    people: list[str]
    reviewed: bool


class Store:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        # Create it owner-only before SQLite writes face templates into it.
        os.close(os.open(path, os.O_CREAT | os.O_RDWR, 0o600))
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.execute("PRAGMA secure_delete = ON")  # Deleted faces are erased.
        self._db.executescript(_SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _run(self, sql: str, args: Sequence[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            return self._db.execute(sql, args)

    def _all(self, sql: str, args: Sequence[Any] = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    # Events

    def add_clip(self, clip_key: str, camera: str, recorded_at: datetime) -> bool:
        """Queue a clip; returns False when it is already known."""

        cursor = self._run(
            "INSERT OR IGNORE INTO events (clip_key, camera, recorded_at) VALUES (?, ?, ?)",
            (clip_key, camera, recorded_at.timestamp()),
        )
        return cursor.rowcount == 1

    def event(self, event_id: int) -> Optional[Event]:
        rows = self._all("SELECT * FROM events WHERE id = ?", (event_id,))
        return _event(rows[0]) if rows else None

    def pending(self) -> list[Event]:
        """Clips awaiting analysis, newest first: recent motion matters most."""

        return [
            _event(row)
            for row in self._all(
                "SELECT * FROM events WHERE status = 'pending' ORDER BY recorded_at DESC"
            )
        ]

    def events(self, include_reviewed: bool, limit: int) -> list[Event]:
        """Unreviewed first, then by risk, then newest."""

        where = "" if include_reviewed else "WHERE reviewed = 0"
        return [
            _event(row)
            for row in self._all(
                f"SELECT * FROM events {where} "
                "ORDER BY reviewed, COALESCE(risk, -1) DESC, recorded_at DESC LIMIT ?",
                (limit,),
            )
        ]

    def save_result(
        self,
        event_id: int,
        status: str,
        assessment: Assessment,
        summary: Optional[str],
        people: Sequence[str],
    ) -> None:
        self._run(
            "UPDATE events SET status = ?, category = ?, risk = ?, reasons = ?, "
            "summary = ?, people = ?, analyzed_at = ? WHERE id = ?",
            (
                status,
                assessment.category.value,
                int(assessment.risk),
                json.dumps(assessment.reasons),
                summary,
                json.dumps(list(people)),
                datetime.now(timezone.utc).timestamp(),
                event_id,
            ),
        )

    def correct(self, event_id: int, assessment: Assessment) -> None:
        self._run(
            "UPDATE events SET status = 'done', category = ?, risk = ?, reasons = ? "
            "WHERE id = ?",
            (
                assessment.category.value,
                int(assessment.risk),
                json.dumps(assessment.reasons),
                event_id,
            ),
        )

    def set_reviewed(self, event_id: int, reviewed: bool) -> None:
        self._run("UPDATE events SET reviewed = ? WHERE id = ?", (reviewed, event_id))

    def add_attempt(self, event_id: int) -> int:
        self._run("UPDATE events SET attempts = attempts + 1 WHERE id = ?", (event_id,))
        event = self.event(event_id)
        return event.attempts if event else 0

    def requeue(self, event_id: int) -> None:
        self._run(
            "UPDATE events SET status = 'pending', attempts = 0, category = NULL, "
            "risk = NULL, reasons = '[]' WHERE id = ?",
            (event_id,),
        )

    def delete_before(self, moment: datetime) -> list[int]:
        """Drop events recorded before ``moment``; returns their ids."""

        rows = self._all(
            "DELETE FROM events WHERE recorded_at < ? RETURNING id", (moment.timestamp(),)
        )
        return [row["id"] for row in rows]

    # Daily spend limit

    def clips_sent(self, day: str) -> int:
        rows = self._all("SELECT clips FROM usage WHERE day = ?", (day,))
        return rows[0]["clips"] if rows else 0

    def count_sent(self, day: str) -> None:
        self._run(
            "INSERT INTO usage (day, clips) VALUES (?, 1) "
            "ON CONFLICT (day) DO UPDATE SET clips = clips + 1",
            (day,),
        )

    # People

    def people(self) -> list[dict]:
        return [
            dict(row)
            for row in self._all(
                "SELECT p.id, p.name, COUNT(f.id) AS photos FROM people p "
                "LEFT JOIN faces f ON f.person_id = p.id GROUP BY p.id ORDER BY p.name"
            )
        ]

    def add_face(self, name: str, template: bytes) -> None:
        """Add a face to a person, creating the person on first use."""

        with self._lock, self._db:
            self._db.execute("BEGIN")
            self._db.execute("INSERT OR IGNORE INTO people (name) VALUES (?)", (name,))
            self._db.execute(
                "INSERT INTO faces (person_id, template) "
                "SELECT id, ? FROM people WHERE name = ?",
                (template, name),
            )

    def delete_person(self, person_id: int) -> bool:
        return self._run("DELETE FROM people WHERE id = ?", (person_id,)).rowcount == 1

    def faces(self) -> dict[int, list[bytes]]:
        gallery: dict[int, list[bytes]] = {}
        for row in self._all("SELECT person_id, template FROM faces"):
            gallery.setdefault(row["person_id"], []).append(row["template"])
        return gallery

    # Camera zones

    def zones(self) -> dict[str, Zone]:
        return {r["camera"]: Zone(r["zone"]) for r in self._all("SELECT * FROM zones")}

    def set_zone(self, camera: str, zone: Zone) -> None:
        self._run(
            "INSERT INTO zones (camera, zone) VALUES (?, ?) "
            "ON CONFLICT (camera) DO UPDATE SET zone = excluded.zone",
            (camera, zone.value),
        )


    # Care alerts

    def care(self) -> dict[str, str]:
        """How each camera in care is watched: see ``care.Watch``."""

        return {r["camera"]: r["watch"] for r in self._all("SELECT * FROM care")}

    def set_care(self, camera: str, watch: Optional[str], now: datetime) -> None:
        if watch is None:
            self._run("DELETE FROM care WHERE camera = ?", (camera,))
            return
        self._run(
            "INSERT INTO care (camera, watch, since) VALUES (?, ?, ?) "
            "ON CONFLICT (camera) DO UPDATE SET watch = excluded.watch",
            (camera, watch, now.timestamp()),
        )

    def saw_person(self, camera: str, moment: datetime) -> None:
        self._run(
            "UPDATE care SET last_seen = MAX(COALESCE(last_seen, 0), ?) WHERE camera = ?",
            (moment.timestamp(), camera),
        )

    def last_seen(self) -> Optional[datetime]:
        """When any care camera last saw someone."""

        return self._latest("SELECT MAX(last_seen) AS moment FROM care")

    def nobody_since(self) -> Optional[datetime]:
        """Like ``last_seen``, but counts from switching a camera on if that is later."""

        return self._latest(
            "SELECT MAX(MAX(since, COALESCE(last_seen, 0))) AS moment FROM care"
        )

    def _latest(self, sql: str) -> Optional[datetime]:
        moment = self._all(sql)[0]["moment"]
        return None if moment is None else datetime.fromtimestamp(moment, timezone.utc)

    def add_alert(
        self, key: str, title: str, message: str, priority: int, send: bool
    ) -> bool:
        """Record an alert once per key; returns False when it already exists."""

        cursor = self._run(
            "INSERT OR IGNORE INTO alerts "
            "(key, created_at, title, message, priority, waiting) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (key, datetime.now(timezone.utc).timestamp(), title, message, priority, send),
        )
        return cursor.rowcount == 1

    def waiting_alerts(self) -> list[dict]:
        """Alerts not yet sent to the phone, most urgent first."""

        return [
            dict(row)
            for row in self._all(
                "SELECT * FROM alerts WHERE waiting = 1 ORDER BY priority DESC, id"
            )
        ]

    def alert_sent(self, alert_id: int) -> None:
        self._run("UPDATE alerts SET waiting = 0 WHERE id = ?", (alert_id,))

    def recent_alerts(self, limit: int) -> list[dict]:
        return [
            dict(row)
            for row in self._all("SELECT * FROM alerts ORDER BY id DESC LIMIT ?", (limit,))
        ]

    def delete_alerts_before(self, moment: datetime) -> None:
        self._run("DELETE FROM alerts WHERE created_at < ?", (moment.timestamp(),))


def _event(row: sqlite3.Row) -> Event:
    return Event(
        id=row["id"],
        clip_key=row["clip_key"],
        camera=row["camera"],
        recorded_at=datetime.fromtimestamp(row["recorded_at"], timezone.utc),
        status=row["status"],
        attempts=row["attempts"],
        category=row["category"],
        risk=row["risk"],
        reasons=json.loads(row["reasons"]),
        summary=row["summary"],
        people=json.loads(row["people"]),
        reviewed=bool(row["reviewed"]),
    )
