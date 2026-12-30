from datetime import date, datetime, timedelta, timezone
import io
import json
from fastapi.testclient import TestClient
from PIL import Image
import pytest
from sqlmodel import Session, SQLModel, create_engine

from app.analytics.insights import compute_what_helps_me
from app.db.database import get_session
from app.llm import BudgetExceededError, check_budget, get_monthly_usage
from app.main import app
from app.models.schemas import AiUsageEntity, EntryEntity, GoalEntity, GoalLogEntity, InteractionEntity, KanbanCardEntity, PersonEntity


@pytest.fixture()
def test_session(tmp_path):
    db_file = tmp_path / "test_journal.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


@pytest.fixture()
def client(test_session, tmp_path, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "MEDIA_DIR", str(tmp_path / "media"))
    settings.media_path.mkdir(parents=True, exist_ok=True)

    def override_get_session():
        yield test_session

    app.dependency_overrides[get_session] = override_get_session
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def test_budget_guard_thresholds(test_session):
    month_key = datetime.now(timezone.utc).strftime("%Y-%m")
    test_session.add(AiUsageEntity(month_key=month_key, purpose="capture", model="flash", cost_eur=7.5))
    test_session.commit()

    usage = get_monthly_usage(test_session, month_key)
    assert usage["status"] == "warning"
    check_budget(test_session, "week_review")  # Allowed under 9 EUR

    test_session.add(AiUsageEntity(month_key=month_key, purpose="capture", model="flash", cost_eur=1.8))
    test_session.commit()
    assert get_monthly_usage(test_session, month_key)["status"] == "reserve_only"

    with pytest.raises(BudgetExceededError):
        check_budget(test_session, "week_review")  # Blocked in reserve
    check_budget(test_session, "capture")  # Capture still allowed up to 10 EUR

    test_session.add(AiUsageEntity(month_key=month_key, purpose="capture", model="flash", cost_eur=1.0))
    test_session.commit()
    with pytest.raises(BudgetExceededError):
        check_budget(test_session, "capture")


def test_capture_and_confirm_flow(client, test_session):
    # Create a count goal and an existing person
    g_resp = client.post("/api/goals", json={
        "title": "Gym & Kraftsport",
        "emoji": "🏋️",
        "kind": "count",
        "target_per_week": 3,
        "aliases": ["gym", "training"],
    })
    assert g_resp.status_code == 200
    goal_id = g_resp.json()["goal_id"]

    today_str = date.today().isoformat()
    month_str = today_str[:7]

    # Capture text (works offline via fallback)
    cap = client.post("/api/entries/capture", data={
        "entry_date": today_str,
        "text": "Heute im Gym gewesen und abends mit Alex Pizza gegessen!",
    })
    assert cap.status_code == 200
    draft = cap.json()["draft"]
    assert any(gl["goal_id"] == goal_id for gl in draft["goal_logs"])

    # Confirm with new person + accepted win
    conf = client.post(f"/api/entries/{today_str}/confirm", json={
        "prose": draft["prose"],
        "title": "Starkes Gym & Pizza",
        "mood": 9,
        "energy": 8,
        "sleep_hours": 8.0,
        "goal_logs": [{"goal_id": goal_id, "count": 1}],
        "people": [{"name": "Alex", "circle": "Enge Freunde", "kind": "persönlich", "summary": "Pizza"}],
        "accepted_wins": [{"title": "100kg Bankdrücken", "category": "Sport", "size": "big", "emoji": "🏋️", "person_names": ["Alex"]}],
    })
    assert conf.status_code == 200
    data = conf.json()
    assert data["streak_days"] >= 1
    assert len(data["created_win_ids"]) == 1

    # Verify calendar & pinboard reflect it
    cal = client.get(f"/api/calendar?month={month_str}").json()
    day_entry = next(d for d in cal["days"] if d["date"] == today_str)
    assert day_entry["has_entry"] is True
    assert day_entry["has_win"] is True
    assert day_entry["mood"] == 9


def test_win_photo_upload_strips_exif_and_creates_thumb(client):
    win = client.post("/api/wins", json={"title": "Polaroid Test", "category": "Persönlich"}).json()
    win_id = win["id"]

    # Generate an in-memory PNG/JPEG
    buf = io.BytesIO()
    Image.new("RGB", (1200, 900), color=(40, 120, 200)).save(buf, format="JPEG")
    buf.seek(0)

    up = client.post(f"/api/wins/{win_id}/photos", files={"file": ("test.jpg", buf.getvalue(), "image/jpeg")})
    assert up.status_code == 200
    photo = up.json()
    assert photo["width"] == 1200
    assert client.get(photo["thumb_url"]).status_code == 200

    # Delete photo
    del_res = client.delete(f"/api/wins/{win_id}/photos/{photo['id']}")
    assert del_res.status_code == 200


def test_people_merge_and_insights(client, test_session):
    p1 = client.post("/api/people", json={"name": "Alex", "circle": "Enge Freunde"}).json()
    p2 = client.post("/api/people", json={"name": "Alexander", "circle": "Freunde"}).json()

    test_session.add(InteractionEntity(entry_date="2026-11-10", person_id=p2["id"], kind="persönlich", summary="Kaffee"))
    test_session.commit()

    merge = client.post("/api/people/merge", json={"source_id": p2["id"], "target_id": p1["id"]})
    assert merge.status_code == 200

    tl = client.get(f"/api/people/{p1['id']}/timeline").json()
    assert len(tl["interactions"]) == 1
    assert "alexander" in tl["person"]["aliases"]

    # Insights needs >= 5 entries
    for i in range(1, 6):
        dt = f"2026-11-0{i}"
        test_session.add(EntryEntity(entry_date=dt, title=f"Tag {i}", prose="...", mood=9 if i <= 2 else 5, sleep_hours=8.0 if i <= 2 else 5.5, status="confirmed"))
    test_session.commit()
    ins = compute_what_helps_me(test_session)
    assert ins["ready"] is True
    assert ins["factors"][0]["delta"] > 0


def test_goals_voice_assistant_create_update_archive_restore_delete(client):
    # 1. Create via assistant (offline text fallback)
    resp = client.post("/api/goals/assistant", data={"text": "Neues Ziel: 3x pro Woche joggen gehen"})
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["actions"]) == 1
    assert data["actions"][0]["action"] == "create"
    assert data["actions"][0]["kind"] == "count"
    assert data["actions"][0]["target_per_week"] == 3.0

    apply_res = client.post("/api/goals/apply-actions", json={"actions": data["actions"]})
    assert apply_res.status_code == 200
    created_ids = apply_res.json()["created"]
    assert len(created_ids) == 1
    gid = created_ids[0]

    # 2. Update via assistant
    upd_cmd = client.post("/api/goals/assistant", data={"text": "Erhöhe joggen auf 5x pro Woche"})
    assert upd_cmd.status_code == 200
    upd_actions = upd_cmd.json()["actions"]
    assert upd_actions[0]["action"] == "update"
    assert upd_actions[0]["goal_id"] == gid
    assert upd_actions[0]["target_per_week"] == 5.0
    client.post("/api/goals/apply-actions", json={"actions": upd_actions})

    goals = client.get("/api/goals").json()
    assert goals[0]["target_per_week"] == 5.0

    # 3. Archive via assistant
    arch_cmd = client.post("/api/goals/assistant", data={"text": "Archiviere joggen"})
    assert arch_cmd.status_code == 200
    assert arch_cmd.json()["actions"][0]["action"] == "archive"
    client.post("/api/goals/apply-actions", json={"actions": arch_cmd.json()["actions"]})

    assert client.get("/api/goals").json() == []
    all_goals = client.get("/api/goals?include_archived=true").json()
    assert len(all_goals) == 1 and all_goals[0]["is_active"] is False

    # 4. Restore via endpoint & permanently delete
    rest = client.post(f"/api/goals/{gid}/restore")
    assert rest.status_code == 200
    assert len(client.get("/api/goals").json()) == 1

    perm_del = client.delete(f"/api/goals/{gid}?permanent=true")
    assert perm_del.status_code == 200
    assert client.get("/api/goals?include_archived=true").json() == []


def test_wins_voice_assistant_and_edit_flow(client):
    # Create a goal first so win assistant can link it
    g = client.post("/api/goals", json={"title": "Laufen", "kind": "count", "target_per_week": 3, "aliases": ["laufen", "km"]}).json()

    # 1. Create win via assistant
    cmd = client.post("/api/wins/assistant", data={"text": "Neuer Win: Heute 10 km unter 50 Minuten gelaufen!"})
    assert cmd.status_code == 200
    actions = cmd.json()["actions"]
    assert len(actions) == 1
    assert actions[0]["action"] == "create"
    assert actions[0]["goal_id"] == g["goal_id"]

    applied = client.post("/api/wins/apply-actions", json={"actions": actions}).json()
    assert len(applied["created_win_ids"]) == 1
    wid = applied["created_win_ids"][0]

    # 2. Favorite via assistant
    fav_cmd = client.post("/api/wins/assistant", data={"text": "Pack meinen letzten Win in die Hall of Fame"})
    assert fav_cmd.status_code == 200
    fav_actions = fav_cmd.json()["actions"]
    assert fav_actions[0]["action"] == "update"
    assert fav_actions[0]["win_id"] == wid
    assert fav_actions[0]["is_favorite"] is True
    client.post("/api/wins/apply-actions", json={"actions": fav_actions})

    # 3. Manual full edit via PATCH
    patched = client.patch(f"/api/wins/{wid}", json={
        "title": "10 km Bestzeit",
        "win_date": "2026-11-20",
        "quote": "Lief wie von selbst!",
        "goal_id": g["goal_id"],
    })
    assert patched.status_code == 200
    assert patched.json()["title"] == "10 km Bestzeit"
    assert patched.json()["win_date"] == "2026-11-20"
    assert patched.json()["is_favorite"] is True

    # 4. Delete via assistant
    del_cmd = client.post("/api/wins/assistant", data={"text": "Lösche den Win 10 km Bestzeit"})
    assert del_cmd.status_code == 200
    assert del_cmd.json()["actions"][0]["action"] == "delete"
    client.post("/api/wins/apply-actions", json={"actions": del_cmd.json()["actions"]})
    assert client.get("/api/wins").json()["wins"] == []


def test_capture_creates_accepted_new_goals_and_reset_clears_all(client):
    today_str = date.today().isoformat()
    cap = client.post("/api/entries/capture", data={
        "entry_date": today_str,
        "text": "Schöner Tag heute. Neues Ziel: 4 Stunden Spanisch lernen",
    })
    assert cap.status_code == 200
    suggestions = cap.json()["draft"]["new_goal_suggestions"]
    assert len(suggestions) == 1
    assert suggestions[0]["kind"] == "hours"
    assert suggestions[0]["target_per_week"] == 4.0

    conf = client.post(f"/api/entries/{today_str}/confirm", json={
        "prose": "Schöner Tag heute.",
        "title": "Spanisch gestartet",
        "mood": 8,
        "energy": 8,
        "accepted_new_goals": suggestions,
    })
    assert conf.status_code == 200
    assert len(conf.json()["created_goal_ids"]) == 1
    assert len(client.get("/api/goals").json()) == 1

    # Reset clears everything cleanly
    reset_res = client.post("/api/system/reset")
    assert reset_res.status_code == 200
    assert client.get("/api/goals?include_archived=true").json() == []
    assert client.get(f"/api/entries/{today_str}").json()["exists"] is False


def test_purge_demo_data_keeps_real_user_data(test_session):
    from scripts.seed_data import purge_demo_data

    # Insert one demo goal + one real user goal
    test_session.add(GoalEntity(goal_id="g_work", title="Hauptberuf", kind="hours", target_per_week=38.0))
    test_session.add(GoalEntity(goal_id="g_eigenes_ziel", title="Gitarre üben", kind="hours", target_per_week=3.0))
    test_session.commit()

    removed = purge_demo_data(test_session)
    assert removed["goals"] == 1
    remaining = test_session.get(GoalEntity, "g_eigenes_ziel")
    assert remaining is not None
    assert test_session.get(GoalEntity, "g_work") is None


def test_people_network_graph_edges_and_delete(client, test_session):
    p1 = client.post("/api/people", json={"name": "Mia", "circle": "Enge Freunde"}).json()
    p2 = client.post("/api/people", json={"name": "Ben", "circle": "Freunde"}).json()
    p3 = client.post("/api/people", json={"name": "Sam", "circle": "Kolleg·innen"}).json()

    # Same-day interactions WITHOUT explicit relation must NOT create an edge
    test_session.add(InteractionEntity(entry_date="2026-11-20", person_id=p1["id"], kind="persönlich", summary="Kaffee morgens"))
    test_session.add(InteractionEntity(entry_date="2026-11-20", person_id=p2["id"], kind="persönlich", summary="Gym abends"))
    test_session.add(InteractionEntity(entry_date="2026-11-21", person_id=p3["id"], kind="persönlich", summary="Lunch"))
    test_session.commit()

    net_empty = client.get("/api/people/network").json()
    assert len(net_empty["nodes"]) == 3
    assert net_empty["links"] == []

    # Capture fallback: separate mentions on the same day -> 0 connections
    cap_sep = client.post("/api/entries/capture", data={
        "entry_date": "2026-11-18",
        "text": "Morgens mit Mia telefoniert. Abends mit Ben trainiert.",
    }).json()
    assert cap_sep["draft"]["person_connections"] == []

    # Capture fallback: explicit togetherness phrasing -> 1 connection
    cap_tog = client.post("/api/entries/capture", data={
        "entry_date": "2026-11-19",
        "text": "Abends zusammen mit Mia und Ben gegessen.",
    }).json()
    assert len(cap_tog["draft"]["person_connections"]) == 1

    # Confirm entry with explicit person_connections + manual connection + shared win
    client.post("/api/entries/2026-11-19/confirm", json={
        "prose": "Abends zusammen mit Mia und Ben gegessen.",
        "title": "Abendessen",
        "mood": 8,
        "energy": 8,
        "people": [
            {"name": "Mia", "matched_person_id": p1["id"], "kind": "persönlich", "summary": "Essen", "vibe": 1},
            {"name": "Ben", "matched_person_id": p2["id"], "kind": "persönlich", "summary": "Essen", "vibe": 1},
        ],
        "person_connections": [
            {"person_a": "Mia", "person_b": "Ben", "context": "Zusammen gegessen"}
        ],
    })
    client.post("/api/people/connections", json={
        "person_a_id": p1["id"],
        "person_b_id": p3["id"],
        "context": "Projektteam",
    })
    client.post("/api/wins", json={
        "title": "Gemeinsamer Ausflug",
        "win_date": "2026-11-20",
        "person_ids": [p1["id"], p2["id"]],
    })

    net = client.get("/api/people/network")
    assert net.status_code == 200
    data = net.json()
    assert len(data["links"]) == 2
    mia_ben = next(l for l in data["links"] if {l["source"], l["target"]} == {p1["id"], p2["id"]})
    assert mia_ben["shared_occasions"] == 1
    assert mia_ben["shared_wins"] == 1
    assert mia_ben["weight"] == 3
    assert "Zusammen gegessen" in mia_ben["contexts"]

    mia_sam = next(l for l in data["links"] if {l["source"], l["target"]} == {p1["id"], p3["id"]})
    assert mia_sam["contexts"] == ["Projektteam"]

    # Delete manual connection Mia <-> Sam
    del_conn = client.delete(f"/api/people/connections?person_a_id={p1['id']}&person_b_id={p3['id']}")
    assert del_conn.status_code == 200
    net_after_conn = client.get("/api/people/network").json()
    assert len(net_after_conn["links"]) == 1

    # Delete Ben removes node & edge cleanly
    del_res = client.delete(f"/api/people/{p2['id']}")
    assert del_res.status_code == 200
    net2 = client.get("/api/people/network").json()
    assert len(net2["nodes"]) == 2
    assert net2["links"] == []


def test_kanban_done_clones_and_attaches_to_day(client):
    board = client.get("/api/kanban/board")
    assert board.status_code == 200
    labels = board.json()["labels"]
    assert len(labels) >= 8
    mobile_lbl = next(l for l in labels if l["name"] == "Mobile Comp")

    # Create a card in in_progress
    created = client.post("/api/kanban/cards", json={
        "title": "Push Nachrichten anfangen",
        "status": "in_progress",
        "label_id": mobile_lbl["id"],
    }).json()
    assert created["status"] == "in_progress"
    assert created["done_date"] is None

    # Move to done -> sets done_date & clones into todo with same label
    today_str = date.today().isoformat()
    moved = client.patch(f"/api/kanban/cards/{created['id']}", json={
        "status": "done",
        "auto_clone": True,
    })
    assert moved.status_code == 200
    mdata = moved.json()
    assert mdata["card"]["status"] == "done"
    assert mdata["card"]["done_date"] == today_str
    assert mdata["cloned_card"] is not None
    assert mdata["cloned_card"]["status"] == "todo"
    assert mdata["cloned_card"]["label_id"] == mobile_lbl["id"]

    # Entry endpoint exposes done_tasks even before an entry is written
    entry = client.get(f"/api/entries/{today_str}").json()
    assert len(entry["done_tasks"]) == 1
    assert entry["done_tasks"][0]["title"] == "Push Nachrichten anfangen"
    assert entry["done_tasks"][0]["label_name"] == "Mobile Comp"

    # Capture fallback considers done_tasks in highlights & mood
    cap = client.post("/api/entries/capture", data={
        "entry_date": today_str,
        "text": "Heute konzentriert gearbeitet.",
    }).json()
    assert any("Push Nachrichten anfangen" in h for h in cap["draft"]["highlights"])
    assert cap["draft"]["mood"] >= 7


def test_patch_entry_full_edit_and_addendum_preserves_edits(client, test_session):
    from app.config import settings

    g1 = client.post("/api/goals", json={
        "title": "Lesen",
        "emoji": "📚",
        "kind": "hours",
        "target_per_week": 5,
    }).json()
    g2 = client.post("/api/goals", json={
        "title": "Laufen",
        "emoji": "🏃",
        "kind": "count",
        "target_per_week": 3,
    }).json()
    p_existing = client.post("/api/people", json={"name": "Lena", "circle": "Enge Freunde"}).json()

    entry_dt = date.today().isoformat()
    month_str = entry_dt[:7]

    # Initial capture + confirm
    cap = client.post("/api/entries/capture", data={
        "entry_date": entry_dt,
        "text": "Erste Version vom Tag.",
    })
    assert cap.status_code == 200

    conf = client.post(f"/api/entries/{entry_dt}/confirm", json={
        "prose": "Erste Version vom Tag.",
        "title": "Erster Titel",
        "mood": 6,
        "energy": 6,
        "sleep_hours": 7.0,
        "emotions": ["ruhig"],
        "highlights": ["Kaffee"],
        "lowlights": ["Regen"],
        "goal_logs": [{"goal_id": g1["goal_id"], "hours": 1.0}],
        "people": [{"name": "Lena", "matched_person_id": p_existing["id"], "kind": "Call", "summary": "Kurz telefoniert", "vibe": 1}],
    })
    assert conf.status_code == 200

    # Attach fake audio clip in DB + media dir to verify deletion
    audio_dir = settings.media_path / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    clip_file = audio_dir / "clip_test.webm"
    clip_file.write_bytes(b"fake-audio")
    db_entry = test_session.get(EntryEntity, entry_dt)
    db_entry.audio_clips_json = json.dumps([
        {"id": "clip-1", "path": "audio/clip_test.webm", "duration_s": 12, "mime": "audio/webm"}
    ])
    test_session.commit()

    # Full PATCH edit (all fields + new person + clip deletion)
    patched = client.patch(f"/api/entries/{entry_dt}", json={
        "title": "Bearbeiteter Titel",
        "prose": "Komplett überarbeitete Prosa mit wichtigen Details.",
        "raw_transcript": "Korrigiertes Original-Transkript.",
        "mood": 9,
        "energy": 8,
        "sleep_hours": 8.5,
        "emotions": ["stolz", "dankbar"],
        "highlights": ["Toller Lauf", "Gutes Gespräch"],
        "lowlights": ["Wenig Zeit"],
        "goal_logs": [{"goal_id": g2["goal_id"], "count": 1, "note": "8km"}],
        "people": [
            {"name": "Lena", "matched_person_id": p_existing["id"], "kind": "persönlich", "summary": "Spaziergang", "vibe": 1},
            {"name": "Jonas", "circle": "Freunde", "kind": "Nachricht", "summary": "Kurz geschrieben", "vibe": 0, "create_if_new": True},
        ],
        "delete_audio_clip_ids": ["clip-1"],
    })
    assert patched.status_code == 200
    pdata = patched.json()
    assert pdata["title"] == "Bearbeiteter Titel"
    assert pdata["prose"] == "Komplett überarbeitete Prosa mit wichtigen Details."
    assert pdata["raw_transcript"] == "Korrigiertes Original-Transkript."
    assert pdata["mood"] == 9
    assert pdata["energy"] == 8
    assert pdata["sleep_hours"] == 8.5
    assert pdata["emotions"] == ["stolz", "dankbar"]
    assert pdata["highlights"] == ["Toller Lauf", "Gutes Gespräch"]
    assert pdata["lowlights"] == ["Wenig Zeit"]
    assert pdata["audio_clips"] == []
    assert not clip_file.exists()
    assert len(pdata["goal_logs"]) == 1
    assert pdata["goal_logs"][0]["goal_id"] == g2["goal_id"]
    assert pdata["goal_logs"][0]["title"] == "Laufen"
    assert len(pdata["interactions"]) == 2
    assert {i["name"] for i in pdata["interactions"]} == {"Lena", "Jonas"}

    # Verify calendar reflects updated mood, goal, and people
    cal = client.get(f"/api/calendar?month={month_str}").json()
    day_row = next(d for d in cal["days"] if d["date"] == entry_dt)
    assert day_row["title"] == "Bearbeiteter Titel"
    assert day_row["mood"] == 9
    assert day_row["goals"][0]["goal_id"] == g2["goal_id"]
    assert {p["name"] for p in day_row["people"]} == {"Lena", "Jonas"}

    # Verify clear_sleep_hours resets sleep_hours to None
    cleared = client.patch(f"/api/entries/{entry_dt}", json={"clear_sleep_hours": True}).json()
    assert cleared["sleep_hours"] is None

    # Verify addendum capture preserves manually edited prose instead of stale draft
    addendum = client.post("/api/entries/capture", data={
        "entry_date": entry_dt,
        "mode": "addendum",
        "text": "Abends noch kurz gelesen.",
    })
    assert addendum.status_code == 200
    merged_draft = addendum.json()["draft"]
    assert "Komplett überarbeitete Prosa mit wichtigen Details." in merged_draft["prose"]
    assert "Abends noch kurz gelesen." in merged_draft["prose"]

    # Delete entry cleanly
    del_res = client.delete(f"/api/entries/{entry_dt}")
    assert del_res.status_code == 200
    assert client.get(f"/api/entries/{entry_dt}").json()["exists"] is False


def test_kanban_archive_reorder_and_no_clone_on_false(client, test_session):
    today_str = date.today().isoformat()
    yesterday_str = (date.today() - timedelta(days=1)).isoformat()

    # Insert an older done card directly -> should count toward archived_done_count, not done_today_count
    test_session.add(KanbanCardEntity(title="Alte Aufgabe", status="done", done_date=yesterday_str, position=0))
    test_session.commit()

    c1 = client.post("/api/kanban/cards", json={"title": "Erste Todo", "status": "todo"}).json()
    c2 = client.post("/api/kanban/cards", json={"title": "Zweite Todo", "status": "todo"}).json()

    board = client.get("/api/kanban/board").json()
    assert board["today"] == today_str
    assert board["done_today_count"] == 0
    assert board["archived_done_count"] == 1

    # Reorder vertically within todo (c2 before c1)
    reorder_res = client.post("/api/kanban/cards/reorder", json={
        "updates": [
            {"id": c2["id"], "status": "todo", "position": 0},
            {"id": c1["id"], "status": "todo", "position": 1},
        ],
        "auto_clone": False,
    })
    assert reorder_res.status_code == 200
    todo_cards = [c for c in client.get("/api/kanban/board").json()["cards"] if c["status"] == "todo"]
    assert [c["id"] for c in todo_cards] == [c2["id"], c1["id"]]

    # Move c1 to done with auto_clone=False -> NO cloned card created (cancel-safe flow)
    moved = client.patch(f"/api/kanban/cards/{c1['id']}", json={"status": "done", "auto_clone": False}).json()
    assert moved["card"]["status"] == "done"
    assert moved["card"]["done_date"] == today_str
    assert moved["cloned_card"] is None

    board2 = client.get("/api/kanban/board").json()
    assert board2["done_today_count"] == 1
    assert board2["archived_done_count"] == 1
    assert len([c for c in board2["cards"] if c["status"] == "todo"]) == 1


def test_async_audio_capture_passes_done_tickets_and_optional_review(client, test_session, monkeypatch):
    from app.rag.capture import CaptureResult, WinCandidateDraft, _build_context_block
    from app.api import routes as api_routes

    today_str = date.today().isoformat()
    month_str = today_str[:7]

    # Create a Kanban ticket completed today (with description!)
    lbl = client.post("/api/kanban/labels", json={"name": "Bachelor", "color": "#ef4444"}).json()
    card = client.post(
        "/api/kanban/cards",
        json={
            "title": "Kapitel 3 fertig schreiben",
            "description": "Evaluation + Diagramme sauber formuliert",
            "status": "done",
            "label_id": lbl["id"],
            "done_date": today_str,
        },
    ).json()
    assert card["done_date"] == today_str

    # Verify _build_context_block includes ticket description
    done_tasks = api_routes._get_done_tasks_for_date(test_session, today_str)
    ctx_str = _build_context_block(today_str, [], [], [], done_tasks=done_tasks)
    assert "Kapitel 3 fertig schreiben" in ctx_str
    assert "Evaluation + Diagramme sauber formuliert" in ctx_str

    captured_calls = []

    def fake_capture_entry(**kwargs):
        captured_calls.append(("capture", kwargs.get("done_tasks")))
        return (
            CaptureResult(
                transcript="Heute Kapitel 3 fertig geschrieben, lief richtig gut.",
                prose="Ich habe heute Kapitel 3 fertig geschrieben – es lief richtig gut.",
                title="Kapitel 3 abgeschlossen",
                mood=9,
                energy=8,
                highlights=["Kapitel 3 fertig geschrieben"],
                win_candidates=[
                    WinCandidateDraft(
                        title="Kapitel 3 der Bachelorarbeit fertig",
                        description="Evaluation und Diagramme stehen.",
                        category="Uni",
                        size="big",
                        emoji="🎓",
                    )
                ],
                followup_questions=["Wie feierst du den Meilenstein?"],
            ),
            None,
        )

    def fake_merge_addendum(**kwargs):
        captured_calls.append(("addendum", kwargs.get("done_tasks")))
        prev = kwargs["existing_draft"]
        return CaptureResult(
            transcript=f"{prev.transcript}\n\nAbends noch entspannt spazieren gewesen.",
            prose=f"{prev.prose}\n\nAbends war ich noch entspannt spazieren.",
            title="Kapitel 3 & Abendspaziergang",
            mood=9,
            energy=7,
            highlights=["Kapitel 3 fertig geschrieben", "Abendspaziergang"],
            win_candidates=[],
            followup_questions=[],
        )

    monkeypatch.setattr(api_routes, "capture_entry", fake_capture_entry)
    monkeypatch.setattr(api_routes, "merge_addendum", fake_merge_addendum)

    # 1. Upload first audio -> returns 202 and runs background job
    resp1 = client.post(
        "/api/entries/capture-audio",
        data={"entry_date": today_str, "audio_seconds": "180"},
        files={"audio_file": ("memo1.webm", b"fake-webm-audio-1", "audio/webm")},
    )
    assert resp1.status_code == 202
    job1_id = resp1.json()["job"]["id"]
    assert job1_id is not None

    # Done tickets (with description) were passed to Gemini
    assert len(captured_calls) == 1
    assert captured_calls[0][0] == "capture"
    assert any(
        t["title"] == "Kapitel 3 fertig schreiben" and "Diagramme" in t["description"]
        for t in captured_calls[0][1]
    )

    # Entry is IMMEDIATELY confirmed (visible in calendar!) with review_pending=True
    entry = client.get(f"/api/entries/{today_str}").json()
    assert entry["exists"] is True
    assert entry["status"] == "confirmed"
    assert entry["review_pending"] is True
    assert len(entry["pending_draft"]["win_candidates"]) == 1
    assert len(entry["audio_clips"]) == 1

    cal = client.get(f"/api/calendar?month={month_str}").json()
    day_entry = next(d for d in cal["days"] if d["date"] == today_str)
    assert day_entry["has_entry"] is True

    # 2. Upload second audio on same day -> runs merge_addendum and preserves unreviewed win candidate
    resp2 = client.post(
        "/api/entries/capture-audio",
        data={"entry_date": today_str, "audio_seconds": "180"},
        files={"audio_file": ("memo2.webm", b"fake-webm-audio-2", "audio/webm")},
    )
    assert resp2.status_code == 202
    assert len(captured_calls) == 2
    assert captured_calls[1][0] == "addendum"

    entry2 = client.get(f"/api/entries/{today_str}").json()
    assert len(entry2["audio_clips"]) == 2
    assert "Abendspaziergang" in entry2["title"]
    assert entry2["review_pending"] is True
    assert len(entry2["pending_draft"]["win_candidates"]) == 1  # Preserved from Audio #1!

    # 3. Global audio-jobs endpoint lists the pending review
    jobs_overview = client.get("/api/audio-jobs").json()
    assert jobs_overview["active_count"] == 0
    assert any(r["entry_date"] == today_str and r["win_candidates_count"] == 1 for r in jobs_overview["pending_reviews"])

    # 4. Dismissing review keeps the saved entry intact without adding wins
    dismiss = client.post(f"/api/entries/{today_str}/dismiss-review")
    assert dismiss.status_code == 200
    entry3 = client.get(f"/api/entries/{today_str}").json()
    assert entry3["status"] == "confirmed"
    assert entry3["review_pending"] is False
    assert entry3["pending_draft"] is None
    assert client.get("/api/wins").json()["wins"] == []


def test_async_audio_error_preserves_file_and_allows_retry(client, monkeypatch):
    from app.rag.capture import CaptureResult
    from app.api import routes as api_routes

    entry_dt = "2026-11-25"
    should_fail = {"flag": True}

    def flaky_capture(**kwargs):
        if should_fail["flag"]:
            raise RuntimeError("Temporärer Gemini-Fehler")
        return (
            CaptureResult(
                transcript="Retry hat geklappt.",
                prose="Die erneute Verarbeitung hat problemlos geklappt.",
                title="Retry erfolgreich",
                mood=8,
                energy=7,
            ),
            None,
        )

    monkeypatch.setattr(api_routes, "capture_entry", flaky_capture)

    resp = client.post(
        "/api/entries/capture-audio",
        data={"entry_date": entry_dt, "audio_seconds": "95"},
        files={"audio_file": ("memo.webm", b"saved-audio-bytes", "audio/webm")},
    )
    assert resp.status_code == 202
    job_id = resp.json()["job"]["id"]

    # Audio is still playable & job is in error state
    day_state = client.get(f"/api/entries/{entry_dt}").json()
    assert day_state["exists"] is False
    assert len(day_state["audio_jobs"]) == 1
    assert day_state["audio_jobs"][0]["status"] == "error"
    assert "Temporärer Gemini-Fehler" in day_state["audio_jobs"][0]["error_message"]
    assert client.get(f"/api/media/{day_state['audio_jobs'][0]['audio_path']}").status_code == 200

    # Retry succeeds
    should_fail["flag"] = False
    retry_res = client.post(f"/api/audio-jobs/{job_id}/retry")
    assert retry_res.status_code == 200

    day_after = client.get(f"/api/entries/{entry_dt}").json()
    assert day_after["exists"] is True
    assert day_after["title"] == "Retry erfolgreich"
    assert day_after["review_pending"] is True
    assert day_after["audio_jobs"][0]["status"] == "done"


def test_compress_audio_clip_fallback_and_ffmpeg_args(tmp_path, monkeypatch):
    from app import media as media_mod
    from app.config import settings

    monkeypatch.setattr(settings, "MEDIA_DIR", str(tmp_path / "media"))
    settings.media_path.mkdir(parents=True, exist_ok=True)
    clip = media_mod.save_audio_clip("2026-11-29", b"raw-webm-data", "audio/webm", 180.0)

    # 1. Without ffmpeg -> graceful fallback to original
    monkeypatch.setattr(media_mod.shutil, "which", lambda _name: None)
    res_fallback = media_mod.compress_audio_clip(clip["path"], "audio/webm", 180.0)
    assert res_fallback["compressed"] is False
    assert res_fallback["path"] == clip["path"]

    # 2. With ffmpeg -> invokes 24k mono AAC +faststart and replaces original with .m4a
    captured_cmd = {}

    def fake_run(cmd, **kwargs):
        captured_cmd["cmd"] = cmd
        out_path = cmd[-1]
        from pathlib import Path
        Path(out_path).write_bytes(b"compressed-m4a")

        class _P:
            returncode = 0
            stderr = b""
            stdout = ""

        return _P()

    monkeypatch.setattr(media_mod.shutil, "which", lambda name: "/usr/bin/ffmpeg" if name == "ffmpeg" else None)
    monkeypatch.setattr(media_mod.subprocess, "run", fake_run)

    res_comp = media_mod.compress_audio_clip(clip["path"], "audio/webm", 180.0)
    assert res_comp["compressed"] is True
    assert res_comp["mime"] == "audio/mp4"
    assert res_comp["path"].endswith(".m4a")
    assert "-ac" in captured_cmd["cmd"] and "1" in captured_cmd["cmd"]
    assert "-b:a" in captured_cmd["cmd"] and "24k" in captured_cmd["cmd"]
    assert "+faststart" in captured_cmd["cmd"]
    assert media_mod.resolve_media_path(res_comp["path"]).exists()
    assert not media_mod.resolve_media_path(clip["path"]).exists()


def test_kanban_duration_assignment_and_settings(client):
    # 1. Board returns default duration settings: 1h default + 0.5h & 2.5h options
    board = client.get("/api/kanban/board")
    assert board.status_code == 200
    data = board.json()
    assert data["duration_settings"]["default_duration_hours"] == 1.0
    assert data["duration_settings"]["duration_options"] == [0.5, 1.0, 2.5]

    # 2. Creating a card without duration assigns the default (1.0h)
    c1 = client.post("/api/kanban/cards", json={"title": "Standard-Aufgabe"}).json()
    assert c1["duration_hours"] == 1.0

    # 3. Creating a card with explicit duration (2.5h) persists it
    c2 = client.post("/api/kanban/cards", json={"title": "Tiefe Projektarbeit", "duration_hours": 2.5}).json()
    assert c2["duration_hours"] == 2.5

    # 4. Quick duration update via PATCH works
    patched = client.patch(f"/api/kanban/cards/{c1['id']}", json={"duration_hours": 0.5})
    assert patched.status_code == 200
    assert patched.json()["card"]["duration_hours"] == 0.5

    # 5. Moving cards to done reflects done_today_hours on board
    client.patch(f"/api/kanban/cards/{c1['id']}", json={"status": "done", "auto_clone": False})
    client.patch(f"/api/kanban/cards/{c2['id']}", json={"status": "done", "auto_clone": False})
    board_after = client.get("/api/kanban/board").json()
    assert board_after["done_today_count"] == 2
    assert board_after["done_today_hours"] == 3.0

    # 6. Customizing the 3 preset durations & default persists and applies to new cards
    upd = client.patch("/api/kanban/settings", json={
        "default_duration_hours": 1.5,
        "duration_options": [0.5, 1.5, 3.0],
    })
    assert upd.status_code == 200
    assert upd.json() == {"default_duration_hours": 1.5, "duration_options": [0.5, 1.5, 3.0]}

    c3 = client.post("/api/kanban/cards", json={"title": "Nach neuem Standard"}).json()
    assert c3["duration_hours"] == 1.5

    # 7. Assistant fallback parses duration mentions (e.g. "zweieinhalb Stunden")
    cmd = client.post("/api/kanban/assistant", data={"text": "Neues Todo: Klausur üben zweieinhalb Stunden"})
    assert cmd.status_code == 200
    actions = cmd.json()["actions"]
    assert len(actions) == 1
    assert actions[0]["duration_hours"] == 2.5

    # 8. Categories (labels) can be renamed/recolored and deleted without re-seeding
    lbl = client.post("/api/kanban/labels", json={"name": "Haushalt", "color": "#38bdf8"}).json()
    upd_lbl = client.patch(f"/api/kanban/labels/{lbl['id']}", json={"name": "Zuhause", "color": "#10b981"})
    assert upd_lbl.status_code == 200
    assert upd_lbl.json()["name"] == "Zuhause"
    assert upd_lbl.json()["color"] == "#10b981"

    del_lbl = client.delete(f"/api/kanban/labels/{lbl['id']}")
    assert del_lbl.status_code == 200
    remaining_ids = [l["id"] for l in client.get("/api/kanban/board").json()["labels"]]
    assert lbl["id"] not in remaining_ids


def test_family_auto_connect_and_vision_board_image_flow(client):
    # 1. Family auto-connect links sisters & parents in circle "Familie" without duplicates
    p1 = client.post("/api/people", json={"name": "Mama", "circle": "Familie"}).json()
    p2 = client.post("/api/people", json={"name": "Papa", "circle": "Familie"}).json()
    p3 = client.post("/api/people", json={"name": "Schwester", "circle": "Familie"}).json()
    client.post("/api/people", json={"name": "Alex", "circle": "Freunde"})

    fam1 = client.post("/api/people/connections/family")
    assert fam1.status_code == 200
    assert fam1.json()["created"] == 3  # 3 pairs among 3 family members

    fam2 = client.post("/api/people/connections/family")
    assert fam2.status_code == 200
    assert fam2.json()["created"] == 0  # idempotent

    net = client.get("/api/people/network").json()
    assert len(net["links"]) == 3

    # 2. Vision Board image upload + manual item + achieve toggle
    import io
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (600, 400), color=(30, 80, 140)).save(buf, format="PNG")
    img_bytes = buf.getvalue()

    insp = client.post("/api/vision-boards/inspect", files={"file": ("vision.png", img_bytes, "image/png")})
    assert insp.status_code == 200
    assert insp.json()["file_type"] == "image"
    assert insp.json()["is_landscape"] is True

    up = client.post(
        "/api/vision-boards",
        data={"year": "2026", "title": "Vision 2026", "rotate": "0", "auto_analyze": "false"},
        files={"file": ("vision.png", img_bytes, "image/png")},
    )
    assert up.status_code == 200
    board = up.json()
    assert board["year"] == 2026
    assert len(board["pages"]) == 1

    add_it = client.post(
        "/api/vision-items",
        json={
            "year": 2026,
            "page_no": 1,
            "title": "Japan-Reise",
            "emoji": "🗾",
            "category": "Persönlich",
            "bbox": {"x": 0.1, "y": 0.1, "w": 0.3, "h": 0.3},
        },
    )
    assert add_it.status_code == 200
    item_id = add_it.json()["items"][0]["id"]

    toggled = client.patch(f"/api/vision-items/{item_id}", json={"is_achieved": True})
    assert toggled.status_code == 200
    assert toggled.json()["items"][0]["is_unlocked"] is True


def test_vision_board_empty_year_metadata_and_upload_carryover(client):
    # 1. Create an empty digital Vision Board with motto for 2027
    empty_res = client.post(
        "/api/vision-boards/empty",
        json={"year": 2027, "title": "Mein 2027", "motto": "Fokus & Balance"},
    )
    assert empty_res.status_code == 200
    b27 = empty_res.json()
    assert b27["year"] == 2027
    assert b27["title"] == "Mein 2027"
    assert b27["motto"] == "Fokus & Balance"
    assert b27["page_count"] == 0

    # 2. Add two digital vision items without bbox across categories
    add1 = client.post(
        "/api/vision-items",
        json={
            "year": 2027,
            "title": "Halbmarathon laufen",
            "description": "Sub 2h schaffen",
            "emoji": "🏃",
            "category": "Sport",
        },
    )
    assert add1.status_code == 200
    item1_id = add1.json()["items"][0]["id"]

    add2 = client.post(
        "/api/vision-items",
        json={
            "year": 2027,
            "title": "Spanisch lernen",
            "emoji": "🗣️",
            "category": "Uni",
        },
    )
    assert add2.status_code == 200

    # Unlock one item and verify summary stats in GET /api/vision-boards
    client.patch(f"/api/vision-items/{item1_id}", json={"is_achieved": True})

    listing = client.get("/api/vision-boards")
    assert listing.status_code == 200
    summary = next(b for b in listing.json()["boards"] if b["year"] == 2027)
    assert summary["motto"] == "Fokus & Balance"
    assert summary["item_count"] == 2
    assert summary["unlocked_count"] == 1
    assert summary["progress_pct"] == 50
    cat_names = {c["category"] for c in summary["categories"]}
    assert cat_names == {"Sport", "Uni"}

    # 3. Update board metadata (title, motto, reflection)
    patched = client.patch(
        "/api/vision-boards/2027",
        json={"title": "Vision 2027 Pro", "motto": "Klarheit & Energie", "reflection": "Starker Start!"},
    )
    assert patched.status_code == 200
    assert patched.json()["title"] == "Vision 2027 Pro"
    assert patched.json()["motto"] == "Klarheit & Energie"
    assert patched.json()["reflection"] == "Starker Start!"

    # 4. Upload an image to the existing empty board and verify digital items are preserved
    import io
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (600, 400), color=(40, 90, 120)).save(buf, format="PNG")
    up = client.post(
        "/api/vision-boards",
        data={"year": "2027", "title": "", "motto": "", "rotate": "0", "auto_analyze": "false"},
        files={"file": ("vision2027.png", buf.getvalue(), "image/png")},
    )
    assert up.status_code == 200
    after = up.json()
    assert after["page_count"] == 1
    assert after["motto"] == "Klarheit & Energie"
    assert after["stats"]["total"] == 2
    assert after["stats"]["unlocked"] == 1
    assert after["stats"]["progress_pct"] == 50


def test_vision_board_carry_over_open_items_only(client):
    client.post("/api/vision-boards/empty", json={"year": 2026, "title": "Vision 2026"})
    r1 = client.post(
        "/api/vision-items",
        json={"year": 2026, "title": "Marathon finishen", "emoji": "🏃", "category": "Sport"},
    )
    r2 = client.post(
        "/api/vision-items",
        json={"year": 2026, "title": "Japan besuchen", "emoji": "🗾", "category": "Reisen"},
    )
    assert r1.status_code == 200 and r2.status_code == 200
    items_2026 = r2.json()["items"]
    marathon_id = next(i["id"] for i in items_2026 if i["title"] == "Marathon finishen")
    client.patch(f"/api/vision-items/{marathon_id}", json={"is_achieved": True})

    # First carry-over moves only the open item ("Japan besuchen")
    co1 = client.post("/api/vision-boards/2026/carry-over", json={"target_year": 2027})
    assert co1.status_code == 200
    assert co1.json()["copied_count"] == 1
    assert co1.json()["skipped_count"] == 0
    titles_2027 = [i["title"] for i in co1.json()["board"]["items"]]
    assert titles_2027 == ["Japan besuchen"]

    # Second carry-over is idempotent (skips duplicate title)
    co2 = client.post("/api/vision-boards/2026/carry-over", json={"target_year": 2027})
    assert co2.status_code == 200
    assert co2.json()["copied_count"] == 0
    assert co2.json()["skipped_count"] == 1


def test_web_push_subscription_settings_and_rfc8291_encryption(client):
    import base64
    import os
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from app.push import encrypt_webpush_payload

    # 1. Initial status exposes VAPID public key
    st0 = client.get("/api/push/status")
    assert st0.status_code == 200
    assert len(st0.json()["vapid_public_key"]) > 50
    assert st0.json()["subscription_count"] == 0

    # 2. Generate realistic UA keypair & auth secret, test RFC 8291 encryption
    ua_priv = ec.generate_private_key(ec.SECP256R1())
    ua_pub_raw = ua_priv.public_key().public_bytes(
        encoding=serialization.Encoding.X962,
        format=serialization.PublicFormat.UncompressedPoint,
    )
    p256dh = base64.urlsafe_b64encode(ua_pub_raw).rstrip(b"=").decode("ascii")
    auth = base64.urlsafe_b64encode(os.urandom(16)).rstrip(b"=").decode("ascii")

    encrypted = encrypt_webpush_payload(b'{"title":"Test","body":"Hallo"}', p256dh, auth)
    assert len(encrypted) > 86 + 16  # 86-byte aes128gcm header + GCM tag + ciphertext

    # 3. Subscribe -> updates count & auto-enables
    sub_res = client.post(
        "/api/push/subscribe",
        json={
            "endpoint": "https://fcm.googleapis.com/fcm/send/example-token-123",
            "p256dh": p256dh,
            "auth": auth,
            "user_agent": "pytest",
        },
    )
    assert sub_res.status_code == 200
    assert sub_res.json()["subscription_count"] == 1
    assert sub_res.json()["enabled"] is True

    # 4. Update reminder settings (valid & invalid time)
    bad = client.patch("/api/push/settings", json={"reminder_time": "25:99"})
    assert bad.status_code == 400
    ok = client.patch(
        "/api/push/settings",
        json={"reminder_time": "21:15", "only_if_no_entry": False},
    )
    assert ok.status_code == 200
    assert ok.json()["reminder_time"] == "21:15"
    assert ok.json()["only_if_no_entry"] is False

    # 5. Unsubscribe removes subscription and disables reminder when none remain
    unsub = client.post(
        "/api/push/unsubscribe",
        json={"endpoint": "https://fcm.googleapis.com/fcm/send/example-token-123"},
    )
    assert unsub.status_code == 200
    assert unsub.json()["subscription_count"] == 0
    assert unsub.json()["enabled"] is False
