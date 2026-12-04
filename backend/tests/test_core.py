"""Comprehensive tests for OpenGym sync, Health Connect ingestion, Science Engine, and API routes."""

from __future__ import annotations

import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import get_settings
from app.database import init_db
from app.main import app
from app.services.demo_seed import seed_demo_data
from app.services.health_ingest import (
    _build_step_windows,
    _parse_steps_rollup_buckets,
    _upsert_health_days,
    import_weight_csv,
    ingest_health_payload,
    parse_google_health_datapoints,
)
from app.services.opengym_sync import (
    calculate_epley_1rm,
    map_muscle_group,
    parse_opengym_payload,
    persist_opengym_data,
    sync_from_opengym_dir,
)
from app.services.science_engine import (
    build_analytics_snapshot,
    build_daily_history,
    compute_body_composition_summary,
    compute_exercise_e1rm_trends,
    compute_illness_warning,
    compute_muscle_volume_and_recovery,
    compute_rir_summary,
    compute_sleep_debt,
    is_checkin_fresh,
)


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "test_pulsegym.db"
    og_dir = tmp_path / "opengym"
    og_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("DB_PATH", str(db_file))
    monkeypatch.setenv("OPENGYM_DATA_DIR", str(og_dir))
    monkeypatch.setenv("WEBHOOK_SECRET", "test-secret-123")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    get_settings.cache_clear()
    init_db(str(db_file))
    yield db_file, og_dir
    get_settings.cache_clear()


def test_muscle_mapping_and_e1rm():
    assert map_muscle_group("Bankdrücken (Langhantel)") == "chest"
    assert map_muscle_group("Rumänisches Kreuzheben") == "hamstrings"
    assert map_muscle_group("Kniebeugen", "quadriceps") == "quads"
    assert calculate_epley_1rm(100.0, 1) == 100.0
    assert calculate_epley_1rm(100.0, 10) == pytest.approx(133.33, rel=0.01)


def test_opengym_dir_sync(isolated_env):
    db_file, og_dir = isolated_env
    today = date.today().isoformat()
    state_payload = {
        "exercises": {
            "ex1": {"name": "Bench Press", "muscleGroup": "chest"},
            "ex2": {"name": "Barbell Row", "muscleGroup": "back"},
        },
        "workouts": [
            {
                "id": "w_001",
                "title": "Oberkörper Push/Pull",
                "startedAt": f"{today}T17:00:00Z",
                "duration": 3600,
                "exercises": [
                    {
                        "exerciseId": "ex1",
                        "sets": [
                            {"reps": 10, "weightKg": 40, "isWarmup": True},
                            {"reps": 8, "weightKg": 80, "rpe": 8},
                            {"reps": 8, "weightKg": 80, "rpe": 8.5},
                        ],
                    },
                    {
                        "exerciseId": "ex2",
                        "sets": [
                            {"reps": 10, "weightKg": 70, "rpe": 8},
                        ],
                    },
                ],
            }
        ],
        "bodyWeight": [{"date": today, "weightKg": 80.5}],
    }
    (og_dir / "state-user1.json").write_text(json.dumps(state_payload), encoding="utf-8")

    res = sync_from_opengym_dir(str(db_file), str(og_dir))
    assert res["status"] == "ok"
    assert res["workouts_synced"] == 1
    assert res["body_logs_synced"] == 1

    snap = build_analytics_snapshot(str(db_file))
    assert len(snap["recent_workouts"]) == 1
    w = snap["recent_workouts"][0]
    assert w["total_sets"] == 3  # warmup excluded
    assert w["total_volume_kg"] == pytest.approx(1980.0, rel=0.01)


def test_health_connect_webhook_and_science_engine(isolated_env):
    db_file, _ = isolated_env
    today = date.today()
    records = []
    for i in range(14, 0, -1):
        d = (today - timedelta(days=i)).isoformat()
        records.extend(
            [
                {
                    "recordType": "SleepSession",
                    "startTime": f"{d}T23:00:00Z",
                    "endTime": f"{(today - timedelta(days=i - 1)).isoformat()}T06:30:00Z",
                },
                {"recordType": "HeartRateVariabilityRmssd", "time": f"{d}T07:00:00Z", "heartRateVariabilityMillis": 58.0 + (i % 4)},
                {"recordType": "RestingHeartRate", "time": f"{d}T07:00:00Z", "beatsPerMinute": 53.0},
                {"recordType": "Steps", "endTime": f"{d}T22:00:00Z", "count": 9200},
            ]
        )

    ingest_res = ingest_health_payload(str(db_file), {"records": records}, source="health_connect")
    assert ingest_res["status"] == "ok"
    assert ingest_res["days_updated"] >= 14

    snap = build_analytics_snapshot(str(db_file))
    assert snap["readiness"]["score"] is not None
    assert 0 <= snap["readiness"]["score"] <= 100
    assert "hrv" in snap["readiness"]["factors"]
    assert "sleep" in snap["readiness"]["factors"]


def test_api_endpoints_and_demo_flow(isolated_env):
    with TestClient(app) as client:
        assert client.get("/api/healthz").status_code == 200

        # Webhook auth enforcement
        unauth = client.post("/api/sync/health-connect", json={"date": "2026-11-26", "steps": 5000})
        assert unauth.status_code == 401

        bad_auth = client.post(
            "/api/sync/health-connect",
            headers={"Authorization": "Bearer wrong"},
            json={"date": "2026-11-26", "steps": 5000},
        )
        assert bad_auth.status_code == 403

        ok_hook = client.post(
            "/api/sync/health-connect",
            headers={"Authorization": "Bearer test-secret-123"},
            json={"date": "2026-11-26", "steps": 8400, "hrv": 61, "resting_hr": 52, "sleepHours": 7.8},
        )
        assert ok_hook.status_code == 200
        assert ok_hook.json()["days_updated"] == 1

        # Seed demo data & inspect full dashboard + coach fallback
        seed_resp = client.post("/api/demo/seed")
        assert seed_resp.status_code == 200
        assert seed_resp.json()["workouts_synced"] > 10

        ov = client.get("/api/dashboard/overview")
        assert ov.status_code == 200
        data = ov.json()
        assert data["readiness"]["score"] is not None
        assert data["acwr"]["acwr"] > 0
        assert len(data["muscle_volume"]) == 10
        assert len(data["e1rm_trends"]) > 0
        assert len(data["correlations"]) >= 1

        checkin_resp = client.post(
            "/api/coach/text-checkin",
            json={"text": "Heute 4x Zeit diese Woche, Schulter zwickt etwas, aber sonst super motiviert."},
        )
        assert checkin_resp.status_code == 200
        assert checkin_resp.json()["available_days_week"] == 4

        plan_resp = client.post(
            "/api/coach/weekly-plan",
            json={"days_available": 4, "focus": "Oberkörper"},
        )
        assert plan_resp.status_code == 200
        assert "Upper / Lower" in plan_resp.json()["recommended_split"]

        diag_resp = client.get("/api/sync/diagnostics?live_google=false")
        assert diag_resp.status_code == 200
        assert "opengym" in diag_resp.json()


def test_opengym_prefers_history_over_undated_templates():
    payload = {
        "customEx": [{"id": "c1", "name": "Bankdrücken KH", "muscleGroup": "chest"}],
        "workouts": [
            {"id": "tpl_1", "name": "C – Ganzkörper · Ausgewogen", "exercises": [{"exerciseId": "c1", "sets": []}]},
        ],
        "history": [
            {
                "id": "hist_1",
                "name": "C – Ganzkörper · Ausgewogen",
                "date": "2026-11-25",
                "duration": 3600,
                "exercises": [
                    {
                        "exerciseId": "c1",
                        "sets": [
                            {"type": "normal", "w": 30, "r": 10, "rir": 2, "completed": True},
                            {"type": "normal", "w": 30, "r": 10, "rir": 2, "completed": True},
                        ],
                    }
                ],
            }
        ],
    }
    workouts, _ = parse_opengym_payload(payload)
    assert len(workouts) == 1
    assert workouts[0]["id"] == "hist_1"
    assert workouts[0]["date"] == "2026-11-25"
    assert workouts[0]["total_sets"] == 2
    assert workouts[0]["total_volume_kg"] == 600.0
    assert workouts[0]["rpe_avg"] == 8.0


def test_google_health_v4_datapoint_parsing():
    daily: dict[str, dict] = {"2026-11-26": {}}
    parse_google_health_datapoints(
        "sleep",
        [
            {
                "sleep": {
                    "interval": {"startTime": "2026-11-25T23:00:00Z", "endTime": "2026-11-26T06:30:00Z"},
                    "stages": [
                        {"stage": "DEEP", "interval": {"startTime": "2026-11-26T00:00:00Z", "endTime": "2026-11-26T01:30:00Z"}},
                        {"stage": "REM", "interval": {"startTime": "2026-11-26T02:00:00Z", "endTime": "2026-11-26T03:45:00Z"}},
                        {"stage": "LIGHT", "interval": {"startTime": "2026-11-26T03:45:00Z", "endTime": "2026-11-26T06:30:00Z"}},
                    ],
                }
            }
        ],
        daily,
    )
    parse_google_health_datapoints(
        "daily_hrv",
        [{"dailyHeartRateVariability": {"date": "2026-11-26", "rootMeanSquareOfSuccessiveDifferences": 54.3}}],
        daily,
    )
    parse_google_health_datapoints(
        "daily_rhr",
        [{"dailyRestingHeartRate": {"date": "2026-11-26", "rate": 64}}],
        daily,
    )
    parse_google_health_datapoints(
        "steps",
        [{"interval": {"civilEndTime": "2026-11-26T18:00:00"}, "steps": {"count": 4200}}, {"interval": {"endTime": "2026-11-26T21:00:00Z"}, "steps": {"count": 3100}}],
        daily,
    )

    row = daily["2026-11-26"]
    assert row["sleep_minutes"] == 450.0
    assert row["sleep_deep_min"] == 90.0
    assert row["sleep_rem_min"] == 105.0
    assert row["sleep_light_min"] == 165.0
    assert row["hrv_rmssd"] == 54.3
    assert row["resting_hr"] == 64.0
    assert row["steps"] == 7300

    # Official Google Health v4 averageHeartRateVariabilityMilliseconds field
    daily_v4: dict[str, dict] = {}
    parse_google_health_datapoints(
        "daily_hrv",
        [
            {
                "dailyHeartRateVariability": {
                    "date": {"year": 2026, "month": 11, "day": 27},
                    "averageHeartRateVariabilityMilliseconds": 41.8,
                }
            }
        ],
        daily_v4,
    )
    assert daily_v4["2026-11-27"]["hrv_rmssd"] == 41.8


def test_opengym_compact_schema_dates_duration_and_catalogue(isolated_env):
    db_file, _ = isolated_env
    payload = {
        "unit": "kg",
        "customEx": [{"id": "custom_1", "n": "Kabel-Seitheben", "muscleGroup": "side-delts"}],
        "bodyweight": [{"d": "2026-11-24", "ins": [{"w": 81.4, "at": "07:15"}]}],
        "workouts": [
            {
                "id": "wk_old",
                "name": "C – Ganzkörper · Ausgewogen",
                "d": "2026-11-10",
                "start": 1794326400000,
                "end": 1794330900000,  # +75 min
                "entries": [
                    {"id": "0314", "sets": [{"w": 28, "r": 10, "done": True}]},
                    {"id": "custom_1", "sets": [{"w": 10, "r": 14, "done": True}]},
                ],
            },
            {
                "id": "wk_recent",
                "name": "C – Ganzkörper · Ausgewogen",
                "d": "2026-11-25",
                "start": 1795622400000,
                "end": 1795626000000,  # +60 min
                "entries": [
                    {
                        "id": "0314",
                        "sets": [
                            {"w": 15, "r": 10, "wu": True, "done": True},
                            {"w": 30, "r": 10, "done": True},
                        ],
                    }
                ],
            },
        ],
    }

    extra_lookup = {"0314": ("Bankdrücken auf der Schrägbank mit Kurzhantel", "chest")}
    workouts, body_logs = parse_opengym_payload(payload, extra_lookup=extra_lookup)
    assert len(workouts) == 2
    assert workouts[0]["date"] == "2026-11-10"
    assert workouts[0]["duration_min"] == 75.0
    assert workouts[0]["sets"][0]["exercise_name"] == "Bankdrücken auf der Schrägbank mit Kurzhantel"
    assert workouts[0]["sets"][0]["muscle_group"] == "chest"
    assert workouts[0]["sets"][1]["exercise_name"] == "Kabel-Seitheben"
    assert workouts[0]["sets"][1]["muscle_group"] == "shoulders"

    assert workouts[1]["date"] == "2026-11-25"
    assert workouts[1]["duration_min"] == 60.0
    assert workouts[1]["total_sets"] == 1  # warmup excluded
    assert body_logs == [("2026-11-24", 81.4, None)]


def test_google_health_steps_rollup_buckets():
    pts = _parse_steps_rollup_buckets(
        [
            {
                "range": {
                    "start": {"date": {"year": 2026, "month": 10, "day": 15}},
                    "end": {"date": {"year": 2026, "month": 10, "day": 16}},
                },
                "steps": {"countSum": 11420},
            }
        ]
    )
    daily: dict[str, dict] = {}
    parse_google_health_datapoints("steps", pts, daily)
    assert daily["2026-10-15"]["steps"] == 11420


def test_sleep_debt_calculation():
    base = date(2026, 11, 14)
    health_rows = []
    for i in range(10):
        d = (base + timedelta(days=i)).isoformat()
        # 8 nights with 6.5h sleep, then 2 nights with 10.5h (catch-up capped at -1.5h/night)
        hrs = 6.5 if i < 8 else 10.5
        hrv = 50.0 if i < 8 else 65.0
        health_rows.append(
            {"date": d, "sleep_minutes": hrs * 60.0, "hrv_rmssd": hrv, "resting_hr": 58.0 if i < 8 else 53.0}
        )
    workouts = [{"date": (base + timedelta(days=2)).isoformat(), "session_load": 520.0}]

    res = compute_sleep_debt(health_rows, workouts, sleep_target_hours=7.5)
    assert res["debt_hours"] is not None
    assert res["debt_hours"] > 0.0
    assert res["training_bonus_nights"] == 1
    assert len(res["series_14d"]) == 10
    assert res["estimated_personal_need_hours"] is not None
    assert res["zone"] in ("optimal", "moderate", "high")


def test_checkin_48h_expiry():
    now = datetime(2026, 11, 28, 9, 0, tzinfo=timezone.utc)
    fresh = {"created_at": (now - timedelta(hours=12)).isoformat()}
    expired = {"created_at": (now - timedelta(hours=49)).isoformat()}
    assert is_checkin_fresh(fresh, max_hours=48.0, now=now) is True
    assert is_checkin_fresh(expired, max_hours=48.0, now=now) is False
    assert is_checkin_fresh(None, max_hours=48.0, now=now) is False


def test_illness_early_warning_and_respiratory_rate():
    # Parse Google Health daily-respiratory-rate
    daily_resp: dict[str, dict] = {}
    parse_google_health_datapoints(
        "daily_resp",
        [{"dailyRespiratoryRate": {"date": "2026-11-28", "breathsPerMinute": 17.2}}],
        daily_resp,
    )
    assert daily_resp["2026-11-28"]["respiratory_rate"] == 17.2

    base = date(2026, 11, 1)
    rows = [
        {
            "date": (base + timedelta(days=i)).isoformat(),
            "resting_hr": 55.0,
            "hrv_rmssd": 60.0,
            "respiratory_rate": 14.5,
            "spo2_pct": 97.5,
        }
        for i in range(14)
    ]
    assert compute_illness_warning(rows)["level"] == "clear"

    # Trigger alert on 3 simultaneous deviations
    rows_alert = rows + [
        {
            "date": (base + timedelta(days=14)).isoformat(),
            "resting_hr": 61.0,
            "hrv_rmssd": 45.0,
            "respiratory_rate": 16.5,
            "spo2_pct": 97.0,
        }
    ]
    warn = compute_illness_warning(rows_alert)
    assert warn["active"] is True
    assert warn["level"] == "alert"
    assert len(warn["signals"]) == 3


def test_daily_history_and_events(isolated_env):
    db_file, _ = isolated_env
    seed_demo_data(str(db_file), days=45)

    res = build_daily_history(str(db_file), days=30)
    days_list = res["days"]
    assert len(days_list) == 30
    assert [d["date"] for d in days_list] == sorted(d["date"] for d in days_list)
    assert days_list[0]["delta"] is None
    for d in days_list:
        for key in ("readiness", "delta", "drivers", "acwr", "sleep_debt_hours"):
            assert key in d
    assert any(d["workout"] is not None for d in days_list)
    assert res["summary"]["trend_label"] in ("steigend", "fallend", "stabil")
    assert isinstance(res["events"], list)
    for ev in res["events"]:
        assert ev["type"] in ("readiness", "sleep_debt", "acwr")
        assert ev["direction"] in ("up", "down", "neutral")

    with TestClient(app) as client:
        resp = client.get("/api/dashboard/history?days=14")
        assert resp.status_code == 200
        body = resp.json()
        assert len(body["days"]) == 14


def test_recovery_uses_real_hours():
    workouts = [
        {
            "id": "w1",
            "date": "2026-12-02",
            "started_at": "2026-12-02T17:00:00+00:00",
            "duration_min": 85.0,
        }
    ]
    sets_rows = [
        {"workout_id": "w1", "muscle_group": "chest", "is_warmup": 0},
        {"workout_id": "w1", "muscle_group": "chest", "is_warmup": 0},
    ]

    _, rec_morning = compute_muscle_volume_and_recovery(
        workouts,
        sets_rows,
        readiness_score=72,
        now=datetime(2026, 12, 3, 9, 0, tzinfo=timezone.utc),
    )
    chest_morning = next(m for m in rec_morning if m["muscle"] == "chest")
    assert chest_morning["recovery_pct"] < 50
    assert chest_morning["state"] == "fatigued"

    _, rec_later = compute_muscle_volume_and_recovery(
        workouts,
        sets_rows,
        readiness_score=72,
        now=datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc),
    )
    chest_later = next(m for m in rec_later if m["muscle"] == "chest")
    assert chest_later["recovery_pct"] >= 85


def test_build_step_windows():
    end_dt = datetime(2026, 12, 3, 9, 0, 0, tzinfo=timezone.utc)
    start_dt = end_dt - timedelta(days=5)
    windows = _build_step_windows(start_dt, end_dt, chunk_days=2)
    assert len(windows) == 3
    assert windows[0] == ("2026-12-01T09:00:00Z", "2026-12-03T09:00:00Z")
    assert windows[1] == ("2026-11-29T09:00:00Z", "2026-12-01T09:00:00Z")
    assert windows[2] == ("2026-11-28T09:00:00Z", "2026-11-29T09:00:00Z")


def test_google_health_civil_steps_rollup_and_weight_grams():
    pts = _parse_steps_rollup_buckets(
        [
            {
                "civilStartTime": {"date": {"year": 2026, "month": 12, "day": 2}},
                "civilEndTime": {"date": {"year": 2026, "month": 12, "day": 3}},
                "steps": {"countSum": "9840"},
            }
        ]
    )
    daily: dict[str, dict] = {}
    parse_google_health_datapoints("steps", pts, daily)
    parse_google_health_datapoints(
        "weight",
        [{"weight": {"sampleTime": "2026-12-02T07:30:00Z", "weightGrams": 81400}}],
        daily,
    )
    assert daily["2026-12-02"]["steps"] == 9840
    assert daily["2026-12-02"]["weight_kg"] == 81.4


def test_journal_proxy_routes(isolated_env, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("JOURNAL_INTERNAL_URL", "http://127.0.0.1:59999")
    get_settings.cache_clear()
    try:
        client = TestClient(app)
        redir = client.get("/journal", follow_redirects=False)
        assert redir.status_code == 307
        assert redir.headers.get("location") == "/journal/"

        root_res = client.get("/journal/", follow_redirects=False)
        assert root_res.status_code == 502
        assert "Journal-Service" in root_res.json().get("detail", "")

        health_res = client.get("/journal/health", follow_redirects=False)
        assert health_res.status_code == 502
    finally:
        get_settings.cache_clear()


def test_google_health_body_fat_and_migration(tmp_path: Path):
    import sqlite3

    # 1. Verify idempotent migration adds body_fat_pct to legacy health_daily
    legacy_db = tmp_path / "legacy.db"
    conn = sqlite3.connect(legacy_db)
    conn.execute(
        """
        CREATE TABLE health_daily (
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
            raw_json TEXT,
            updated_at TEXT
        )
        """
    )
    conn.commit()
    conn.close()

    init_db(str(legacy_db))
    conn = sqlite3.connect(legacy_db)
    cols = {row[1] for row in conn.execute("PRAGMA table_info(health_daily)").fetchall()}
    conn.close()
    assert "body_fat_pct" in cols

    # 2. Verify Google Health body-fat percentage & fraction parsing + upsert
    daily: dict[str, dict] = {}
    parse_google_health_datapoints(
        "body_fat",
        [
            {"bodyFat": {"sampleTime": "2026-12-01T07:15:00Z", "percentage": 17.4}},
            {"bodyFat": {"sampleTime": "2026-12-02T07:15:00Z", "percentage": 0.168}},
        ],
        daily,
    )
    assert daily["2026-12-01"]["body_fat_pct"] == 17.4
    assert daily["2026-12-02"]["body_fat_pct"] == 16.8

    updated = _upsert_health_days(str(legacy_db), daily, source="google_health")
    assert updated == 2
    conn = sqlite3.connect(legacy_db)
    rows = conn.execute("SELECT date, body_fat_pct FROM health_daily ORDER BY date ASC").fetchall()
    conn.close()
    assert rows == [("2026-12-01", 17.4), ("2026-12-02", 16.8)]


def test_rir_parsing_summary_and_patch(isolated_env):
    db_file, _ = isolated_env
    today_str = date.today().isoformat()
    payload = {
        "unit": "kg",
        "effort": "rir",
        "workouts": [
            {
                "id": "wk_rir_1",
                "name": "Push RIR Test",
                "d": today_str,
                "entries": [
                    {
                        "name": "Bench Press",
                        "muscleGroup": "chest",
                        "sets": [{"w": 100, "r": 8, "e": 2, "done": True}],
                    }
                ],
            }
        ],
    }
    workouts, _ = parse_opengym_payload(payload)
    assert workouts[0]["sets"][0]["rpe"] == 8.0
    assert workouts[0]["sets"][0]["estimated_1rm"] == calculate_epley_1rm(100.0, 10.0)

    persist_opengym_data(db_file, payload, source_label="test")
    rir_sum = compute_rir_summary(
        [{"id": "wk_rir_1", "date": today_str}],
        [{"workout_id": "wk_rir_1", "rpe": 8.0, "is_warmup": 0}],
        ref_date=date.today(),
    )
    assert rir_sum["avg_rir_7d"] == 2.0
    assert rir_sum["stimulating_sets_7d"] == 1
    assert rir_sum["zone"] == "optimal"

    client = TestClient(app)
    res = client.patch("/api/workouts/wk_rir_1/rir", json={"rir": 1})
    assert res.status_code == 200
    assert res.json()["rpe_avg"] == 9.0
    detail = client.get("/api/workouts/wk_rir_1").json()
    assert detail["sets"][0]["estimated_1rm"] == calculate_epley_1rm(100.0, 9.0)


def test_weight_csv_import_german_format(isolated_env):
    db_file, _ = isolated_env
    csv_text = "Datum;Gewicht (kg);Körperfett (%)\n01.12.2026;82,4;17,2\n02.12.2026;81,9;16,9\n"
    res = import_weight_csv(db_file, csv_text)
    assert res["days_updated"] == 2
    snap = build_analytics_snapshot(db_file, days=60)
    by_date = {d["date"]: d for d in snap["health_series"]}
    assert by_date["2026-12-01"]["weight_kg"] == 82.4
    assert by_date["2026-12-01"]["body_fat_pct"] == 17.2
    assert by_date["2026-12-02"]["weight_kg"] == 81.9


def test_body_composition_and_relative_strength():
    health_rows = [
        {"date": "2026-11-01", "weight_kg": 70.0, "body_fat_pct": 14.0},
        {"date": "2026-11-15", "weight_kg": 70.5, "body_fat_pct": 14.0},
        {"date": "2026-11-29", "weight_kg": 71.0, "body_fat_pct": 14.0},
    ]
    bc = compute_body_composition_summary(health_rows)
    assert bc["latest_weight_kg"] == 71.0
    assert bc["latest_body_fat_pct"] == 14.0
    assert bc["latest_lbm_kg"] == round(71.0 * 0.86, 1)
    assert bc["weekly_rate_kg"] == 0.25
    assert bc["phase"] == "lean_bulk"

    trends = compute_exercise_e1rm_trends(
        workouts=[
            {"id": "w1", "date": "2026-11-20"},
            {"id": "w2", "date": "2026-11-29"},
        ],
        sets_rows=[
            {"workout_id": "w1", "exercise_name": "Bench Press", "is_warmup": 0, "estimated_1rm": 80.0},
            {"workout_id": "w2", "exercise_name": "Bench Press", "is_warmup": 0, "estimated_1rm": 85.2},
        ],
        latest_weight_kg=bc["latest_weight_kg"],
    )
    assert len(trends) == 1
    assert trends[0]["relative_e1rm"] == round(85.2 / 71.0, 2)
