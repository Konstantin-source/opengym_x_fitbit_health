from datetime import date, timedelta
import json
from typing import Any, Optional
from sqlmodel import Session, select

from app import opengym
from app.models.schemas import (
    EntryEntity,
    GoalEntity,
    GoalLogEntity,
    InteractionEntity,
    PersonEntity,
    WinEntity,
)


def get_iso_week_key(dt_str: str) -> str:
    try:
        d = date.fromisoformat(dt_str)
        y, w, _ = d.isocalendar()
        return f"{y}-W{w:02d}"
    except ValueError:
        return ""


def _previous_week_keys(iso_week: str, count: int = 8) -> list[str]:
    try:
        y_str, w_str = iso_week.split("-W")
        monday = date.fromisocalendar(int(y_str), int(w_str), 1)
    except Exception:
        today = date.today()
        monday = today - timedelta(days=today.weekday())
    keys = []
    for i in range(count - 1, -1, -1):
        d = monday - timedelta(weeks=i)
        y, w, _ = d.isocalendar()
        keys.append(f"{y}-W{w:02d}")
    return keys


def compute_diary_streak(session: Session, reference_date: Optional[date] = None) -> int:
    entries = session.exec(select(EntryEntity).where(EntryEntity.status == "confirmed")).all()
    dates = {e.entry_date for e in entries}
    if not dates:
        return 0
    ref = reference_date or date.today()
    # If today isn't logged yet, allow streak starting from yesterday
    if ref.isoformat() not in dates:
        ref = ref - timedelta(days=1)
    streak = 0
    while ref.isoformat() in dates:
        streak += 1
        ref -= timedelta(days=1)
    return streak


def compute_goal_progress(session: Session, iso_week: Optional[str] = None) -> dict[str, Any]:
    target_week = iso_week or get_iso_week_key(date.today().isoformat())
    goals = list(session.exec(select(GoalEntity).where(GoalEntity.is_active == True)).all())
    logs = list(session.exec(select(GoalLogEntity)).all())

    # Map: (goal_id, week_key) -> value, and (goal_id, weekday_0_6) for target_week
    week_totals: dict[tuple[str, str], float] = {}
    day_values: dict[tuple[str, int], float] = {}

    for log in logs:
        wk = get_iso_week_key(log.entry_date)
        val = float(log.hours or 0.0) if log.hours is not None else float(log.count or 0)
        if val <= 0:
            continue
        week_totals[(log.goal_id, wk)] = week_totals.get((log.goal_id, wk), 0.0) + val
        if wk == target_week:
            try:
                wd = date.fromisoformat(log.entry_date).weekday()
                day_values[(log.goal_id, wd)] = day_values.get((log.goal_id, wd), 0.0) + val
            except ValueError:
                pass

    last_8_weeks = _previous_week_keys(target_week, 8)
    progress_list = []

    for g in goals:
        current_val = round(week_totals.get((g.goal_id, target_week), 0.0), 1)
        if g.kind == "count":
            current_val = int(round(current_val))
        target = g.target_per_week or 1.0
        pct = round(min(150.0, (current_val / target) * 100.0), 1)

        weekdays = [
            round(day_values.get((g.goal_id, wd), 0.0), 1)
            for wd in range(7)
        ]

        # Sparkline of last 8 weeks (percentage 0..120)
        sparkline = []
        for wk in last_8_weeks:
            v = week_totals.get((g.goal_id, wk), 0.0)
            sparkline.append(round(min(120.0, (v / target) * 100.0), 0))

        # Weekly streak (counting backwards from previous week, plus current if already met)
        streak = 0
        # Check current week first
        if current_val >= target:
            streak += 1
        # Check prior weeks
        prior_weeks = _previous_week_keys(target_week, 26)[:-1]
        for wk in reversed(prior_weeks):
            if week_totals.get((g.goal_id, wk), 0.0) >= target:
                streak += 1
            else:
                break

        progress_list.append({
            "goal_id": g.goal_id,
            "title": g.title,
            "emoji": g.emoji,
            "color": g.color,
            "category": g.category,
            "kind": g.kind,
            "target_per_week": g.target_per_week,
            "current": current_val,
            "pct": pct,
            "completed": current_val >= target,
            "weekdays": weekdays,
            "streak_weeks": streak,
            "sparkline": sparkline,
            "deadline": g.deadline,
        })

    return {"iso_week": target_week, "goals": progress_list}


def compute_milestone_candidates(session: Session, entry_date: str) -> list[dict[str, Any]]:
    """
    Checks for local milestone achievements (0 EUR) that aren't already on the pinboard.
    """
    existing_titles = {w.title for w in session.exec(select(WinEntity)).all()}
    candidates = []

    streak = compute_diary_streak(session)
    for threshold in (7, 14, 30, 60, 100):
        if streak >= threshold:
            title = f"{threshold} Tage Tagebuch-Streak"
            if title not in existing_titles:
                candidates.append({
                    "title": title,
                    "description": f"Du hast {threshold} Tage am Stück dein Leben reflektiert.",
                    "category": "Persönlich",
                    "size": "big" if threshold >= 30 else "medium",
                    "emoji": "🔥",
                    "quote": f"{streak} Tage in Folge eingetragen",
                    "source": "milestone",
                })

    wk = get_iso_week_key(entry_date)
    prog = compute_goal_progress(session, wk)
    for g in prog["goals"]:
        if g["streak_weeks"] >= 4:
            title = f"{g['title']}: 4-Wochen-Serie"
            if title not in existing_titles:
                candidates.append({
                    "title": title,
                    "description": f"Wochenziel für {g['title']} mindestens 4 Wochen in Folge erreicht.",
                    "category": g["category"] if g["category"] in ("Sport", "Karriere", "Uni", "Sozial", "Persönlich", "Projekt", "Gesundheit") else "Persönlich",
                    "size": "big",
                    "emoji": g["emoji"],
                    "goal_id": g["goal_id"],
                    "quote": f"{g['streak_weeks']} Wochen am Stück erfüllt",
                    "source": "milestone",
                })

    # openGym local milestones (0 EUR)
    og_summary = opengym.get_overall_summary()
    if og_summary.get("connected"):
        total_workouts = og_summary.get("total_workouts", 0)
        for threshold in (500, 300, 200, 100, 50, 25):
            if total_workouts >= threshold:
                title = f"{threshold} Trainings in openGym"
                if title not in existing_titles:
                    candidates.append({
                        "title": title,
                        "description": f"Du hast insgesamt {total_workouts} Einheiten in openGym absolviert.",
                        "category": "Sport",
                        "size": "big" if threshold >= 100 else "medium",
                        "emoji": "🏋️",
                        "quote": f"{total_workouts} Workouts geloggt",
                        "source": "milestone",
                    })
                break

        og_streak = og_summary.get("training_streak_weeks", 0)
        for w_thresh in (12, 8, 4):
            if og_streak >= w_thresh:
                title = f"Gym-Serie: {w_thresh} Wochen am Stück"
                if title not in existing_titles:
                    candidates.append({
                        "title": title,
                        "description": f"Mindestens 2× pro Woche trainiert — {og_streak} Wochen in Folge!",
                        "category": "Sport",
                        "size": "big",
                        "emoji": "🔥",
                        "quote": f"{og_streak} Trainingswochen in Serie",
                        "source": "milestone",
                    })
                break

        day_workouts = opengym.get_workouts_for_date(entry_date)
        day_prs = [pr for w in day_workouts for pr in (w.get("prs") or [])]
        if len(day_prs) >= 3:
            title = f"PR-Feuerwerk: {len(day_prs)} Bestleistungen"
            if title not in existing_titles:
                candidates.append({
                    "title": title,
                    "description": ", ".join(pr["exercise_name"] for pr in day_prs[:4]),
                    "category": "Sport",
                    "size": "big",
                    "emoji": "🏆",
                    "quote": f"{len(day_prs)} neue PRs an einem Tag",
                    "source": "milestone",
                })

    return candidates[:3]


def compute_what_helps_me(session: Session) -> dict[str, Any]:
    """
    Local Python correlation engine ('Was tut mir gut?'):
    Compares average mood on days WITH vs. WITHOUT specific goals, people, and sleep >= 7h.
    """
    entries = list(session.exec(select(EntryEntity).where(EntryEntity.status == "confirmed")).all())
    if len(entries) < 5:
        return {
            "ready": False,
            "entries_count": len(entries),
            "min_required": 5,
            "factors": [],
        }

    mood_by_date = {e.entry_date: e.mood for e in entries}
    sleep_by_date = {e.entry_date: e.sleep_hours for e in entries}
    all_dates = set(mood_by_date.keys())
    factors: list[dict[str, Any]] = []

    def add_factor(label: str, kind: str, with_dates: set[str]):
        with_d = with_dates & all_dates
        without_d = all_dates - with_d
        if len(with_d) < 2 or len(without_d) < 2:
            return
        avg_with = sum(mood_by_date[d] for d in with_d) / len(with_d)
        avg_without = sum(mood_by_date[d] for d in without_d) / len(without_d)
        delta = round(avg_with - avg_without, 2)
        if abs(delta) >= 0.3:
            factors.append({
                "label": label,
                "kind": kind,
                "avg_with": round(avg_with, 1),
                "avg_without": round(avg_without, 1),
                "delta": delta,
                "sample_with": len(with_d),
            })

    # Sleep >= 7.5h
    good_sleep_dates = {d for d, s in sleep_by_date.items() if s is not None and s >= 7.5}
    add_factor("Schlaf ≥ 7,5 Stunden", "sleep", good_sleep_dates)

    # Goals
    goals = list(session.exec(select(GoalEntity).where(GoalEntity.is_active == True)).all())
    goal_logs = list(session.exec(select(GoalLogEntity)).all())
    for g in goals:
        g_dates = {l.entry_date for l in goal_logs if l.goal_id == g.goal_id}
        add_factor(f"{g.emoji} {g.title}", "goal", g_dates)

    # People
    people = list(session.exec(select(PersonEntity)).all())
    interactions = list(session.exec(select(InteractionEntity)).all())
    for p in people:
        p_dates = {i.entry_date for i in interactions if i.person_id == p.id}
        add_factor(f"Zeit mit {p.name}", "person", p_dates)

    # Social days in general
    any_social_dates = {i.entry_date for i in interactions}
    add_factor("Sozialer Kontakt allgemein", "social", any_social_dates)

    # openGym training correlations
    workout_dates, pr_dates = opengym.get_all_workout_dates_and_pr_dates()
    if workout_dates:
        add_factor("🏋️ Trainingstag (openGym)", "workout", workout_dates)
        next_day_dates: set[str] = set()
        for d_str in workout_dates:
            try:
                next_day_dates.add((date.fromisoformat(d_str) + timedelta(days=1)).isoformat())
            except ValueError:
                pass
        add_factor("💪 Tag nach dem Training", "workout_next_day", next_day_dates)
    if pr_dates:
        add_factor("🏆 PR-Tag (Bestleistung)", "pr", pr_dates)

    factors.sort(key=lambda x: x["delta"], reverse=True)
    return {
        "ready": True,
        "entries_count": len(entries),
        "min_required": 5,
        "factors": factors[:10],
    }
