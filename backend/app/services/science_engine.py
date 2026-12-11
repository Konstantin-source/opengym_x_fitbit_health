"""Scientific sports-analytics engine: Readiness Z-Scores, ACWR, MEV/MAV/MRV, Monotony/Strain, Muscle Recovery & Correlations."""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any

from app.database import get_conn, json_loads_safe

# Hypertrophy volume landmarks (effective working sets/week) by muscle group
MUSCLE_LANDMARKS: dict[str, dict[str, Any]] = {
    "chest": {"label": "Brust", "mev": 8, "mav": 14, "mrv": 20},
    "back": {"label": "Rücken", "mev": 10, "mav": 16, "mrv": 22},
    "quads": {"label": "Quads", "mev": 8, "mav": 14, "mrv": 20},
    "hamstrings": {"label": "Beinbeuger", "mev": 6, "mav": 12, "mrv": 16},
    "glutes": {"label": "Glutes", "mev": 4, "mav": 10, "mrv": 16},
    "shoulders": {"label": "Schultern", "mev": 8, "mav": 16, "mrv": 22},
    "biceps": {"label": "Bizeps", "mev": 6, "mav": 14, "mrv": 20},
    "triceps": {"label": "Trizeps", "mev": 6, "mav": 12, "mrv": 18},
    "calves": {"label": "Waden", "mev": 6, "mav": 12, "mrv": 18},
    "core": {"label": "Core / Bauch", "mev": 4, "mav": 10, "mrv": 16},
}


def _mean_std(values: list[float]) -> tuple[float | None, float | None]:
    clean = [float(v) for v in values if v is not None]
    if not clean:
        return None, None
    mean = statistics.fmean(clean)
    std = statistics.pstdev(clean) if len(clean) >= 2 else 0.0
    return mean, std


def _z_score(value: float | None, history: list[float], invert: bool = False) -> float | None:
    """Compute bounded Z-score against personal baseline."""
    if value is None:
        return None
    mean, std = _mean_std(history)
    if mean is None:
        return None
    eff_std = max(std or 0.0, abs(mean) * 0.05, 1.0)
    z = (value - mean) / eff_std
    if invert:
        z = -z
    return max(-2.5, min(2.5, z))


def _clamp(val: float, low: float, high: float) -> float:
    return max(low, min(high, val))


def _pearson(xs: list[float], ys: list[float]) -> float | None:
    if len(xs) < 4 or len(xs) != len(ys):
        return None
    mx = statistics.fmean(xs)
    my = statistics.fmean(ys)
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    den_x = math.sqrt(sum((x - mx) ** 2 for x in xs))
    den_y = math.sqrt(sum((y - my) ** 2 for y in ys))
    if den_x == 0 or den_y == 0:
        return None
    return round(num / (den_x * den_y), 3)


def compute_readiness(
    health_rows: list[dict[str, Any]],
    latest_checkin: dict[str, Any] | None,
    sleep_target_hours: float = 7.5,
) -> dict[str, Any]:
    """Calculate composite Readiness Score (0-100) from Z-scores of HRV, RHR, Sleep, and subjective Check-in."""
    if not health_rows and not latest_checkin:
        return {
            "score": None,
            "zone": "no_data",
            "label": "Keine Daten",
            "recommendation": "Verbinde Fitbit/Health Connect oder lade Demo-Daten, um deinen Readiness Score zu berechnen.",
            "factors": {},
            "latest_date": None,
        }

    # Sort ascending by date
    ordered = sorted(health_rows, key=lambda r: r["date"])
    latest = ordered[-1] if ordered else {}
    baseline_window = ordered[-29:-1] if len(ordered) > 1 else ordered

    hrv_hist = [r["hrv_rmssd"] for r in baseline_window if r.get("hrv_rmssd") is not None]
    rhr_hist = [r["resting_hr"] for r in baseline_window if r.get("resting_hr") is not None]
    sleep_hist = [r["sleep_minutes"] for r in baseline_window if r.get("sleep_minutes") is not None]

    # 7-day rolling HRV vs 28-day baseline reduces single-night noise
    recent_hrv_vals = [r["hrv_rmssd"] for r in ordered[-3:] if r.get("hrv_rmssd") is not None]
    cur_hrv = statistics.fmean(recent_hrv_vals) if recent_hrv_vals else latest.get("hrv_rmssd")
    cur_rhr = latest.get("resting_hr")
    cur_sleep = latest.get("sleep_minutes")

    weights: list[tuple[str, float, float, dict[str, Any]]] = []

    z_hrv = _z_score(cur_hrv, hrv_hist)
    if z_hrv is not None:
        hrv_score = _clamp(72.0 + z_hrv * 14.0, 15.0, 100.0)
        weights.append(("hrv", 0.35, hrv_score, {
            "value": round(cur_hrv, 1) if cur_hrv is not None else None,
            "baseline": round(statistics.fmean(hrv_hist), 1) if hrv_hist else None,
            "z": round(z_hrv, 2),
            "score": round(hrv_score, 0),
            "unit": "ms",
        }))

    z_rhr = _z_score(cur_rhr, rhr_hist, invert=True)
    if z_rhr is not None:
        rhr_score = _clamp(72.0 + z_rhr * 14.0, 15.0, 100.0)
        weights.append(("rhr", 0.25, rhr_score, {
            "value": round(cur_rhr, 1) if cur_rhr is not None else None,
            "baseline": round(statistics.fmean(rhr_hist), 1) if rhr_hist else None,
            "z": round(z_rhr, 2),
            "score": round(rhr_score, 0),
            "unit": "bpm",
        }))

    if cur_sleep is not None:
        target_min = sleep_target_hours * 60.0
        sleep_ratio_score = _clamp(75.0 + ((cur_sleep - target_min) / 60.0) * 14.0, 20.0, 100.0)
        z_sleep = _z_score(cur_sleep, sleep_hist)
        if z_sleep is not None:
            sleep_score_val = 0.65 * sleep_ratio_score + 0.35 * _clamp(72.0 + z_sleep * 14.0, 20.0, 100.0)
        else:
            sleep_score_val = sleep_ratio_score
        weights.append(("sleep", 0.25, sleep_score_val, {
            "value": round(cur_sleep / 60.0, 2),
            "baseline": round(statistics.fmean(sleep_hist) / 60.0, 2) if sleep_hist else sleep_target_hours,
            "z": round(z_sleep, 2) if z_sleep is not None else 0.0,
            "score": round(sleep_score_val, 0),
            "unit": "h",
        }))

    if latest_checkin:
        # Check-in within last 48h carries subjective weight
        mood = latest_checkin.get("mood") or 3
        energy = latest_checkin.get("energy") or 3
        soreness = latest_checkin.get("soreness") or 3
        stress = latest_checkin.get("stress") or 3
        subj_raw = ((mood + energy + (6 - soreness) + (6 - stress)) / 20.0) * 100.0
        subj_score = _clamp(subj_raw, 15.0, 100.0)
        weights.append(("subjective", 0.15, subj_score, {
            "value": round(subj_score, 0),
            "mood": mood,
            "energy": energy,
            "soreness": soreness,
            "stress": stress,
            "score": round(subj_score, 0),
            "unit": "pts",
        }))

    if not weights:
        return {
            "score": 68,
            "zone": "normal",
            "label": "Basisdaten unvollständig",
            "recommendation": "Es liegen noch wenige Vitaldaten vor. Trainiere moderat nach Körpergefühl.",
            "factors": {},
            "latest_date": latest.get("date"),
        }

    total_w = sum(w[1] for w in weights)
    composite = round(sum((w[1] / total_w) * w[2] for w in weights))
    composite = int(_clamp(composite, 0, 100))

    if composite >= 80:
        zone = "push"
        label = "Top-Verfassung (PR-Tag)"
        rec = "Dein Nervensystem ist stark erholt. Ideal für schwere Grundübungen oder neue PR-Versuche."
    elif composite >= 62:
        zone = "normal"
        label = "Gut belastbar"
        rec = "Normale Trainingsbereitschaft. Trainiere nach Plan mit sauberer Progression."
    elif composite >= 45:
        zone = "reduce"
        label = "Leicht ermüdet"
        rec = "Reduziere heute das Satzvolumen um ~20 % oder halte 1–2 Reps im Tank (RPE 7)."
    else:
        zone = "recover"
        label = "Regeneration priorisieren"
        rec = "Deutliche Erholungsschuld erkannt. Besser Mobility, Zone-2-Cardio oder ein Rest Day."

    factors = {name: detail for name, _, _, detail in weights}
    return {
        "score": composite,
        "zone": zone,
        "label": label,
        "recommendation": rec,
        "factors": factors,
        "latest_date": latest.get("date"),
    }


def compute_acwr_and_monotony(
    workouts: list[dict[str, Any]],
    ref_date: date | None = None,
) -> dict[str, Any]:
    """Compute Acute:Chronic Workload Ratio (7d vs 28d) and Foster Monotony / Strain."""
    today = ref_date or datetime.now(timezone.utc).date()
    daily_load: dict[date, float] = defaultdict(float)
    for w in workouts:
        try:
            d = date.fromisoformat(str(w["date"])[:10])
        except ValueError:
            continue
        daily_load[d] += float(w.get("session_load") or 0.0)

    last_7_loads = [daily_load[today - timedelta(days=i)] for i in range(7)]
    last_28_loads = [daily_load[today - timedelta(days=i)] for i in range(28)]

    acute_load = sum(last_7_loads)
    chronic_weekly_avg = sum(last_28_loads) / 4.0

    if chronic_weekly_avg <= 1.0:
        acwr = 1.0 if acute_load > 0 else 0.0
    else:
        acwr = round(acute_load / chronic_weekly_avg, 2)

    if acwr == 0:
        zone = "no_data"
        label = "Keine Trainingslast"
    elif acwr < 0.8:
        zone = "undertraining"
        label = "Unterbelastung (<0,8)"
    elif acwr <= 1.3:
        zone = "sweet_spot"
        label = "Optimaler Sweet Spot (0,8–1,3)"
    elif acwr <= 1.5:
        zone = "caution"
        label = "Erhöhte Last (1,3–1,5)"
    else:
        zone = "danger"
        label = "Überlastungsrisiko (>1,5)"

    # Foster Training Monotony = Weekly Mean Daily Load / Weekly SD Daily Load
    mean_daily = statistics.fmean(last_7_loads)
    sd_daily = statistics.pstdev(last_7_loads)
    if mean_daily <= 0:
        monotony = 0.0
        strain = 0.0
    else:
        monotony = round(mean_daily / max(sd_daily, mean_daily * 0.25, 1.0), 2)
        strain = round(acute_load * monotony, 0)

    # Weekly load series for last 6 weeks
    weekly_series: list[dict[str, Any]] = []
    for w_idx in range(5, -1, -1):
        end_d = today - timedelta(days=w_idx * 7)
        start_d = end_d - timedelta(days=6)
        w_load = sum(daily_load[start_d + timedelta(days=k)] for k in range(7))
        weekly_series.append(
            {
                "week": f"KW {start_d.isocalendar().week}",
                "load": round(w_load, 0),
            }
        )

    return {
        "acwr": acwr,
        "zone": zone,
        "label": label,
        "acute_load": round(acute_load, 0),
        "chronic_weekly_load": round(chronic_weekly_avg, 0),
        "monotony": monotony,
        "strain": strain,
        "monotony_warning": monotony > 2.0,
        "weekly_series": weekly_series,
    }


def compute_rir_summary(
    workouts: list[dict[str, Any]],
    sets_rows: list[dict[str, Any]],
    ref_date: date | None = None,
) -> dict[str, Any]:
    """Summarize training proximity-to-failure (RIR = 10 - RPE) over 7d and 28d."""
    today = ref_date or date.today()
    workout_dates = {w["id"]: str(w["date"])[:10] for w in workouts}

    rirs_7d: list[float] = []
    rirs_28d: list[float] = []
    total_working_7d = 0
    dist = {"rir_0": 0, "rir_1_2": 0, "rir_3": 0, "rir_4_plus": 0}

    for s in sets_rows:
        if s.get("is_warmup"):
            continue
        d_str = workout_dates.get(s.get("workout_id"))
        if not d_str:
            continue
        try:
            delta_days = (today - date.fromisoformat(d_str)).days
        except ValueError:
            continue
        if delta_days < 0 or delta_days > 27:
            continue

        if delta_days <= 6:
            total_working_7d += 1

        rpe = s.get("rpe")
        if rpe is None:
            continue
        rpe_f = float(rpe)
        if not (5.0 <= rpe_f <= 10.0):
            continue
        rir = round(max(0.0, min(5.0, 10.0 - rpe_f)), 1)
        rirs_28d.append(rir)
        if delta_days <= 6:
            rirs_7d.append(rir)
            if rir <= 0.5:
                dist["rir_0"] += 1
            elif rir <= 2.5:
                dist["rir_1_2"] += 1
            elif rir <= 3.5:
                dist["rir_3"] += 1
            else:
                dist["rir_4_plus"] += 1

    avg_7d = round(sum(rirs_7d) / len(rirs_7d), 1) if rirs_7d else None
    avg_28d = round(sum(rirs_28d) / len(rirs_28d), 1) if rirs_28d else None
    stimulating_7d = dist["rir_0"] + dist["rir_1_2"] + dist["rir_3"]
    failure_7d = dist["rir_0"]

    if avg_7d is None:
        zone = "no_data"
        label = "Noch keine RIR-Daten"
        advice = "Tippe unten bei einem Workout auf einen Satz oder setze direkt eine RIR (0–4) für genauere Intensitäts- & e1RM-Analysen."
    elif avg_7d < 0.8:
        zone = "very_hard"
        label = "Sehr nah am Versagen"
        advice = "Viele Sätze bis 0 RIR — perfekt für Endspurt, aber ZNS-Ermüdung und Erholung im Blick behalten."
    elif avg_7d <= 2.5:
        zone = "optimal"
        label = "Hypertrophie-Sweet-Spot"
        advice = "Ø 1–2,5 RIR: maximaler Wachstumsreiz bei kontrollierter Ermüdung."
    elif avg_7d <= 3.5:
        zone = "moderate"
        label = "Moderat / Technik-Fokus"
        advice = "Sauberer Reiz (RIR 3) — ideal für hohe Trainingsfrequenz oder Deload-Übergang."
    else:
        zone = "light"
        label = "Sehr locker (> 3,5 RIR)"
        advice = "Noch viel Luft im Tank — bei guter Readiness ruhig 1–2 Wiederholungen näher ans Versagen gehen."

    return {
        "avg_rir_7d": avg_7d,
        "avg_rir_28d": avg_28d,
        "stimulating_sets_7d": stimulating_7d,
        "failure_sets_7d": failure_7d,
        "logged_sets_7d": len(rirs_7d),
        "total_working_sets_7d": total_working_7d,
        "zone": zone,
        "label": label,
        "advice": advice,
        "distribution": dist,
    }


def _parse_workout_end_ts(w: dict[str, Any]) -> datetime | None:
    """Resolve workout completion timestamp from started_at + duration_min, or date fallback."""
    d_str = str(w.get("date") or "")[:10]
    raw_start = w.get("started_at")
    dt: datetime | None = None
    if raw_start:
        try:
            dt = datetime.fromisoformat(str(raw_start).strip().replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
        except Exception:
            dt = None
    if dt is None and d_str:
        try:
            dt = datetime.fromisoformat(f"{d_str}T18:00:00+00:00")
        except Exception:
            return None
    if dt is not None:
        dur = float(w.get("duration_min") or 0.0)
        if dur > 0:
            dt = dt + timedelta(minutes=dur)
    return dt


def compute_muscle_volume_and_recovery(
    workouts: list[dict[str, Any]],
    sets_rows: list[dict[str, Any]],
    readiness_score: int | None,
    sore_muscles: list[str] | None = None,
    ref_date: date | None = None,
    now: datetime | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Compute weekly working sets vs MEV/MAV/MRV and recovery % per muscle group."""
    ref_now = now or (
        datetime(ref_date.year, ref_date.month, ref_date.day, 12, 0, tzinfo=timezone.utc)
        if ref_date
        else datetime.now(timezone.utc)
    )
    today = ref_date or ref_now.date()
    workout_dates = {w["id"]: str(w["date"])[:10] for w in workouts}
    workout_end_ts: dict[str, datetime] = {}
    for w in workouts:
        end_ts = _parse_workout_end_ts(w)
        if end_ts is not None:
            workout_end_ts[w["id"]] = end_ts

    weekly_sets: dict[str, int] = defaultdict(int)
    last_trained: dict[str, tuple[datetime, float]] = {}

    # Aggregate sets per workout & muscle (recovery fatigue lightly weighted by RIR if logged)
    per_workout_muscle: dict[tuple[str, str], float] = defaultdict(float)
    for s in sets_rows:
        if s.get("is_warmup"):
            continue
        w_id = s["workout_id"]
        d_str = workout_dates.get(w_id)
        if not d_str:
            continue
        try:
            d = date.fromisoformat(d_str)
        except ValueError:
            continue
        mg = s.get("muscle_group") or "other"
        if mg not in MUSCLE_LANDMARKS:
            continue

        if (today - d).days <= 6:
            weekly_sets[mg] += 1
        fatigue_weight = 1.0
        rpe_val = s.get("rpe")
        if rpe_val is not None and 5.0 <= float(rpe_val) <= 10.0:
            rir_val = 10.0 - float(rpe_val)
            if rir_val <= 1.0:
                fatigue_weight = 1.15
            elif rir_val >= 4.0:
                fatigue_weight = 0.80
        per_workout_muscle[(w_id, mg)] += fatigue_weight

    for (w_id, mg), cnt in per_workout_muscle.items():
        end_ts = workout_end_ts.get(w_id)
        if end_ts is None:
            continue
        if mg not in last_trained or end_ts > last_trained[mg][0]:
            last_trained[mg] = (end_ts, cnt)

    # Recovery speed modulated by Readiness Score (0.85x to 1.15x)
    recovery_mult = 1.0
    if readiness_score is not None:
        recovery_mult = 0.85 + (readiness_score / 100.0) * 0.3

    sore_set = {m.lower() for m in (sore_muscles or [])}

    volume_report: list[dict[str, Any]] = []
    recovery_report: list[dict[str, Any]] = []

    for mg, lm in MUSCLE_LANDMARKS.items():
        sets_7d = weekly_sets.get(mg, 0)
        if sets_7d < lm["mev"]:
            vol_status = "below_mev"
        elif sets_7d <= lm["mav"]:
            vol_status = "optimal"
        elif sets_7d <= lm["mrv"]:
            vol_status = "high"
        else:
            vol_status = "over_mrv"

        volume_report.append(
            {
                "muscle": mg,
                "label": lm["label"],
                "sets_7d": sets_7d,
                "mev": lm["mev"],
                "mav": lm["mav"],
                "mrv": lm["mrv"],
                "status": vol_status,
            }
        )

        if mg in last_trained:
            last_ts, last_sets = last_trained[mg]
            days_ago = max(0, (ref_now.date() - last_ts.date()).days)
            hours_ago = max(0.0, (ref_now - last_ts).total_seconds() / 3600.0)
            # Typical muscle recovery window scales with session sets (48h base + 4h per set up to 88h)
            needed_hours = 48.0 + min(last_sets, 10) * 4.0
            pct = _clamp((hours_ago * recovery_mult / needed_hours) * 100.0, 10.0, 100.0)
            if mg in sore_set:
                pct = min(pct, 55.0)
            pct_int = int(round(pct))
        else:
            days_ago = None
            pct_int = 100

        if pct_int >= 85:
            rec_state = "ready"
        elif pct_int >= 60:
            rec_state = "recovering"
        else:
            rec_state = "fatigued"

        recovery_report.append(
            {
                "muscle": mg,
                "label": lm["label"],
                "recovery_pct": pct_int,
                "state": rec_state,
                "days_since_trained": days_ago,
                "reported_sore": mg in sore_set,
            }
        )

    return volume_report, recovery_report


def compute_exercise_e1rm_trends(
    workouts: list[dict[str, Any]],
    sets_rows: list[dict[str, Any]],
    latest_weight_kg: float | None = None,
) -> list[dict[str, Any]]:
    """Compute e1RM progression and trend per frequently trained exercise."""
    workout_dates = {w["id"]: str(w["date"])[:10] for w in workouts}
    by_ex: dict[str, dict[str, float]] = defaultdict(dict)

    for s in sets_rows:
        if s.get("is_warmup"):
            continue
        e1rm = float(s.get("estimated_1rm") or 0.0)
        if e1rm <= 0:
            continue
        d_str = workout_dates.get(s["workout_id"])
        if not d_str:
            continue
        ex_name = s["exercise_name"]
        if e1rm > by_ex[ex_name].get(d_str, 0.0):
            by_ex[ex_name][d_str] = round(e1rm, 1)

    trends: list[dict[str, Any]] = []
    for ex_name, date_map in by_ex.items():
        if len(date_map) < 2:
            continue
        points = [{"date": d, "e1rm": v} for d, v in sorted(date_map.items())]
        latest_val = points[-1]["e1rm"]
        best_val = max(p["e1rm"] for p in points)
        baseline_pts = points[:-1][-3:]
        prev_avg = statistics.fmean(p["e1rm"] for p in baseline_pts)
        delta_pct = round(((latest_val - prev_avg) / prev_avg) * 100.0, 1) if prev_avg > 0 else 0.0
        if delta_pct >= 1.5:
            status = "improving"
        elif delta_pct <= -2.0:
            status = "declining"
        else:
            status = "plateau"

        rel_latest = round(latest_val / latest_weight_kg, 2) if latest_weight_kg and latest_weight_kg > 25 else None
        rel_best = round(best_val / latest_weight_kg, 2) if latest_weight_kg and latest_weight_kg > 25 else None

        trends.append(
            {
                "exercise_name": ex_name,
                "latest_e1rm": latest_val,
                "best_e1rm": best_val,
                "relative_e1rm": rel_latest,
                "best_relative_e1rm": rel_best,
                "delta_pct": delta_pct,
                "is_pr": latest_val >= best_val and len(points) >= 3,
                "status": status,
                "sessions": len(points),
                "history": points[-12:],
            }
        )

    trends.sort(key=lambda x: x["sessions"], reverse=True)
    return trends[:12]


def compute_body_composition_summary(health_rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute EWMA weight trend, weekly rate (kg/week), and Lean Body Mass (LBM)."""
    sorted_rows = sorted(health_rows, key=lambda r: str(r.get("date") or "")[:10])
    series: list[dict[str, Any]] = []
    ewma: float | None = None
    alpha = 0.30

    for row in sorted_rows:
        d_str = str(row.get("date") or "")[:10]
        if not d_str:
            continue
        w = row.get("weight_kg")
        bf = row.get("body_fat_pct")
        if w is None and bf is None:
            continue
        w_val = round(float(w), 2) if w is not None else None
        bf_val = round(float(bf), 1) if bf is not None else None
        if w_val is not None:
            ewma = w_val if ewma is None else (alpha * w_val + (1.0 - alpha) * ewma)
        lbm = round(w_val * (1.0 - bf_val / 100.0), 1) if (w_val is not None and bf_val is not None) else None
        series.append(
            {
                "date": d_str,
                "shortDate": d_str[5:],
                "weight_kg": w_val,
                "trend_weight_kg": round(ewma, 2) if ewma is not None else None,
                "body_fat_pct": bf_val,
                "lbm_kg": lbm,
            }
        )

    weight_pts = [p for p in series if p["weight_kg"] is not None]
    bf_pts = [p for p in series if p["body_fat_pct"] is not None]
    lbm_pts = [p for p in series if p["lbm_kg"] is not None]

    latest_weight = weight_pts[-1]["weight_kg"] if weight_pts else None
    latest_bf = bf_pts[-1]["body_fat_pct"] if bf_pts else None
    latest_lbm = lbm_pts[-1]["lbm_kg"] if lbm_pts else None
    latest_date = series[-1]["date"] if series else None

    lbm_delta: float | None = None
    if len(lbm_pts) >= 2:
        try:
            ref_d = date.fromisoformat(lbm_pts[-1]["date"])
            recent_lbm = [p for p in lbm_pts if (ref_d - date.fromisoformat(p["date"])).days <= 90]
            base_lbm = recent_lbm[0] if len(recent_lbm) >= 2 else lbm_pts[0]
            lbm_delta = round(lbm_pts[-1]["lbm_kg"] - base_lbm["lbm_kg"], 1)
        except ValueError:
            lbm_delta = round(lbm_pts[-1]["lbm_kg"] - lbm_pts[0]["lbm_kg"], 1)

    weekly_rate: float | None = None
    if len(weight_pts) >= 2:
        try:
            last_d = date.fromisoformat(weight_pts[-1]["date"])
            recent_w = [p for p in weight_pts if (last_d - date.fromisoformat(p["date"])).days <= 60]
            window = recent_w if len(recent_w) >= 2 and (date.fromisoformat(recent_w[-1]["date"]) - date.fromisoformat(recent_w[0]["date"])).days >= 5 else weight_pts
            span_days = (date.fromisoformat(window[-1]["date"]) - date.fromisoformat(window[0]["date"])).days
            if span_days >= 5:
                d0 = date.fromisoformat(window[0]["date"])
                xs = [(date.fromisoformat(p["date"]) - d0).days for p in window]
                ys = [float(p["weight_kg"]) for p in window]
                x_mean = statistics.fmean(xs)
                y_mean = statistics.fmean(ys)
                denom = sum((x - x_mean) ** 2 for x in xs)
                if denom > 0:
                    slope_per_day = sum((x - x_mean) * (y - y_mean) for x, y in zip(xs, ys)) / denom
                    weekly_rate = round(slope_per_day * 7.0, 2)
        except Exception:
            weekly_rate = None

    if weekly_rate is None:
        phase = "no_data"
        phase_label = "Zu wenig Verlauf"
        advice = "Mindestens 2 Messungen im Abstand von 5+ Tagen nötig für die Wochen-Rate."
    elif weekly_rate > 0.45:
        phase = "fast_bulk"
        phase_label = "Schneller Aufbau"
        advice = f"+{weekly_rate:.2f} kg/Woche — bei KFA-Fokus Kalorienüberschuss leicht drosseln (~200 kcal)."
    elif weekly_rate >= 0.12:
        phase = "lean_bulk"
        phase_label = "Lean Bulk"
        advice = f"+{weekly_rate:.2f} kg/Woche — idealer Bereich für sauberen Muskelaufbau bei wenig Fettansatz."
    elif weekly_rate > -0.12:
        phase = "maintenance"
        phase_label = "Erhalt / Recomp"
        advice = "Gewicht stabil — optimal für Kraftsteigerung und Body Recomposition."
    elif weekly_rate >= -0.60:
        phase = "cut"
        phase_label = "Moderater Cut"
        advice = f"{weekly_rate:.2f} kg/Woche — gesundes Defizit mit gutem Muskelschutz."
    else:
        phase = "fast_cut"
        phase_label = "Schneller Cut"
        advice = f"{weekly_rate:.2f} kg/Woche — sehr hohes Defizit, Protein & LBM im Blick behalten."

    return {
        "latest_weight_kg": latest_weight,
        "latest_body_fat_pct": latest_bf,
        "latest_lbm_kg": latest_lbm,
        "lbm_delta_kg": lbm_delta,
        "weekly_rate_kg": weekly_rate,
        "phase": phase,
        "phase_label": phase_label,
        "advice": advice,
        "latest_date": latest_date,
        "series": series,
    }


def compute_personal_correlations(
    health_rows: list[dict[str, Any]],
    workouts: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Discover data-backed personal insights connecting Fitbit sleep/HRV and OpenGym workouts."""
    health_by_date = {r["date"]: r for r in health_rows}
    workout_by_date: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for w in workouts:
        workout_by_date[str(w["date"])[:10]].append(w)

    insights: list[dict[str, Any]] = []

    # 1. Sleep duration -> Workout volume on training days
    sleep_hrs_list: list[float] = []
    vol_list: list[float] = []
    good_sleep_vols: list[float] = []
    low_sleep_vols: list[float] = []

    for d_str, w_list in workout_by_date.items():
        h = health_by_date.get(d_str)
        if not h or h.get("sleep_minutes") is None:
            continue
        hrs = float(h["sleep_minutes"]) / 60.0
        vol = sum(float(w.get("total_volume_kg") or 0.0) for w in w_list)
        if vol <= 0:
            continue
        sleep_hrs_list.append(hrs)
        vol_list.append(vol)
        if hrs >= 7.25:
            good_sleep_vols.append(vol)
        else:
            low_sleep_vols.append(vol)

    r_sleep_vol = _pearson(sleep_hrs_list, vol_list)
    if good_sleep_vols and low_sleep_vols:
        avg_good = statistics.fmean(good_sleep_vols)
        avg_low = statistics.fmean(low_sleep_vols)
        diff_pct = round(((avg_good - avg_low) / max(avg_low, 1.0)) * 100.0, 1)
        insights.append(
            {
                "id": "sleep_vs_volume",
                "title": "Schlaf → Trainingsvolumen",
                "correlation_r": r_sleep_vol,
                "strength": "positiv" if diff_pct > 2 else "neutral",
                "description": (
                    f"Bei ≥ 7,25 h Schlaf bewegst du im Schnitt {diff_pct:+.1f} % Trainingsvolumen "
                    f"({round(avg_good):.0f} kg vs. {round(avg_low):.0f} kg) über {len(vol_list)} gemeinsame Einheiten."
                ),
            }
        )

    # 2. High training load -> Next-day HRV response
    hrv_after_train: list[float] = []
    hrv_after_rest: list[float] = []
    for d_str, h in health_by_date.items():
        if h.get("hrv_rmssd") is None:
            continue
        try:
            prev_d = (date.fromisoformat(d_str) - timedelta(days=1)).isoformat()
        except ValueError:
            continue
        if prev_d in workout_by_date:
            hrv_after_train.append(float(h["hrv_rmssd"]))
        else:
            hrv_after_rest.append(float(h["hrv_rmssd"]))

    if len(hrv_after_train) >= 3 and len(hrv_after_rest) >= 3:
        m_tr = statistics.fmean(hrv_after_train)
        m_re = statistics.fmean(hrv_after_rest)
        delta_hrv = round(m_tr - m_re, 1)
        insights.append(
            {
                "id": "training_vs_nextday_hrv",
                "title": "Training → HRV am Folgetag",
                "correlation_r": None,
                "strength": "info",
                "description": (
                    f"Nach Trainingstagen liegt deine HRV am Folgetag im Schnitt bei {m_tr:.1f} ms "
                    f"({delta_hrv:+.1f} ms im Vergleich zu Ruhetagen mit {m_re:.1f} ms)."
                ),
            }
        )

    # 3. HRV vs RHR inverse coherence
    hrvs: list[float] = []
    rhrs: list[float] = []
    for h in health_rows:
        if h.get("hrv_rmssd") is not None and h.get("resting_hr") is not None:
            hrvs.append(float(h["hrv_rmssd"]))
            rhrs.append(float(h["resting_hr"]))
    r_hrv_rhr = _pearson(hrvs, rhrs)
    if r_hrv_rhr is not None:
        insights.append(
            {
                "id": "hrv_rhr_coherence",
                "title": "Autonome Erholungs-Kohärenz",
                "correlation_r": r_hrv_rhr,
                "strength": "stark" if r_hrv_rhr <= -0.35 else "moderat",
                "description": (
                    f"Korrelation zwischen HRV und Ruhepuls: r = {r_hrv_rhr:.2f}. "
                    + ("Saubere inverse Kopplung – dein Tracker misst Erholungsphasen sehr konsistent."
                       if r_hrv_rhr < -0.2 else "Moderate Kopplung über den gewählten Zeitraum.")
                ),
            }
        )

    if not insights:
        insights.append(
            {
                "id": "need_more_overlap",
                "title": "Mehr gemeinsame Daten nötig",
                "correlation_r": None,
                "strength": "info",
                "description": "Sobald mindestens 4 Trainingstage mit Schlaf- und HRV-Daten überlappen, berechnet PulseGym deine persönlichen Korrelationen.",
            }
        )

    return insights


def compute_sleep_debt(
    health_rows: list[dict[str, Any]],
    workouts: list[dict[str, Any]],
    sleep_target_hours: float = 7.5,
) -> dict[str, Any]:
    """Compute exponentially decayed 14-day sleep debt, training sleep bonus, and personal sleep need from HRV."""
    sleep_days = [
        r for r in sorted(health_rows, key=lambda x: x["date"])
        if r.get("sleep_minutes") is not None and float(r["sleep_minutes"]) > 0
    ]
    if not sleep_days:
        return {
            "debt_hours": None,
            "zone": "no_data",
            "label": "Keine Schlafdaten",
            "target_hours": sleep_target_hours,
            "avg_sleep_14d_hours": None,
            "estimated_personal_need_hours": None,
            "training_bonus_nights": 0,
            "weekend_advice": "Sobald Schlafdaten vorliegen, berechnet PulseGym dein 14-Tage-Schlafdefizit.",
            "hrv_calibration_hint": None,
            "series_14d": [],
        }

    # Map workout load by date so intense sessions add +0.4h (+24 min) recovery need
    load_by_date: dict[str, float] = defaultdict(float)
    for w in workouts:
        d_str = str(w.get("date") or "")[:10]
        if d_str:
            load_by_date[d_str] += float(w.get("session_load") or 0.0)

    recent_14 = sleep_days[-14:]
    debt = 0.0
    training_bonus_nights = 0
    series_14d: list[dict[str, Any]] = []
    sleep_hrs_14: list[float] = []

    for row in recent_14:
        d_str = str(row["date"])[:10]
        actual_h = float(row["sleep_minutes"]) / 60.0
        sleep_hrs_14.append(actual_h)
        bonus_h = 0.4 if load_by_date.get(d_str, 0.0) >= 450.0 else 0.0
        if bonus_h > 0:
            training_bonus_nights += 1
        eff_target = sleep_target_hours + bonus_h
        delta = eff_target - actual_h
        # Cap catch-up sleep reduction at 1.5 h/night to discourage >2h social jetlag
        if delta < -1.5:
            delta = -1.5
        debt = _clamp(debt * 0.85 + delta, 0.0, 14.0)
        series_14d.append(
            {
                "date": d_str,
                "shortDate": d_str[5:],
                "sleep_hours": round(actual_h, 2),
                "target_hours": round(eff_target, 2),
                "debt_hours": round(debt, 2),
            }
        )

    debt_rounded = round(debt, 1)
    avg_14 = round(statistics.fmean(sleep_hrs_14), 2)

    # Data-driven personal sleep need: median sleep on nights with >= median HRV (and <= median RHR)
    hrv_pairs = [
        r for r in sleep_days
        if r.get("hrv_rmssd") is not None and float(r["hrv_rmssd"]) > 0
    ]
    estimated_need: float | None = None
    if len(hrv_pairs) >= 7:
        med_hrv = statistics.median(float(r["hrv_rmssd"]) for r in hrv_pairs)
        rhr_vals = [float(r["resting_hr"]) for r in hrv_pairs if r.get("resting_hr") is not None]
        med_rhr = statistics.median(rhr_vals) if rhr_vals else None
        good_nights = [
            float(r["sleep_minutes"]) / 60.0
            for r in hrv_pairs
            if float(r["hrv_rmssd"]) >= med_hrv
            and (med_rhr is None or r.get("resting_hr") is None or float(r["resting_hr"]) <= med_rhr + 1.0)
        ]
        if len(good_nights) >= 3:
            estimated_need = round(_clamp(statistics.median(good_nights), 6.0, 9.5), 1)

    # Calibration hint when user's HRV is thriving despite calculated debt
    hrv_calibration_hint: str | None = None
    if debt_rounded >= 2.5 and estimated_need is not None and estimated_need <= sleep_target_hours - 0.3:
        all_hrvs = [float(r["hrv_rmssd"]) for r in hrv_pairs[-28:]]
        recent_7_hrvs = [float(r["hrv_rmssd"]) for r in hrv_pairs[-7:]]
        if all_hrvs and recent_7_hrvs and statistics.fmean(recent_7_hrvs) >= statistics.fmean(all_hrvs):
            hrv_calibration_hint = (
                f"Hinweis: Deine HRV ist in den letzten 7 Tagen trotz Defizit stabil/stark – "
                f"dein echter persönlicher Bedarf liegt laut Tracker-Daten eher bei ca. {estimated_need:.1f} h statt {sleep_target_hours:.1f} h."
            )

    if debt_rounded < 2.0:
        zone = "optimal"
        label = "Ausgeglichen"
        weekend_advice = "Dein Schlafkonto ist im grünen Bereich – behalte deinen gewohnten Rhythmus am Wochenende bei."
    elif debt_rounded < 5.0:
        zone = "moderate"
        label = "Leichtes Defizit"
        weekend_advice = (
            f"Schlafkonto bei -{debt_rounded:.1f} h: Am Wochenende je +45 bis +60 Min länger schlafen "
            "(max. 1,5 h später aufstehen, um Social Jetlag zu vermeiden)."
        )
    else:
        zone = "high"
        label = "Hohes Defizit"
        weekend_advice = (
            f"Deutliche Schlafschuld (-{debt_rounded:.1f} h): Besser 45–60 Min früher schlafen gehen als extrem spät aufstehen, "
            "und schwere PR-Versuche bis zur Erholung verschieben."
        )

    return {
        "debt_hours": debt_rounded,
        "zone": zone,
        "label": label,
        "target_hours": sleep_target_hours,
        "avg_sleep_14d_hours": avg_14,
        "estimated_personal_need_hours": estimated_need,
        "training_bonus_nights": training_bonus_nights,
        "weekend_advice": weekend_advice,
        "hrv_calibration_hint": hrv_calibration_hint,
        "series_14d": series_14d,
    }


def is_checkin_fresh(
    checkin: dict[str, Any] | None,
    max_hours: float = 48.0,
    now: datetime | None = None,
) -> bool:
    """Return True if the check-in was created within the last max_hours (default 48h)."""
    if not checkin:
        return False
    ref_now = now or datetime.now(timezone.utc)
    raw_ts = checkin.get("created_at") or checkin.get("date")
    if not raw_ts:
        return False
    text = str(raw_ts).strip()
    try:
        if len(text) == 10:
            dt = datetime.fromisoformat(f"{text}T12:00:00+00:00")
        else:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
        age_hours = (ref_now - dt).total_seconds() / 3600.0
        return age_hours <= max_hours
    except Exception:
        return False


def compute_illness_warning(health_rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Detect multi-signal autonomic anomalies (RHR jump, HRV drop, respiratory rate spike, low SpO2)."""
    ordered = sorted(health_rows, key=lambda r: r["date"])
    if len(ordered) < 9:
        return {
            "active": False,
            "level": "no_data",
            "title": "Frühcheck sammelt Baseline",
            "advice": "Für die Infekt- & Überlastungs-Früherkennung werden mindestens 9 Tage Vitaldaten benötigt.",
            "signals": [],
            "checked_date": ordered[-1]["date"] if ordered else None,
            "baseline_days": max(0, len(ordered) - 2),
        }

    baseline_rows = ordered[-30:-2]
    recent_rows = ordered[-2:]

    rhr_base_vals = [float(r["resting_hr"]) for r in baseline_rows if r.get("resting_hr") is not None]
    hrv_base_vals = [float(r["hrv_rmssd"]) for r in baseline_rows if r.get("hrv_rmssd") is not None]
    resp_base_vals = [float(r["respiratory_rate"]) for r in baseline_rows if r.get("respiratory_rate") is not None]
    spo2_base_vals = [float(r["spo2_pct"]) for r in baseline_rows if r.get("spo2_pct") is not None]

    base_rhr = statistics.fmean(rhr_base_vals) if len(rhr_base_vals) >= 5 else None
    base_hrv = statistics.fmean(hrv_base_vals) if len(hrv_base_vals) >= 5 else None
    base_resp = statistics.fmean(resp_base_vals) if len(resp_base_vals) >= 5 else None
    base_spo2 = statistics.fmean(spo2_base_vals) if len(spo2_base_vals) >= 5 else None

    def _eval_day(row: dict[str, Any]) -> list[str]:
        sigs: list[str] = []
        rhr = row.get("resting_hr")
        if base_rhr is not None and rhr is not None and float(rhr) >= base_rhr + 3.0:
            sigs.append(f"Ruhepuls +{float(rhr) - base_rhr:.1f} bpm ({float(rhr):.0f} vs. Ø {base_rhr:.0f})")

        hrv = row.get("hrv_rmssd")
        if base_hrv is not None and hrv is not None and float(hrv) <= base_hrv * 0.85:
            drop_pct = ((base_hrv - float(hrv)) / max(base_hrv, 1.0)) * 100.0
            sigs.append(f"HRV −{drop_pct:.0f} % ({float(hrv):.0f} ms vs. Ø {base_hrv:.0f} ms)")

        resp = row.get("respiratory_rate")
        if base_resp is not None and resp is not None and float(resp) >= base_resp + 1.2:
            sigs.append(f"Atemfrequenz +{float(resp) - base_resp:.1f}/min ({float(resp):.1f} vs. Ø {base_resp:.1f})")

        spo2 = row.get("spo2_pct")
        if spo2 is not None and (float(spo2) <= 94.5 or (base_spo2 is not None and float(spo2) <= base_spo2 - 1.5)):
            sigs.append(f"SpO₂ niedrig ({float(spo2):.1f} %)")
        return sigs

    prev_sigs = _eval_day(recent_rows[0])
    latest_row = recent_rows[-1]
    latest_sigs = _eval_day(latest_row)

    # Strong multi-signal or 2-day sustained anomaly
    strong_single = False
    if base_rhr is not None and latest_row.get("resting_hr") is not None:
        if float(latest_row["resting_hr"]) >= base_rhr + 3.5 and len(prev_sigs) >= 1:
            strong_single = True
    if base_hrv is not None and latest_row.get("hrv_rmssd") is not None:
        if float(latest_row["hrv_rmssd"]) <= base_hrv * 0.82 and len(prev_sigs) >= 1:
            strong_single = True

    if len(latest_sigs) >= 3 or (len(latest_sigs) >= 2 and len(prev_sigs) >= 2):
        return {
            "active": True,
            "level": "alert",
            "title": "Deutliche Vitalwert-Abweichung erkannt",
            "advice": "Mehrere Erholungsmarker schlagen gleichzeitig an – heute besser pausieren, viel trinken/schlafen und auf Infekt-Anzeichen achten (kein medizinischer Test).",
            "signals": latest_sigs,
            "checked_date": latest_row["date"],
            "baseline_days": len(baseline_rows),
        }
    if len(latest_sigs) >= 2 or strong_single:
        return {
            "active": True,
            "level": "watch",
            "title": "Frühwarnsignal: Erhöhte Körperbelastung",
            "advice": "Deine Vitalwerte weichen spürbar von deiner Baseline ab – Intensität heute drosseln (RPE 6–7) oder einen Ruhetag einlegen.",
            "signals": latest_sigs,
            "checked_date": latest_row["date"],
            "baseline_days": len(baseline_rows),
        }
    return {
        "active": False,
        "level": "clear",
        "title": "Vitalwerte unauffällig",
        "advice": "Ruhepuls, HRV und Atemfrequenz liegen im normalen Bereich deiner 28-Tage-Baseline.",
        "signals": [],
        "checked_date": latest_row["date"],
        "baseline_days": len(baseline_rows),
    }


def _load_enriched_health_rows(conn: Any) -> list[dict[str, Any]]:
    """Load health_daily rows and backfill missing weight/body_fat from body_metrics."""
    health_rows = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM health_daily ORDER BY date ASC"
        ).fetchall()
    ]
    body_by_date = {
        r["date"]: dict(r)
        for r in conn.execute(
            "SELECT date, weight_kg, body_fat_pct FROM body_metrics ORDER BY date ASC"
        ).fetchall()
    }
    seen_dates: set[str] = set()
    for h_row in health_rows:
        seen_dates.add(h_row["date"])
        bm = body_by_date.get(h_row["date"])
        if bm:
            if h_row.get("weight_kg") is None and bm.get("weight_kg") is not None:
                h_row["weight_kg"] = bm["weight_kg"]
            if h_row.get("body_fat_pct") is None and bm.get("body_fat_pct") is not None:
                h_row["body_fat_pct"] = bm["body_fat_pct"]

    for d_str, bm in body_by_date.items():
        if d_str not in seen_dates and (bm.get("weight_kg") is not None or bm.get("body_fat_pct") is not None):
            health_rows.append(
                {
                    "date": d_str,
                    "weight_kg": bm.get("weight_kg"),
                    "body_fat_pct": bm.get("body_fat_pct"),
                }
            )

    health_rows.sort(key=lambda r: str(r.get("date") or "")[:10])
    return health_rows


def build_analytics_snapshot(db_path: str, days: int = 60) -> dict[str, Any]:
    """Load DB records and assemble the full scientific dashboard state."""
    with get_conn(db_path) as conn:
        profile_row = conn.execute("SELECT * FROM user_profile WHERE id = 1").fetchone()
        profile = dict(profile_row) if profile_row else {"sleep_target_hours": 7.5}

        workouts = [
            dict(r)
            for r in conn.execute(
                "SELECT id, source, started_at, date, duration_min, title, notes, total_volume_kg, total_sets, session_load, rpe_avg FROM workouts ORDER BY date DESC, started_at DESC"
            ).fetchall()
        ]
        sets_rows = [
            dict(r)
            for r in conn.execute(
                "SELECT workout_id, exercise_id, exercise_name, muscle_group, set_index, reps, weight_kg, rpe, is_warmup, estimated_1rm FROM workout_sets"
            ).fetchall()
        ]
        health_rows = _load_enriched_health_rows(conn)
        checkin_rows = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM voice_checkins ORDER BY created_at DESC LIMIT 20"
            ).fetchall()
        ]

    latest_checkin = None
    active_checkin = None
    if checkin_rows:
        c = dict(checkin_rows[0])
        c["sore_muscles"] = json_loads_safe(c.get("sore_muscles_json"), [])
        c["pain_flags"] = json_loads_safe(c.get("pain_flags_json"), [])
        c["tags"] = json_loads_safe(c.get("tags_json"), [])
        fresh = is_checkin_fresh(c, max_hours=48.0)
        c["is_active_48h"] = fresh
        latest_checkin = c
        if fresh:
            active_checkin = c

    sleep_target = float(profile.get("sleep_target_hours") or 7.5)
    readiness = compute_readiness(
        health_rows=health_rows,
        latest_checkin=active_checkin,
        sleep_target_hours=sleep_target,
    )
    sleep_debt = compute_sleep_debt(
        health_rows=health_rows,
        workouts=workouts,
        sleep_target_hours=sleep_target,
    )
    illness_warning = compute_illness_warning(health_rows)
    acwr = compute_acwr_and_monotony(workouts)
    volume_report, recovery_report = compute_muscle_volume_and_recovery(
        workouts=workouts,
        sets_rows=sets_rows,
        readiness_score=readiness.get("score"),
        sore_muscles=active_checkin.get("sore_muscles") if active_checkin else [],
    )
    body_composition = compute_body_composition_summary(health_rows)
    e1rm_trends = compute_exercise_e1rm_trends(
        workouts,
        sets_rows,
        latest_weight_kg=body_composition.get("latest_weight_kg"),
    )
    rir_summary = compute_rir_summary(workouts, sets_rows)
    correlations = compute_personal_correlations(health_rows[-days:], workouts)

    return {
        "readiness": readiness,
        "sleep_debt": sleep_debt,
        "illness_warning": illness_warning,
        "acwr": acwr,
        "rir_summary": rir_summary,
        "body_composition": body_composition,
        "muscle_volume": volume_report,
        "muscle_recovery": recovery_report,
        "e1rm_trends": e1rm_trends,
        "correlations": correlations,
        "latest_health": health_rows[-1] if health_rows else None,
        "health_series": health_rows[-days:],
        "recent_workouts": workouts[:15],
        "latest_checkin": latest_checkin,
        "profile": profile,
    }


_WEEKDAYS_DE = ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")
_FACTOR_WEIGHTS = {"hrv": 0.35, "rhr": 0.25, "sleep": 0.25, "subjective": 0.15}
_SLEEP_DEBT_LABELS = {
    "optimal": "Ausgeglichen",
    "moderate": "Leichtes Defizit",
    "high": "Hohes Defizit",
}
_ACWR_ZONE_LABELS = {
    "undertraining": "Unterbelastung",
    "sweet_spot": "Sweet Spot",
    "caution": "Erhöhte Last",
    "danger": "Überlastungsrisiko",
}
_SLEEP_DEBT_RANK = {"optimal": 0, "moderate": 1, "high": 2}


def _fmt_de(val: float, decimals: int = 1) -> str:
    return f"{val:.{decimals}f}".replace(".", ",")


def _compute_day_drivers(
    prev: dict[str, Any],
    cur: dict[str, Any],
    workout_load_by_date: dict[str, float],
) -> list[str]:
    """Explain the main reasons why readiness shifted between two consecutive history entries."""
    if prev.get("readiness") is None or cur.get("readiness") is None:
        return []

    prev_factors = prev.get("factors") or {}
    cur_factors = cur.get("factors") or {}
    impacts: list[tuple[float, str]] = []

    for key, weight in _FACTOR_WEIGHTS.items():
        pf = prev_factors.get(key)
        cf = cur_factors.get(key)
        if pf and cf and pf.get("value") is not None and cf.get("value") is not None:
            impact = (float(cf.get("score") or 0) - float(pf.get("score") or 0)) * weight
            pv = float(pf["value"])
            cv = float(cf["value"])
            if key == "hrv":
                txt = f"HRV {round(pv):.0f} → {round(cv):.0f} ms"
            elif key == "rhr":
                txt = f"Ruhepuls {round(pv):.0f} → {round(cv):.0f} bpm"
            elif key == "sleep":
                txt = f"Schlaf {_fmt_de(pv, 1)} → {_fmt_de(cv, 1)} h"
            else:
                txt = f"Check-in {round(pv):.0f} → {round(cv):.0f} pts"
            impacts.append((impact, txt))
        elif key == "subjective":
            if cf and not pf:
                val = round(float(cf.get("value") or cf.get("score") or 0))
                impacts.append((5.0, f"Check-in neu ({val} pts)"))
            elif pf and not cf:
                impacts.append((-5.0, "Check-in abgelaufen (>48 h)"))

    impacts.sort(key=lambda item: abs(item[0]), reverse=True)
    drivers = [txt for imp, txt in impacts if abs(imp) >= 1.0][:2]

    try:
        prev_cal_day = (date.fromisoformat(cur["date"]) - timedelta(days=1)).isoformat()
    except ValueError:
        prev_cal_day = ""
    prev_load = workout_load_by_date.get(prev_cal_day, 0.0)
    if prev_load >= 450.0:
        drivers.append(f"nach hartem Training gestern (Load {round(prev_load)})")

    return drivers


def _collect_history_events(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Scan consecutive day entries for notable Readiness, Sleep-Debt, and ACWR shifts."""
    events: list[dict[str, Any]] = []
    for idx in range(1, len(entries)):
        prev = entries[idx - 1]
        cur = entries[idx]

        # 1. Readiness jump or zone change
        if prev.get("readiness") is not None and cur.get("readiness") is not None:
            delta = cur["readiness"] - prev["readiness"]
            zone_changed = (
                prev.get("zone") not in (None, "no_data")
                and cur.get("zone") not in (None, "no_data")
                and prev.get("zone") != cur.get("zone")
            )
            if abs(delta) >= 7 or zone_changed:
                sign = f"+{delta}" if delta > 0 else (f"−{abs(delta)}" if delta < 0 else "±0")
                title = f"Readiness {sign} ({prev['readiness']} → {cur['readiness']})"
                if zone_changed:
                    title += f" · {prev['label']} → {cur['label']}"
                detail = ", ".join(cur.get("drivers") or []) or "Mehrere kleine Veränderungen"
                events.append(
                    {
                        "type": "readiness",
                        "date": cur["date"],
                        "short_date": cur["short_date"],
                        "weekday": cur["weekday"],
                        "title": title,
                        "detail": detail,
                        "direction": "up" if delta >= 0 else "down",
                    }
                )

        # 2. Sleep debt zone transition
        pz = prev.get("sleep_debt_zone")
        cz = cur.get("sleep_debt_zone")
        if pz in _SLEEP_DEBT_LABELS and cz in _SLEEP_DEBT_LABELS and pz != cz:
            debt_val = cur.get("sleep_debt_hours")
            debt_str = "0,0 h" if not debt_val or debt_val < 0.1 else f"−{_fmt_de(debt_val, 1)} h"
            direction = "up" if _SLEEP_DEBT_RANK[cz] < _SLEEP_DEBT_RANK[pz] else "down"
            events.append(
                {
                    "type": "sleep_debt",
                    "date": cur["date"],
                    "short_date": cur["short_date"],
                    "weekday": cur["weekday"],
                    "title": f"Schlafdefizit: {_SLEEP_DEBT_LABELS[pz]} → {_SLEEP_DEBT_LABELS[cz]}",
                    "detail": f"Konto jetzt {debt_str}",
                    "direction": direction,
                }
            )

        # 3. ACWR zone transition
        apz = prev.get("acwr_zone")
        acz = cur.get("acwr_zone")
        if apz in _ACWR_ZONE_LABELS and acz in _ACWR_ZONE_LABELS and apz != acz:
            acwr_val = cur.get("acwr") or 0.0
            if acz == "sweet_spot":
                direction = "up"
            elif acz in ("caution", "danger"):
                direction = "down"
            else:
                direction = "neutral"
            events.append(
                {
                    "type": "acwr",
                    "date": cur["date"],
                    "short_date": cur["short_date"],
                    "weekday": cur["weekday"],
                    "title": f"ACWR: {_ACWR_ZONE_LABELS[apz]} → {_ACWR_ZONE_LABELS[acz]}",
                    "detail": f"ACWR jetzt {_fmt_de(acwr_val, 2)}",
                    "direction": direction,
                }
            )

    events.reverse()
    return events[:10]


def build_daily_history(db_path: str, days: int = 30) -> dict[str, Any]:
    """Reconstruct daily Readiness, Sleep Debt, ACWR, and change events over the last N health days."""
    with get_conn(db_path) as conn:
        profile_row = conn.execute("SELECT sleep_target_hours FROM user_profile WHERE id = 1").fetchone()
        sleep_target = float(profile_row["sleep_target_hours"]) if profile_row and profile_row["sleep_target_hours"] else 7.5

        workouts = [
            dict(r)
            for r in conn.execute(
                "SELECT id, date, title, total_sets, session_load FROM workouts ORDER BY date ASC, started_at ASC"
            ).fetchall()
        ]
        health_rows = _load_enriched_health_rows(conn)
        checkin_rows = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM voice_checkins ORDER BY created_at ASC"
            ).fetchall()
        ]

    if not health_rows:
        return {"days": [], "events": [], "summary": None}

    parsed_checkins: list[tuple[datetime, dict[str, Any]]] = []
    for row in checkin_rows:
        c = dict(row)
        c["sore_muscles"] = json_loads_safe(c.get("sore_muscles_json"), [])
        c["pain_flags"] = json_loads_safe(c.get("pain_flags_json"), [])
        c["tags"] = json_loads_safe(c.get("tags_json"), [])
        raw_ts = c.get("created_at") or c.get("date")
        try:
            ts_str = str(raw_ts).strip()
            dt = datetime.fromisoformat(f"{ts_str}T12:00:00+00:00") if len(ts_str) == 10 else datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            parsed_checkins.append((dt, c))
        except Exception:
            continue

    workouts_by_date: dict[str, list[dict[str, Any]]] = defaultdict(list)
    workout_load_by_date: dict[str, float] = defaultdict(float)
    for w in workouts:
        d_str = str(w.get("date") or "")[:10]
        if d_str:
            workouts_by_date[d_str].append(w)
            workout_load_by_date[d_str] += float(w.get("session_load") or 0.0)

    target_rows = health_rows[-days:]
    start_idx = len(health_rows) - len(target_rows)
    entries: list[dict[str, Any]] = []

    for offset, row in enumerate(target_rows):
        d_str = str(row["date"])[:10]
        try:
            d_obj = date.fromisoformat(d_str)
        except ValueError:
            continue

        rows_upto = health_rows[: start_idx + offset + 1]
        end_of_day = datetime.fromisoformat(f"{d_str}T23:59:59+00:00")

        active_checkin = None
        for c_dt, c_obj in reversed(parsed_checkins):
            if c_dt <= end_of_day:
                if is_checkin_fresh(c_obj, max_hours=48.0, now=end_of_day):
                    active_checkin = c_obj
                break

        rd = compute_readiness(rows_upto, active_checkin, sleep_target)
        acwr = compute_acwr_and_monotony(workouts, ref_date=d_obj)
        sd = compute_sleep_debt(rows_upto, workouts, sleep_target)

        day_ws = workouts_by_date.get(d_str, [])
        if day_ws:
            first_title = str(day_ws[0].get("title") or "Workout")
            if len(day_ws) > 1:
                first_title += f" +{len(day_ws) - 1}"
            workout_summary = {
                "title": first_title,
                "load": round(sum(float(x.get("session_load") or 0.0) for x in day_ws)),
                "sets": int(sum(int(x.get("total_sets") or 0) for x in day_ws)),
            }
        else:
            workout_summary = None

        sleep_min = row.get("sleep_minutes")
        sleep_h = round(float(sleep_min) / 60.0, 2) if sleep_min is not None else None

        entry: dict[str, Any] = {
            "date": d_str,
            "short_date": d_obj.strftime("%d.%m."),
            "weekday": _WEEKDAYS_DE[d_obj.weekday()],
            "readiness": rd.get("score"),
            "zone": rd.get("zone"),
            "label": rd.get("label"),
            "factors": rd.get("factors") or {},
            "hrv": row.get("hrv_rmssd"),
            "rhr": row.get("resting_hr"),
            "sleep_hours": sleep_h,
            "steps": row.get("steps"),
            "sleep_debt_hours": sd.get("debt_hours"),
            "sleep_debt_zone": sd.get("zone"),
            "acwr": acwr.get("acwr"),
            "acwr_zone": acwr.get("zone"),
            "workout": workout_summary,
            "checkin_active": bool(active_checkin),
            "delta": None,
            "drivers": [],
        }

        if entries:
            prev = entries[-1]
            if prev.get("readiness") is not None and entry.get("readiness") is not None:
                entry["delta"] = entry["readiness"] - prev["readiness"]
                entry["drivers"] = _compute_day_drivers(prev, entry, workout_load_by_date)

        entries.append(entry)

    events = _collect_history_events(entries)

    # Summary over last 7 vs previous 7 entries + best/worst over full range
    last_7_scores = [e["readiness"] for e in entries[-7:] if e.get("readiness") is not None]
    prev_7_scores = [e["readiness"] for e in entries[-14:-7] if e.get("readiness") is not None]
    avg_7d = round(statistics.fmean(last_7_scores)) if last_7_scores else None
    avg_prev_7d = round(statistics.fmean(prev_7_scores)) if prev_7_scores else None
    trend_delta = (avg_7d - avg_prev_7d) if (avg_7d is not None and avg_prev_7d is not None) else None
    if trend_delta is not None and trend_delta >= 3:
        trend_label = "steigend"
    elif trend_delta is not None and trend_delta <= -3:
        trend_label = "fallend"
    else:
        trend_label = "stabil"

    scored_entries = [e for e in entries if e.get("readiness") is not None]
    best_day = None
    worst_day = None
    if scored_entries:
        b = max(scored_entries, key=lambda e: (e["readiness"], e["date"]))
        w = min(scored_entries, key=lambda e: (e["readiness"], e["date"]))
        best_day = {"date": b["date"], "short_date": b["short_date"], "weekday": b["weekday"], "readiness": b["readiness"]}
        worst_day = {"date": w["date"], "short_date": w["short_date"], "weekday": w["weekday"], "readiness": w["readiness"]}

    summary = {
        "avg_7d": avg_7d,
        "avg_prev_7d": avg_prev_7d,
        "trend_delta": trend_delta,
        "trend_label": trend_label,
        "best_day": best_day,
        "worst_day": worst_day,
    }

    return {"days": entries, "events": events, "summary": summary}
