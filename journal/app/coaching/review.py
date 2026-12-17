from datetime import date, timedelta
import hashlib
import json
import logging
import random
from typing import Any, Optional
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from app import opengym
from app.analytics.insights import compute_goal_progress, get_iso_week_key
from app.config import settings
from app.llm import BudgetExceededError, generate_structured, is_gemini_available
from app.models.schemas import (
    AiReportEntity,
    EntryEntity,
    InteractionEntity,
    PersonEntity,
    WinEntity,
)

logger = logging.getLogger(__name__)


class WeekReviewAiOutput(BaseModel):
    reflection_paragraphs: list[str] = Field(..., min_length=1, max_length=3)
    highlight: str = Field(..., description="Größter Lichtblick der Woche (1 Satz)")
    tension: str = Field(..., description="Zentrales Spannungsfeld oder Lernfeld (1 Satz)")
    impulses: list[str] = Field(..., min_length=1, max_length=3, description="3 konkrete, menschliche Impulse für nächste Woche")
    question: str = Field(..., description="Eine ehrliche Frage zum Nachdenken")


class MonthReviewAiOutput(BaseModel):
    five_sentences: list[str] = Field(..., min_length=3, max_length=5, description="Dein Monat in 5 prägnanten Sätzen")
    biggest_win: str
    social_note: str = Field(..., description="Beobachtung zu Kontakten und sozialen Momenten")
    next_month_focus: str = Field(..., description="Konkreter Fokus für den kommenden Monat")


def _compute_hash(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _week_dates(iso_week: str) -> list[str]:
    try:
        y_str, w_str = iso_week.split("-W")
        monday = date.fromisocalendar(int(y_str), int(w_str), 1)
    except Exception:
        today = date.today()
        monday = today - timedelta(days=today.weekday())
    return [(monday + timedelta(days=i)).isoformat() for i in range(7)]


def get_or_generate_week_review(
    session: Session,
    iso_week: Optional[str] = None,
    force_refresh: bool = False,
) -> dict[str, Any]:
    target_week = iso_week or get_iso_week_key(date.today().isoformat())
    week_days = _week_dates(target_week)

    entries = [
        e for e in session.exec(select(EntryEntity).where(EntryEntity.status == "confirmed")).all()
        if e.entry_date in week_days
    ]
    entries.sort(key=lambda x: x.entry_date)

    interactions = [
        i for i in session.exec(select(InteractionEntity)).all()
        if i.entry_date in week_days
    ]
    people_map = {p.id: p for p in session.exec(select(PersonEntity)).all()}
    wins = [
        w for w in session.exec(select(WinEntity).where(WinEntity.pinned == True)).all()
        if w.win_date in week_days
    ]
    goals_prog = compute_goal_progress(session, target_week)
    prev_week_start = (date.fromisoformat(week_days[0]) - timedelta(days=7)).isoformat()
    prev_week_end = (date.fromisoformat(week_days[-1]) - timedelta(days=7)).isoformat()
    training = opengym.get_period_summary(week_days[0], week_days[-1], prev_week_start, prev_week_end)
    week_workouts = opengym.get_workouts_in_range(week_days[0], week_days[-1])
    workout_days = {w["date"] for w in week_workouts}
    pr_days = {w["date"] for w in week_workouts if w.get("prs")}

    # Local metrics (0 EUR)
    mood_series = []
    for d_str in week_days:
        e = next((x for x in entries if x.entry_date == d_str), None)
        mood_series.append({
            "date": d_str,
            "mood": e.mood if e else None,
            "energy": e.energy if e else None,
            "sleep": e.sleep_hours if e else None,
            "title": e.title if e else None,
            "has_workout": d_str in workout_days,
            "has_pr": d_str in pr_days,
        })

    avg_mood = round(sum(e.mood for e in entries) / len(entries), 1) if entries else None
    avg_energy = round(sum(e.energy for e in entries) / len(entries), 1) if entries else None
    sleeps = [e.sleep_hours for e in entries if e.sleep_hours is not None]
    avg_sleep = round(sum(sleeps) / len(sleeps), 1) if sleeps else None

    person_counts: dict[int, int] = {}
    for inter in interactions:
        person_counts[inter.person_id] = person_counts.get(inter.person_id, 0) + 1
    top_people = [
        {
            "id": pid,
            "name": people_map[pid].name,
            "color": people_map[pid].color,
            "count": cnt,
        }
        for pid, cnt in sorted(person_counts.items(), key=lambda x: x[1], reverse=True)
        if pid in people_map
    ]

    # Hash for cache validity
    hash_input = {
        "entries": [(e.entry_date, e.updated_at.isoformat(), e.mood, e.prose) for e in entries],
        "wins": [(w.id, w.title) for w in wins],
        "training": {
            "sessions": training["sessions"],
            "pr_count": training["pr_count"],
            "total_volume": training["total_volume"],
        },
    }
    current_hash = _compute_hash(hash_input)

    cached = session.exec(
        select(AiReportEntity).where(
            AiReportEntity.kind == "week",
            AiReportEntity.period_key == target_week,
        )
    ).first()

    week_end_dt = date.fromisoformat(week_days[-1])
    is_active_week = date.today() <= week_end_dt

    ai_section: Optional[dict[str, Any]] = None
    cache_hit = False
    ai_pending = False
    needs_refresh = False

    if not entries:
        ai_section = {
            "reflection_paragraphs": [f"Für {target_week} liegen noch keine bestätigten Tagebucheinträge vor."],
            "highlight": "Sobald du deinen ersten Tag einsprichst, erscheint hier dein persönlicher Wochenkompass.",
            "tension": "Noch keine Daten.",
            "impulses": ["Sprich heute Abend kurz 1–2 Minuten über deinen Tag ein."],
            "question": "Worauf freust du dich diese Woche am meisten?",
        }
    elif is_active_week and not force_refresh:
        # Active/ongoing week: never auto-spend Gemini on page visit; show cache if available or wait for explicit button press
        if cached:
            ai_section = json.loads(cached.content_json)
            cache_hit = True
            needs_refresh = cached.data_hash != current_hash
        else:
            ai_pending = True
    elif cached and not force_refresh and cached.data_hash == current_hash:
        ai_section = json.loads(cached.content_json)
        cache_hit = True
    else:
        ai_section = _generate_week_ai(target_week, entries, top_people, goals_prog["goals"], wins, session, training=training)
        if cached:
            cached.content_json = json.dumps(ai_section, ensure_ascii=False)
            cached.data_hash = current_hash
        else:
            session.add(
                AiReportEntity(
                    kind="week",
                    period_key=target_week,
                    content_json=json.dumps(ai_section, ensure_ascii=False),
                    data_hash=current_hash,
                )
            )
        session.commit()

    return {
        "iso_week": target_week,
        "days_logged": len(entries),
        "avg_mood": avg_mood,
        "avg_energy": avg_energy,
        "avg_sleep": avg_sleep,
        "mood_series": mood_series,
        "goals": goals_prog["goals"],
        "top_people": top_people,
        "wins": [{"id": w.id, "title": w.title, "emoji": w.emoji, "win_date": w.win_date} for w in wins],
        "training": training,
        "ai": ai_section,
        "cached": cache_hit,
        "is_active_week": is_active_week,
        "ai_pending": ai_pending,
        "needs_refresh": needs_refresh,
    }


def _generate_week_ai(
    iso_week: str,
    entries: list[EntryEntity],
    top_people: list[dict],
    goals: list[dict],
    wins: list[WinEntity],
    session: Session,
    training: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    def fallback() -> dict[str, Any]:
        best = max(entries, key=lambda x: x.mood)
        return {
            "reflection_paragraphs": [
                f"In {iso_week} hast du {len(entries)} Tage dokumentiert. Dein stärkster Tag war der {best.entry_date} ({best.title or 'guter Tag'}, Stimmung {best.mood}/10)."
            ],
            "highlight": best.title or f"Stimmungshoch am {best.entry_date} ({best.mood}/10).",
            "tension": "Manche Tage schwankten in Energie und Schlaf.",
            "impulses": [
                "Halte deine aktuelle Schlafroutine stabil.",
                "Plane bewusst eine kleine Auszeit oder ein Treffen ein.",
            ],
            "question": "Was hat dir diese Woche am meisten Energie gegeben?",
        }

    if not is_gemini_available():
        return fallback()

    try:
        entries_txt = "\n\n".join(
            f"[{e.entry_date}] {e.title} (Stimmung {e.mood}/10, Energie {e.energy}/10, Schlaf {e.sleep_hours or '--'}h):\n{e.prose}"
            for e in entries
        )
        goals_txt = json.dumps(
            [
                {
                    "title": g["title"],
                    "deposits_7d": g.get("deposits_7d", 0),
                    "deposits_30d": g.get("deposits_30d", 0),
                    "points_30d": g.get("points_30d", 0),
                    "days_since_last": g.get("days_since_last"),
                    "momentum": g.get("momentum_label"),
                    "recent_notes": [n["note"] for n in g.get("recent_notes", [])[:2]],
                }
                for g in goals
            ],
            ensure_ascii=False,
        )
        training_line = ""
        if training and training.get("sessions", 0) > 0:
            training_line = (
                f"openGym Training: {training['sessions']} Einheiten, {training['total_duration_min']} min, "
                f"{training['total_volume']} {training.get('unit', 'kg')} Volumen, {training['pr_count']} PRs "
                f"({[p['exercise_name'] for p in training.get('prs', [])[:5]]})\n"
            )
        prompt = (
            f"Erstelle einen warmen, ehrlichen, konkreten Wochenkompass auf Deutsch für {iso_week}.\n"
            "Kein Business-Sprech, keine Floskeln, kein Leistungsdruck. Ziele sind Einzahlungskonten: feiere, worauf eingezahlt wurde, und gib nur bei Bedarf einen sanften Impuls für Ziele, die länger geruht haben oder wenn viel gechillt wurde.\n\n"
            f"Ziele (Einzahlungen): {goals_txt}\n"
            f"Häufige Kontakte: {json.dumps(top_people, ensure_ascii=False)}\n"
            f"Wins: {[w.title for w in wins]}\n"
            f"{training_line}\n"
            f"Einträge:\n{entries_txt}"
        )
        out = generate_structured(
            prompt=prompt,
            schema_cls=WeekReviewAiOutput,
            temperature=0.3,
            model=settings.effective_coach_model,
            session=session,
            purpose="week_review",
        )
        return out.model_dump()
    except BudgetExceededError as be:
        fb = fallback()
        fb["budget_note"] = str(be)
        return fb
    except Exception as e:
        logger.warning("Week AI review failed: %s", e)
        return fallback()


def get_or_generate_month_review(
    session: Session,
    month_str: Optional[str] = None,
    force_refresh: bool = False,
) -> dict[str, Any]:
    target_month = month_str or date.today().strftime("%Y-%m")
    entries = [
        e for e in session.exec(select(EntryEntity).where(EntryEntity.status == "confirmed")).all()
        if e.entry_date.startswith(target_month)
    ]
    entries.sort(key=lambda x: x.entry_date)
    wins = [
        w for w in session.exec(select(WinEntity).where(WinEntity.pinned == True)).all()
        if w.win_date.startswith(target_month)
    ]
    interactions = [
        i for i in session.exec(select(InteractionEntity)).all()
        if i.entry_date.startswith(target_month)
    ]
    people_map = {p.id: p for p in session.exec(select(PersonEntity)).all()}

    avg_mood = round(sum(e.mood for e in entries) / len(entries), 1) if entries else None
    sleeps = [e.sleep_hours for e in entries if e.sleep_hours is not None]
    avg_sleep = round(sum(sleeps) / len(sleeps), 1) if sleeps else None

    person_counts: dict[int, int] = {}
    for i in interactions:
        person_counts[i.person_id] = person_counts.get(i.person_id, 0) + 1
    top_people = [
        {"name": people_map[pid].name, "count": cnt}
        for pid, cnt in sorted(person_counts.items(), key=lambda x: x[1], reverse=True)[:5]
        if pid in people_map
    ]

    try:
        y_m, m_m = map(int, target_month.split("-"))
        m_start = date(y_m, m_m, 1)
        next_m = date(y_m + (1 if m_m == 12 else 0), 1 if m_m == 12 else m_m + 1, 1)
        m_end = next_m - timedelta(days=1)
        prev_end = m_start - timedelta(days=1)
        prev_start = date(prev_end.year, prev_end.month, 1)
        training = opengym.get_period_summary(
            m_start.isoformat(), m_end.isoformat(), prev_start.isoformat(), prev_end.isoformat()
        )
    except Exception:
        training = opengym.get_period_summary(f"{target_month}-01", f"{target_month}-31")

    hash_input = {
        "entries": [(e.entry_date, e.updated_at.isoformat(), e.mood) for e in entries],
        "wins": [w.id for w in wins],
        "training": {
            "sessions": training["sessions"],
            "pr_count": training["pr_count"],
            "total_volume": training["total_volume"],
        },
    }
    current_hash = _compute_hash(hash_input)

    cached = session.exec(
        select(AiReportEntity).where(
            AiReportEntity.kind == "month",
            AiReportEntity.period_key == target_month,
        )
    ).first()

    cache_hit = False
    if cached and not force_refresh and cached.data_hash == current_hash:
        ai_section = json.loads(cached.content_json)
        cache_hit = True
    elif not entries:
        ai_section = {
            "five_sentences": [
                f"Für {target_month} gibt es noch keine Einträge.",
                "Sobald du ein paar Tage erfasst hast, entsteht hier dein Monatsrückblick.",
                "Jeder kleine Eintrag zählt.",
            ],
            "biggest_win": "Noch offen.",
            "social_note": "Noch keine Kontakte im Monat erfasst.",
            "next_month_focus": "Starte mit 2 Minuten Einsprechen pro Abend.",
        }
    else:
        ai_section = _generate_month_ai(target_month, entries, wins, top_people, avg_mood, avg_sleep, session, training=training)
        if cached:
            cached.content_json = json.dumps(ai_section, ensure_ascii=False)
            cached.data_hash = current_hash
        else:
            session.add(
                AiReportEntity(
                    kind="month",
                    period_key=target_month,
                    content_json=json.dumps(ai_section, ensure_ascii=False),
                    data_hash=current_hash,
                )
            )
        session.commit()

    return {
        "month": target_month,
        "days_logged": len(entries),
        "avg_mood": avg_mood,
        "avg_sleep": avg_sleep,
        "wins_count": len(wins),
        "top_people": top_people,
        "training": training,
        "ai": ai_section,
        "cached": cache_hit,
    }


def _generate_month_ai(
    month_str: str,
    entries: list[EntryEntity],
    wins: list[WinEntity],
    top_people: list[dict],
    avg_mood: Optional[float],
    avg_sleep: Optional[float],
    session: Session,
    training: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    def fallback() -> dict[str, Any]:
        return {
            "five_sentences": [
                f"Im {month_str} hast du {len(entries)} Tage festgehalten.",
                f"Deine durchschnittliche Stimmung lag bei {avg_mood or '--'}/10.",
                f"Du hast {len(wins)} Wins an deine Pinnwand geheftet.",
            ],
            "biggest_win": wins[0].title if wins else "Drangeblieben am Tagebuch.",
            "social_note": f"Am häufigsten gesehen: {', '.join(p['name'] for p in top_people[:3]) or 'keine Kontakte geloggt'}.",
            "next_month_focus": "Nimm dir bewusst Zeit für die Menschen und Ziele, die dir gut tun.",
        }

    if not is_gemini_available():
        return fallback()

    try:
        summaries = "\n".join(
            f"- {e.entry_date}: {e.title} (Stimmung {e.mood}/10) – {e.prose[:180]}"
            for e in entries
        )
        training_line = ""
        if training and training.get("sessions", 0) > 0:
            training_line = (
                f"openGym Training: {training['sessions']} Einheiten, {training['total_volume']} {training.get('unit', 'kg')} "
                f"Volumen, {training['pr_count']} PRs.\n"
            )
        prompt = (
            f"Fasse den Monat {month_str} in 5 ehrlichen, persönlichen Sätzen zusammen.\n"
            "Würdige, worauf der Nutzer eingezahlt hat, und gib bei `next_month_focus` einen sanften, druckfreien Impuls (z. B. wenn viel gechillt wurde oder ein Lebensbereich etwas ruhig war).\n"
            f"Ø Stimmung: {avg_mood}/10, Ø Schlaf: {avg_sleep}h, Wins: {[w.title for w in wins]}\n"
            f"Top-Kontakte: {top_people}\n"
            f"{training_line}\n"
            f"Tage:\n{summaries}"
        )
        out = generate_structured(
            prompt=prompt,
            schema_cls=MonthReviewAiOutput,
            temperature=0.3,
            model=settings.effective_coach_model,
            session=session,
            purpose="month_review",
        )
        return out.model_dump()
    except Exception as e:
        logger.warning("Month AI review failed: %s", e)
        return fallback()


def get_on_this_day(session: Session) -> Optional[dict[str, Any]]:
    today = date.today()
    wins = [w for w in session.exec(select(WinEntity).where(WinEntity.pinned == True)).all() if w.win_date != today.isoformat()]
    if wins:
        w = random.choice(wins)
        return {
            "type": "win",
            "date": w.win_date,
            "title": w.title,
            "emoji": w.emoji,
            "quote": w.quote or w.description,
        }
    good_entries = [
        e for e in session.exec(select(EntryEntity).where(EntryEntity.status == "confirmed")).all()
        if e.mood >= 8 and e.entry_date != today.isoformat()
    ]
    if good_entries:
        e = random.choice(good_entries)
        return {
            "type": "entry",
            "date": e.entry_date,
            "title": e.title or "Starker Tag",
            "emoji": "✨",
            "quote": e.prose[:160],
        }
    return None
