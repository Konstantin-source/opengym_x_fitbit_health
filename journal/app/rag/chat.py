"""Health & Journal AI Chat context builder and Q&A engine."""

from __future__ import annotations

from datetime import date, timedelta
import json
import logging
from typing import Any

import httpx
from sqlmodel import Session, select

from app import opengym
from app.analytics.insights import compute_goal_progress
from app.config import settings
from app.llm import generate_text, is_gemini_available
from app.models.schemas import (
    EntryEntity,
    InteractionEntity,
    KanbanCardEntity,
    PersonEntity,
    WinEntity,
)

logger = logging.getLogger(__name__)


def _parse_json_list(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return [str(x).strip() for x in parsed if str(x).strip()]
    except Exception:
        pass
    return []


def fetch_pulsegym_health_context(days: int = 30) -> dict[str, Any]:
    """Fetch live health & recovery metrics from the companion PulseGym service."""
    base = (settings.PULSEGYM_INTERNAL_URL or "").strip().rstrip("/")
    if not base:
        return {"connected": False}

    try:
        with httpx.Client(timeout=4.0) as client:
            ov_resp = client.get(f"{base}/api/dashboard/overview", params={"days": days})
            if not ov_resp.is_success:
                return {"connected": False}
            ov = ov_resp.json()

            hist_days: list[dict[str, Any]] = []
            try:
                hist_resp = client.get(f"{base}/api/dashboard/history", params={"days": 14})
                if hist_resp.is_success:
                    hist_json = hist_resp.json()
                    raw_hist = hist_json.get("days") or hist_json.get("history") or []
                    if isinstance(raw_hist, list):
                        hist_days = raw_hist
            except Exception:
                pass

        raw_series = hist_days or ov.get("health_series") or []
        recent_health_days: list[dict[str, Any]] = []
        for item in raw_series[-14:]:
            if not isinstance(item, dict):
                continue
            recent_health_days.append({
                "date": item.get("date"),
                "sleep_hours": item.get("sleep_hours"),
                "hrv_ms": item.get("hrv_ms"),
                "resting_hr": item.get("resting_hr"),
                "steps": item.get("steps"),
                "weight_kg": item.get("weight_kg"),
                "body_fat_pct": item.get("body_fat_pct"),
                "respiratory_rate": item.get("respiratory_rate"),
                "spo2_pct": item.get("spo2_pct"),
                "readiness_score": item.get("readiness_score"),
            })

        latest_plan = ov.get("latest_plan")
        compact_plan = None
        if isinstance(latest_plan, dict):
            compact_plan = {
                "week_start": latest_plan.get("week_start"),
                "recommended_split": latest_plan.get("recommended_split"),
                "rationale": latest_plan.get("rationale"),
            }

        return {
            "connected": True,
            "readiness": ov.get("readiness"),
            "illness_warning": ov.get("illness_warning") or ov.get("illness"),
            "sleep_debt": ov.get("sleep_debt"),
            "acwr": ov.get("acwr"),
            "body_composition": ov.get("body_composition"),
            "muscle_recovery": ov.get("muscle_recovery"),
            "weekly_volume": ov.get("weekly_volume"),
            "recent_health_days": recent_health_days,
            "latest_plan": compact_plan,
        }
    except Exception as exc:
        logger.debug("PulseGym health context unavailable: %s", exc)
        return {"connected": False}


def build_chat_context(session: Session) -> tuple[dict[str, Any], dict[str, Any]]:
    """Aggregate PulseGym health, openGym workouts, and PulseJournal entries for Q&A."""
    today_iso = date.today().isoformat()
    start_14d = (date.today() - timedelta(days=13)).isoformat()

    health_ctx = fetch_pulsegym_health_context(days=30)

    entries = list(session.exec(select(EntryEntity).where(EntryEntity.status == "confirmed")).all())
    entries.sort(key=lambda e: e.entry_date, reverse=True)
    recent_entries = [
        {
            "date": e.entry_date,
            "title": e.title,
            "mood": e.mood,
            "energy": e.energy,
            "sleep_hours": e.sleep_hours,
            "highlights": _parse_json_list(e.highlights_json)[:4],
            "lowlights": _parse_json_list(e.lowlights_json)[:4],
            "prose": (e.prose or "")[:320],
        }
        for e in entries[:14]
    ]

    goals_prog = compute_goal_progress(session)
    goals_ctx = [
        {
            "title": g["title"],
            "total_deposits": g.get("total_deposits", 0),
            "deposits_30d": g.get("deposits_30d", 0),
            "hours_30d": g.get("hours_30d", 0),
            "momentum": g.get("momentum_label"),
            "days_since_last": g.get("days_since_last"),
        }
        for g in goals_prog.get("goals", [])
    ]

    try:
        workouts = opengym.get_workouts_in_range(start_14d, today_iso)
    except Exception:
        workouts = []
    workouts_ctx = [
        {
            "date": w.get("date"),
            "name": w.get("name"),
            "duration_min": w.get("duration_min"),
            "total_volume": w.get("total_volume"),
            "total_sets": w.get("total_sets"),
            "muscles": w.get("muscles"),
            "prs": [pr.get("exercise_name") for pr in (w.get("prs") or [])][:4],
        }
        for w in workouts[-14:]
    ]

    people = list(session.exec(select(PersonEntity)).all())
    interactions = list(session.exec(select(InteractionEntity)).all())
    inter_counts: dict[int, int] = {}
    last_seen: dict[int, str] = {}
    for inter in interactions:
        if inter.person_id is None:
            continue
        inter_counts[inter.person_id] = inter_counts.get(inter.person_id, 0) + 1
        prev = last_seen.get(inter.person_id, "")
        if inter.entry_date > prev:
            last_seen[inter.person_id] = inter.entry_date

    people_ctx = [
        {
            "name": p.name,
            "circle": p.circle,
            "interactions": inter_counts.get(p.id, 0),
            "last_seen": last_seen.get(p.id),
        }
        for p in sorted(people, key=lambda x: inter_counts.get(x.id or -1, 0), reverse=True)[:12]
        if p.id is not None
    ]

    open_cards = list(
        session.exec(
            select(KanbanCardEntity).where(KanbanCardEntity.status.in_(["todo", "in_progress"]))
        ).all()
    )
    open_todos = [
        {"title": c.title, "status": c.status}
        for c in open_cards[:12]
    ]

    wins = list(session.exec(select(WinEntity).where(WinEntity.pinned == True)).all())
    wins.sort(key=lambda w: w.win_date, reverse=True)
    recent_wins = [
        {"date": w.win_date, "title": w.title, "category": w.category}
        for w in wins[:8]
    ]

    context = {
        "today": today_iso,
        "pulsegym_health": health_ctx,
        "journal_entries": recent_entries,
        "goals": goals_ctx,
        "opengym_workouts": workouts_ctx,
        "people": people_ctx,
        "open_todos": open_todos,
        "recent_wins": recent_wins,
    }
    sources = {
        "health_connected": bool(health_ctx.get("connected")),
        "entries_count": len(entries),
        "workouts_14d": len(workouts_ctx),
        "goals_count": len(goals_ctx),
    }
    return context, sources


def get_chat_status(session: Session) -> dict[str, Any]:
    """Lightweight status endpoint for the ChatView header badges."""
    health_connected = False
    base = (settings.PULSEGYM_INTERNAL_URL or "").strip().rstrip("/")
    if base:
        try:
            with httpx.Client(timeout=2.0) as client:
                resp = client.get(f"{base}/api/dashboard/overview", params={"days": 7})
                health_connected = resp.is_success
        except Exception:
            health_connected = False

    entries_count = len(
        session.exec(select(EntryEntity).where(EntryEntity.status == "confirmed")).all()
    )
    today_iso = date.today().isoformat()
    start_14d = (date.today() - timedelta(days=13)).isoformat()
    try:
        workouts_14d = len(opengym.get_workouts_in_range(start_14d, today_iso))
    except Exception:
        workouts_14d = 0

    return {
        "gemini_available": is_gemini_available(),
        "health_connected": health_connected,
        "entries_count": entries_count,
        "workouts_14d": workouts_14d,
    }


def answer_chat_question(
    session: Session,
    message: str,
    history: list[dict[str, str]],
) -> dict[str, Any]:
    """Answer a user question grounded in PulseGym health, openGym, and PulseJournal data."""
    context, sources = build_chat_context(session)

    sys_instruction = (
        "Du bist der persönliche Gesundheits-, Trainings- und Lebens-Assistent in 'PulseJournal' auf Deutsch.\n"
        "Du beantwortest Fragen des Nutzers präzise, warm und faktenbasiert anhand seiner echten Daten aus:\n"
        "1. PulseGym (Readiness, Schlaf, Schlafschuld, HRV, Ruhepuls, Schritte, Gewicht, Körperfett, ACWR, Muskelregeneration)\n"
        "2. openGym (Trainings, Volumen, Sätze, PRs)\n"
        "3. PulseJournal (Tagebucheinträge, Stimmung, Energie, S/M/L-Ziele, Menschen, Wins, offene Todos)\n\n"
        "REGELN:\n"
        "- Stütze dich ausschließlich auf die bereitgestellten Daten. Wenn ein Wert fehlt oder nicht verbunden ist, sage das offen und knapp.\n"
        "- Nenne konkrete Zahlen und Daten (z. B. `2026-12-09`, `7,5 h Schlaf`, `Readiness 82`), aber erfinde nichts.\n"
        "- Antworte übersichtlich mit kurzen Absätzen oder Stichpunkten, ohne steifes Business-Deutsch.\n"
        "- Stelle keine medizinischen Diagnosen."
    )

    trimmed_history = [
        {"role": m.get("role", "user"), "content": str(m.get("content", "")).strip()}
        for m in (history or [])[-8:]
        if str(m.get("content", "")).strip()
    ]

    history_block = ""
    if trimmed_history:
        lines = [
            f"{'Nutzer' if h['role'] == 'user' else 'Assistent'}: {h['content']}"
            for h in trimmed_history
        ]
        history_block = "Bisheriger Gesprächsverlauf:\n" + "\n".join(lines) + "\n\n"

    prompt = (
        f"Aktuelle Nutzerdaten (JSON):\n{json.dumps(context, ensure_ascii=False)}\n\n"
        f"{history_block}"
        f"Aktuelle Frage des Nutzers:\n{message}"
    )

    reply = generate_text(
        contents=prompt,
        system_instruction=sys_instruction,
        temperature=0.3,
        model=settings.effective_coach_model,
        session=session,
        purpose="chat",
    )
    return {
        "reply": reply,
        "sources": sources,
    }
