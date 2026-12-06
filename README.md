# PulseGym & PulseJournal – Trainings-, Gesundheits- & Lebens-Dashboard

PulseGym verbindet deine **OpenGym**-Workouts, deine **Fitbit-/Google-Health-Daten** (ueber Android Health Connect Webhook und/oder Google Health API) und **OpenAI Voice-Check-ins** zusammen mit dem Companion-Service **PulseJournal** (Sprachtagebuch, S/M/L-Ziele, Kanban-Board, Menschen-Radar & Rückblick) in einem gemeinsamen **Docker-&-Portainer-Stack** (`pulsegym` + `pulsegym_journal`).

> **Bedienungsanleitung:** Eine verständliche Schritt-für-Schritt-Anleitung für Alltag, Einrichtung und Updates findest du in **[ANLEITUNG.md](./ANLEITUNG.md)**.

## Features

- **Mobile-First PWA & Desktop-Dashboard:** Daumenfreundliche Bottom-Navigation mit zentralem Voice-Mic auf dem Smartphone, Sidebar + Multi-Column-Ansicht am PC.
- **OpenGym Read-Only Sync:** Liest `/opt/openGym/data` (`state-*.json`) sicher im `:ro`-Modus aus (plus manueller JSON-Import).
- **Android Fitbit / Health Connect Integration:**
  - **Webhook-Endpoint (`/api/sync/health-connect`)** fuer Open-Source-Apps wie [`health-connect-webhook`](https://github.com/mcnaveen/health-connect-webhook) – **kein 7-Tage-OAuth-Token-Ablauf**.
  - **Google Health API OAuth2** optional zusaetzlich nutzbar + historischer JSON/Takeout-Import.
- **Wissenschaftliche Sport- & Erholungsmetriken:**
  - **Readiness Score (0–100):** Gewichteter Z-Score gegen deine persoenliche 28/60-Tage-Baseline (HRV, Ruhepuls, Schlaf, subjektives Empfinden).
  - **ACWR (Acute:Chronic Workload Ratio):** 7-Tage vs. 28-Tage Belastung inkl. Sweet-Spot-Zone (0,8–1,3).
  - **Wochenvolumen vs. MEV / MAV / MRV:** Effektive harte Saetze je Muskelgruppe.
  - **Muskel-Regenerations-Heatmap:** Erholungsstatus (0–100 %) je Muskelgruppe anhand Satzvolumen, Zeitabstand und Schlaf/HRV.
  - **e1RM & Progressive Overload:** Geschaetztes 1RM (Epley), Trends & PR-Erkennung.
  - **Training Monotony & Strain (Foster)** sowie **Persoenliche Korrelationen** (z. B. Schlaf vs. Trainingsleistung).
- **OpenAI Voice-Journal & KI-Coach:** Sprachnotizen direkt vom Handy transkribieren (`gpt-4o-transcribe` / `whisper-1`), automatisch strukturierte Tags/Schmerzhinweise extrahieren und datenbasierte Tages- & Wochenplan-Empfehlungen erhalten (mit regelbasiertem Fallback ohne API-Key).

---

## Schnellstart in Portainer (auf Port 8686)

### 1. Verzeichnis auf dem Host vorbereiten
```bash
sudo mkdir -p /opt/pulsegym/data
```
*(Dein OpenGym-Verzeichnis `/opt/openGym/data` existiert bereits und wird nur lesend gemountet.)*

### 2. Stack in Portainer anlegen
1. In Portainer: **Stacks -> Add stack -> Name: `pulsegym`**.
2. Repo per **Git Repository** einbinden (oder `docker-compose.yml` einfuegen) und die Environment-Variablen aus `.env.example` setzen:
   - `WEBHOOK_SECRET`: langer Zufalls-String
   - `OPENAI_API_KEY`: dein OpenAI Key (optional, ohne Key greift der lokale Fallback)
3. Deployen.

### 3. HTTPS fuer Handy-Mikrofon & PWA via Tailscale Serve (Empfohlen!)
Da Browser aus Sicherheitsgruenden den **Mikrofon-Zugriff** (`MediaRecorder`) und die **PWA-Installation** auf dem Handy nur ueber **HTTPS** erlauben, binde Port `8686` ueber Tailscale Serve per HTTPS ein (genau wie bei deinem OpenGym auf `8787`):

```bash
tailscale serve --bg --https=8686 http://127.0.0.1:8686
```

Danach erreichst du PulseGym sicher auf Handy und PC unter:
`https://server.tail2d2f40.ts.net:8686`

> **Hinweis zu Tailscale IP vs. eigenem DNS:** Fuer den schnellen Start ist `tailscale serve --https=8686` ideal, weil du sofort kostenloses TLS/HTTPS ohne Port-Forwarding bekommst. Wenn dir die Ports (`8787`, `8686`, ...) irgendwann zu unuebersichtlich werden, kannst du spaeter problemlos einen internen Reverse Proxy (z. B. **Caddy** oder **Nginx Proxy Manager**) mit einer Wildcard-Subdomain (`gym.deinedomain.de`, `health.deinedomain.de`) vor alle Container setzen.

---

## Android Health Connect + Fitbit Air verbinden

1. In der **Fitbit App** auf Android: Einstellungen -> **Health Connect** aktivieren, sodass Schlaf, HRV, Ruhepuls, Schritte, SpO2 und Gewicht synchronisiert werden.
2. Open-Source-App **[health-connect-webhook](https://github.com/mcnaveen/health-connect-webhook)** auf Android installieren.
3. In der App konfigurieren:
   - **Webhook URL:** `https://server.tail2d2f40.ts.net:8686/api/sync/health-connect`
   - **Header / Authorization:** `Bearer <DEIN_WEBHOOK_SECRET>`
   - **Sync-Intervall:** z. B. alle 1–2 Stunden oder morgens nach dem Aufwachen.
4. Die korrekte URL + Header kannst du auch direkt in PulseGym unter **Einstellungen -> Health Connect Webhook** kopieren.

---

## Lokale Entwicklung & Tests

```bash
# Backend Tests
cd backend
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt
pytest tests/test_core.py

# Frontend Build
cd ../frontend
npm install
npm run build
```
