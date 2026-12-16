"""SQLite persistence: user preferences, command history and daily subscriptions.

All timestamps are stored as ISO-8601 strings in UTC.
"""

from __future__ import annotations

import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone

VALID_UNITS = ("metric", "imperial")
DEFAULT_UNITS = "metric"

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id       INTEGER PRIMARY KEY,
    default_city  TEXT,
    default_query TEXT,
    timezone      TEXT,
    units         TEXT NOT NULL DEFAULT 'metric'
                  CHECK (units IN ('metric', 'imperial')),
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS command_history (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    command     TEXT NOT NULL,
    city        TEXT,
    success     INTEGER NOT NULL DEFAULT 1,
    queried_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_history_user_time
    ON command_history (user_id, queried_at DESC);

CREATE TABLE IF NOT EXISTS subscriptions (
    user_id      INTEGER PRIMARY KEY,
    channel_id   INTEGER,
    notify_time  TEXT NOT NULL DEFAULT '08:00',
    last_sent    TEXT,
    created_at   TEXT NOT NULL
);
"""


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(frozen=True)
class UserPreferences:
    user_id: int
    default_city: str | None = None
    default_query: str | None = None
    timezone: str | None = None
    units: str = DEFAULT_UNITS

    @property
    def city_query(self) -> str | None:
        """What to send to the weather API for the default city."""
        return self.default_query or self.default_city


@dataclass(frozen=True)
class HistoryEntry:
    command: str
    city: str | None
    success: bool
    queried_at: datetime


@dataclass(frozen=True)
class Subscription:
    user_id: int
    channel_id: int | None
    notify_time: str
    last_sent: str | None
    default_city: str | None
    default_query: str | None
    timezone: str | None
    units: str

    @property
    def city_query(self) -> str | None:
        return self.default_query or self.default_city


class Database:
    """Thin, thread-safe wrapper around a single SQLite connection.

    SQLite operations here are tiny (single-row reads/writes), so they are run
    synchronously; a lock keeps the connection safe if used from several threads.
    """

    def __init__(self, path: str = "weather_bot.db") -> None:
        self.path = path
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        if path != ":memory:":
            self._conn.execute("PRAGMA journal_mode = WAL")
        with self._lock, self._conn:
            self._conn.executescript(SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ------------------------------------------------------------------ users
    def _ensure_user(self, user_id: int) -> None:
        now = utc_now_iso()
        self._conn.execute(
            "INSERT OR IGNORE INTO users (user_id, units, created_at, updated_at) "
            "VALUES (?, ?, ?, ?)",
            (user_id, DEFAULT_UNITS, now, now),
        )

    def get_preferences(self, user_id: int) -> UserPreferences:
        with self._lock:
            row = self._conn.execute(
                "SELECT user_id, default_city, default_query, timezone, units "
                "FROM users WHERE user_id = ?",
                (user_id,),
            ).fetchone()
        if row is None:
            return UserPreferences(user_id=user_id)
        return UserPreferences(
            user_id=row["user_id"],
            default_city=row["default_city"],
            default_query=row["default_query"],
            timezone=row["timezone"],
            units=row["units"] or DEFAULT_UNITS,
        )

    def set_default_city(self, user_id: int, city: str, tz: str | None = None,
                         query: str | None = None) -> None:
        """``city`` is the display name, ``query`` (e.g. "lat,lon") what the API gets."""
        city = city.strip()
        if not city:
            raise ValueError("City must not be empty.")
        with self._lock, self._conn:
            self._ensure_user(user_id)
            self._conn.execute(
                "UPDATE users SET default_city = ?, default_query = ?, timezone = ?, "
                "updated_at = ? WHERE user_id = ?",
                (city, query, tz, utc_now_iso(), user_id),
            )

    def set_units(self, user_id: int, units: str) -> None:
        units = units.lower().strip()
        if units not in VALID_UNITS:
            raise ValueError(f"Units must be one of: {', '.join(VALID_UNITS)}.")
        with self._lock, self._conn:
            self._ensure_user(user_id)
            self._conn.execute(
                "UPDATE users SET units = ?, updated_at = ? WHERE user_id = ?",
                (units, utc_now_iso(), user_id),
            )

    # ---------------------------------------------------------------- history
    def log_command(self, user_id: int, command: str, city: str | None,
                    success: bool = True, when: datetime | None = None) -> None:
        stamp = (when or datetime.now(timezone.utc)).astimezone(timezone.utc)
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO command_history (user_id, command, city, success, queried_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (user_id, command, city, int(success), stamp.isoformat(timespec="seconds")),
            )

    def get_history(self, user_id: int, limit: int = 10) -> list[HistoryEntry]:
        limit = max(1, min(int(limit), 100))
        with self._lock:
            rows = self._conn.execute(
                "SELECT command, city, success, queried_at FROM command_history "
                "WHERE user_id = ? ORDER BY queried_at DESC, id DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()
        return [
            HistoryEntry(
                command=row["command"],
                city=row["city"],
                success=bool(row["success"]),
                queried_at=datetime.fromisoformat(row["queried_at"]),
            )
            for row in rows
        ]

    def count_history(self, user_id: int) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS n FROM command_history WHERE user_id = ?", (user_id,)
            ).fetchone()
        return int(row["n"])

    def top_cities(self, user_id: int, limit: int = 3) -> list[tuple[str, int]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT city, COUNT(*) AS n FROM command_history "
                "WHERE user_id = ? AND city IS NOT NULL AND success = 1 "
                "GROUP BY city COLLATE NOCASE ORDER BY n DESC, MAX(queried_at) DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()
        return [(row["city"], int(row["n"])) for row in rows]

    def clear_history(self, user_id: int) -> int:
        with self._lock, self._conn:
            cur = self._conn.execute(
                "DELETE FROM command_history WHERE user_id = ?", (user_id,)
            )
        return cur.rowcount

    # ---------------------------------------------------------- subscriptions
    def subscribe(self, user_id: int, channel_id: int | None, notify_time: str,
                  last_sent: str | None = None) -> bool:
        """Create or update a subscription. Returns True if it was newly created."""
        with self._lock, self._conn:
            self._ensure_user(user_id)
            existed = self._conn.execute(
                "SELECT 1 FROM subscriptions WHERE user_id = ?", (user_id,)
            ).fetchone() is not None
            self._conn.execute(
                "INSERT INTO subscriptions (user_id, channel_id, notify_time, last_sent, created_at) "
                "VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(user_id) DO UPDATE SET channel_id = excluded.channel_id, "
                "notify_time = excluded.notify_time, last_sent = excluded.last_sent",
                (user_id, channel_id, notify_time, last_sent, utc_now_iso()),
            )
        return not existed

    def unsubscribe(self, user_id: int) -> bool:
        with self._lock, self._conn:
            cur = self._conn.execute("DELETE FROM subscriptions WHERE user_id = ?", (user_id,))
        return cur.rowcount > 0

    def get_subscription(self, user_id: int) -> Subscription | None:
        subs = self._select_subscriptions("WHERE s.user_id = ?", (user_id,))
        return subs[0] if subs else None

    def all_subscriptions(self) -> list[Subscription]:
        return self._select_subscriptions("", ())

    def clear_channel(self, user_id: int) -> None:
        """Remove the channel fallback of a subscription."""
        with self._lock, self._conn:
            self._conn.execute(
                "UPDATE subscriptions SET channel_id = NULL WHERE user_id = ?", (user_id,)
            )

    def mark_sent(self, user_id: int, local_date: str) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "UPDATE subscriptions SET last_sent = ? WHERE user_id = ?",
                (local_date, user_id),
            )

    def _select_subscriptions(self, where: str, params: tuple) -> list[Subscription]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT s.user_id, s.channel_id, s.notify_time, s.last_sent, "
                "u.default_city, u.default_query, u.timezone, u.units "
                "FROM subscriptions s LEFT JOIN users u ON u.user_id = s.user_id " + where,
                params,
            ).fetchall()
        return [
            Subscription(
                user_id=row["user_id"],
                channel_id=row["channel_id"],
                notify_time=row["notify_time"],
                last_sent=row["last_sent"],
                default_city=row["default_city"],
                default_query=row["default_query"],
                timezone=row["timezone"],
                units=row["units"] or DEFAULT_UNITS,
            )
            for row in rows
        ]
