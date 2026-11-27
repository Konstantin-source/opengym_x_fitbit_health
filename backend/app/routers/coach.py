"""OpenAI Speech-to-Text Check-ins & AI Training Coach endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from app.config import Settings, get_settings
from app.database import get_conn, json_loads_safe
from app.services.openai_coach import (
    analyze_checkin_with_coach,
    generate_weekly_plan,
    save_checkin,
    transcribe_audio_bytes,
)
from app.services.science_engine import build_analytics_snapshot

router = APIRouter(prefix="/api/coach", tags=["coach"])


class TextCheckinRequest(BaseModel):
    text: str = Field(min_length=3, max_length=4000)


class WeeklyPlanRequest(BaseModel):
    days_available: int = Field(default=4, ge=1, le=7)
    focus: str = Field(default="", max_length=300)


@router.post("/voice-checkin")
async def create_voice_checkin(
    audio: UploadFile = File(...),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Transcribe uploaded voice recording via OpenAI and analyze with Training Coach."""
    audio_bytes = await audio.read()
    if len(audio_bytes) < 100:
        raise HTTPException(status_code=400, detail="Audiodatei ist zu kurz oder leer.")

    try:
        transcript = await transcribe_audio_bytes(
            settings=settings,
            audio_bytes=audio_bytes,
            filename=audio.filename or "checkin.webm",
            content_type=audio.content_type or "audio/webm",
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    snapshot = build_analytics_snapshot(settings.db_path, days=45)
    analysis = await analyze_checkin_with_coach(settings, transcript, snapshot)
    saved = save_checkin(settings.db_path, transcript, analysis)
    return saved


@router.post("/text-checkin")
async def create_text_checkin(
    body: TextCheckinRequest,
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Analyze a typed check-in note (works both with OpenAI and local fallback)."""
    snapshot = build_analytics_snapshot(settings.db_path, days=45)
    analysis = await analyze_checkin_with_coach(settings, body.text.strip(), snapshot)
    return save_checkin(settings.db_path, body.text.strip(), analysis)


@router.get("/checkins")
def list_checkins(settings: Settings = Depends(get_settings)) -> list[dict[str, Any]]:
    with get_conn(settings.db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM voice_checkins ORDER BY created_at DESC LIMIT 30"
        ).fetchall()

    out = []
    for r in rows:
        d = dict(r)
        out.append(
            {
                "id": d["id"],
                "created_at": d["created_at"],
                "date": d["date"],
                "transcript": d["transcript"],
                "mood": d["mood"],
                "energy": d["energy"],
                "soreness": d["soreness"],
                "stress": d["stress"],
                "sore_muscles": json_loads_safe(d.get("sore_muscles_json"), []),
                "pain_flags": json_loads_safe(d.get("pain_flags_json"), []),
                "available_days_week": d.get("available_days_week"),
                "tags": json_loads_safe(d.get("tags_json"), []),
                "summary": d.get("summary"),
                "daily_recommendation": d.get("daily_recommendation"),
                "model_used": d.get("model_used"),
            }
        )
    return out


@router.post("/weekly-plan")
async def create_weekly_plan(
    body: WeeklyPlanRequest,
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Generate a personalized weekly split & volume plan from all biometric & workout metrics."""
    snapshot = build_analytics_snapshot(settings.db_path, days=45)
    return await generate_weekly_plan(
        settings=settings,
        snapshot=snapshot,
        days_available=body.days_available,
        focus=body.focus,
    )


@router.get("/plans")
def list_plans(settings: Settings = Depends(get_settings)) -> list[dict[str, Any]]:
    with get_conn(settings.db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM coach_plans ORDER BY created_at DESC LIMIT 10"
        ).fetchall()

    return [
        {
            "id": r["id"],
            "created_at": r["created_at"],
            "week_start": r["week_start"],
            "recommended_split": r["recommended_split"],
            "rationale": r["rationale"],
            "volume_adjustments": json_loads_safe(r["volume_adjustments_json"], {}),
            "days": json_loads_safe(r["days_json"], []),
            "model_used": r["model_used"],
        }
        for r in rows
    ]
