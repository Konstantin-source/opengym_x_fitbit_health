"""Dashboard, Training, Health, Profile, and Demo endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.config import Settings, get_settings
from app.database import get_conn, json_loads_safe
from app.services.demo_seed import clear_all_data, seed_demo_data
from app.services.opengym_sync import calculate_epley_1rm
from app.services.science_engine import build_analytics_snapshot, build_daily_history

router = APIRouter(prefix="/api", tags=["dashboard"])


class ProfileUpdate(BaseModel):
    goal: str = Field(default="hypertrophy")
    experience_level: str = Field(default="intermediate")
    preferred_days_per_week: int = Field(default=4, ge=1, le=7)
    session_duration_min: int = Field(default=60, ge=15, le=180)
    injuries_notes: str = Field(default="")
    sleep_target_hours: float = Field(default=7.5, ge=5.0, le=11.0)


@router.get("/dashboard/overview")
def get_overview(
    days: int = Query(default=60, ge=7, le=180),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Return full aggregated dashboard analytics snapshot."""
    snap = build_analytics_snapshot(settings.db_path, days=days)
    with get_conn(settings.db_path) as conn:
        latest_plan_row = conn.execute(
            "SELECT * FROM coach_plans ORDER BY created_at DESC LIMIT 1"
        ).fetchone()
        sync_rows = [
            dict(r)
            for r in conn.execute(
                "SELECT source, status, records_synced, message, synced_at FROM sync_log ORDER BY id DESC LIMIT 8"
            ).fetchall()
        ]
        oauth_row = conn.execute(
            "SELECT provider, needs_reauth, updated_at FROM oauth_tokens WHERE provider = 'google_health'"
        ).fetchone()

    latest_plan = None
    if latest_plan_row:
        p = dict(latest_plan_row)
        latest_plan = {
            "id": p["id"],
            "created_at": p["created_at"],
            "week_start": p["week_start"],
            "recommended_split": p["recommended_split"],
            "rationale": p["rationale"],
            "volume_adjustments": json_loads_safe(p.get("volume_adjustments_json"), {}),
            "days": json_loads_safe(p.get("days_json"), []),
            "model_used": p.get("model_used"),
        }

    return {
        **snap,
        "latest_plan": latest_plan,
        "sync_logs": sync_rows,
        "integrations": {
            "openai_configured": bool(settings.openai_api_key),
            "opengym_dir": settings.opengym_data_dir,
            "google_configured": bool(settings.google_client_id and settings.google_client_secret),
            "google_connected": bool(oauth_row),
            "google_needs_reauth": bool(oauth_row["needs_reauth"]) if oauth_row else False,
            "journal_url": settings.journal_url,
        },
    }


@router.get("/dashboard/history")
def get_daily_history(
    days: int = Query(default=30, ge=7, le=90),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Return reconstructed daily score history, drivers, and notable change events."""
    return build_daily_history(settings.db_path, days=days)


@router.get("/workouts/{workout_id}")
def get_workout_detail(
    workout_id: str,
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Return workout header and all sets grouped."""
    with get_conn(settings.db_path) as conn:
        w_row = conn.execute("SELECT * FROM workouts WHERE id = ?", (workout_id,)).fetchone()
        if not w_row:
            raise HTTPException(status_code=404, detail="Workout nicht gefunden")
        sets = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM workout_sets WHERE workout_id = ? ORDER BY id ASC",
                (workout_id,),
            ).fetchall()
        ]
    return {"workout": dict(w_row), "sets": sets}


class RirUpdate(BaseModel):
    rir: float | None = Field(default=None, ge=0.0, le=5.0)


def _recalc_workout_effort(conn: Any, workout_id: str) -> dict[str, Any]:
    w_row = conn.execute("SELECT duration_min FROM workouts WHERE id = ?", (workout_id,)).fetchone()
    if not w_row:
        raise HTTPException(status_code=404, detail="Workout nicht gefunden")
    rpe_rows = conn.execute(
        "SELECT rpe FROM workout_sets WHERE workout_id = ? AND is_warmup = 0 AND rpe IS NOT NULL",
        (workout_id,),
    ).fetchall()
    rpes = [float(r["rpe"]) for r in rpe_rows]
    rpe_avg = round(sum(rpes) / len(rpes), 2) if rpes else None
    dur = float(w_row["duration_min"] or 45.0)
    session_load = round(dur * (rpe_avg if rpe_avg is not None else 6.5), 1)
    conn.execute(
        "UPDATE workouts SET rpe_avg = ?, session_load = ? WHERE id = ?",
        (rpe_avg, session_load, workout_id),
    )
    return {"workout_id": workout_id, "rpe_avg": rpe_avg, "session_load": session_load}


@router.patch("/workouts/{workout_id}/sets/{set_id}/rir")
def update_set_rir(
    workout_id: str,
    set_id: int,
    body: RirUpdate,
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Tag or clear RIR (0..5) on a single working set and update e1RM + workout load."""
    with get_conn(settings.db_path) as conn:
        s_row = conn.execute(
            "SELECT id, reps, weight_kg, is_warmup FROM workout_sets WHERE id = ? AND workout_id = ?",
            (set_id, workout_id),
        ).fetchone()
        if not s_row:
            raise HTTPException(status_code=404, detail="Satz nicht gefunden")
        rpe_val = round(10.0 - body.rir, 1) if body.rir is not None else None
        eff_reps = float(s_row["reps"] or 0.0) + (body.rir if body.rir is not None else 0.0)
        e1rm = 0.0 if s_row["is_warmup"] else calculate_epley_1rm(float(s_row["weight_kg"] or 0.0), eff_reps)
        conn.execute(
            "UPDATE workout_sets SET rpe = ?, estimated_1rm = ? WHERE id = ?",
            (rpe_val, e1rm, set_id),
        )
        summary = _recalc_workout_effort(conn, workout_id)
    return {**summary, "set_id": set_id, "rir": body.rir, "rpe": rpe_val, "estimated_1rm": e1rm}


@router.patch("/workouts/{workout_id}/rir")
def update_workout_rir(
    workout_id: str,
    body: RirUpdate,
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Tag or clear uniform RIR (0..5) across all working sets of a workout."""
    with get_conn(settings.db_path) as conn:
        s_rows = conn.execute(
            "SELECT id, reps, weight_kg FROM workout_sets WHERE workout_id = ? AND is_warmup = 0",
            (workout_id,),
        ).fetchall()
        if not s_rows:
            w_exists = conn.execute("SELECT id FROM workouts WHERE id = ?", (workout_id,)).fetchone()
            if not w_exists:
                raise HTTPException(status_code=404, detail="Workout nicht gefunden")
        rpe_val = round(10.0 - body.rir, 1) if body.rir is not None else None
        for s in s_rows:
            eff_reps = float(s["reps"] or 0.0) + (body.rir if body.rir is not None else 0.0)
            e1rm = calculate_epley_1rm(float(s["weight_kg"] or 0.0), eff_reps)
            conn.execute(
                "UPDATE workout_sets SET rpe = ?, estimated_1rm = ? WHERE id = ?",
                (rpe_val, e1rm, s["id"]),
            )
        summary = _recalc_workout_effort(conn, workout_id)
    return {**summary, "rir": body.rir, "rpe": rpe_val}


@router.get("/profile")
def get_profile(settings: Settings = Depends(get_settings)) -> dict[str, Any]:
    with get_conn(settings.db_path) as conn:
        row = conn.execute("SELECT * FROM user_profile WHERE id = 1").fetchone()
    return dict(row) if row else {}


@router.put("/profile")
def update_profile(
    body: ProfileUpdate,
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    with get_conn(settings.db_path) as conn:
        conn.execute(
            """
            UPDATE user_profile
            SET goal = ?, experience_level = ?, preferred_days_per_week = ?,
                session_duration_min = ?, injuries_notes = ?, sleep_target_hours = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = 1
            """,
            (
                body.goal,
                body.experience_level,
                body.preferred_days_per_week,
                body.session_duration_min,
                body.injuries_notes,
                body.sleep_target_hours,
            ),
        )
        row = conn.execute("SELECT * FROM user_profile WHERE id = 1").fetchone()
    return dict(row)


@router.post("/demo/seed")
def trigger_demo_seed(settings: Settings = Depends(get_settings)) -> dict[str, Any]:
    res = seed_demo_data(settings.db_path, days=45)
    return {"status": "ok", **res}


@router.post("/demo/clear")
def trigger_demo_clear(settings: Settings = Depends(get_settings)) -> dict[str, str]:
    clear_all_data(settings.db_path)
    return {"status": "cleared"}
