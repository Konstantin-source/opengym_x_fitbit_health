# PulseGym & PulseJournal – Bedienungsanleitung

Diese Anleitung erklärt dir den Alltag mit **PulseGym** (Training, Schlaf, HRV, Erholung) und **PulseJournal** (Sprachtagebuch, Ziele, Kanban-Board, Menschen, Rückblick) sowie die wichtigsten Einstellungen im Stack.

---

## 1. Überblick: Was gehört zusammen?

Im Docker-Stack (`docker-compose.yml`) laufen zwei Dienste Hand in Hand:

| App | Zweck | Datenquellen |
| :--- | :--- | :--- |
| **PulseGym** (`/`) | Training, Muskel-Regeneration, Schlaf, HRV, Readiness Score, KI-Trainings-Coach | `/opt/openGym/data` (Read-Only), Fitbit / Health Connect, OpenAI API |
| **PulseJournal** (`/journal/`) | Sprachtagebuch, S/M/L-Ziele, Kanban-Board, Menschen-Radar, Pinnwand, Rückblick & Insights | Eigene SQLite-DB (`/opt/journal/data/journal.db`), `/opt/openGym/data` (Read-Only), Gemini API, optional BigQuery |

Oben in der Leiste wechselst du mit einem Klick zwischen **PulseGym** und **PulseJournal**.

---

## 2. Dein Alltag (Empfohlener Ablauf)

1. **Trainieren & Tracken (wie gewohnt):**
   - Logge dein Training ganz normal in **openGym**. PulseGym und PulseJournal lesen die Daten automatisch im Hintergrund aus.
   - Schlaf-, Schritt- und Vitaldaten landen über **Android Health Connect Webhook** automatisch in PulseGym.
2. **Abends 1–2 Minuten einsprechen (`PulseJournal → Einsprechen`):**
   - Tippe auf das Mikrofon-Symbol (oder schreibe kurz) und erzähle frei von deinem Tag: was du gemacht hast, wen du getroffen hast, wie es dir geht, welche Todos erledigt oder neu dazugekommen sind.
   - **Tipp:** Im Journal siehst du vor dem Speichern die KI-Vorschläge (Prosa, Stimmung, Personen, Todos, Ziel-Einzahlungen, Wins) und kannst alles noch anpassen.
   - Falls du den **Live-Coach** nutzt: Ihr führt ein kurzes Sprachgespräch, danach wird der Tag genauso strukturiert übernommen.
3. **Ziele ohne Druck (`PulseJournal → Ziele`):**
   - Ziele funktionieren als **Einzahlungskonten**, nicht als strenge Wochenquoten.
   - Jede Aktivität wird grob in **S** (~25 min / 1 Pkt), **M** (~1–2 Std / 2 Pkt) oder **L** (~3 Std+ / 3 Pkt) gewichtet. So zählt ein 8h-Arbeitstag (`L`) mehr als 1,5h Gym (`M`), ohne andere Lebensbereiche komplett zu verdrängen.
   - **openGym-Trainings** fließen automatisch in dein Sport-/Gym-Ziel ein (ohne Doppelzählung, falls du am selben Tag zusätzlich etwas einsprichst).
   - Unten auf jeder Karte kannst du jederzeit per 1-Tap (`+ S`, `+ M`, `+ L`) manuell einzahlen.
4. **Board, Pinnwand & Menschen:**
   - **Board:** Verwalte deine Todos (`Todo` → `In Arbeit` → `Done`). Erledigte Tickets fließen beim Einsprechen am selben Tag als Leistung mit in den Tageseintrag.
   - **Menschen:** Hält automatisch fest, wann du wen zuletzt gesehen hast und in welchem Kontext.
   - **Pinnwand:** Sammelt deine echten Erfolge, Meilensteine und PRs (inkl. optionaler Fotos).
5. **Wochen- & Monatsrückblick (`PulseJournal → Rückblick`):**
   - **Woche / Monat:** Zeigt Stimmungsverlauf, openGym-Trainingsvolumen & PRs sowie einen KI-Kompass (gecacht, kostet 0 € beim erneuten Öffnen, solange keine neuen Einträge dazukommen).
   - **Insights:** Lokale Korrelationen (*„Was tut mir gut?“*, ab 5 Einträgen), BigQuery KI-Kosten & Guthaben sowie openGym-Verbindungsstatus.

---

## 3. Verbindungen & Authentifizierung

### openGym (Automatisch, Read-Only)
- Läuft über den Volume-Mount `/opt/openGym/data:/opengym-data:ro`.
- Keine Anmeldung nötig. Neue Workouts und Körpergewichte werden automatisch erkannt.

### Fitbit / Gesundheitsdaten (Android)
Du hast zwei Möglichkeiten:
1. **Health Connect Webhook (Empfohlen – kein Token-Ablauf):**
   - In der Android-App `health-connect-webhook` deine URL (`https://<dein-server>:8686/api/sync/health-connect`) und `Authorization: Bearer <WEBHOOK_SECRET>` eintragen.
   - Läuft dauerhaft ohne erneuten Login.
2. **Google Health OAuth2 (Optional):**
   - Wenn die Google-Cloud-App im OAuth-Zustimmungsbildschirm noch auf **Testing** steht, läuft der Refresh-Token alle **7 Tage** ab.
   - **Dauerhaft lösen:** In der Google Cloud Console unter *Google Auth Platform → Audience / Zielgruppe* den Status von **Testing** auf **In Production** stellen (keine Verifizierung nötig für Eigennutzung) und einmal neu verbinden.

### BigQuery Billing (KI-Kosten & Guthaben)
- In `docker-compose.yml` über `BIGQUERY_BILLING_TABLE` und `GCP_SERVICE_ACCOUNT_JSON` (`/opt/journal/data/gcp-billing-sa.json`) angebunden.
- Der Service Account läuft ohne Ablaufdatum.
- **Monats-Cap (10 €):** Misst gezielt nur Gemini-/AI-Kosten, während darunter bei Bedarf das gesamte GCP-Konto nach Services aufgeschlüsselt angezeigt wird.

---

## 4. Datenschutz & KI-Nutzung

- Sprachnotizen, Tagebuchtexte, bekannte Namen und Tageskontexte (openGym-Workouts, offene/erledigte Todos) gehen aktuell unanonymisiert an die **Gemini API** (PulseJournal) bzw. **OpenAI API** (PulseGym).
- Im Paid-Tier der Gemini API werden API-Anfragen nicht fürs Modell-Training verwendet; die Daten verlassen aber deinen Server.
- Der **Budget-Guard** (`MONTHLY_BUDGET_CAP_EUR`, Standard `10.0`) schützt vor unerwarteten API-Kosten.

---

## 5. Updates einspielen (Portainer)

Nach Änderungen im Git-Repository:
1. **Portainer** öffnen → **Stacks** → **`pulsegym`** auswählen.
2. Auf **Pull and redeploy** (bzw. **Update the stack** mit *Re-pull image and redeploy*) klicken.
3. Kurz warten, bis beide Container (`pulsegym` und `pulsegym_journal`) wieder **healthy** sind. Deine Datenbanken in `/opt/pulsegym/data` und `/opt/journal/data` bleiben dabei vollständig erhalten.
