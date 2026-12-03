"""PulseGym FastAPI entrypoint: API routers, background OpenGym sync, and static PWA serving."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
import httpx

from app.config import get_settings
from app.database import get_conn, init_db
from app.routers import coach, dashboard, sync
from app.services.health_ingest import sync_google_health
from app.services.opengym_sync import sync_from_opengym_dir


async def _periodic_sync_loop() -> None:
    """Periodically pull new OpenGym workouts and Google Health data."""
    settings = get_settings()
    interval_sec = max(60, settings.sync_interval_minutes * 60)
    while True:
        try:
            sync_from_opengym_dir(
                settings.db_path,
                settings.opengym_data_dir,
                settings.opengym_user_id,
            )
            if settings.google_client_id and settings.google_client_secret:
                with get_conn(settings.db_path) as conn:
                    tok = conn.execute(
                        "SELECT needs_reauth FROM oauth_tokens WHERE provider = 'google_health'"
                    ).fetchone()
                if tok and not tok["needs_reauth"]:
                    await sync_google_health(settings, days=14)
        except Exception:
            pass
        await asyncio.sleep(interval_sec)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    init_db(settings.db_path)
    task = asyncio.create_task(_periodic_sync_loop())
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


app = FastAPI(
    title="PulseGym API",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(dashboard.router)
app.include_router(sync.router)
app.include_router(coach.router)


@app.get("/api/healthz")
def healthz() -> dict[str, str]:
    """Container healthcheck endpoint."""
    return {"status": "ok"}


_HOP_BY_HOP_REQ_HEADERS = {"host", "connection", "content-length", "accept-encoding"}
_HOP_BY_HOP_RESP_HEADERS = {
    "content-encoding",
    "transfer-encoding",
    "content-length",
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "upgrade",
}


@app.get("/journal")
def journal_root_redirect() -> RedirectResponse:
    """Ensure /journal redirects to /journal/ so relative assets & SPA router work."""
    return RedirectResponse(url="/journal/", status_code=307)


@app.api_route(
    "/journal/{path:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"],
)
async def proxy_journal(path: str, request: Request) -> Response:
    """Reverse-proxy /journal/* requests internally to the Journal companion service."""
    settings = get_settings()
    base = settings.journal_internal_url.strip().rstrip("/")
    if not base:
        return JSONResponse(
            {"detail": "Journal-Service ist nicht konfiguriert."},
            status_code=502,
        )

    target = f"{base}/{path}"
    if request.url.query:
        target = f"{target}?{request.url.query}"

    fwd_headers = {
        k: v
        for k, v in request.headers.items()
        if k.lower() not in _HOP_BY_HOP_REQ_HEADERS
    }
    body = await request.body()

    try:
        async with httpx.AsyncClient(timeout=180.0, follow_redirects=False) as client:
            upstream = await client.request(
                method=request.method,
                url=target,
                headers=fwd_headers,
                content=body,
            )
    except httpx.TimeoutException:
        return JSONResponse(
            {"detail": "Journal-Service antwortet nicht rechtzeitig (Timeout)."},
            status_code=504,
        )
    except httpx.RequestError:
        return JSONResponse(
            {"detail": "Journal-Service nicht erreichbar (startet eventuell noch)."},
            status_code=502,
        )

    resp_headers = {
        k: v
        for k, v in upstream.headers.items()
        if k.lower() not in _HOP_BY_HOP_RESP_HEADERS
    }
    return Response(
        content=upstream.content,
        status_code=upstream.status_code,
        headers=resp_headers,
    )


def _configure_static(application: FastAPI) -> None:
    static_root = Path(get_settings().static_dir)
    if not static_root.exists():
        return

    assets_dir = static_root / "assets"
    if assets_dir.exists():
        application.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @application.get("/{full_path:path}")
    def serve_spa(full_path: str):
        if full_path.startswith(("api/", "journal")):
            raise HTTPException(status_code=404, detail="Not found")
        candidate = static_root / full_path
        if full_path and candidate.is_file():
            return FileResponse(str(candidate))
        index_file = static_root / "index.html"
        if index_file.exists():
            return FileResponse(str(index_file))
        raise HTTPException(status_code=404, detail="Frontend build not found")


_configure_static(app)
