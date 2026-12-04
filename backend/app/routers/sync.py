"""Synchronization & ingestion endpoints: OpenGym, Health Connect Webhook, Google Health OAuth2."""

from __future__ import annotations

import json
import secrets
from typing import Any

from fastapi import APIRouter, Body, Depends, File, Header, HTTPException, Query, UploadFile
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.config import Settings, get_settings
from app.database import get_conn
from app.services.health_ingest import (
    exchange_google_code,
    get_google_auth_url,
    import_weight_csv,
    ingest_health_payload,
    sync_google_health,
    upsert_single_weight_entry,
)
from app.services.opengym_sync import inspect_opengym_dir, persist_opengym_data, sync_from_opengym_dir

router = APIRouter(prefix="/api/sync", tags=["sync"])


def _verify_webhook_auth(authorization: str | None, settings: Settings) -> None:
    expected = (settings.webhook_secret or "").strip()
    if not expected:
        return
    if not authorization:
        raise HTTPException(status_code=401, detail="Authorization Header fehlt (Bearer Token erforderlich).")
    token = authorization.removeprefix("Bearer ").removeprefix("bearer ").strip()
    if not secrets.compare_digest(token, expected):
        raise HTTPException(status_code=403, detail="Ungültiges Webhook-Secret.")


@router.get("/status")
def sync_status(settings: Settings = Depends(get_settings)) -> dict[str, Any]:
    """Return latest sync logs and integration configuration metadata."""
    with get_conn(settings.db_path) as conn:
        logs = [
            dict(r)
            for r in conn.execute(
                "SELECT source, status, records_synced, message, synced_at FROM sync_log ORDER BY id DESC LIMIT 12"
            ).fetchall()
        ]
        oauth = conn.execute(
            "SELECT provider, expires_at, needs_reauth, updated_at FROM oauth_tokens WHERE provider = 'google_health'"
        ).fetchone()
        counts = {
            "workouts": conn.execute("SELECT COUNT(*) FROM workouts").fetchone()[0],
            "health_days": conn.execute("SELECT COUNT(*) FROM health_daily").fetchone()[0],
            "checkins": conn.execute("SELECT COUNT(*) FROM voice_checkins").fetchone()[0],
        }
    return {
        "counts": counts,
        "logs": logs,
        "opengym_data_dir": settings.opengym_data_dir,
        "webhook_secret_preview": f"{settings.webhook_secret[:4]}***" if settings.webhook_secret else "",
        "google": dict(oauth) if oauth else None,
        "google_configured": bool(settings.google_client_id and settings.google_client_secret),
    }


@router.post("/opengym")
def trigger_opengym_sync(settings: Settings = Depends(get_settings)) -> dict[str, Any]:
    """Manually trigger read-only sync from mounted OpenGym DATA_DIR."""
    return sync_from_opengym_dir(
        settings.db_path,
        settings.opengym_data_dir,
        settings.opengym_user_id,
    )


@router.post("/opengym/import")
async def import_opengym_json_file(
    file: UploadFile = File(...),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Upload and import an OpenGym JSON backup / state-*.json file."""
    raw = await file.read()
    try:
        payload = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Ungültiges JSON: {exc}") from exc
    return persist_opengym_data(settings.db_path, payload, source_label="opengym_upload")


@router.post("/health-connect")
def receive_health_connect_webhook(
    payload: Any = Body(...),
    authorization: str | None = Header(default=None),
    x_webhook_secret: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Receive Health Connect webhook pushes from Android (e.g., health-connect-webhook app)."""
    auth_header = authorization or (f"Bearer {x_webhook_secret}" if x_webhook_secret else None)
    _verify_webhook_auth(auth_header, settings)
    return ingest_health_payload(settings.db_path, payload, source="health_connect")


@router.post("/health/import")
async def import_health_json_file(
    file: UploadFile = File(...),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Import historical Fitbit / Google Takeout / Health Connect JSON."""
    raw = await file.read()
    try:
        payload = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Ungültiges JSON: {exc}") from exc
    return ingest_health_payload(settings.db_path, payload, source="health_import")


class WeightEntryPayload(BaseModel):
    date: str
    weight_kg: float = Field(..., ge=25.0, le=300.0)
    body_fat_pct: float | None = Field(default=None, ge=3.0, le=70.0)


@router.post("/weight/import")
async def import_weight_file(
    file: UploadFile = File(...),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Import historical weight & body-fat measurements from CSV or JSON."""
    raw = await file.read()
    text = raw.decode("utf-8-sig", errors="replace")
    fname = (file.filename or "").lower()
    if fname.endswith(".json") or text.lstrip().startswith(("{", "[")):
        try:
            payload = json.loads(text)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Ungültiges JSON: {exc}") from exc
        return ingest_health_payload(settings.db_path, payload, source="weight_import")
    return import_weight_csv(settings.db_path, text, source="weight_csv")


@router.post("/weight/entry")
def add_weight_entry(
    body: WeightEntryPayload,
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Manually save a weight / body-fat measurement."""
    try:
        return upsert_single_weight_entry(
            settings.db_path,
            date_str=body.date,
            weight_kg=body.weight_kg,
            body_fat_pct=body.body_fat_pct,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/google/auth-url")
def google_auth_url(settings: Settings = Depends(get_settings)) -> dict[str, str]:
    try:
        return {"url": get_google_auth_url(settings)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/google/callback")
async def google_oauth_callback(
    code: str = Query(...),
    settings: Settings = Depends(get_settings),
) -> HTMLResponse:
    try:
        await exchange_google_code(settings, code)
        return HTMLResponse(
            "<html><body style='font-family:sans-serif;background:#0f172a;color:#f8fafc;padding:2rem;'>"
            "<h2>Google Health erfolgreich verbunden!</h2>"
            "<p>Du kannst dieses Fenster jetzt schließen und zu PulseGym zurückkehren.</p>"
            "<script>setTimeout(()=>window.location.href='/',1500);</script>"
            "</body></html>"
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"OAuth Fehler: {exc}") from exc


@router.post("/google/sync")
async def trigger_google_sync(
    days: int = Query(default=60, ge=1, le=90),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    return await sync_google_health(settings, days=days)


@router.get("/diagnostics")
async def get_sync_diagnostics(
    live_google: bool = Query(default=False),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Inspect OpenGym schema structure and optionally run live Google Health endpoint diagnostics."""
    opengym_info = inspect_opengym_dir(settings.opengym_data_dir)
    google_diag = None
    if live_google:
        google_diag = await sync_google_health(settings, days=60)
    return {
        "opengym": opengym_info,
        "google": google_diag,
    }
