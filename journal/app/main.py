from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes import resume_pending_audio_jobs, router as api_router
from app.api.vault_routes import router as vault_router
from app.config import settings
from app.db.database import init_db
from scripts.seed_data import purge_demo_data

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIST = BASE_DIR / "frontend" / "dist"


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    purge_demo_data()
    resume_pending_audio_jobs()
    yield


app = FastAPI(title="PulseJournal — Interaktives Lebens-Tagebuch", lifespan=lifespan)
app.include_router(api_router, prefix="/api")
app.include_router(vault_router, prefix="/api")


@app.get("/health")
def health_check():
    return {"status": "ok", "app": "PulseJournal", "pulsegym_url": settings.PULSEGYM_URL}


# Serve built Vue 3 frontend (registered AFTER /api and /health)
if FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST / "assets")), name="assets")

    @app.get("/{full_path:path}")
    async def serve_vue_spa(full_path: str):
        dist_file = FRONTEND_DIST / full_path
        if full_path and dist_file.exists() and dist_file.is_file():
            return FileResponse(dist_file)
        return FileResponse(FRONTEND_DIST / "index.html")
else:
    @app.get("/")
    def fallback():
        return {"status": "Vue frontend dist not found. Run 'npm run build' in frontend/"}
