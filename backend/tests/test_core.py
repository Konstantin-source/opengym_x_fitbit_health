"""Comprehensive tests for OpenGym sync, Health Connect ingestion, Science Engine, and API routes."""

from __future__ import annotations

import json
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import get_settings
from app.database import init_db
from app.main import app
from app.services.health_ingest import ingest_health_payload, parse_google_health_datapoints
from app.services.opengym_sync import (
    calculate_epley_1rm,
    map_muscle_group,
    parse_opengym_payload,
    sync_from_opengym_dir,
)
from app.services.science_engine import build_analytics_snapshot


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
