from datetime import date, timedelta
import json
import re
from types import SimpleNamespace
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


def _log_to_tier_and_points(
    hours: Optional[float],
    count: Optional[int],
    note: Optional[str] = None,
) -> tuple[str, int]:
    """Map a goal log's effort to an S/M/L focus tier and 1/2/3 points."""
    if hours is not None and hours > 0:
        if hours < 0.75:
            return ("S", 1)
        if hours < 2.25:
            return ("M", 2)
        return ("L", 3)
    if count is not None and count > 0:
        if count >= 3:
            return ("L", 3)
        if count == 2:
            return ("M", 2)
        return ("S", 1)
    return ("S", 1)


def _points_to_tier(points: int) -> Optional[str]:
    if points <= 0:
        return None
    if points == 1:
        return "S"
    if points == 2:
        return "M"
    return "L"


def _week_key_to_monday(iso_week: str) -> Optional[date]:
    try:
        y_str, w_str = iso_week.split("-W")
        return date.fromisocalendar(int(y_str), int(w_str), 1)
    except Exception:
        return None


def _build_gentle_impulse(
    progress_list: list[dict[str, Any]],
    focus_30d: list[dict[str, Any]],
    quiet_goals: list[dict[str, Any]],
) -> Optional[str]:
    if not progress_list:
        return None
    if quiet_goals:
        quietest = sorted(
            quiet_goals,
            key=lambda q: (q["days_since_last"] is None, q["days_since_last"] or 0),
            reverse=True,
        )[0]
        days = quietest["days_since_last"]
        if days is None:
            return f"Für „{quietest['title']}“ gab es noch keine Einzahlung – vielleicht ein kleiner S-Moment die Tage?"
        return f"Bei „{quietest['title']}“ war es {days} Tage ruhig – vielleicht tut dir heute ein kleiner Impuls dafür gut?"
    if len(focus_30d) >= 2 and focus_30d[0]["share_pct"] >= 55:
        top = focus_30d[0]
        other = focus_30d[-1]
        return f"Viel Energie ging zuletzt in „{top['title']}“ – vielleicht ein kleiner Ausgleich für „{other['title']}“?"
    return "Schöner Mix in den letzten 30 Tagen – deine Einzahlungen sind im Fluss."


_SPORT_GOAL_RE = re.compile(
    r"\b(gym|training|kraftsport|krafttraining|sport|workout|fitness|opengym|pumpen)\b",
    re.IGNORECASE,
)


def _find_sport_goal(goals: list[GoalEntity]) -> Optional[GoalEntity]:
    for g in goals:
        if (g.category or "").strip().lower() == "sport":
            return g
    for g in goals:
        aliases: list[str] = []
        try:
            parsed = json.loads(g.aliases_json or "[]")
            if isinstance(parsed, list):
                aliases = [str(a) for a in parsed]
        except Exception:
            pass
        haystack = " ".join([g.title or "", g.category or "", *aliases])
        if _SPORT_GOAL_RE.search(haystack):
            return g
    return None


def compute_goal_progress(session: Session, iso_week: Optional[str] = None) -> dict[str, Any]:
    target_week = iso_week or get_iso_week_key(date.today().isoformat())
    goals = list(session.exec(select(GoalEntity).where(GoalEntity.is_active == True)).all())
    logs = list(session.exec(select(GoalLogEntity)).all())

    today = date.today()
    cutoff_30d = today - timedelta(days=29)
    cutoff_7d = today - timedelta(days=6)

    # Map: (goal_id, week_key) -> value, and (goal_id, weekday_0_6) for target_week
    week_totals: dict[tuple[str, str], float] = {}
    day_values: dict[tuple[str, int], float] = {}
    day_points: dict[tuple[str, str], int] = {}
    goal_logs: dict[str, list[tuple[GoalLogEntity, str, int, Optional[date]]]] = {}

    for log in logs:
        wk = get_iso_week_key(log.entry_date)
        val = float(log.hours or 0.0) if log.hours is not None else float(log.count or 0)
        if val <= 0:
            continue
        week_totals[(log.goal_id, wk)] = week_totals.get((log.goal_id, wk), 0.0) + val

        tier, pts = _log_to_tier_and_points(log.hours, log.count, log.note)
        day_points[(log.goal_id, log.entry_date)] = day_points.get((log.goal_id, log.entry_date), 0) + pts

        parsed_dt: Optional[date] = None
        try:
            parsed_dt = date.fromisoformat(log.entry_date)
        except ValueError:
            pass

        goal_logs.setdefault(log.goal_id, []).append((log, tier, pts, parsed_dt))

        if wk == target_week and parsed_dt is not None:
            wd = parsed_dt.weekday()
            day_values[(log.goal_id, wd)] = day_values.get((log.goal_id, wd), 0.0) + val

    # Auto-merge openGym workouts into the Sport/Gym goal for days without an explicit DB GoalLog
    sport_goal = _find_sport_goal(goals)
    if sport_goal is not None:
        existing_sport_dates = {
            log.entry_date
            for log, _t, _p, _d in goal_logs.get(sport_goal.goal_id, [])
        }
        try:
            og_workouts = opengym.get_workouts_in_range("2000-01-01", "2099-12-31")
        except Exception:
            og_workouts = []
        og_by_date: dict[str, list[dict[str, Any]]] = {}
        for w in og_workouts:
            w_date = str(w.get("date") or "").strip()
            if not w_date or w_date in existing_sport_dates:
                continue
            og_by_date.setdefault(w_date, []).append(w)

        for w_date, day_ws in og_by_date.items():
            try:
                parsed_dt = date.fromisoformat(w_date)
            except ValueError:
                continue
            wk = get_iso_week_key(w_date)
            total_dur_min = sum(float(w.get("duration_min") or 60.0) for w in day_ws)
            hrs = round(max(0.5, total_dur_min / 60.0), 2)
            val = hrs if sport_goal.kind == "hours" else float(len(day_ws))
            first_name = day_ws[0].get("name") or "Training"
            if len(day_ws) > 1:
                note = f"🏋️ {first_name} +{len(day_ws) - 1} ({int(round(total_dur_min))} min)"
            else:
                note = f"🏋️ {first_name} ({int(round(total_dur_min))} min)"
            synth_log = SimpleNamespace(
                id=0,
                goal_id=sport_goal.goal_id,
                entry_date=w_date,
                hours=hrs,
                count=len(day_ws),
                note=note,
                is_opengym_auto=True,
            )
            week_totals[(sport_goal.goal_id, wk)] = week_totals.get((sport_goal.goal_id, wk), 0.0) + val
            tier, pts = _log_to_tier_and_points(hrs, len(day_ws), note)
            day_points[(sport_goal.goal_id, w_date)] = day_points.get((sport_goal.goal_id, w_date), 0) + pts
            goal_logs.setdefault(sport_goal.goal_id, []).append((synth_log, tier, pts, parsed_dt))
            if wk == target_week:
                wd = parsed_dt.weekday()
                day_values[(sport_goal.goal_id, wd)] = day_values.get((sport_goal.goal_id, wd), 0.0) + val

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
        if current_val >= target:
            streak += 1
        prior_weeks = _previous_week_keys(target_week, 26)[:-1]
        for wk in reversed(prior_weeks):
            if week_totals.get((g.goal_id, wk), 0.0) >= target:
                streak += 1
            else:
                break

        # Deposit / Contribution metrics
        g_entries = goal_logs.get(g.goal_id, [])
        total_deposits = len(g_entries)
        deposits_30d = 0
        deposits_7d = 0
        points_30d = 0
        manual_points_30d = 0
        points_total = 0
        hours_30d = 0.0
        hours_total = 0.0
        active_days_30d_set: set[str] = set()
        manual_days_30d_set: set[str] = set()
        opengym_auto_days_30d_set: set[str] = set()
        last_dt: Optional[date] = None

        for log, _tier, pts, parsed_dt in g_entries:
            is_og_auto = bool(getattr(log, "is_opengym_auto", False))
            points_total += pts
            hrs = float(log.hours or 0.0)
            hours_total += hrs
            if parsed_dt is not None:
                if last_dt is None or parsed_dt > last_dt:
                    last_dt = parsed_dt
                if cutoff_30d <= parsed_dt <= today:
                    deposits_30d += 1
                    points_30d += pts
                    hours_30d += hrs
                    active_days_30d_set.add(log.entry_date)
                    if is_og_auto:
                        opengym_auto_days_30d_set.add(log.entry_date)
                    else:
                        manual_points_30d += pts
                        manual_days_30d_set.add(log.entry_date)
                if cutoff_7d <= parsed_dt <= today:
                    deposits_7d += 1

        last_activity_date = last_dt.isoformat() if last_dt else None
        days_since_last = (today - last_dt).days if last_dt else None

        if (days_since_last is not None and days_since_last <= 3) or deposits_7d >= 2:
            momentum_state = "active"
            momentum_label = "✨ Aktiv"
        elif (days_since_last is not None and days_since_last <= 10) or deposits_30d >= 2:
            momentum_state = "flowing"
            momentum_label = "🌿 Im Fluss"
        else:
            momentum_state = "quiet"
            momentum_label = "💤 Ruht gerade"

        # 8-week heatmap (8 weeks x 7 days)
        heatmap_8w: list[list[dict[str, Any]]] = []
        for wk in last_8_weeks:
            monday = _week_key_to_monday(wk)
            if monday is None:
                continue
            week_cells = []
            for wd in range(7):
                d_iso = (monday + timedelta(days=wd)).isoformat()
                pts = day_points.get((g.goal_id, d_iso), 0)
                week_cells.append({
                    "date": d_iso,
                    "points": pts,
                    "tier": _points_to_tier(pts),
                })
            heatmap_8w.append(week_cells)

        # Latest up to 3 diary notes
        noted = [
            (log.entry_date, log.id or 0, log.note.strip(), tier)
            for log, tier, _pts, _dt in g_entries
            if log.note and log.note.strip()
        ]
        noted.sort(key=lambda item: (item[0], item[1]), reverse=True)
        recent_notes = [
            {"date": d, "note": n, "tier": t}
            for d, _id, n, t in noted[:3]
        ]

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
            "total_deposits": total_deposits,
            "deposits_30d": deposits_30d,
            "deposits_7d": deposits_7d,
            "points_30d": points_30d,
            "manual_points_30d": manual_points_30d,
            "opengym_auto_days_30d": len(opengym_auto_days_30d_set),
            "manual_days_30d": len(manual_days_30d_set),
            "points_total": points_total,
            "active_days_30d": len(active_days_30d_set),
            "hours_30d": round(hours_30d, 1),
            "hours_total": round(hours_total, 1),
            "last_activity_date": last_activity_date,
            "days_since_last": days_since_last,
            "momentum_state": momentum_state,
            "momentum_label": momentum_label,
            "heatmap_8w": heatmap_8w,
            "recent_notes": recent_notes,
        })

    # Balance auto-synced openGym workouts in the 30-day focus bar so passive workout
    # syncs do not drown out manually journaled goals (e.g. Uni, Projekte, Soziales).
    total_non_og_manual_pts = sum(
        p["manual_points_30d"] for p in progress_list if p["opengym_auto_days_30d"] == 0
    )
    total_non_og_days = sum(
        p["active_days_30d"] for p in progress_list if p["opengym_auto_days_30d"] == 0
    )

    balanced_entries: list[tuple[dict[str, Any], float, float, bool]] = []
    for p in progress_list:
        if p["points_30d"] <= 0 and p["active_days_30d"] <= 0:
            continue
        og_days = p["opengym_auto_days_30d"]
        if og_days > 0:
            auto_pts = og_days * 0.65
            auto_days = og_days * 0.65
            if total_non_og_manual_pts > 0:
                auto_pts = min(auto_pts, total_non_og_manual_pts * 0.75)
            if total_non_og_days > 0:
                auto_days = min(auto_days, total_non_og_days * 0.75)
            eff_pts = round(p["manual_points_30d"] + auto_pts, 2)
            eff_days = round(p["manual_days_30d"] + auto_days, 2)
            balanced_entries.append((p, eff_pts, eff_days, True))
        else:
            balanced_entries.append((p, float(p["points_30d"]), float(p["active_days_30d"]), False))

    total_eff_points_30d = sum(ep for _p, ep, _ed, _b in balanced_entries)
    total_eff_days_30d = sum(ed for _p, _ep, ed, _b in balanced_entries)
    focus_30d = [
        {
            "goal_id": p["goal_id"],
            "title": p["title"],
            "emoji": p["emoji"],
            "color": p["color"],
            "points_30d": p["points_30d"],
            "manual_points_30d": p["manual_points_30d"],
            "opengym_auto_days_30d": p["opengym_auto_days_30d"],
            "manual_days_30d": p["manual_days_30d"],
            "opengym_balanced": is_bal,
            "active_days_30d": p["active_days_30d"],
            "hours_30d": p["hours_30d"],
            "share_pct": round((eff_pts / total_eff_points_30d) * 100.0, 1) if total_eff_points_30d > 0 else 0.0,
            "days_share_pct": round((eff_days / total_eff_days_30d) * 100.0, 1) if total_eff_days_30d > 0 else 0.0,
        }
        for p, eff_pts, eff_days, is_bal in sorted(
            balanced_entries, key=lambda x: (x[1], x[2]), reverse=True
        )
    ]

    quiet_goals = [
        {
            "goal_id": p["goal_id"],
            "title": p["title"],
            "emoji": p["emoji"],
            "days_since_last": p["days_since_last"],
        }
        for p in progress_list
        if p["momentum_state"] == "quiet"
    ]

    gentle_impulse = _build_gentle_impulse(progress_list, focus_30d, quiet_goals)

    return {
        "iso_week": target_week,
        "goals": progress_list,
        "focus_30d": focus_30d,
        "quiet_goals": quiet_goals,
        "gentle_impulse": gentle_impulse,
    }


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


def _parse_json_str_list(raw: Optional[str]) -> list[str]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return [str(item).strip() for item in parsed if str(item).strip()]
    except Exception:
        pass
    return []


def compute_what_helps_me(session: Session) -> dict[str, Any]:
    """
    Local Python 3-pillar insights ('Was tut mir gut?'):
    1. Habits & measurable routines (stricter sample thresholds, no people blame).
    2. People & support based on interaction vibe rather than daily mood.
    3. Energizers & stressors from entry highlights/lowlights.
    """
    entries = list(session.exec(select(EntryEntity).where(EntryEntity.status == "confirmed")).all())
    entries.sort(key=lambda e: e.entry_date, reverse=True)
    min_required = 12
    habits_ready = len(entries) >= min_required

    mood_by_date = {e.entry_date: e.mood for e in entries}
    sleep_by_date = {e.entry_date: e.sleep_hours for e in entries}
    all_dates = set(mood_by_date.keys())
    factors: list[dict[str, Any]] = []

    def add_factor(label: str, kind: str, with_dates: set[str]):
        with_d = with_dates & all_dates
        without_d = all_dates - with_d
        if len(with_d) < 4 or len(without_d) < 4:
            return
        avg_with = sum(mood_by_date[d] for d in with_d) / len(with_d)
        avg_without = sum(mood_by_date[d] for d in without_d) / len(without_d)
        delta = round(avg_with - avg_without, 2)
        if abs(delta) >= 0.4:
            factors.append({
                "label": label,
                "kind": kind,
                "avg_with": round(avg_with, 1),
                "avg_without": round(avg_without, 1),
                "delta": delta,
                "sample_with": len(with_d),
                "sample_without": len(without_d),
                "confidence": "Stabiles Muster" if len(with_d) >= 7 else "Erste Tendenz",
            })

    workout_dates, pr_dates = opengym.get_all_workout_dates_and_pr_dates()

    if habits_ready:
        # Sleep >= 7.5h
        good_sleep_dates = {d for d, s in sleep_by_date.items() if s is not None and s >= 7.5}
        add_factor("Schlaf ≥ 7,5 Stunden", "sleep", good_sleep_dates)

        # Goals (including openGym workout dates for the Sport goal)
        goals = list(session.exec(select(GoalEntity).where(GoalEntity.is_active == True)).all())
        goal_logs = list(session.exec(select(GoalLogEntity)).all())
        sport_goal = _find_sport_goal(goals)
        for g in goals:
            g_dates = {l.entry_date for l in goal_logs if l.goal_id == g.goal_id}
            if sport_goal and g.goal_id == sport_goal.goal_id and workout_dates:
                g_dates = g_dates | workout_dates
            add_factor(f"{g.emoji} {g.title}", "goal", g_dates)

        # openGym training correlations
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

    # Pillar 2: People based on interaction vibe & support on tough days (never day-mood blame)
    people = list(session.exec(select(PersonEntity)).all())
    interactions = list(session.exec(select(InteractionEntity)).all())
    inter_by_pid: dict[int, list[InteractionEntity]] = {}
    for inter in interactions:
        if inter.person_id is not None:
            inter_by_pid.setdefault(inter.person_id, []).append(inter)

    people_vibes: list[dict[str, Any]] = []
    for p in people:
        if p.id is None or p.id not in inter_by_pid:
            continue
        p_inters = inter_by_pid[p.id]
        total = len(p_inters)
        positive = sum(1 for i in p_inters if (i.vibe or 0) > 0)
        neutral = sum(1 for i in p_inters if (i.vibe or 0) == 0)
        draining = sum(1 for i in p_inters if (i.vibe or 0) < 0)
        support_count = sum(
            1
            for i in p_inters
            if mood_by_date.get(i.entry_date, 7) <= 5 and (i.vibe or 0) >= 0
        )

        if draining > positive:
            tone, label = "draining", "⚡ Öfter anstrengend"
        elif support_count >= 1 and draining == 0:
            tone, label = "support", "🫶 Rückhalt an schweren Tagen"
        elif positive >= 1 and draining == 0:
            tone, label = "positive", "💛 Tut dir gut"
        else:
            tone, label = "neutral", "🤝 Ruhiger Kontakt"

        people_vibes.append({
            "person_id": p.id,
            "name": p.name,
            "color": p.color or "#ec4899",
            "circle": p.circle,
            "total": total,
            "positive": positive,
            "neutral": neutral,
            "draining": draining,
            "support_count": support_count,
            "tone": tone,
            "label": label,
        })

    people_vibes.sort(key=lambda x: (x["positive"] + x["support_count"], x["total"]), reverse=True)
    people_vibes = people_vibes[:8]

    # Pillar 3: Energizers & Stressors from highlights / lowlights
    stressors: list[dict[str, Any]] = []
    seen_stress: set[str] = set()
    energizers: list[dict[str, Any]] = []
    seen_energy: set[str] = set()

    for e in entries:
        for txt in _parse_json_str_list(e.lowlights_json):
            key = txt.lower()
            if key in seen_stress:
                continue
            seen_stress.add(key)
            stressors.append({"date": e.entry_date, "text": txt, "mood": e.mood})
            if len(stressors) >= 6:
                break
        if e.mood >= 7:
            for txt in _parse_json_str_list(e.highlights_json):
                key = txt.lower()
                if key in seen_energy:
                    continue
                seen_energy.add(key)
                energizers.append({"date": e.entry_date, "text": txt, "mood": e.mood})
                if len(energizers) >= 6:
                    break
        if len(stressors) >= 6 and len(energizers) >= 6:
            break

    return {
        "ready": habits_ready or bool(people_vibes) or bool(stressors) or bool(energizers),
        "habits_ready": habits_ready,
        "entries_count": len(entries),
        "min_required": min_required,
        "factors": factors[:8],
        "habits": factors[:8],
        "people_vibes": people_vibes,
        "stressors": stressors[:6],
        "energizers": energizers[:6],
    }
