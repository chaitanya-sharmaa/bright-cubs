from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

from app.config import DATA_DIR, DEFAULT_APP_SETTINGS

DB_PATH = DATA_DIR / "app.db"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS episodes (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                tags_json TEXT NOT NULL DEFAULT '[]',
                status TEXT NOT NULL DEFAULT 'queued',
                progress INTEGER NOT NULL DEFAULT 0,
                current_step TEXT NOT NULL DEFAULT 'Queued',
                target_minutes INTEGER NOT NULL DEFAULT 30,
                actual_duration_sec REAL NOT NULL DEFAULT 0,
                video_path TEXT,
                thumbnail_path TEXT,
                chapters_json TEXT NOT NULL DEFAULT '[]',
                youtube_video_id TEXT,
                youtube_url TEXT,
                privacy_status TEXT NOT NULL DEFAULT 'private',
                error_message TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS story_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                episode_id TEXT NOT NULL,
                segment_type TEXT NOT NULL,
                title TEXT NOT NULL,
                moral TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS job_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                episode_id TEXT NOT NULL,
                level TEXT NOT NULL DEFAULT 'info',
                message TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )


def get_all_settings() -> dict[str, Any]:
    merged = dict(DEFAULT_APP_SETTINGS)
    with get_conn() as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
        for row in rows:
            try:
                merged[row["key"]] = json.loads(row["value"])
            except json.JSONDecodeError:
                merged[row["key"]] = row["value"]
    return merged


def save_settings(updates: dict[str, Any]) -> dict[str, Any]:
    with get_conn() as conn:
        for key, value in updates.items():
            if key not in DEFAULT_APP_SETTINGS:
                continue
            conn.execute(
                "INSERT INTO settings(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, json.dumps(value)),
            )
    return get_all_settings()


def create_episode(
    episode_id: str,
    title: str,
    target_minutes: int,
    privacy_status: str = "private",
) -> dict[str, Any]:
    now = _utc_now()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO episodes (
                id, title, target_minutes, privacy_status,
                status, progress, current_step, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 'running', 2, 'Starting pipeline', ?, ?)
            """,
            (episode_id, title, target_minutes, privacy_status, now, now),
        )
    return get_episode(episode_id)  # type: ignore[return-value]


def update_episode(episode_id: str, **fields: Any) -> None:
    if not fields:
        return
    fields["updated_at"] = _utc_now()
    cols = ", ".join(f"{k} = ?" for k in fields.keys())
    vals = list(fields.values()) + [episode_id]
    with get_conn() as conn:
        conn.execute(f"UPDATE episodes SET {cols} WHERE id = ?", vals)


def get_episode(episode_id: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM episodes WHERE id = ?", (episode_id,)
        ).fetchone()
    if not row:
        return None
    return _deserialize_episode(row)


def list_episodes(limit: int = 30) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM episodes ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
    return [_deserialize_episode(r) for r in rows]


def _deserialize_episode(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    d["tags"] = json.loads(d.pop("tags_json", "[]") or "[]")
    d["chapters"] = json.loads(d.pop("chapters_json", "[]") or "[]")
    return d


def add_story_history(
    episode_id: str, segment_type: str, title: str, moral: str = ""
) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO story_history (episode_id, segment_type, title, moral, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (episode_id, segment_type, title, moral, _utc_now()),
        )


def get_recent_story_titles(limit: int = 120) -> list[str]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT title FROM story_history ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [r["title"] for r in rows]


def add_job_log(episode_id: str, message: str, level: str = "info") -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO job_logs (episode_id, level, message, created_at) VALUES (?, ?, ?, ?)",
            (episode_id, level, message, _utc_now()),
        )


def get_job_logs(episode_id: str, limit: int = 100) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, level, message, created_at FROM job_logs "
            "WHERE episode_id = ? ORDER BY id DESC LIMIT ?",
            (episode_id, limit),
        ).fetchall()
    return [dict(r) for r in reversed(rows)]
