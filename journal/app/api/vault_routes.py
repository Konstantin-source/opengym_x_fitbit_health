import base64
from datetime import date
import hashlib
import hmac
import json
import math
import secrets
import threading
import time
from typing import Any, Optional

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from app.db.database import get_session
from app.models.schemas import (
    EntryEntity,
    PersonEntity,
    ProblemMentionEntity,
    ProblemThemeEntity,
    VaultConfigEntity,
    utc_now,
)
from app.rag.problems import (
    CATEGORY_COLORS,
    CATEGORY_EMOJIS,
    compute_theme_visual_metrics,
    decompose_problem_theme,
    extract_problems_from_entry,
)

router = APIRouter(prefix="/vault", tags=["vault"])

TOKEN_TTL_SECONDS = 600.0  # 10-minute sliding TTL
WEBAUTHN_CHALLENGE_TTL_SECONDS = 120.0
COOLDOWN_SECONDS = 30.0
MAX_FAILED_ATTEMPTS = 5
PBKDF2_ITERATIONS = 200_000

_state_lock = threading.Lock()
_vault_tokens: dict[str, float] = {}
_webauthn_challenges: dict[str, float] = {}
_failed_attempts: int = 0
_cooldown_until: float = 0.0


def reset_vault_runtime_state() -> None:
    """Clears in-memory vault tokens, challenges, and rate-limit state."""
    global _failed_attempts, _cooldown_until
    with _state_lock:
        _vault_tokens.clear()
        _webauthn_challenges.clear()
        _failed_attempts = 0
        _cooldown_until = 0.0


def _prune_expired_locked(now: float) -> None:
    expired_tokens = [tok for tok, exp in _vault_tokens.items() if exp <= now]
    for tok in expired_tokens:
        del _vault_tokens[tok]
    expired_challenges = [ch for ch, exp in _webauthn_challenges.items() if exp <= now]
    for ch in expired_challenges:
        del _webauthn_challenges[ch]


def _issue_token() -> str:
    token = secrets.token_urlsafe(32)
    now = time.monotonic()
    with _state_lock:
        _prune_expired_locked(now)
        _vault_tokens[token] = now + TOKEN_TTL_SECONDS
    return token


def _is_token_valid(token: Optional[str]) -> bool:
    if not token:
        return False
    now = time.monotonic()
    with _state_lock:
        _prune_expired_locked(now)
        exp = _vault_tokens.get(token)
        if exp is None or exp <= now:
            return False
        _vault_tokens[token] = now + TOKEN_TTL_SECONDS
        return True


def require_vault_unlocked(
    x_vault_token: Optional[str] = Header(default=None, alias="X-Vault-Token"),
) -> str:
    if not _is_token_valid(x_vault_token):
        raise HTTPException(status_code=401, detail="Tresor ist gesperrt oder Sitzung abgelaufen.")
    return x_vault_token  # type: ignore[return-value]


def _hash_pin(pin: str, salt_hex: Optional[str] = None) -> tuple[str, str]:
    salt = salt_hex or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        pin.encode("utf-8"),
        bytes.fromhex(salt),
        PBKDF2_ITERATIONS,
    ).hex()
    return digest, salt


def _verify_pin(pin: str, stored_hash: str, stored_salt: str) -> bool:
    if not stored_hash or not stored_salt:
        return False
    try:
        candidate, _ = _hash_pin(pin, stored_salt)
    except ValueError:
        return False
    return hmac.compare_digest(candidate, stored_hash)


def _get_or_create_config(session: Session) -> VaultConfigEntity:
    cfg = session.get(VaultConfigEntity, 1)
    if cfg is None:
        cfg = VaultConfigEntity(id=1)
        session.add(cfg)
        session.commit()
        session.refresh(cfg)
    return cfg


def _parse_json_list(raw: Optional[str]) -> list[Any]:
    try:
        parsed = json.loads(raw or "[]")
        return parsed if isinstance(parsed, list) else []
    except Exception:
        return []


def _serialize_person_for_privacy(p: PersonEntity) -> dict:
    return {
        "id": p.id,
        "name": p.name,
        "aliases": _parse_json_list(p.aliases_json),
    }


def _serialize_theme(
    t: ProblemThemeEntity,
    latest_sentiment: Optional[str] = None,
) -> dict[str, Any]:
    metrics = compute_theme_visual_metrics(t, latest_mention_sentiment=latest_sentiment)
    return {
        "id": t.id,
        "title": t.title,
        "category": t.category,
        "emoji": t.emoji,
        "color": t.color or CATEGORY_COLORS.get(t.category, "#94a3b8"),
        "summary": t.summary,
        "intensity": t.intensity,
        "status": t.status,
        "sub_factors": _parse_json_list(t.sub_factors_json),
        "suggestions": _parse_json_list(t.suggestions_json),
        "user_notes": t.user_notes,
        "first_seen_date": t.first_seen_date,
        "last_seen_date": t.last_seen_date,
        "mention_count": t.mention_count,
        "created_at": t.created_at.isoformat() if t.created_at else None,
        "updated_at": t.updated_at.isoformat() if t.updated_at else None,
        **metrics,
    }


def _serialize_mention(m: ProblemMentionEntity) -> dict[str, Any]:
    return {
        "id": m.id,
        "theme_id": m.theme_id,
        "entry_date": m.entry_date,
        "quote": m.quote,
        "own_part": m.own_part,
        "intensity": m.intensity,
        "sentiment": m.sentiment,
        "source": m.source,
        "created_at": m.created_at.isoformat() if m.created_at else None,
    }


def _decode_b64url_json(raw: str) -> dict[str, Any]:
    padded = raw + "=" * (-len(raw) % 4)
    decoded = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
    parsed = json.loads(decoded)
    return parsed if isinstance(parsed, dict) else {}


# --- Request Schemas ---

class VaultSetupRequest(BaseModel):
    pin: str
    sensitive_terms: Optional[list[str]] = None
    current_pin: Optional[str] = None


class VaultUnlockRequest(BaseModel):
    pin: str


class WebAuthnChallengeRequest(BaseModel):
    purpose: str = "verify"


class WebAuthnRegisterRequest(BaseModel):
    id: str
    raw_id: Optional[str] = None
    label: str = "Passkey"
    public_key: Optional[str] = None
    client_data_json: Optional[str] = None
    attestation_object: Optional[str] = None
    challenge: Optional[str] = None
    transports: list[str] = Field(default_factory=list)


class WebAuthnVerifyRequest(BaseModel):
    id: Optional[str] = None
    credential_id: Optional[str] = None
    challenge: Optional[str] = None
    client_data_json: Optional[str] = None
    authenticator_data: Optional[str] = None
    signature: Optional[str] = None


class VaultSettingsUpdateRequest(BaseModel):
    sensitive_terms: Optional[list[str]] = None
    new_pin: Optional[str] = None
    current_pin: Optional[str] = None


class ThemeCreateRequest(BaseModel):
    title: str
    category: str = "Sonstiges"
    emoji: Optional[str] = None
    color: Optional[str] = None
    summary: str = ""
    intensity: float = Field(default=5.0, ge=1.0, le=10.0)
    user_notes: str = ""
    first_seen_date: Optional[str] = None


class ThemePatchRequest(BaseModel):
    title: Optional[str] = None
    category: Optional[str] = None
    emoji: Optional[str] = None
    color: Optional[str] = None
    summary: Optional[str] = None
    intensity: Optional[float] = Field(default=None, ge=1.0, le=10.0)
    status: Optional[str] = None
    user_notes: Optional[str] = None
    sub_factors: Optional[list[dict[str, Any]]] = None
    suggestions: Optional[list[dict[str, Any]]] = None


class VaultNoteRequest(BaseModel):
    text: str
    entry_date: Optional[str] = None
    theme_id: Optional[int] = None


class VaultBackfillRequest(BaseModel):
    limit: int = Field(default=30, ge=1, le=365)
    force: bool = False


# --- Auth & Status Endpoints ---

@router.get("/status")
def get_vault_status(
    x_vault_token: Optional[str] = Header(default=None, alias="X-Vault-Token"),
    session: Session = Depends(get_session),
):
    cfg = session.get(VaultConfigEntity, 1)
    configured = bool(cfg and cfg.pin_hash)
    creds = _parse_json_list(cfg.webauthn_credentials_json) if cfg else []
    unlocked = _is_token_valid(x_vault_token) if configured else False
    theme_count = len(list(session.exec(select(ProblemThemeEntity.id)).all()))

    now = time.monotonic()
    with _state_lock:
        cooldown_remaining = max(0, int(math.ceil(_cooldown_until - now))) if _cooldown_until > now else 0

    return {
        "configured": configured,
        "unlocked": unlocked,
        "has_webauthn": len(creds) > 0,
        "webauthn_count": len(creds),
        "cooldown_remaining_s": cooldown_remaining,
        "theme_count": theme_count,
    }


@router.post("/setup")
def setup_vault(
    payload: VaultSetupRequest,
    x_vault_token: Optional[str] = Header(default=None, alias="X-Vault-Token"),
    session: Session = Depends(get_session),
):
    global _failed_attempts, _cooldown_until
    pin = (payload.pin or "").strip()
    if len(pin) < 4 or len(pin) > 64:
        raise HTTPException(status_code=400, detail="PIN muss zwischen 4 und 64 Zeichen lang sein.")

    cfg = _get_or_create_config(session)
    already_configured = bool(cfg.pin_hash)
    if already_configured:
        authorized = _is_token_valid(x_vault_token) or (
            bool(payload.current_pin) and _verify_pin(payload.current_pin or "", cfg.pin_hash, cfg.pin_salt)
        )
        if not authorized:
            raise HTTPException(status_code=409, detail="Tresor ist bereits eingerichtet.")

    pin_hash, pin_salt = _hash_pin(pin)
    cfg.pin_hash = pin_hash
    cfg.pin_salt = pin_salt
    if payload.sensitive_terms is not None:
        cleaned_terms = list(dict.fromkeys(t.strip() for t in payload.sensitive_terms if t and len(t.strip()) >= 2))
        cfg.sensitive_terms_json = json.dumps(cleaned_terms, ensure_ascii=False)
    cfg.updated_at = utc_now()
    session.add(cfg)
    session.commit()

    with _state_lock:
        _failed_attempts = 0
        _cooldown_until = 0.0

    token = _issue_token()
    return {
        "status": "configured",
        "configured": True,
        "unlocked": True,
        "token": token,
        "vault_token": token,
        "expires_in": int(TOKEN_TTL_SECONDS),
    }


@router.post("/unlock")
def unlock_vault(payload: VaultUnlockRequest, session: Session = Depends(get_session)):
    global _failed_attempts, _cooldown_until
    cfg = session.get(VaultConfigEntity, 1)
    if not cfg or not cfg.pin_hash:
        raise HTTPException(status_code=400, detail="Tresor wurde noch nicht eingerichtet.")

    now = time.monotonic()
    with _state_lock:
        if now < _cooldown_until:
            wait_s = max(1, int(math.ceil(_cooldown_until - now)))
            raise HTTPException(
                status_code=429,
                detail=f"Zu viele Fehlversuche. Bitte {wait_s} Sekunden warten.",
            )

    if not _verify_pin((payload.pin or "").strip(), cfg.pin_hash, cfg.pin_salt):
        with _state_lock:
            _failed_attempts += 1
            if _failed_attempts >= MAX_FAILED_ATTEMPTS:
                _cooldown_until = time.monotonic() + COOLDOWN_SECONDS
                _failed_attempts = 0
                raise HTTPException(
                    status_code=401,
                    detail=f"Falscher PIN. {int(COOLDOWN_SECONDS)}s Sperrzeit aktiviert.",
                )
        raise HTTPException(status_code=401, detail="Falscher PIN.")

    with _state_lock:
        _failed_attempts = 0
        _cooldown_until = 0.0

    token = _issue_token()
    return {
        "unlocked": True,
        "token": token,
        "expires_in": int(TOKEN_TTL_SECONDS),
    }


@router.post("/lock")
def lock_vault(x_vault_token: Optional[str] = Header(default=None, alias="X-Vault-Token")):
    with _state_lock:
        if x_vault_token:
            _vault_tokens.pop(x_vault_token, None)
        else:
            _vault_tokens.clear()
    return {"locked": True}


# --- WebAuthn / Passkey Endpoints ---

@router.post("/webauthn/challenge")
def create_webauthn_challenge(
    payload: Optional[WebAuthnChallengeRequest] = None,
    session: Session = Depends(get_session),
):
    challenge = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode("ascii")
    now = time.monotonic()
    with _state_lock:
        _prune_expired_locked(now)
        _webauthn_challenges[challenge] = now + WEBAUTHN_CHALLENGE_TTL_SECONDS

    cfg = session.get(VaultConfigEntity, 1)
    creds = _parse_json_list(cfg.webauthn_credentials_json) if cfg else []
    allow_credentials = [
        {"id": c["id"], "type": "public-key", "transports": c.get("transports", [])}
        for c in creds
        if isinstance(c, dict) and c.get("id")
    ]
    return {
        "challenge": challenge,
        "rp": {"name": "PulseJournal Tresor", "id": "localhost"},
        "allow_credentials": allow_credentials,
        "credential_ids": [c["id"] for c in allow_credentials],
        "timeout": 60000,
        "purpose": payload.purpose if payload else "verify",
    }


@router.post("/webauthn/register")
def register_webauthn_credential(
    payload: WebAuthnRegisterRequest,
    _token: str = Depends(require_vault_unlocked),
    session: Session = Depends(get_session),
):
    cred_id = (payload.id or "").strip()
    if not cred_id:
        raise HTTPException(status_code=400, detail="Credential-ID fehlt.")

    if payload.challenge:
        now = time.monotonic()
        with _state_lock:
            _prune_expired_locked(now)
            exp = _webauthn_challenges.pop(payload.challenge, None)
            if exp is None or exp <= now:
                raise HTTPException(status_code=400, detail="WebAuthn-Challenge ungültig oder abgelaufen.")

    if payload.client_data_json:
        try:
            cd = _decode_b64url_json(payload.client_data_json)
        except Exception:
            raise HTTPException(status_code=400, detail="Ungültiges client_data_json.")
        if cd.get("type") and cd.get("type") != "webauthn.create":
            raise HTTPException(status_code=400, detail="Unerwarteter WebAuthn-Typ.")
        if payload.challenge and cd.get("challenge") and cd.get("challenge") != payload.challenge:
            raise HTTPException(status_code=400, detail="Challenge stimmt nicht überein.")

    cfg = _get_or_create_config(session)
    creds = [c for c in _parse_json_list(cfg.webauthn_credentials_json) if isinstance(c, dict)]
    new_entry = {
        "id": cred_id,
        "label": (payload.label or "Passkey").strip()[:80],
        "public_key": payload.public_key or "",
        "transports": list(payload.transports or []),
        "created_at": utc_now().isoformat(),
    }
    creds = [c for c in creds if c.get("id") != cred_id]
    creds.append(new_entry)
    cfg.webauthn_credentials_json = json.dumps(creds, ensure_ascii=False)
    cfg.updated_at = utc_now()
    session.add(cfg)
    session.commit()

    return {
        "status": "registered",
        "credential": {"id": new_entry["id"], "label": new_entry["label"], "transports": new_entry["transports"]},
        "credentials": [{"id": c["id"], "label": c.get("label", "Passkey"), "created_at": c.get("created_at")} for c in creds],
    }


@router.delete("/webauthn/{cred_id}")
def delete_webauthn_credential(
    cred_id: str,
    _token: str = Depends(require_vault_unlocked),
    session: Session = Depends(get_session),
):
    cfg = _get_or_create_config(session)
    creds = [c for c in _parse_json_list(cfg.webauthn_credentials_json) if isinstance(c, dict)]
    remaining = [c for c in creds if c.get("id") != cred_id]
    if len(remaining) == len(creds):
        raise HTTPException(status_code=404, detail="Passkey nicht gefunden.")
    cfg.webauthn_credentials_json = json.dumps(remaining, ensure_ascii=False)
    cfg.updated_at = utc_now()
    session.add(cfg)
    session.commit()
    return {
        "status": "deleted",
        "id": cred_id,
        "credentials": [{"id": c["id"], "label": c.get("label", "Passkey"), "created_at": c.get("created_at")} for c in remaining],
    }


@router.post("/webauthn/verify")
def verify_webauthn_assertion(
    payload: WebAuthnVerifyRequest,
    session: Session = Depends(get_session),
):
    global _failed_attempts, _cooldown_until
    cfg = session.get(VaultConfigEntity, 1)
    if not cfg or not cfg.pin_hash:
        raise HTTPException(status_code=400, detail="Tresor wurde noch nicht eingerichtet.")

    cred_id = (payload.id or payload.credential_id or "").strip()
    if not cred_id:
        raise HTTPException(status_code=401, detail="Credential-ID fehlt.")

    cd: dict[str, Any] = {}
    if payload.client_data_json:
        try:
            cd = _decode_b64url_json(payload.client_data_json)
        except Exception:
            raise HTTPException(status_code=401, detail="Ungültiges client_data_json.")
        if cd.get("type") and cd.get("type") != "webauthn.get":
            raise HTTPException(status_code=401, detail="Unerwarteter WebAuthn-Typ.")

    challenge_val = (payload.challenge or cd.get("challenge") or "").strip()
    if not challenge_val:
        raise HTTPException(status_code=401, detail="WebAuthn-Challenge fehlt.")
    if cd.get("challenge") and cd.get("challenge") != challenge_val:
        raise HTTPException(status_code=401, detail="WebAuthn-Challenge stimmt nicht überein.")

    now = time.monotonic()
    with _state_lock:
        _prune_expired_locked(now)
        exp = _webauthn_challenges.pop(challenge_val, None)
        if exp is None or exp <= now:
            raise HTTPException(status_code=401, detail="WebAuthn-Challenge ungültig oder abgelaufen.")

    creds = [c for c in _parse_json_list(cfg.webauthn_credentials_json) if isinstance(c, dict)]
    matched = next((c for c in creds if c.get("id") == cred_id), None)
    if not matched:
        raise HTTPException(status_code=401, detail="Unbekannter Passkey.")

    with _state_lock:
        _failed_attempts = 0
        _cooldown_until = 0.0

    token = _issue_token()
    return {
        "unlocked": True,
        "token": token,
        "vault_token": token,
        "expires_in": int(TOKEN_TTL_SECONDS),
    }


# --- Settings ---

@router.get("/settings")
def get_vault_settings(
    _token: str = Depends(require_vault_unlocked),
    session: Session = Depends(get_session),
):
    cfg = _get_or_create_config(session)
    creds = [c for c in _parse_json_list(cfg.webauthn_credentials_json) if isinstance(c, dict)]
    analyzed_dates = _parse_json_list(cfg.analyzed_dates_json)
    total_entries = len(list(session.exec(select(EntryEntity.entry_date).where(EntryEntity.status == "confirmed")).all()))
    return {
        "sensitive_terms": _parse_json_list(cfg.sensitive_terms_json),
        "webauthn_credentials": [
            {
                "id": c.get("id"),
                "label": c.get("label", "Passkey"),
                "transports": c.get("transports", []),
                "created_at": c.get("created_at"),
            }
            for c in creds
        ],
        "analyzed_dates": analyzed_dates,
        "analyzed_dates_count": len(analyzed_dates),
        "analyzed_count": len(analyzed_dates),
        "total_entries": total_entries,
        "unanalyzed_count": max(0, total_entries - len(analyzed_dates)),
    }


@router.put("/settings")
def update_vault_settings(
    payload: VaultSettingsUpdateRequest,
    _token: str = Depends(require_vault_unlocked),
    session: Session = Depends(get_session),
):
    cfg = _get_or_create_config(session)
    if payload.sensitive_terms is not None:
        cleaned = list(dict.fromkeys(t.strip() for t in payload.sensitive_terms if t and len(t.strip()) >= 2))
        cfg.sensitive_terms_json = json.dumps(cleaned, ensure_ascii=False)

    if payload.new_pin is not None:
        new_pin = payload.new_pin.strip()
        if len(new_pin) < 4 or len(new_pin) > 64:
            raise HTTPException(status_code=400, detail="Neuer PIN muss 4 bis 64 Zeichen lang sein.")
        if payload.current_pin is not None and not _verify_pin(payload.current_pin.strip(), cfg.pin_hash, cfg.pin_salt):
            raise HTTPException(status_code=401, detail="Aktueller PIN ist falsch.")
        pin_hash, pin_salt = _hash_pin(new_pin)
        cfg.pin_hash = pin_hash
        cfg.pin_salt = pin_salt

    cfg.updated_at = utc_now()
    session.add(cfg)
    session.commit()

    analyzed_dates = _parse_json_list(cfg.analyzed_dates_json)
    creds = [c for c in _parse_json_list(cfg.webauthn_credentials_json) if isinstance(c, dict)]
    total_entries = len(list(session.exec(select(EntryEntity.entry_date).where(EntryEntity.status == "confirmed")).all()))
    return {
        "status": "updated",
        "sensitive_terms": _parse_json_list(cfg.sensitive_terms_json),
        "webauthn_credentials": [
            {
                "id": c.get("id"),
                "label": c.get("label", "Passkey"),
                "transports": c.get("transports", []),
                "created_at": c.get("created_at"),
            }
            for c in creds
        ],
        "analyzed_dates_count": len(analyzed_dates),
        "analyzed_count": len(analyzed_dates),
        "total_entries": total_entries,
        "unanalyzed_count": max(0, total_entries - len(analyzed_dates)),
    }


# --- Themes CRUD & Decomposition ---

@router.get("/themes")
def list_vault_themes(
    status: Optional[str] = None,
    _token: str = Depends(require_vault_unlocked),
    session: Session = Depends(get_session),
):
    stmt = select(ProblemThemeEntity)
    if status and status != "all":
        stmt = stmt.where(ProblemThemeEntity.status == status)
    themes = list(session.exec(stmt).all())

    mentions = list(session.exec(select(ProblemMentionEntity)).all())
    latest_sentiment_by_theme: dict[int, tuple[str, int, str]] = {}
    for m in mentions:
        key = (m.entry_date or "", m.id or 0, m.sentiment)
        prev = latest_sentiment_by_theme.get(m.theme_id)
        if prev is None or (key[0], key[1]) > (prev[0], prev[1]):
            latest_sentiment_by_theme[m.theme_id] = key

    serialized = [
        _serialize_theme(
            t,
            latest_sentiment=latest_sentiment_by_theme[t.id][2] if t.id in latest_sentiment_by_theme else None,
        )
        for t in themes
    ]
    serialized.sort(key=lambda item: item["effective_weight"], reverse=True)
    return {"themes": serialized, "total": len(serialized)}


@router.get("/themes/{theme_id}")
def get_vault_theme(
    theme_id: int,
    _token: str = Depends(require_vault_unlocked),
    session: Session = Depends(get_session),
):
    theme = session.get(ProblemThemeEntity, theme_id)
    if not theme:
        raise HTTPException(status_code=404, detail="Problemthema nicht gefunden.")

    mentions = list(
        session.exec(
            select(ProblemMentionEntity).where(ProblemMentionEntity.theme_id == theme_id)
        ).all()
    )
    mentions.sort(key=lambda m: (m.entry_date or "", m.id or 0), reverse=True)
    latest_sentiment = mentions[0].sentiment if mentions else None

    return {
        **_serialize_theme(theme, latest_sentiment=latest_sentiment),
        "mentions": [_serialize_mention(m) for m in mentions],
    }


@router.post("/themes")
def create_vault_theme(
    payload: ThemeCreateRequest,
    _token: str = Depends(require_vault_unlocked),
    session: Session = Depends(get_session),
):
    clean_title = (payload.title or "").strip()[:120]
    if not clean_title:
        raise HTTPException(status_code=400, detail="Titel darf nicht leer sein.")
    cat = payload.category if payload.category in CATEGORY_COLORS else "Sonstiges"
    today_str = payload.first_seen_date or date.today().isoformat()
    theme = ProblemThemeEntity(
        title=clean_title,
        category=cat,
        emoji=(payload.emoji or CATEGORY_EMOJIS.get(cat, "🫧")).strip() or "🫧",
        color=payload.color or CATEGORY_COLORS.get(cat, "#94a3b8"),
        summary=payload.summary.strip(),
        intensity=float(payload.intensity),
        status="active",
        user_notes=payload.user_notes.strip(),
        first_seen_date=today_str,
        last_seen_date=today_str,
        mention_count=1,
    )
    session.add(theme)
    session.commit()
    session.refresh(theme)
    return _serialize_theme(theme)


@router.patch("/themes/{theme_id}")
def update_vault_theme(
    theme_id: int,
    payload: ThemePatchRequest,
    _token: str = Depends(require_vault_unlocked),
    session: Session = Depends(get_session),
):
    theme = session.get(ProblemThemeEntity, theme_id)
    if not theme:
        raise HTTPException(status_code=404, detail="Problemthema nicht gefunden.")

    if payload.title is not None:
        clean_title = payload.title.strip()[:120]
        if not clean_title:
            raise HTTPException(status_code=400, detail="Titel darf nicht leer sein.")
        theme.title = clean_title
    if payload.category is not None:
        cat = payload.category if payload.category in CATEGORY_COLORS else "Sonstiges"
        theme.category = cat
        if payload.color is None:
            theme.color = CATEGORY_COLORS.get(cat, theme.color)
    if payload.emoji is not None:
        theme.emoji = payload.emoji.strip() or theme.emoji
    if payload.color is not None:
        theme.color = payload.color.strip() or theme.color
    if payload.summary is not None:
        theme.summary = payload.summary.strip()
    if payload.intensity is not None:
        theme.intensity = float(payload.intensity)
    if payload.status is not None:
        theme.status = payload.status.strip() or theme.status
    if payload.user_notes is not None:
        theme.user_notes = payload.user_notes
    if payload.sub_factors is not None:
        theme.sub_factors_json = json.dumps(payload.sub_factors, ensure_ascii=False)
    if payload.suggestions is not None:
        theme.suggestions_json = json.dumps(payload.suggestions, ensure_ascii=False)

    theme.updated_at = utc_now()
    session.add(theme)
    session.commit()
    session.refresh(theme)

    mentions = list(
        session.exec(
            select(ProblemMentionEntity).where(ProblemMentionEntity.theme_id == theme_id)
        ).all()
    )
    mentions.sort(key=lambda m: (m.entry_date or "", m.id or 0), reverse=True)
    return {
        **_serialize_theme(theme, latest_sentiment=mentions[0].sentiment if mentions else None),
        "mentions": [_serialize_mention(m) for m in mentions],
    }


@router.delete("/themes/{theme_id}")
def delete_vault_theme(
    theme_id: int,
    _token: str = Depends(require_vault_unlocked),
    session: Session = Depends(get_session),
):
    theme = session.get(ProblemThemeEntity, theme_id)
    if not theme:
        raise HTTPException(status_code=404, detail="Problemthema nicht gefunden.")
    mentions = list(
        session.exec(
            select(ProblemMentionEntity).where(ProblemMentionEntity.theme_id == theme_id)
        ).all()
    )
    for m in mentions:
        session.delete(m)
    session.delete(theme)
    session.commit()
    return {"status": "deleted", "id": theme_id}


@router.post("/themes/{theme_id}/decompose")
def decompose_vault_theme(
    theme_id: int,
    _token: str = Depends(require_vault_unlocked),
    session: Session = Depends(get_session),
):
    theme = session.get(ProblemThemeEntity, theme_id)
    if not theme:
        raise HTTPException(status_code=404, detail="Problemthema nicht gefunden.")

    mentions = list(
        session.exec(
            select(ProblemMentionEntity).where(ProblemMentionEntity.theme_id == theme_id)
        ).all()
    )
    mentions.sort(key=lambda m: (m.entry_date or "", m.id or 0), reverse=True)

    cfg = session.get(VaultConfigEntity, 1)
    sensitive_terms = _parse_json_list(cfg.sensitive_terms_json) if cfg else []
    people = [_serialize_person_for_privacy(p) for p in session.exec(select(PersonEntity)).all()]

    decomposition = decompose_problem_theme(
        theme=theme,
        mentions=mentions,
        people=people,
        sensitive_terms=sensitive_terms,
        session=session,
    )
    session.refresh(theme)
    return {
        "theme": _serialize_theme(theme, latest_sentiment=mentions[0].sentiment if mentions else None),
        "decomposition": decomposition.model_dump(),
    }


# --- Vault Notes & Backfill ---

@router.post("/notes")
def add_vault_note(
    payload: VaultNoteRequest,
    _token: str = Depends(require_vault_unlocked),
    session: Session = Depends(get_session),
):
    text = (payload.text or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Notiztext darf nicht leer sein.")
    dt = (payload.entry_date or date.today().isoformat()).strip()

    if payload.theme_id is not None:
        theme = session.get(ProblemThemeEntity, payload.theme_id)
        if not theme:
            raise HTTPException(status_code=404, detail="Problemthema nicht gefunden.")
        mention = ProblemMentionEntity(
            theme_id=theme.id,  # type: ignore[arg-type]
            entry_date=dt,
            quote=text[:500],
            own_part="",
            intensity=int(round(theme.intensity)),
            sentiment="mixed",
            source="vault_note",
        )
        session.add(mention)
        if not theme.first_seen_date or dt < theme.first_seen_date:
            theme.first_seen_date = dt
        if not theme.last_seen_date or dt >= theme.last_seen_date:
            theme.last_seen_date = dt
        theme.mention_count = (theme.mention_count or 0) + 1
        theme.updated_at = utc_now()
        session.add(theme)
        session.commit()
        session.refresh(mention)
        return {
            "status": "saved",
            "theme_id": theme.id,
            "mention": _serialize_mention(mention),
            "extracted": [],
        }

    cfg = session.get(VaultConfigEntity, 1)
    sensitive_terms = _parse_json_list(cfg.sensitive_terms_json) if cfg else []
    people = [_serialize_person_for_privacy(p) for p in session.exec(select(PersonEntity)).all()]
    existing_themes = [
        {"id": t.id, "title": t.title, "category": t.category, "summary": t.summary, "status": t.status}
        for t in session.exec(select(ProblemThemeEntity)).all()
    ]
    from app.privacy.pseudonymizer import Pseudonymizer

    p_helper = Pseudonymizer(people, sensitive_terms)
    p_helper.anonymize(text)
    rep_count = p_helper.stats().get("total_replacements", 0)

    extracted = extract_problems_from_entry(
        entry_date=dt,
        text=text,
        existing_themes=existing_themes,
        people=people,
        sensitive_terms=sensitive_terms,
        session=session,
        source="vault_note",
    )
    return {
        "status": "saved",
        "extracted": extracted,
        "extracted_count": len(extracted),
        "pseudonymized_replacements": rep_count,
    }


@router.post("/backfill")
def backfill_vault_from_entries(
    payload: Optional[VaultBackfillRequest] = None,
    _token: str = Depends(require_vault_unlocked),
    session: Session = Depends(get_session),
):
    limit = payload.limit if payload else 30
    force = payload.force if payload else False

    cfg = _get_or_create_config(session)
    analyzed_dates = [str(d) for d in _parse_json_list(cfg.analyzed_dates_json)]
    analyzed_set = set(analyzed_dates)
    sensitive_terms = _parse_json_list(cfg.sensitive_terms_json)
    people = [_serialize_person_for_privacy(p) for p in session.exec(select(PersonEntity)).all()]

    entries = list(
        session.exec(select(EntryEntity).where(EntryEntity.status == "confirmed")).all()
    )
    entries.sort(key=lambda e: e.entry_date, reverse=True)

    all_candidates = [e for e in entries if force or e.entry_date not in analyzed_set]
    candidates = all_candidates[:limit]
    newly_analyzed: list[str] = []
    extracted_mentions = 0

    for entry in candidates:
        content = (entry.prose or entry.raw_transcript or "").strip()
        if content:
            existing_themes = [
                {"id": t.id, "title": t.title, "category": t.category, "summary": t.summary, "status": t.status}
                for t in session.exec(select(ProblemThemeEntity)).all()
            ]
            extracted = extract_problems_from_entry(
                entry_date=entry.entry_date,
                text=content,
                existing_themes=existing_themes,
                people=people,
                sensitive_terms=sensitive_terms,
                session=session,
                source="journal",
            )
            extracted_mentions += len(extracted)
        if entry.entry_date not in analyzed_set:
            analyzed_set.add(entry.entry_date)
            analyzed_dates.append(entry.entry_date)
        newly_analyzed.append(entry.entry_date)

    cfg.analyzed_dates_json = json.dumps(sorted(set(analyzed_dates)), ensure_ascii=False)
    cfg.updated_at = utc_now()
    session.add(cfg)
    session.commit()

    themes_total = len(list(session.exec(select(ProblemThemeEntity.id)).all()))
    return {
        "analyzed_count": len(newly_analyzed),
        "scanned_count": len(newly_analyzed),
        "remaining_count": max(0, len(all_candidates) - len(newly_analyzed)),
        "analyzed_dates": newly_analyzed,
        "extracted_mentions": extracted_mentions,
        "themes_total": themes_total,
    }
