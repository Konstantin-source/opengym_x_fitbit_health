"""PulseGym FastAPI entrypoint: API routers, background OpenGym sync, and static PWA serving."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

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


def _configure_static(application: FastAPI) -> None:
    static_root = Path(get_settings().static_dir)
    if not static_root.exists():
        return

    assets_dir = static_root / "assets"
    if assets_dir.exists():
        application.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @application.get("/{full_path:path}")
    def serve_spa(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not found")
        candidate = static_root / full_path
        if full_path and candidate.is_file():
            return FileResponse(str(candidate))
        index_file = static_root / "index.html"
        if index_file.exists():
            return FileResponse(str(index_file))
        raise HTTPException(status_code=404, detail="Frontend build not found")


_configure_static(app)
