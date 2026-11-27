"""Seed realistic 45-day correlated OpenGym + Fitbit + Voice Check-in demo data."""

from __future__ import annotations

import json
import math
import random
from datetime import datetime, timedelta, timezone

from app.database import get_conn
from app.services.opengym_sync import calculate_epley_1rm


def seed_demo_data(db_path: str, days: int = 45) -> dict[str, int]:
    """Populate SQLite with realistic workouts, Fitbit metrics, and voice check-ins."""
    rng = random.Random(42)
    today = datetime.now(timezone.utc).date()

    templates = [
        {
            "title": "Push A – Brust & Schultern",
            "duration": 62.0,
            "rpe": 8.0,
            "exercises": [
                ("Bankdrücken (Langhantel)", "chest", 77.5, 8, 4),
                ("Schrägbank Kurzhantel", "chest", 28.0, 10, 3),
                ("Schulterdrücken Kurzhantel", "shoulders", 22.0, 10, 3),
                ("Seitheben Kabel", "shoulders", 10.0, 14, 4),
                ("Trizeps Pushdown Seil", "triceps", 27.5, 12, 3),
            ],
        },
        {
            "title": "Pull A – Rücken & Bizeps",
            "duration": 65.0,
            "rpe": 8.2,
            "exercises": [
                ("Klimmzüge (Zusatzgewicht)", "back", 86.0, 8, 4),
                ("Langhantelrudern", "back", 70.0, 9, 4),
                ("Face Pulls", "back", 22.5, 15, 3),
                ("Hammer Curls", "biceps", 16.0, 11, 3),
                ("SZ-Curls", "biceps", 30.0, 10, 3),
            ],
        },
        {
            "title": "Legs – Unterkörper & Core",
            "duration": 68.0,
            "rpe": 8.6,
            "exercises": [
                ("Kniebeugen (Langhantel)", "quads", 100.0, 6, 4),
                ("Rumänisches Kreuzheben", "hamstrings", 95.0, 8, 4),
                ("Beinpresse 45°", "quads", 170.0, 11, 3),
                ("Hip Thrusts", "glutes", 110.0, 10, 3),
                ("Wadenheben stehend", "calves", 60.0, 14, 3),
                ("Hanging Leg Raises", "core", 1.0, 14, 3),
            ],
        },
        {
            "title": "Upper Body Hypertrophy",
            "duration": 58.0,
            "rpe": 7.8,
            "exercises": [
                ("Schrägbankdrücken Multipresse", "chest", 65.0, 10, 4),
                ("Latzug breit", "back", 65.0, 10, 4),
                ("Kabelrudern eng", "back", 62.5, 11, 3),
                ("Seitheben Kurzhantel", "shoulders", 12.0, 14, 4),
                ("French Press", "triceps", 27.5, 11, 3),
                ("Schrägbank Curls", "biceps", 14.0, 12, 3),
            ],
        },
    ]

    workout_count = 0
    health_count = 0
    t_idx = 0

    with get_conn(db_path) as conn:
        prev_was_hard_legs = False
        for offset in range(days - 1, -1, -1):
            d = today - timedelta(days=offset)
            d_str = d.isoformat()
            progress_factor = 1.0 + ((days - offset) / days) * 0.06

            # Simulate realistic sleep & HRV coupled with prior hard leg sessions
            base_sleep = 445.0 + rng.gauss(0, 32)
            if d.weekday() in (5, 6):
                base_sleep += 35.0
            sleep_min = max(310.0, min(555.0, round(base_sleep, 1)))
            deep_min = round(sleep_min * rng.uniform(0.16, 0.22), 1)
            rem_min = round(sleep_min * rng.uniform(0.19, 0.25), 1)
            light_min = round(max(0.0, sleep_min - deep_min - rem_min), 1)

            hrv_base = 56.0 + (sleep_min - 440.0) * 0.08 - (6.0 if prev_was_hard_legs else 0.0)
            hrv = round(max(28.0, min(88.0, hrv_base + rng.gauss(0, 4.5))), 1)
            rhr = round(max(46.0, min(68.0, 54.0 - (hrv - 55.0) * 0.14 + rng.gauss(0, 1.2))), 1)
            steps = int(max(3500, min(16500, 8800 + rng.gauss(0, 2100))))
            weight_kg = round(81.2 - ((days - offset) / days) * 0.8 + math.sin(offset / 4.0) * 0.25, 2)

            conn.execute(
                """
                INSERT OR REPLACE INTO health_daily (
                    date, source, sleep_minutes, sleep_deep_min, sleep_rem_min, sleep_light_min,
                    sleep_score, hrv_rmssd, resting_hr, steps, active_minutes, calories_active,
                    spo2_pct, respiratory_rate, weight_kg
                )
                VALUES (?, 'demo_fitbit', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    d_str,
                    sleep_min,
                    deep_min,
                    rem_min,
                    light_min,
                    round(min(96.0, max(58.0, 74.0 + (sleep_min - 420.0) * 0.12)), 0),
                    hrv,
                    rhr,
                    steps,
                    round(rng.uniform(25, 75), 0),
                    round(steps * 0.045 + rng.uniform(120, 420), 0),
                    round(rng.uniform(96.2, 98.8), 1),
                    round(rng.uniform(13.8, 15.8), 1),
                    weight_kg,
                ),
            )
            health_count += 1

            # Train ~4x/week (Mon, Tue, Thu, Sat)
            prev_was_hard_legs = False
            if d.weekday() in (0, 1, 3, 5) and offset > 0:
                tpl = templates[t_idx % len(templates)]
                t_idx += 1
                if "Legs" in tpl["title"]:
                    prev_was_hard_legs = True

                w_id = f"demo_og_{d_str}"
                started_at = f"{d_str}T17:30:00+00:00"
                # Better sleep yields slightly better performance
                sleep_perf = 1.02 if sleep_min >= 450 else (0.97 if sleep_min < 390 else 1.0)

                total_vol = 0.0
                total_sets = 0
                sets_rows = []
                for ex_name, muscle, base_w, base_reps, n_sets in tpl["exercises"]:
                    for s_i in range(n_sets):
                        w = round((base_w * progress_factor * sleep_perf) / 2.5) * 2.5 if base_w > 5 else base_w
                        reps = max(4, base_reps - (1 if s_i == n_sets - 1 and rng.random() < 0.35 else 0))
                        e1rm = calculate_epley_1rm(w, reps)
                        total_vol += reps * max(w, 1.0)
                        total_sets += 1
                        sets_rows.append((w_id, ex_name.lower().replace(" ", "_"), ex_name, muscle, s_i, reps, w, tpl["rpe"], 0, e1rm))

                dur = tpl["duration"] + rng.uniform(-5, 8)
                s_load = round(dur * tpl["rpe"] + total_sets * 6.0, 1)
                conn.execute(
                    """
                    INSERT OR REPLACE INTO workouts (id, source, started_at, date, duration_min, title, notes, total_volume_kg, total_sets, session_load, rpe_avg)
                    VALUES (?, 'opengym_demo', ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (w_id, started_at, d_str, round(dur, 1), tpl["title"], "Demo-Session aus OpenGym", round(total_vol, 1), total_sets, s_load, tpl["rpe"]),
                )
                conn.execute("DELETE FROM workout_sets WHERE workout_id = ?", (w_id,))
                conn.executemany(
                    """
                    INSERT INTO workout_sets (workout_id, exercise_id, exercise_name, muscle_group, set_index, reps, weight_kg, rpe, is_warmup, estimated_1rm)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    sets_rows,
                )
                workout_count += 1

        # Add 2 realistic sample voice check-ins
        existing_checkins = conn.execute("SELECT COUNT(*) FROM voice_checkins").fetchone()[0]
        if existing_checkins == 0:
            samples = [
                (
                    (today - timedelta(days=2)).isoformat(),
                    "Training lief richtig stark heute, Bankdruecken fuehlt sich stabil an. Nur die linke Schulter war beim Seitheben minimal steif, Schlaf war aber super.",
                    4, 4, 2, 2, ["shoulders"], ["Linke Schulter leicht steif"], 4,
                    ["Kraftzuwachs", "Guter Schlaf", "Schulter beobachten"],
                    "Starke Einheit mit leichtem Hinweis auf die linke Schulter.",
                    "Weiter wie geplant trainieren, aber vor Schulterdruecken 5 Min Extra-Warmup fuer die Rotatorenmanschette einbauen.",
                ),
                (
                    today.isoformat(),
                    "Bin heute etwas muede aufgewacht nach der Bein-Einheit vorgestern, Beine haben noch leichten Muskelkater. Habe diese Woche 4 Tage Zeit fuer Sport.",
                    4, 3, 3, 2, ["quads", "hamstrings"], [], 4,
                    ["Leichter Muskelkater", "4 Tage verfuegbar"],
                    "Leichte Restmuedigkeit in den Beinen, insgesamt gute Verfassung.",
                    "Heute ideal fuer Oberkoerper (Push oder Pull) mit moderatem Volumen; Beine noch 24h schonen.",
                ),
            ]
            for d_str, tr, mood, energy, sore, stress, sm, pf, avail, tags, summ, rec in samples:
                conn.execute(
                    """
                    INSERT INTO voice_checkins (
                        created_at, date, transcript, mood, energy, soreness, stress,
                        sore_muscles_json, pain_flags_json, available_days_week, tags_json,
                        summary, daily_recommendation, model_used
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'demo_seed')
                    """,
                    (
                        f"{d_str}T08:15:00+00:00",
                        d_str,
                        tr,
                        mood,
                        energy,
                        sore,
                        stress,
                        json.dumps(sm),
                        json.dumps(pf),
                        avail,
                        json.dumps(tags),
                        summ,
                        rec,
                    ),
                )

    return {
        "workouts_synced": workout_count,
        "workouts_seeded": workout_count,
        "health_days_seeded": health_count,
    }


def clear_all_data(db_path: str) -> None:
    """Clear synced/demo records (keeps user_profile and oauth_tokens)."""
    with get_conn(db_path) as conn:
        for tbl in ("workout_sets", "workouts", "body_metrics", "health_daily", "voice_checkins", "coach_plans", "sync_log"):
            conn.execute(f"DELETE FROM {tbl}")
