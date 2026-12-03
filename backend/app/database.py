"""SQLite persistence layer with WAL mode and schema initialization."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from typing import Iterator

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS workouts (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL DEFAULT 'opengym',
    started_at TEXT NOT NULL,
    date TEXT NOT NULL,
    duration_min REAL,
    title TEXT NOT NULL DEFAULT 'Workout',
    notes TEXT,
    total_volume_kg REAL NOT NULL DEFAULT 0,
    total_sets INTEGER NOT NULL DEFAULT 0,
    session_load REAL NOT NULL DEFAULT 0,
    rpe_avg REAL,
    raw_json TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_workouts_date ON workouts(date);

CREATE TABLE IF NOT EXISTS workout_sets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    workout_id TEXT NOT NULL,
    exercise_id TEXT,
    exercise_name TEXT NOT NULL,
    muscle_group TEXT NOT NULL DEFAULT 'other',
    set_index INTEGER NOT NULL DEFAULT 0,
    reps REAL NOT NULL DEFAULT 0,
    weight_kg REAL NOT NULL DEFAULT 0,
    rpe REAL,
    is_warmup INTEGER NOT NULL DEFAULT 0,
    estimated_1rm REAL NOT NULL DEFAULT 0,
    FOREIGN KEY (workout_id) REFERENCES workouts(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_sets_workout ON workout_sets(workout_id);
CREATE INDEX IF NOT EXISTS idx_sets_muscle ON workout_sets(muscle_group);
CREATE INDEX IF NOT EXISTS idx_sets_exercise ON workout_sets(exercise_name);

CREATE TABLE IF NOT EXISTS body_metrics (
    date TEXT PRIMARY KEY,
    weight_kg REAL,
    body_fat_pct REAL,
    source TEXT NOT NULL DEFAULT 'opengym'
);

CREATE TABLE IF NOT EXISTS health_daily (
    date TEXT PRIMARY KEY,
    source TEXT NOT NULL DEFAULT 'health_connect',
    sleep_minutes REAL,
    sleep_deep_min REAL,
    sleep_rem_min REAL,
    sleep_light_min REAL,
    sleep_score REAL,
    hrv_rmssd REAL,
    resting_hr REAL,
    steps INTEGER,
    active_minutes REAL,
    calories_active REAL,
    spo2_pct REAL,
    respiratory_rate REAL,
    weight_kg REAL,
    body_fat_pct REAL,
    raw_json TEXT,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS voice_checkins (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    date TEXT NOT NULL,
    transcript TEXT NOT NULL,
    mood INTEGER,
    energy INTEGER,
    soreness INTEGER,
    stress INTEGER,
    sore_muscles_json TEXT NOT NULL DEFAULT '[]',
    pain_flags_json TEXT NOT NULL DEFAULT '[]',
    available_days_week INTEGER,
    tags_json TEXT NOT NULL DEFAULT '[]',
    summary TEXT,
    daily_recommendation TEXT,
    model_used TEXT
);

CREATE INDEX IF NOT EXISTS idx_checkins_date ON voice_checkins(date);

CREATE TABLE IF NOT EXISTS coach_plans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    week_start TEXT NOT NULL,
    recommended_split TEXT NOT NULL,
    rationale TEXT NOT NULL,
    volume_adjustments_json TEXT NOT NULL DEFAULT '{}',
    days_json TEXT NOT NULL DEFAULT '[]',
    readiness_context_json TEXT NOT NULL DEFAULT '{}',
    model_used TEXT
);

CREATE TABLE IF NOT EXISTS oauth_tokens (
    provider TEXT PRIMARY KEY,
    access_token TEXT,
    refresh_token TEXT,
    expires_at TEXT,
    scope TEXT,
    needs_reauth INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS sync_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    status TEXT NOT NULL,
    records_synced INTEGER NOT NULL DEFAULT 0,
    message TEXT,
    synced_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS user_profile (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    goal TEXT NOT NULL DEFAULT 'hypertrophy',
    experience_level TEXT NOT NULL DEFAULT 'intermediate',
    preferred_days_per_week INTEGER NOT NULL DEFAULT 4,
    session_duration_min INTEGER NOT NULL DEFAULT 60,
    injuries_notes TEXT NOT NULL DEFAULT '',
    sleep_target_hours REAL NOT NULL DEFAULT 7.5,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS exercise_catalogue (
    id TEXT PRIMARY KEY,
    name_de TEXT,
    name_en TEXT,
    muscle_group TEXT NOT NULL DEFAULT 'other',
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);
"""


def ensure_db_dir(db_path: str) -> None:
    """Create parent directory for SQLite file if needed."""
    parent = os.path.dirname(os.path.abspath(db_path))
    if parent and db_path != ":memory:":
        os.makedirs(parent, exist_ok=True)


def init_db(db_path: str) -> None:
    """Initialize SQLite schema and default user profile."""
    ensure_db_dir(db_path)
    conn = sqlite3.connect(db_path, check_same_thread=False)
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.executescript(SCHEMA_SQL)
        cols = {row[1] for row in conn.execute("PRAGMA table_info(health_daily)").fetchall()}
        if "body_fat_pct" not in cols:
            conn.execute("ALTER TABLE health_daily ADD COLUMN body_fat_pct REAL")
        conn.execute(
            """
            INSERT OR IGNORE INTO user_profile (id, goal, experience_level, preferred_days_per_week, session_duration_min, injuries_notes, sleep_target_hours)
            VALUES (1, 'hypertrophy', 'intermediate', 4, 60, '', 7.5)
            """
        )
        conn.commit()
    finally:
        conn.close()


@contextmanager
def get_conn(db_path: str) -> Iterator[sqlite3.Connection]:
    """Yield a configured SQLite connection with Row factory."""
    ensure_db_dir(db_path)
    conn = sqlite3.connect(db_path, check_same_thread=False, timeout=15.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys=ON;")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def json_loads_safe(value: str | None, default):
    """Safely parse JSON column values."""
    if not value:
        return default
    try:
        return json.loads(value)
    except Exception:
        return default
