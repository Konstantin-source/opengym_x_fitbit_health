import base64
import hashlib
import hmac
import json
import logging
import os
import struct
import time
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlmodel import Session, select

from app.analytics.insights import compute_diary_streak
from app.config import settings
from app.models.schemas import (
    EntryEntity,
    PushSettingsEntity,
    PushSubscriptionEntity,
    utc_now,
)

logger = logging.getLogger(__name__)


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(val: str) -> bytes:
    padded = val.strip() + "=" * ((4 - len(val.strip()) % 4) % 4)
    return base64.urlsafe_b64decode(padded.encode("ascii"))


def _hkdf_extract(salt: bytes, ikm: bytes) -> bytes:
    if not salt:
        salt = b"\x00" * 32
    return hmac.new(salt, ikm, hashlib.sha256).digest()


def _hkdf_expand(prk: bytes, info: bytes, length: int) -> bytes:
    okm = b""
    counter = 1
    prev = b""
    while len(okm) < length:
        prev = hmac.new(prk, prev + info + bytes([counter]), hashlib.sha256).digest()
        okm += prev
        counter += 1
    return okm[:length]


def _public_key_to_uncompressed_b64url(private_key: ec.EllipticCurvePrivateKey) -> str:
    raw = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.X962,
        format=serialization.PublicFormat.UncompressedPoint,
    )
    return _b64url_encode(raw)


def _load_private_key_from_env_or_pem(raw_private: str) -> ec.EllipticCurvePrivateKey:
    text = raw_private.strip().replace("\\n", "\n")
    if "BEGIN" in text:
        key = serialization.load_pem_private_key(text.encode("utf-8"), password=None)
        if not isinstance(key, ec.EllipticCurvePrivateKey):
            raise ValueError("VAPID_PRIVATE_KEY must be an EC P-256 private key.")
        return key
    # Support raw 32-byte base64url scalar d
    d_bytes = _b64url_decode(text)
    if len(d_bytes) != 32:
        raise ValueError("VAPID_PRIVATE_KEY raw format must be 32 bytes base64url.")
    d_int = int.from_bytes(d_bytes, "big")
    return ec.derive_private_key(d_int, ec.SECP256R1())


def get_or_create_vapid_keys() -> tuple[str, ec.EllipticCurvePrivateKey]:
    """Returns (public_key_b64url, private_key_obj) from env or persistent media_path file."""
    env_pub = (settings.VAPID_PUBLIC_KEY or "").strip()
    env_priv = (settings.VAPID_PRIVATE_KEY or "").strip()
    if env_pub and env_priv:
        priv = _load_private_key_from_env_or_pem(env_priv)
        return env_pub, priv

    key_file = settings.media_path / "vapid_keys.json"
    if key_file.exists():
        try:
            data = json.loads(key_file.read_text(encoding="utf-8"))
            priv = serialization.load_pem_private_key(
                data["private_pem"].encode("utf-8"), password=None
            )
            pub = str(data["public_key"]).strip()
            if isinstance(priv, ec.EllipticCurvePrivateKey) and pub:
                return pub, priv
        except Exception as exc:
            logger.warning("Failed to load existing vapid_keys.json, regenerating: %s", exc)

    priv = ec.generate_private_key(ec.SECP256R1())
    pub = _public_key_to_uncompressed_b64url(priv)
    pem = priv.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")

    key_file.parent.mkdir(parents=True, exist_ok=True)
    key_file.write_text(
        json.dumps({"public_key": pub, "private_pem": pem}, indent=2),
        encoding="utf-8",
    )
    return pub, priv


def build_vapid_auth_header(
    endpoint: str,
    public_key_b64url: str,
    private_key: ec.EllipticCurvePrivateKey,
    subject: str | None = None,
) -> str:
    """Builds an RFC 8292 VAPID Authorization header using ES256."""
    parsed = urlparse(endpoint)
    audience = f"{parsed.scheme}://{parsed.netloc}"
    header = _b64url_encode(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode("utf-8"))
    claims = {
        "aud": audience,
        "exp": int(time.time()) + 12 * 3600,
        "sub": (subject or settings.VAPID_SUBJECT or "mailto:journal@pulsegym.local").strip(),
    }
    body = _b64url_encode(json.dumps(claims, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{header}.{body}".encode("ascii")
    der_sig = private_key.sign(signing_input, ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der_sig)
    raw_sig = r.to_bytes(32, "big") + s.to_bytes(32, "big")
    jwt_token = f"{header}.{body}.{_b64url_encode(raw_sig)}"
    return f"vapid t={jwt_token}, k={public_key_b64url}"


def encrypt_webpush_payload(payload_bytes: bytes, p256dh_b64url: str, auth_b64url: str) -> bytes:
    """Encrypts a Web Push payload according to RFC 8291 (aes128gcm content encoding)."""
    ua_public_bytes = _b64url_decode(p256dh_b64url)
    auth_secret = _b64url_decode(auth_b64url)

    ua_public_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public_bytes)
    as_private = ec.generate_private_key(ec.SECP256R1())
    as_public_bytes = as_private.public_key().public_bytes(
        encoding=serialization.Encoding.X962,
        format=serialization.PublicFormat.UncompressedPoint,
    )

    salt = os.urandom(16)
    shared_secret = as_private.exchange(ec.ECDH(), ua_public_key)

    prk_key = _hkdf_extract(auth_secret, shared_secret)
    key_info = b"WebPush: info\x00" + ua_public_bytes + as_public_bytes
    ikm = _hkdf_expand(prk_key, key_info, 32)

    prk = _hkdf_extract(salt, ikm)
    cek = _hkdf_expand(prk, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf_expand(prk, b"Content-Encoding: nonce\x00", 12)

    plaintext = payload_bytes + b"\x02"
    ciphertext = AESGCM(cek).encrypt(nonce, plaintext, None)

    header = salt + struct.pack("!I", 4096) + bytes([len(as_public_bytes)]) + as_public_bytes
    return header + ciphertext


def send_web_push(subscription: PushSubscriptionEntity, payload_dict: dict[str, Any]) -> dict[str, Any]:
    """Sends a single encrypted Web Push notification to a subscription."""
    try:
        pub_key, priv_key = get_or_create_vapid_keys()
        payload_bytes = json.dumps(payload_dict, ensure_ascii=False).encode("utf-8")
        encrypted = encrypt_webpush_payload(payload_bytes, subscription.p256dh, subscription.auth)
        auth_header = build_vapid_auth_header(subscription.endpoint, pub_key, priv_key)

        headers = {
            "Authorization": auth_header,
            "Content-Encoding": "aes128gcm",
            "Content-Type": "application/octet-stream",
            "TTL": "86400",
            "Urgency": "normal",
        }
        resp = httpx.post(subscription.endpoint, content=encrypted, headers=headers, timeout=15.0)
        if 200 <= resp.status_code < 300:
            return {"ok": True, "gone": False, "status": resp.status_code}
        if resp.status_code in (404, 410):
            return {"ok": False, "gone": True, "status": resp.status_code}
        return {
            "ok": False,
            "gone": False,
            "status": resp.status_code,
            "error": resp.text[:200],
        }
    except Exception as exc:
        logger.warning("Web push failed for %s: %s", subscription.endpoint[:60], exc)
        return {"ok": False, "gone": False, "status": 0, "error": str(exc)[:200]}


def get_or_create_push_settings(session: Session) -> PushSettingsEntity:
    row = session.get(PushSettingsEntity, 1)
    if not row:
        row = PushSettingsEntity(id=1)
        session.add(row)
        session.commit()
        session.refresh(row)
    return row


def send_push_to_all(
    session: Session,
    title: str,
    body: str,
    url: str = "/journal/",
    tag: str = "pulsejournal",
) -> dict[str, int]:
    """Sends a push notification to all stored subscriptions and prunes expired ones."""
    subs = list(session.exec(select(PushSubscriptionEntity)).all())
    payload = {
        "title": title,
        "body": body,
        "url": url,
        "tag": tag,
    }
    sent = 0
    failed = 0
    removed = 0
    for sub in subs:
        res = send_web_push(sub, payload)
        if res.get("ok"):
            sent += 1
        elif res.get("gone"):
            session.delete(sub)
            removed += 1
        else:
            failed += 1
    if removed:
        session.commit()
    return {"sent": sent, "failed": failed, "removed": removed}


def _now_in_tz(tz_name: str) -> datetime:
    try:
        return datetime.now(ZoneInfo(tz_name or "Europe/Berlin"))
    except (ZoneInfoNotFoundError, Exception):
        return datetime.now(timezone.utc)


def check_and_send_daily_reminder(target_engine) -> None:
    """Checks whether the daily journal reminder is due and dispatches it once per day."""
    with Session(target_engine) as session:
        cfg = session.get(PushSettingsEntity, 1)
        if not cfg or not cfg.enabled:
            return

        now_local = _now_in_tz(cfg.timezone)
        today_iso = now_local.date().isoformat()
        if cfg.last_sent_date == today_iso:
            return

        reminder_time = (cfg.reminder_time or "20:30").strip()
        try:
            hh_str, mm_str = reminder_time.split(":")
            due_minutes = int(hh_str) * 60 + int(mm_str)
        except Exception:
            due_minutes = 20 * 60 + 30

        now_minutes = now_local.hour * 60 + now_local.minute
        if now_minutes < due_minutes:
            return

        subs_count = len(list(session.exec(select(PushSubscriptionEntity)).all()))
        if subs_count == 0:
            return

        if cfg.only_if_no_entry:
            entry = session.get(EntryEntity, today_iso)
            has_entry = bool(
                entry
                and (
                    entry.status == "confirmed"
                    or (entry.prose or "").strip()
                    or (entry.raw_transcript or "").strip()
                )
            )
            if has_entry:
                cfg.last_sent_date = today_iso
                cfg.updated_at = utc_now()
                session.add(cfg)
                session.commit()
                return

        try:
            streak = int(compute_diary_streak(session) or 0)
        except Exception:
            streak = 0

        if streak >= 2:
            title = "🔥 PulseJournal Streak"
            body = f"{streak} Tage am Stück! Heute schon kurz gejournaled?"
        else:
            title = "🎙️ PulseJournal"
            body = "Heute schon gejournaled? 60 Sekunden einsprechen reichen."

        target_url = f"{settings.base_path_prefix}/"
        send_push_to_all(
            session,
            title=title,
            body=body,
            url=target_url,
            tag=f"daily-journal-{today_iso}",
        )

        cfg.last_sent_date = today_iso
        cfg.updated_at = utc_now()
        session.add(cfg)
        session.commit()
