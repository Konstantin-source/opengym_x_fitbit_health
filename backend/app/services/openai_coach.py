"""OpenAI Speech-to-Text transcription and context-aware Training Coach (with deterministic fallback)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from app.config import Settings
from app.database import get_conn


async def transcribe_audio_bytes(
    settings: Settings,
    audio_bytes: bytes,
    filename: str = "checkin.webm",
    content_type: str = "audio/webm",
) -> str:
    """Transcribe speech using OpenAI Audio Transcriptions API (with whisper-1 fallback)."""
    if not settings.openai_api_key:
        raise ValueError("OPENAI_API_KEY ist nicht gesetzt. Bitte in Portainer konfigurieren oder Text-Check-in nutzen.")

    models_to_try = [settings.openai_transcribe_model]
    if "whisper-1" not in models_to_try:
        models_to_try.append("whisper-1")

    last_err = ""
    async with httpx.AsyncClient(timeout=45.0) as client:
        for model in models_to_try:
            resp = await client.post(
                "https://api.openai.com/v1/audio/transcriptions",
                headers={"Authorization": f"Bearer {settings.openai_api_key}"},
                data={"model": model, "language": "de"},
                files={"file": (filename, audio_bytes, content_type)},
            )
            if resp.status_code == 200:
                data = resp.json()
                text = str(data.get("text") or "").strip()
                if text:
                    return text
            last_err = f"{resp.status_code}: {resp.text[:250]}"

    raise RuntimeError(f"OpenAI Transkription fehlgeschlagen ({last_err})")


def _heuristic_checkin_analysis(transcript: str, snapshot: dict[str, Any]) -> dict[str, Any]:
    """Deterministic local NLP fallback when OPENAI_API_KEY is not configured."""
    low = transcript.lower()
    mood = 4 if any(w in low for w in ("super", "stark", "gut", "motiviert", "geil")) else (2 if any(w in low for w in ("schlecht", "müde", "muede", "kaputt", "stress")) else 3)
    energy = 4 if any(w in low for w in ("energie", "wach", "fit", "stark")) else (2 if any(w in low for w in ("müde", "muede", "erschöpft", "schlapp", "wenig schlaf")) else 3)
    soreness = 4 if any(w in low for w in ("starker muskelkater", "schmerz", "zwickt", "tut weh")) else (3 if "muskelkater" in low or "steif" in low else 2)
    stress = 4 if any(w in low for w in ("stress", "arbeit", "job", "viel los")) else 2

    muscle_hints = {
        "chest": ("brust", "chest"),
        "back": ("rücken", "ruecken", "lat"),
        "quads": ("bein", "quad", "knie"),
        "hamstrings": ("beinbeuger", "hamstring"),
        "shoulders": ("schulter", "nacken"),
        "biceps": ("bizeps", "arm"),
        "triceps": ("trizeps",),
        "core": ("bauch", "core"),
    }
    sore_muscles = [m for m, kws in muscle_hints.items() if any(kw in low for kw in kws)]
    pain_flags = []
    for joint in ("knie", "schulter", "rücken", "ruecken", "ellenbogen", "handgelenk", "hüfte"):
        if joint in low and any(w in low for w in ("schmerz", "zwick", "steif", "stich", "weh")):
            pain_flags.append(f"{joint.capitalize()} beachten")

    available_days = None
    for n in (2, 3, 4, 5, 6):
        if f"{n}x" in low or f"{n} mal" in low or f"{n} tage" in low:
            available_days = n
            break

    tags = []
    if sore_muscles:
        tags.append("Muskelkater")
    if pain_flags:
        tags.append("Gelenk-Hinweis")
    if energy <= 2:
        tags.append("Niedrige Energie")
    if not tags:
        tags.append("Check-in erfasst")

    readiness_score = (snapshot.get("readiness") or {}).get("score")
    acwr_val = (snapshot.get("acwr") or {}).get("acwr")

    if pain_flags:
        rec = f"Achte heute auf {', '.join(pain_flags)}: gründliches Warm-up und schmerzfreie Übungsvarianten wählen."
    elif readiness_score is not None and readiness_score < 50:
        rec = f"Dein Readiness Score liegt bei {readiness_score}/100 – heute eher moderates Technik-Training (-20 % Volumen) oder aktive Erholung."
    elif sore_muscles:
        rec = f"Trainiere heute bevorzugt erholte Muskelgruppen und spare {', '.join(sore_muscles)} etwas aus."
    else:
        rec = f"Solide Ausgangslage (ACWR {acwr_val or 'n/a'}). Normales Training nach Plan mit Fokus auf saubere Progression."

    return {
        "mood": mood,
        "energy": energy,
        "soreness": soreness,
        "stress": stress,
        "sore_muscles": sore_muscles,
        "pain_flags": pain_flags,
        "available_days_week": available_days,
        "tags": tags,
        "summary": transcript[:140] + ("..." if len(transcript) > 140 else ""),
        "daily_recommendation": rec,
        "model_used": "local-heuristic",
    }


async def analyze_checkin_with_coach(
    settings: Settings,
    transcript: str,
    snapshot: dict[str, Any],
) -> dict[str, Any]:
    """Extract structured subjective metrics and generate immediate training recommendation."""
    if not settings.openai_api_key:
        return _heuristic_checkin_analysis(transcript, snapshot)

    readiness = snapshot.get("readiness") or {}
    acwr = snapshot.get("acwr") or {}
    latest_health = snapshot.get("latest_health") or {}
    recent_workouts = (snapshot.get("recent_workouts") or [])[:4]

    context_summary = {
        "readiness_score": readiness.get("score"),
        "readiness_zone": readiness.get("zone"),
        "sleep_debt": snapshot.get("sleep_debt"),
        "illness_warning": snapshot.get("illness_warning"),
        "acwr": acwr.get("acwr"),
        "acwr_zone": acwr.get("zone"),
        "latest_sleep_min": latest_health.get("sleep_minutes"),
        "latest_hrv_ms": latest_health.get("hrv_rmssd"),
        "latest_rhr_bpm": latest_health.get("resting_hr"),
        "recent_workouts": [
            {"date": w["date"], "title": w["title"], "sets": w["total_sets"], "volume_kg": w["total_volume_kg"]}
            for w in recent_workouts
        ],
    }

    system_prompt = (
        "Du bist ein evidenzbasierter Sportwissenschaftler und Krafttrainingscoach. "
        "Analysiere das Sprach-Check-in des Nutzers auf Deutsch im Kontext seiner echten Biometrie- und OpenGym-Daten. "
        "Antworte ausschließlich mit einem validen JSON-Objekt mit exakt diesen Keys:\n"
        "- mood (int 1-5)\n"
        "- energy (int 1-5)\n"
        "- soreness (int 1-5, 1=kein Muskelkater, 5=extrem)\n"
        "- stress (int 1-5)\n"
        "- sore_muscles (array aus: chest, back, quads, hamstrings, glutes, shoulders, biceps, triceps, calves, core)\n"
        "- pain_flags (array kurzer deutscher Warnhinweise z.B. 'Linkes Knie')\n"
        "- available_days_week (int oder null)\n"
        "- tags (array max 4 kurze deutsche Tags)\n"
        "- summary (1 prägnanter deutscher Satz)\n"
        "- daily_recommendation (2-3 konkrete Sätze auf Deutsch für das heutige Training inkl. Volumen/Intensität)"
    )

    user_prompt = (
        f"Aktuelle Gesundheits- & Trainingsdaten:\n{json.dumps(context_summary, ensure_ascii=False)}\n\n"
        f"Voice Check-in Transkript:\n\"{transcript}\""
    )

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {settings.openai_api_key}"},
                json={
                    "model": settings.openai_coach_model,
                    "response_format": {"type": "json_object"},
                    "temperature": 0.3,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                },
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            parsed = json.loads(content)
            parsed["model_used"] = settings.openai_coach_model
            return parsed
    except Exception:
        return _heuristic_checkin_analysis(transcript, snapshot)


def _heuristic_weekly_plan(snapshot: dict[str, Any], days_available: int, focus: str) -> dict[str, Any]:
    """Deterministic evidence-based weekly split generator when OpenAI key is missing."""
    readiness_score = (snapshot.get("readiness") or {}).get("score") or 70
    acwr = (snapshot.get("acwr") or {}).get("acwr") or 1.0
    vol_report = snapshot.get("muscle_volume") or []

    under_mev = [m["label"] for m in vol_report if m["status"] == "below_mev"]
    over_mrv = [m["label"] for m in vol_report if m["status"] == "over_mrv"]

    if days_available <= 3:
        split = "Ganzkörper (3x/Woche)"
        days = [
            {"day": "Montag", "session": "Ganzkörper A (Fokus Grundübungen)", "focus": "Kniebeugen, Bankdrücken, Rudern, Schulterdrücken", "intensity": "RPE 7.5–8.5"},
            {"day": "Mittwoch", "session": "Ganzkörper B (Fokus Posterior Chain)", "focus": "Rumänisches Kreuzheben, Schrägbank, Klimmzüge, Seitheben", "intensity": "RPE 7.5–8"},
            {"day": "Freitag", "session": "Ganzkörper C (Hypertrophie & Arme)", "focus": "Beinpresse, Latzug, Dips/Fliegende, Bizeps/Trizeps", "intensity": "RPE 8"},
        ]
    elif days_available == 4:
        split = "Upper / Lower (4x/Woche)"
        days = [
            {"day": "Montag", "session": "Upper A (Schwer)", "focus": "Bankdrücken, Langhantelrudern, OHP, Klimmzüge", "intensity": "RPE 8"},
            {"day": "Dienstag", "session": "Lower A (Quad-Fokus)", "focus": "Kniebeugen, Rumänisches Kreuzheben, Beinstrecker, Waden, Core", "intensity": "RPE 8"},
            {"day": "Donnerstag", "session": "Upper B (Volumen)", "focus": "Schrägbank KH, Latzug, Seitheben, Arme", "intensity": "RPE 7.5–8.5"},
            {"day": "Samstag", "session": "Lower B (Posterior-Fokus)", "focus": "Hip Thrusts, Beinpresse, Beinbeuger, Waden, Core", "intensity": "RPE 8"},
        ]
    else:
        split = "Push / Pull / Legs + Upper (5x/Woche)"
        days = [
            {"day": "Montag", "session": "Push", "focus": "Brust, vordere/seitliche Schultern, Trizeps", "intensity": "RPE 8"},
            {"day": "Dienstag", "session": "Pull", "focus": "Rückenbreite, Rückendichte, hintere Schulter, Bizeps", "intensity": "RPE 8"},
            {"day": "Mittwoch", "session": "Legs", "focus": "Quads, Beinbeuger, Glutes, Waden", "intensity": "RPE 8"},
            {"day": "Freitag", "session": "Upper Hypertrophy", "focus": "Schwachstellen-Volumen Oberkörper", "intensity": "RPE 7.5–8"},
            {"day": "Samstag", "session": "Lower / Conditioning", "focus": "Unilaterale Beine + Core + Zone 2", "intensity": "RPE 7.5"},
        ]

    if acwr > 1.35 or readiness_score < 50:
        deload_note = "ACWR/Readiness signalisieren erhöhte Ermüdung – starte die Woche mit -20 % Satzvolumen (Deload-Einstieg)."
    else:
        deload_note = "Belastung im Sweet Spot – planmäßige Progression über +1 Rep oder +2,5 kg bei den Hauptübungen."

    vol_adj = {}
    if under_mev:
        vol_adj["erhöhen (+2 Sätze)"] = ", ".join(under_mev[:4])
    if over_mrv:
        vol_adj["reduzieren (-20%)"] = ", ".join(over_mrv[:3])
    if not vol_adj:
        vol_adj["Status"] = "Alle Muskelgruppen im optimalen MEV–MAV-Bereich"

    rationale = (
        f"Auf Basis von {days_available} verfügbaren Tagen, Readiness {readiness_score}/100 und ACWR {acwr} "
        f"ist '{split}' optimal. {deload_note}"
        + (f" Fokuswunsch: {focus}." if focus else "")
    )

    return {
        "recommended_split": split,
        "rationale": rationale,
        "volume_adjustments": vol_adj,
        "days": days,
        "model_used": "local-rule-engine",
    }


async def generate_weekly_plan(
    settings: Settings,
    snapshot: dict[str, Any],
    days_available: int = 4,
    focus: str = "",
) -> dict[str, Any]:
    """Generate an adaptive weekly training plan using OpenAI (or rule-based fallback)."""
    if not settings.openai_api_key:
        plan = _heuristic_weekly_plan(snapshot, days_available, focus)
    else:
        payload_ctx = {
            "user_profile": snapshot.get("profile"),
            "days_available": days_available,
            "user_focus": focus,
            "readiness": snapshot.get("readiness"),
            "sleep_debt": snapshot.get("sleep_debt"),
            "illness_warning": snapshot.get("illness_warning"),
            "acwr": snapshot.get("acwr"),
            "muscle_volume_7d": snapshot.get("muscle_volume"),
            "muscle_recovery": snapshot.get("muscle_recovery"),
            "e1rm_trends": (snapshot.get("e1rm_trends") or [])[:6],
            "latest_checkin": snapshot.get("latest_checkin"),
        }

        system_prompt = (
            "Du bist ein hochqualifizierter Trainingswissenschaftler und Strength & Hypertrophy Coach. "
            "Erstelle auf Basis der echten OpenGym-, Fitbit- und Voice-Check-in-Daten einen optimalen Wochen-Trainingsplan. "
            "Beachte ACWR (Sweet Spot 0.8-1.3), MEV/MAV/MRV-Volumen-Landmarks, Muskel-Erholung und Schmerzhinweise. "
            "Antworte ausschließlich mit validem JSON mit exakt diesen Keys:\n"
            "- recommended_split (string, z.B. 'Upper / Lower (4x/Woche)')\n"
            "- rationale (string, 3-4 prägnante Sätze auf Deutsch, die Metriken explizit referenzieren)\n"
            "- volume_adjustments (object mit kurzen deutschen Key-Value-Empfehlungen je Muskelgruppe)\n"
            "- days (array aus Objekten mit Keys: day, session, focus, intensity)"
        )

        try:
            async with httpx.AsyncClient(timeout=40.0) as client:
                resp = await client.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers={"Authorization": f"Bearer {settings.openai_api_key}"},
                    json={
                        "model": settings.openai_coach_model,
                        "response_format": {"type": "json_object"},
                        "temperature": 0.35,
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": json.dumps(payload_ctx, ensure_ascii=False)},
                        ],
                    },
                )
                resp.raise_for_status()
                plan = json.loads(resp.json()["choices"][0]["message"]["content"])
                plan["model_used"] = settings.openai_coach_model
        except Exception:
            plan = _heuristic_weekly_plan(snapshot, days_available, focus)

    now_iso = datetime.now(timezone.utc).isoformat()
    today = datetime.now(timezone.utc).date()
    week_start = (today - timedelta(days=today.weekday())).isoformat()

    with get_conn(settings.db_path) as conn:
        conn.execute(
            """
            INSERT INTO coach_plans (
                created_at, week_start, recommended_split, rationale,
                volume_adjustments_json, days_json, readiness_context_json, model_used
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                now_iso,
                week_start,
                plan.get("recommended_split", "Individueller Split"),
                plan.get("rationale", ""),
                json.dumps(plan.get("volume_adjustments", {}), ensure_ascii=False),
                json.dumps(plan.get("days", []), ensure_ascii=False),
                json.dumps(
                    {
                        "readiness": (snapshot.get("readiness") or {}).get("score"),
                        "acwr": (snapshot.get("acwr") or {}).get("acwr"),
                    }
                ),
                plan.get("model_used", "unknown"),
            ),
        )

    plan["created_at"] = now_iso
    plan["week_start"] = week_start
    return plan


def save_checkin(
    db_path: str,
    transcript: str,
    analysis: dict[str, Any],
) -> dict[str, Any]:
    """Persist voice/text check-in and structured analysis."""
    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()
    date_str = now.strftime("%Y-%m-%d")

    with get_conn(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO voice_checkins (
                created_at, date, transcript, mood, energy, soreness, stress,
                sore_muscles_json, pain_flags_json, available_days_week,
                tags_json, summary, daily_recommendation, model_used
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                now_iso,
                date_str,
                transcript,
                analysis.get("mood"),
                analysis.get("energy"),
                analysis.get("soreness"),
                analysis.get("stress"),
                json.dumps(analysis.get("sore_muscles") or [], ensure_ascii=False),
                json.dumps(analysis.get("pain_flags") or [], ensure_ascii=False),
                analysis.get("available_days_week"),
                json.dumps(analysis.get("tags") or [], ensure_ascii=False),
                analysis.get("summary") or "",
                analysis.get("daily_recommendation") or "",
                analysis.get("model_used") or "unknown",
            ),
        )
        new_id = cur.lastrowid

    return {
        "id": new_id,
        "created_at": now_iso,
        "date": date_str,
        "transcript": transcript,
        **analysis,
    }
