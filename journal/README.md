# Journal — Interaktives Lebens-Tagebuch

Mobile-first Tagebuch-App mit Spracheingabe, geglätteter Tages-Prosa, Ziel-Tracking (Stunden & Häufigkeit), sozialem Kontakt-Gedächtnis, Erfolgs-Pinnwand (mit Polaroid-Fotos) und lokalem Kosten-Budget-Guard.

## Lokale Entwicklung

```bash
# Backend
uv sync
uv run uvicorn app.main:app --reload --port 8000

# Frontend (in zweitem Terminal)
cd frontend
npm install
npm run dev
```

## Docker (Homelab)

```bash
docker compose up -d --build
```

Datenbank (`/data/journal.db`) und Medien (`/data/media/audio`, `/data/media/photos`) liegen gemeinsam im Docker-Volume `journal_data`.
