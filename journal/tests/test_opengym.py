from datetime import date, datetime, timedelta
import json
import os
from fastapi.testclient import TestClient
import pytest
from sqlmodel import Session, SQLModel, create_engine

from app import opengym
from app.analytics.insights import compute_milestone_candidates, compute_what_helps_me
from app.config import settings
from app.db.database import get_session
from app.main import app
from app.models.schemas import EntryEntity


@pytest.fixture()
def test_session(tmp_path):
    db_file = tmp_path / "test_opengym.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


@pytest.fixture()
def client(test_session, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "MEDIA_DIR", str(tmp_path / "media"))
    settings.media_path.mkdir(parents=True, exist_ok=True)
    opengym.clear_cache()

    def override_get_session():
        yield test_session

    app.dependency_overrides[get_session] = override_get_session
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    opengym.clear_cache()


def _epoch_ms(day_str: str, hour: int = 18, minute: int = 0) -> int:
    dt = datetime.fromisoformat(f"{day_str}T{hour:02d}:{minute:02d}:00")
    return int(dt.timestamp() * 1000)


def _write_opengym_fixture(og_dir, state_data: dict, uid: str = "user1", name: str = "Max"):
    og_dir.mkdir(parents=True, exist_ok=True)
    db_path = og_dir / "db.json"
    db_path.write_text(
        json.dumps({"users": [{"id": uid, "name": name, "admin": True}], "creds": []}),
        encoding="utf-8",
    )
    state_path = og_dir / f"state-{uid}.json"
    state_path.write_text(json.dumps(state_data), encoding="utf-8")
    return state_path


def test_opengym_disconnected_graceful(client, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "OPENGYM_DATA_DIR", None)
    opengym.clear_cache()
    st = client.get("/api/opengym/status").json()
    assert st["configured"] is False
    assert st["connected"] is False
    assert st["workout_count"] == 0

    missing = tmp_path / "does_not_exist"
    monkeypatch.setattr(settings, "OPENGYM_DATA_DIR", str(missing))
    st2 = client.get("/api/opengym/status").json()
    assert st2["configured"] is True
    assert st2["connected"] is False
    assert st2["error"] is not None

    assert client.get("/api/opengym/workouts").json()["workouts"] == []
    assert client.get("/api/opengym/summary").json()["connected"] is False


def test_opengym_parsing_pr_detection_and_cache_invalidation(tmp_path, monkeypatch):
    og_dir = tmp_path / "opengym-data"
    d1 = "2026-11-10"
    d2 = "2026-11-17"

    state = {
        "unit": "kg",
        "targetW": 80.0,
        "customEx": [
            {"id": "cx_row", "n": "Mein Kabelrudern", "bp": "back"},
        ],
        "exMerged": {
            "old_bench": {"into": "0025"},
        },
        "exShownName": {
            "cx_row": "Kabelrudern Breit",
        },
        "bodyweight": [
            {"d": d1, "w": 82.5},
            {"d": d2, "w": 81.8},
        ],
        "workouts": [
            {
                "id": "w1",
                "name": "Push A",
                "d": d1,
                "start": _epoch_ms(d1, 17, 30),
                "end": _epoch_ms(d1, 18, 30),
                "entries": [
                    {
                        "id": "old_bench",
                        "sets": [
                            {"w": 40, "r": 10, "phase": "warmup", "done": True},
                            {"w": 80, "r": 8, "done": True, "rir": 2},
                            {"w": 80, "r": 8, "done": True, "rir": 1},
                            {"w": 90, "r": 5, "done": False},  # skipped because done=False
                        ],
                    },
                    {
                        "id": "cx_row",
                        "sets": [
                            {"sides": {"L": {"w": 30, "r": 10, "done": True}, "R": {"w": 30, "r": 10, "done": True}}},
                        ],
                    },
                ],
            },
            {
                "id": "w2",
                "name": "Push B",
                "d": d2,
                "start": _epoch_ms(d2, 18, 0),
                "end": _epoch_ms(d2, 19, 10),
                "note": "Super Pump!",
                "prs": ["0025"],
                "entries": [
                    {
                        "id": "0025",
                        "sets": [
                            {"w": 40, "r": 10, "warmup": True, "done": True},
                            {"w": 85, "r": 8, "done": True, "rpe": 8.5},
                            {"w": 85, "r": 8, "done": True, "rpe": 9.0},
                        ],
                    },
                ],
            },
        ],
    }
    state_path = _write_opengym_fixture(og_dir, state)
    monkeypatch.setattr(settings, "OPENGYM_DATA_DIR", str(og_dir))
    monkeypatch.setattr(settings, "OPENGYM_UID", None)
    opengym.clear_cache()

    status = opengym.get_status()
    assert status["connected"] is True
    assert status["uid"] == "user1"
    assert status["profile_name"] == "Max"
    assert status["workout_count"] == 2
    assert status["latest_workout_date"] == d2

    w_d1 = opengym.get_workouts_for_date(d1)
    assert len(w_d1) == 1
    assert w_d1[0]["duration_min"] == 60
    assert w_d1[0]["start_time"] == "17:30"
    # First workout: no computed PRs (no prior baseline), warmup excluded, undone set excluded
    assert w_d1[0]["prs"] == []
    bench_d1 = w_d1[0]["exercises"][0]
    assert bench_d1["id"] == "0025"  # followed exMerged
    assert bench_d1["name"] == "Bankdrücken mit Langhantel"  # German catalog
    assert bench_d1["working_sets"] == 2
    assert bench_d1["warmup_sets"] == 1
    assert bench_d1["volume"] == 1280.0
    row_d1 = w_d1[0]["exercises"][1]
    assert row_d1["name"] == "Kabelrudern Breit"  # exShownName override
    assert row_d1["volume"] == 600.0  # bilateral L + R

    w_d2 = opengym.get_workouts_for_date(d2)
    assert len(w_d2) == 1
    assert w_d2[0]["duration_min"] == 70
    assert w_d2[0]["avg_rpe"] == 8.8
    assert len(w_d2[0]["prs"]) == 1
    pr = w_d2[0]["prs"][0]
    assert pr["exercise_id"] == "0025"
    assert "weight" in pr["pr_types"]
    assert "e1rm" in pr["pr_types"]
    assert "volume" in pr["pr_types"]
    assert pr["delta_weight"] == 5.0
    assert pr["delta_e1rm"] > 0

    bw_d2 = opengym.get_bodyweight_for_date(d2)
    assert bw_d2["weight"] == 81.8
    assert bw_d2["delta_vs_goal"] == 1.8

    # Modify state file on disk -> mtime/size cache invalidates automatically
    state["workouts"].append({
        "id": "w3",
        "name": "Legs",
        "d": "2026-11-19",
        "durationMin": 50,
        "entries": [{"id": "0043", "sets": [{"w": 100, "r": 5, "done": True}]}],
    })
    state_path.write_text(json.dumps(state), encoding="utf-8")
    cur_stat = state_path.stat()
    os.utime(state_path, ns=(cur_stat.st_atime_ns, cur_stat.st_mtime_ns + 1_000_000_000))
    assert opengym.get_status()["workout_count"] == 3


def test_opengym_endpoints_capture_calendar_review_insights_and_milestones(client, test_session, tmp_path, monkeypatch):
    og_dir = tmp_path / "opengym-data"
    today = date.today()
    # Keep all workout dates within same month / recent days for calendar, week, insights
    d_base = (today - timedelta(days=2)).isoformat()
    d_pr = today.isoformat()
    d_other = (today - timedelta(days=4)).isoformat()

    workouts = []
    # Add 25 workouts across past weeks so milestone 25 + 4-week streak trigger cleanly
    for i in range(23):
        day_dt = today - timedelta(days=7 * (i // 2 + 1) + (i % 2))
        workouts.append({
            "id": f"hist_{i}",
            "name": "Upper",
            "d": day_dt.isoformat(),
            "durationMin": 55,
            "entries": [{"id": "0025", "sets": [{"w": 75, "r": 8, "done": True}]}],
        })

    workouts.extend([
        {
            "id": "recent_1",
            "name": "Pull Day",
            "d": d_base,
            "durationMin": 60,
            "entries": [{"id": "0027", "sets": [{"w": 60, "r": 8, "done": True}]}],
        },
        {
            "id": "recent_2",
            "name": "Push PR",
            "d": d_pr,
            "durationMin": 65,
            "entries": [
                {"id": "0025", "sets": [{"w": 100, "r": 5, "done": True}]},
                {"id": "0027", "sets": [{"w": 70, "r": 8, "done": True}]},
                {"id": "0043", "sets": [{"w": 120, "r": 5, "done": True}]},
            ],
            "prs": ["0043"],
        },
    ])

    _write_opengym_fixture(
        og_dir,
        {
            "unit": "kg",
            "targetW": 80.0,
            "bodyweight": [{"d": d_pr, "w": 81.2}],
            "workouts": workouts,
        },
    )
    monkeypatch.setattr(settings, "OPENGYM_DATA_DIR", str(og_dir))
    opengym.clear_cache()

    # 1. API endpoints
    assert client.get("/api/opengym/status").json()["workout_count"] == 25
    assert len(client.get(f"/api/opengym/workouts?date={d_pr}").json()["workouts"]) == 1
    assert client.get("/api/opengym/summary").json()["training_streak_weeks"] >= 4

    # 2. Entry GET even before diary entry exists exposes workouts + bodyweight
    empty_entry = client.get(f"/api/entries/{d_pr}").json()
    assert empty_entry["exists"] is False
    assert len(empty_entry["workouts"]) == 1
    assert empty_entry["bodyweight"]["weight"] == 81.2

    # 3. Sport goal + Capture fallback auto-maps Sport goal, highlights & PR win_candidates
    g = client.post("/api/goals", json={
        "title": "Krafttraining",
        "emoji": "🏋️",
        "category": "Sport",
        "kind": "count",
        "target_per_week": 3,
        "aliases": ["gym", "training"],
    }).json()

    cap = client.post("/api/entries/capture", data={
        "entry_date": d_pr,
        "text": "Heute Abend noch kurz im Studio gewesen.",
    }).json()
    draft = cap["draft"]
    assert any(gl["goal_id"] == g["goal_id"] for gl in draft["goal_logs"])
    assert any("Push PR" in h for h in draft["highlights"])
    assert len(draft["win_candidates"]) >= 1
    assert draft["win_candidates"][0]["category"] == "Sport"

    # 4. Calendar reflects workout and PR flags
    cal = client.get(f"/api/calendar?month={d_pr[:7]}").json()
    day_obj = next(d for d in cal["days"] if d["date"] == d_pr)
    assert day_obj["has_workout"] is True
    assert day_obj["has_pr"] is True
    assert day_obj["pr_count"] == 3

    # 5. Week & Month review include training summary
    iso_y, iso_w, _ = today.isocalendar()
    wk = client.get(f"/api/review/week?week={iso_y}-W{iso_w:02d}").json()
    assert wk["training"]["sessions"] >= 1
    assert wk["training"]["pr_count"] >= 3

    mo = client.get(f"/api/review/month?month={d_pr[:7]}").json()
    assert mo["training"]["sessions"] >= 1
    assert mo["training"]["bodyweight_latest"]["weight"] == 81.2

    # 6. Insights correlation includes openGym Trainingstag factor when >= 5 entries exist
    for idx in range(6):
        dt = (today - timedelta(days=idx)).isoformat()
        is_train = dt in {d_base, d_pr}
        existing_e = test_session.get(EntryEntity, dt)
        if existing_e:
            existing_e.mood = 9 if is_train else 5
            existing_e.energy = 8 if is_train else 5
            existing_e.status = "confirmed"
        else:
            test_session.add(
                EntryEntity(
                    entry_date=dt,
                    title=f"Tag {idx}",
                    prose="...",
                    mood=9 if is_train else 5,
                    energy=8 if is_train else 5,
                    status="confirmed",
                )
            )
    test_session.commit()

    ins = compute_what_helps_me(test_session)
    assert ins["ready"] is True
    workout_factor = next((f for f in ins["factors"] if f["kind"] == "workout"), None)
    assert workout_factor is not None
    assert workout_factor["delta"] > 0

    # 7. Milestones include openGym milestones (25 Trainings, Gym-Serie, PR-Feuerwerk)
    milestones = compute_milestone_candidates(test_session, d_pr)
    titles = [m["title"] for m in milestones]
    assert any("Trainings in openGym" in t or "Gym-Serie" in t or "PR-Feuerwerk" in t for t in titles)
