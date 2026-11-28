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


def compute_muscle_volume_and_recovery(
    workouts: list[dict[str, Any]],
    sets_rows: list[dict[str, Any]],
    readiness_score: int | None,
    sore_muscles: list[str] | None = None,
    ref_date: date | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Compute weekly working sets vs MEV/MAV/MRV and recovery % per muscle group."""
    today = ref_date or datetime.now(timezone.utc).date()
    workout_dates = {w["id"]: str(w["date"])[:10] for w in workouts}

    weekly_sets: dict[str, int] = defaultdict(int)
    last_trained: dict[str, tuple[date, int]] = {}

    # Aggregate sets per workout & muscle
    per_workout_muscle: dict[tuple[str, str], int] = defaultdict(int)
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
        per_workout_muscle[(d_str, mg)] += 1

    for (d_str, mg), cnt in per_workout_muscle.items():
        d = date.fromisoformat(d_str)
        if mg not in last_trained or d > last_trained[mg][0]:
            last_trained[mg] = (d, cnt)

    # Recovery speed modulated by Readiness Score
    recovery_mult = 1.0
    if readiness_score is not None:
        recovery_mult = 0.8 + (readiness_score / 100.0) * 0.4  # 0.8x to 1.2x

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
            last_d, last_sets = last_trained[mg]
            days_ago = max(0, (today - last_d).days)
            hours_ago = days_ago * 24.0 + 12.0
            # Typical muscle recovery window scales with session sets (48h-84h)
            needed_hours = 36.0 + min(last_sets, 12) * 3.5
            pct = _clamp((hours_ago * recovery_mult / needed_hours) * 100.0, 15.0, 100.0)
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

        trends.append(
            {
                "exercise_name": ex_name,
                "latest_e1rm": latest_val,
                "best_e1rm": best_val,
                "delta_pct": delta_pct,
                "is_pr": latest_val >= best_val and len(points) >= 3,
                "status": status,
                "sessions": len(points),
                "history": points[-12:],
            }
        )

    trends.sort(key=lambda x: x["sessions"], reverse=True)
    return trends[:12]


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
        health_rows = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM health_daily ORDER BY date ASC"
            ).fetchall()
        ]
        checkin_rows = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM voice_checkins ORDER BY created_at DESC LIMIT 20"
            ).fetchall()
        ]

    latest_checkin = None
    if checkin_rows:
        c = dict(checkin_rows[0])
        c["sore_muscles"] = json_loads_safe(c.get("sore_muscles_json"), [])
        c["pain_flags"] = json_loads_safe(c.get("pain_flags_json"), [])
        c["tags"] = json_loads_safe(c.get("tags_json"), [])
        latest_checkin = c

    sleep_target = float(profile.get("sleep_target_hours") or 7.5)
    readiness = compute_readiness(
        health_rows=health_rows,
        latest_checkin=latest_checkin,
        sleep_target_hours=sleep_target,
    )
    sleep_debt = compute_sleep_debt(
        health_rows=health_rows,
        workouts=workouts,
        sleep_target_hours=sleep_target,
    )
    acwr = compute_acwr_and_monotony(workouts)
    volume_report, recovery_report = compute_muscle_volume_and_recovery(
        workouts=workouts,
        sets_rows=sets_rows,
        readiness_score=readiness.get("score"),
        sore_muscles=latest_checkin.get("sore_muscles") if latest_checkin else [],
    )
    e1rm_trends = compute_exercise_e1rm_trends(workouts, sets_rows)
    correlations = compute_personal_correlations(health_rows[-days:], workouts)

    return {
        "readiness": readiness,
        "sleep_debt": sleep_debt,
        "acwr": acwr,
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
