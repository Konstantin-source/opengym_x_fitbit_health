from datetime import date, timedelta
import base64
import json
import re

from fastapi.testclient import TestClient
import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from app.api.vault_routes import reset_vault_runtime_state
from app.db.database import get_session
from app.main import app
from app.models.schemas import (
    EntryEntity,
    PersonEntity,
    ProblemMentionEntity,
    ProblemThemeEntity,
)
from app.privacy import Pseudonymizer
from app.rag.problems import (
    CATEGORY_COLORS,
    compute_theme_visual_metrics,
    decompose_problem_theme,
    extract_problems_from_entry,
)


@pytest.fixture()
def test_session(tmp_path):
    db_file = tmp_path / "test_vault.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


@pytest.fixture()
def client(test_session, tmp_path, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "MEDIA_DIR", str(tmp_path / "media"))
    monkeypatch.setattr(settings, "GEMINI_API_KEY", None)
    settings.media_path.mkdir(parents=True, exist_ok=True)
    reset_vault_runtime_state()

    def override_get_session():
        yield test_session

    app.dependency_overrides[get_session] = override_get_session
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    reset_vault_runtime_state()


def test_text_capture_sets_confirmed_and_appears_in_calendar(client):
    today_str = date.today().isoformat()
    month_str = today_str[:7]

    cap = client.post(
        "/api/entries/capture",
        data={
            "entry_date": today_str,
            "text": "Heute einen ruhigen Spaziergang gemacht und viel geschafft.",
        },
    )
    assert cap.status_code == 200

    entry = client.get(f"/api/entries/{today_str}")
    assert entry.status_code == 200
    entry_data = entry.json()
    assert entry_data["exists"] is True
    assert entry_data["status"] == "confirmed"

    cal = client.get(f"/api/calendar?month={month_str}")
    assert cal.status_code == 200
    day_entry = next(d for d in cal.json()["days"] if d["date"] == today_str)
    assert day_entry["has_entry"] is True


def test_pseudonymizer_anonymize_and_deanonymize():
    people = [
        {"id": 1, "name": "Alexander Weber", "aliases": ["Alex", "Ali"]},
        {"id": 2, "name": "Mia", "aliases": ["Mimi"]},
    ]
    sensitive_terms = ["Projekt Phönix", "Phönix", "A"]  # "A" (<2 chars) must be ignored

    pseudo = Pseudonymizer(people=people, sensitive_terms=sensitive_terms)
    original = (
        "Am 2026-12-14 mit Alex und Alexander Weber über Projekt Phönix gesprochen. "
        "Mimi schickte eine Mail an alex.weber@example.com oder rief +49 170 1234567 an. "
        "Auch Alexanderplatz und Phönixsee wurden erwähnt."
    )
    anon = pseudo.anonymize(original)

    # People + aliases mapped consistently to same [PERSON_k], longest-first
    assert re.search(r"(?<!\w)(?:Alexander Weber|Alex|Mimi)(?!\w)", anon) is None
    assert "mit [PERSON_1] und [PERSON_1]" in anon
    assert "[PERSON_2]" in anon
    # Word boundaries respected (Alexanderplatz / Phönixsee untouched, "A" ignored)
    assert "Alexanderplatz" in anon
    assert "Phönixsee" in anon
    assert "Am 2026-12-14" in anon  # ISO date not mistaken for phone number
    # Custom sensitive terms, email, phone scrubbed
    assert "Projekt Phönix" not in anon
    assert "[PRIVAT_1]" in anon
    assert "alex.weber@example.com" not in anon
    assert "[EMAIL_1]" in anon
    assert "1234567" not in anon
    assert "[TELEFON_1]" in anon

    restored = pseudo.deanonymize(anon)
    # Alias "Alex" and "Mimi" restore to canonical names "Alexander Weber" and "Mia"
    assert "Alexander Weber" in restored
    assert "Mia" in restored
    assert "Projekt Phönix" in restored
    assert "alex.weber@example.com" in restored
    assert "+49 170 1234567" in restored

    nested = pseudo.deanonymize_obj(
        {
            "title": "Konflikt mit [PERSON_1]",
            "items": ["[PRIVAT_1]", {"contact": "[PERSON_2]"}],
        }
    )
    assert nested["title"] == "Konflikt mit Alexander Weber"
    assert nested["items"][0] == "Projekt Phönix"
    assert nested["items"][1]["contact"] == "Mia"

    st = pseudo.stats()
    assert st["people_count"] == 2
    assert st["sensitive_terms_count"] == 2
    assert st["emails_scrubbed"] == 1
    assert st["phones_scrubbed"] == 1
    assert st["total_replacements"] >= 6


def test_vault_pin_auth_lock_cooldown_and_webauthn(client):
    # Initially unconfigured
    st0 = client.get("/api/vault/status").json()
    assert st0["configured"] is False
    assert st0["unlocked"] is False

    # Protected routes fail with 401 when locked
    assert client.get("/api/vault/themes").status_code == 401
    assert client.get("/api/vault/settings").status_code == 401
    assert client.post("/api/vault/notes", json={"text": "Geheim"}).status_code == 401

    # Setup PIN (too short fails)
    bad_setup = client.post("/api/vault/setup", json={"pin": "12"})
    assert bad_setup.status_code == 400

    setup = client.post(
        "/api/vault/setup",
        json={"pin": "2580", "sensitive_terms": ["Therapie", "Projekt X"]},
    )
    assert setup.status_code == 200
    token = setup.json()["token"]
    assert token

    # Status with token shows unlocked
    st1 = client.get("/api/vault/status", headers={"X-Vault-Token": token}).json()
    assert st1["configured"] is True
    assert st1["unlocked"] is True

    # Lock invalidates token
    lock_res = client.post("/api/vault/lock", headers={"X-Vault-Token": token})
    assert lock_res.status_code == 200
    assert client.get("/api/vault/themes", headers={"X-Vault-Token": token}).status_code == 401

    # 5 failed PIN attempts trigger 30s cooldown (429 on subsequent attempt)
    for _ in range(5):
        r = client.post("/api/vault/unlock", json={"pin": "9999"})
        assert r.status_code == 401
    cooldown_res = client.post("/api/vault/unlock", json={"pin": "2580"})
    assert cooldown_res.status_code == 429

    # Reset cooldown to test normal unlock + WebAuthn flow
    reset_vault_runtime_state()
    unlock = client.post("/api/vault/unlock", json={"pin": "2580"})
    assert unlock.status_code == 200
    token2 = unlock.json()["token"]
    headers = {"X-Vault-Token": token2}

    # WebAuthn challenge + register
    ch_reg = client.post("/api/vault/webauthn/challenge", json={"purpose": "register"})
    assert ch_reg.status_code == 200
    reg_challenge = ch_reg.json()["challenge"]

    reg = client.post(
        "/api/vault/webauthn/register",
        headers=headers,
        json={
            "id": "cred-abc-123",
            "label": "Windows Hello",
            "challenge": reg_challenge,
            "transports": ["internal"],
        },
    )
    assert reg.status_code == 200
    assert len(reg.json()["credentials"]) == 1

    # Lock and unlock via WebAuthn challenge + verify
    client.post("/api/vault/lock", headers=headers)
    assert client.get("/api/vault/themes", headers=headers).status_code == 401

    ch_ver = client.post("/api/vault/webauthn/challenge", json={"purpose": "verify"})
    assert ch_ver.status_code == 200
    ver_challenge = ch_ver.json()["challenge"]
    assert ch_ver.json()["allow_credentials"][0]["id"] == "cred-abc-123"

    client_data_b64 = (
        base64.urlsafe_b64encode(
            json.dumps({"type": "webauthn.get", "challenge": ver_challenge}).encode("utf-8")
        )
        .rstrip(b"=")
        .decode("ascii")
    )
    ver = client.post(
        "/api/vault/webauthn/verify",
        json={
            "id": "cred-abc-123",
            "challenge": ver_challenge,
            "client_data_json": client_data_b64,
        },
    )
    assert ver.status_code == 200
    token3 = ver.json()["token"]
    assert client.get("/api/vault/themes", headers={"X-Vault-Token": token3}).status_code == 200

    # Delete WebAuthn credential
    del_cred = client.delete("/api/vault/webauthn/cred-abc-123", headers={"X-Vault-Token": token3})
    assert del_cred.status_code == 200
    assert del_cred.json()["credentials"] == []


def test_problem_extraction_offline_fallback_and_visual_decay(test_session, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "GEMINI_API_KEY", None)

    today_str = date.today().isoformat()
    people = [{"id": 1, "name": "Lukas", "aliases": ["Luki"]}]
    extracted = extract_problems_from_entry(
        entry_date=today_str,
        text="Auf der Arbeit enorme Deadline und Überstunden gehabt. Mit Luki gab es einen heftigen Streit.",
        existing_themes=[],
        people=people,
        sensitive_terms=["Geheimprojekt"],
        session=test_session,
        source="journal",
    )
    assert len(extracted) >= 1
    assert any("Lukas" in item["quote"] for item in extracted)

    themes = list(test_session.exec(select(ProblemThemeEntity)).all())
    assert len(themes) >= 1
    first_theme = themes[0]
    mentions = list(
        test_session.exec(
            select(ProblemMentionEntity).where(ProblemMentionEntity.theme_id == first_theme.id)
        ).all()
    )
    assert len(mentions) >= 1

    # Decompose offline fallback
    decomp = decompose_problem_theme(
        theme=first_theme,
        mentions=mentions,
        people=people,
        sensitive_terms=["Geheimprojekt"],
        session=test_session,
    )
    assert len(decomp.sub_factors) >= 2
    assert len(decomp.thinking_directions) >= 2

    # Visual decay metrics bounds and monotonic decay over time / resolved status
    fresh = ProblemThemeEntity(
        title="Aktuelles Thema",
        category="Arbeit & Uni",
        intensity=8.0,
        status="active",
        last_seen_date=today_str,
        mention_count=3,
    )
    old = ProblemThemeEntity(
        title="Altes Thema",
        category="Arbeit & Uni",
        intensity=8.0,
        status="active",
        last_seen_date=(date.today() - timedelta(days=45)).isoformat(),
        mention_count=3,
    )
    resolved = ProblemThemeEntity(
        title="Gelöstes Thema",
        category="Gesundheit",
        intensity=8.0,
        status="resolved",
        last_seen_date=today_str,
        mention_count=3,
    )

    m_fresh = compute_theme_visual_metrics(fresh)
    m_old = compute_theme_visual_metrics(old)
    m_res = compute_theme_visual_metrics(resolved, latest_mention_sentiment="lighter")

    for m in (m_fresh, m_old, m_res):
        assert 0.15 <= m["effective_weight"] <= 1.0
        assert 26 <= m["bubble_radius"] <= 66
        assert 0.28 <= m["bubble_opacity"] <= 1.0
        assert 85 <= m["ring_distance"] <= 275

    assert m_fresh["effective_weight"] > m_old["effective_weight"]
    assert m_fresh["bubble_radius"] > m_old["bubble_radius"]
    assert m_fresh["bubble_opacity"] > m_old["bubble_opacity"]
    assert m_fresh["ring_distance"] < m_old["ring_distance"]
    assert m_fresh["effective_weight"] > m_res["effective_weight"]
    assert CATEGORY_COLORS["Arbeit & Uni"] == "#38bdf8"


def test_vault_backfill_themes_crud_and_strict_encapsulation(client, test_session):
    # Seed confirmed journal entries (one stressful, one positive) + a person
    test_session.add(PersonEntity(name="Jonas", aliases_json='["Joni"]'))
    test_session.add(
        EntryEntity(
            entry_date="2026-12-10",
            title="Schwieriger Arbeitstag",
            prose="Riesiger Stress wegen der Uni Klausur und Angst vor der Deadline. Mit Joni darüber gesprochen.",
            raw_transcript="Riesiger Stress wegen der Uni Klausur.",
            status="confirmed",
        )
    )
    test_session.add(
        EntryEntity(
            entry_date="2026-12-11",
            title="Entspannter Tag",
            prose="Super Wetter, schön gelaufen und lecker gekocht.",
            raw_transcript="Super Wetter.",
            status="confirmed",
        )
    )
    test_session.commit()

    # Setup & unlock vault
    setup = client.post("/api/vault/setup", json={"pin": "4321"})
    assert setup.status_code == 200
    token = setup.json()["token"]
    headers = {"X-Vault-Token": token}

    # Backfill analyzes entries idempotently
    bf1 = client.post("/api/vault/backfill", headers=headers, json={"limit": 10})
    assert bf1.status_code == 200
    bf1_data = bf1.json()
    assert bf1_data["analyzed_count"] == 2
    assert bf1_data["extracted_mentions"] >= 1
    assert bf1_data["themes_total"] >= 1

    # Second backfill skips already analyzed dates
    bf2 = client.post("/api/vault/backfill", headers=headers, json={"limit": 10})
    assert bf2.status_code == 200
    assert bf2.json()["analyzed_count"] == 0

    # List, detail, patch, decompose, notes, delete
    themes_resp = client.get("/api/vault/themes", headers=headers).json()
    assert themes_resp["total"] >= 1
    tid = themes_resp["themes"][0]["id"]

    detail = client.get(f"/api/vault/themes/{tid}", headers=headers)
    assert detail.status_code == 200
    assert len(detail.json()["mentions"]) >= 1

    patched = client.patch(
        f"/api/vault/themes/{tid}",
        headers=headers,
        json={"user_notes": "Eigene Reflexion dazu", "status": "resolved"},
    )
    assert patched.status_code == 200
    assert patched.json()["user_notes"] == "Eigene Reflexion dazu"
    assert patched.json()["status"] == "resolved"

    decomp = client.post(f"/api/vault/themes/{tid}/decompose", headers=headers)
    assert decomp.status_code == 200
    assert len(decomp.json()["decomposition"]["sub_factors"]) >= 2

    note_res = client.post(
        "/api/vault/notes",
        headers=headers,
        json={"text": "Kurze Tresor-Notiz", "theme_id": tid},
    )
    assert note_res.status_code == 200

    # Strict encapsulation: GET /api/entries/{date} exposes NO vault data
    entry_resp = client.get("/api/entries/2026-12-10")
    assert entry_resp.status_code == 200
    entry_json = entry_resp.json()
    serialized_lower = json.dumps(entry_json).lower()
    assert "vault" not in serialized_lower
    assert "problem_themes" not in entry_json
    assert "sub_factors" not in serialized_lower
    assert "eigene reflexion dazu" not in serialized_lower

    # Strict encapsulation: /api/vault/status without token returns only counts, no theme titles or notes
    locked_status = client.get("/api/vault/status").json()
    assert locked_status["unlocked"] is False
    assert locked_status["theme_count"] >= 1
    assert "themes" not in locked_status
    assert "Eigene Reflexion dazu" not in json.dumps(locked_status)
