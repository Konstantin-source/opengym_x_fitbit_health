"""Read-only connector for DuarteSantos8/openGym DATA_DIR and JSON exports."""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.database import get_conn

MUSCLE_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("hamstrings", ("romanian", "rdl", "leg curl", "hamstring", "good morning", "beinbeuger", "beuger", "gestrecktes kreuzheben", "rumänisches kreuzheben")),
    ("chest", ("bench", "chest", "pec", "fly", "push up", "push-up", "dip", "bankdrück", "brust", "fliegende", "schrägbank", "liegestütz")),
    ("back", ("row", "pull up", "pull-up", "pulldown", "lat", "chin up", "chin-up", "deadlift", "back", "ruder", "klimmzug", "latzug", "kreuzheben", "rücken", "hyperextension", "face pull")),
    ("quads", ("squat", "leg press", "leg extension", "lunge", "split squat", "hack squat", "kniebeug", "beinpress", "beinstrecker", "ausfallschritt", "quad")),
    ("glutes", ("hip thrust", "glute", "bridge", "kickback", "gesäß", "po")),
    ("shoulders", ("overhead press", "ohp", "shoulder", "lateral raise", "rear delt", "arnold", "military", "schulter", "seitheben", "frontheben", "überkopf")),
    ("biceps", ("bicep", "curl", "hammer", "preacher", "bizeps", "konzentrationscurl")),
    ("triceps", ("tricep", "pushdown", "skullcrusher", "french press", "overhead extension", "trizeps", "kickback")),
    ("calves", ("calf", "calves", "waden")),
    ("core", ("plank", "crunch", "ab ", "abs", "sit up", "sit-up", "leg raise", "russian twist", "bauch", "core", "rumpf")),
]

MUSCLE_SYNONYMS: dict[str, str] = {
    "pectorals": "chest",
    "chest": "chest",
    "brust": "chest",
    "lats": "back",
    "upper back": "back",
    "middle back": "back",
    "lower back": "back",
    "traps": "back",
    "back": "back",
    "rücken": "back",
    "quadriceps": "quads",
    "quads": "quads",
    "legs": "quads",
    "beine": "quads",
    "hamstrings": "hamstrings",
    "glutes": "glutes",
    "shoulders": "shoulders",
    "delts": "shoulders",
    "deltoids": "shoulders",
    "schulter": "shoulders",
    "biceps": "biceps",
    "bizeps": "biceps",
    "triceps": "triceps",
    "trizeps": "triceps",
    "calves": "calves",
    "waden": "calves",
    "abdominals": "core",
    "abs": "core",
    "core": "core",
    "bauch": "core",
}


def map_muscle_group(exercise_name: str, explicit_muscle: str | None = None) -> str:
    """Resolve an exercise or explicit muscle string into a canonical muscle group."""
    if explicit_muscle:
        norm = explicit_muscle.strip().lower()
        if norm in MUSCLE_SYNONYMS:
            return MUSCLE_SYNONYMS[norm]
        for key, canonical in MUSCLE_SYNONYMS.items():
            if key in norm:
                return canonical

    lowered = (exercise_name or "").lower()
    for canonical, keywords in MUSCLE_KEYWORDS:
        if any(kw in lowered for kw in keywords):
            return canonical
    return "other"


def calculate_epley_1rm(weight_kg: float, reps: float) -> float:
    """Estimate 1-Rep Max using the Epley formula (returns weight for 1 rep)."""
    if weight_kg <= 0 or reps <= 0:
        return 0.0
    if reps == 1:
        return round(weight_kg, 2)
    return round(weight_kg * (1.0 + min(reps, 30.0) / 30.0), 2)


def _parse_iso_dt(value: Any) -> tuple[str, str]:
    """Return (iso_timestamp, YYYY-MM-DD) from timestamps, epoch ms/s, or date strings."""
    if value is None or value == "":
        now = datetime.now(timezone.utc)
        return now.isoformat(), now.strftime("%Y-%m-%d")

    if isinstance(value, (int, float)):
        ts = float(value)
        if ts > 1e12:  # epoch milliseconds
            ts /= 1000.0
        dt = datetime.fromtimestamp(ts, tz=timezone.utc)
        return dt.isoformat(), dt.strftime("%Y-%m-%d")

    text = str(value).strip()
    if re.fullmatch(r"\d{10,13}", text):
        ts = float(text)
        if ts > 1e12:
            ts /= 1000.0
        dt = datetime.fromtimestamp(ts, tz=timezone.utc)
        return dt.isoformat(), dt.strftime("%Y-%m-%d")

    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return f"{text}T12:00:00+00:00", text

    try:
        cleaned = text.replace("Z", "+00:00")
        dt = datetime.fromisoformat(cleaned)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.isoformat(), dt.strftime("%Y-%m-%d")
    except ValueError:
        now = datetime.now(timezone.utc)
        return now.isoformat(), now.strftime("%Y-%m-%d")


def _to_float(val: Any, default: float = 0.0) -> float:
    if val is None or val == "":
        return default
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _build_exercise_lookup(payload: dict[str, Any]) -> dict[str, tuple[str, str | None]]:
    """Build lookup map from exerciseId -> (name, primary_muscle)."""
    lookup: dict[str, tuple[str, str | None]] = {}
    for key in ("exercises", "customExercises", "exerciseCatalogue", "catalogue"):
        items = payload.get(key)
        if isinstance(items, dict):
            for ex_id, ex in items.items():
                if isinstance(ex, dict):
                    name = str(ex.get("name") or ex.get("title") or ex_id)
                    muscle = _extract_muscle_field(ex)
                    lookup[str(ex_id)] = (name, muscle)
        elif isinstance(items, list):
            for ex in items:
                if isinstance(ex, dict):
                    ex_id = str(ex.get("id") or ex.get("exerciseId") or ex.get("slug") or ex.get("name") or "")
                    name = str(ex.get("name") or ex.get("title") or ex_id)
                    muscle = _extract_muscle_field(ex)
                    if ex_id:
                        lookup[ex_id] = (name, muscle)
    return lookup


def _extract_muscle_field(ex: dict[str, Any]) -> str | None:
    for key in ("muscleGroup", "primaryMuscle", "muscle", "target", "category"):
        val = ex.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    muscles = ex.get("primaryMuscles") or ex.get("muscles")
    if isinstance(muscles, list) and muscles:
        return str(muscles[0])
    return None


def _extract_workouts_list(payload: Any) -> list[dict[str, Any]]:
    """Defensively locate workout arrays in OpenGym state JSON or exports."""
    if isinstance(payload, list):
        return [w for w in payload if isinstance(w, dict)]
    if not isinstance(payload, dict):
        return []

    for key in ("workouts", "history", "workoutHistory", "sessions", "logs"):
        candidate = payload.get(key)
        if isinstance(candidate, list):
            return [w for w in candidate if isinstance(w, dict)]
        if isinstance(candidate, dict):
            return [
                {"id": k, **v} if isinstance(v, dict) else {"id": k}
                for k, v in candidate.items()
            ]

    # Sometimes nested under state/data
    for wrapper in ("state", "data"):
        nested = payload.get(wrapper)
        if isinstance(nested, dict):
            found = _extract_workouts_list(nested)
            if found:
                return found
    return []


def _extract_body_logs(payload: dict[str, Any]) -> list[tuple[str, float, float | None]]:
    """Extract (date, weight_kg, body_fat_pct) from OpenGym body weight logs."""
    results: list[tuple[str, float, float | None]] = []
    for key in ("bodyWeight", "bodyWeights", "bodyweight", "weightLogs", "weights", "measurements"):
        items = payload.get(key)
        if not isinstance(items, list):
            continue
        for entry in items:
            if not isinstance(entry, dict):
                continue
            weight = _to_float(entry.get("weightKg") or entry.get("weight_kg") or entry.get("weight") or entry.get("kg") or entry.get("value"), 0.0)
            if weight <= 0:
                continue
            _, date_str = _parse_iso_dt(entry.get("date") or entry.get("timestamp") or entry.get("createdAt") or entry.get("loggedAt"))
            bf = entry.get("bodyFat") or entry.get("bodyFatPct") or entry.get("fatPct")
            results.append((date_str, weight, _to_float(bf) if bf is not None else None))
    return results


def parse_opengym_payload(payload: Any) -> tuple[list[dict[str, Any]], list[tuple[str, float, float | None]]]:
    """Normalize OpenGym state/export payload into workout dicts and body logs."""
    ex_lookup = _build_exercise_lookup(payload) if isinstance(payload, dict) else {}
    raw_workouts = _extract_workouts_list(payload)
    body_logs = _extract_body_logs(payload) if isinstance(payload, dict) else []

    normalized_workouts: list[dict[str, Any]] = []
    for idx, w in enumerate(raw_workouts):
        started_raw = (
            w.get("startedAt")
            or w.get("startTime")
            or w.get("date")
            or w.get("createdAt")
            or w.get("timestamp")
        )
        started_at, date_str = _parse_iso_dt(started_raw)

        ended_raw = w.get("endedAt") or w.get("endTime") or w.get("finishedAt")
        duration_min = _to_float(w.get("durationMin") or w.get("durationMinutes"), 0.0)
        if duration_min <= 0 and w.get("duration"):
            raw_dur = _to_float(w.get("duration"), 0.0)
            # OpenGym often stores duration in seconds or ms
            if raw_dur > 10000:
                duration_min = round(raw_dur / 60000.0, 1)
            elif raw_dur > 300:
                duration_min = round(raw_dur / 60.0, 1)
            else:
                duration_min = round(raw_dur, 1)
        elif duration_min <= 0 and ended_raw and started_raw:
            end_iso, _ = _parse_iso_dt(ended_raw)
            try:
                delta = datetime.fromisoformat(end_iso) - datetime.fromisoformat(started_at)
                if delta.total_seconds() > 0:
                    duration_min = round(delta.total_seconds() / 60.0, 1)
            except Exception:
                pass
        if duration_min <= 0:
            duration_min = 45.0

        title = str(w.get("title") or w.get("name") or w.get("routineName") or "OpenGym Workout").strip()
        notes = str(w.get("notes") or w.get("note") or "").strip() or None

        raw_id = w.get("id") or w.get("_id") or w.get("uuid")
        if not raw_id:
            digest = hashlib.sha1(f"{started_at}:{title}:{idx}".encode("utf-8")).hexdigest()[:12]
            raw_id = f"og_{date_str}_{digest}"

        # Extract exercises & sets
        sets_out: list[dict[str, Any]] = []
        raw_exercises = w.get("exercises") or w.get("items") or w.get("blocks") or []
        if isinstance(raw_exercises, list):
            for ex in raw_exercises:
                if not isinstance(ex, dict):
                    continue
                ex_id = str(ex.get("exerciseId") or ex.get("id") or ex.get("slug") or "")
                looked_name, looked_muscle = ex_lookup.get(ex_id, ("", None))
                ex_name = str(ex.get("name") or ex.get("exerciseName") or ex.get("title") or looked_name or ex_id or "Exercise").strip()
                explicit_muscle = _extract_muscle_field(ex) or looked_muscle
                muscle_group = map_muscle_group(ex_name, explicit_muscle)

                raw_sets = ex.get("sets") or []
                if isinstance(raw_sets, list):
                    for s_idx, s in enumerate(raw_sets):
                        if not isinstance(s, dict):
                            continue
                        # Skip explicitly uncompleted sets if 'completed' flag is present and False
                        if s.get("completed") is False or s.get("done") is False:
                            continue
                        reps = _to_float(s.get("reps") or s.get("repCount") or s.get("count"), 0.0)
                        weight_kg = _to_float(
                            s.get("weightKg")
                            or s.get("weight_kg")
                            or s.get("weight")
                            or s.get("kg")
                            or s.get("load"),
                            0.0,
                        )
                        rpe = s.get("rpe") or s.get("RPE")
                        rpe_val = _to_float(rpe, 0.0) if rpe is not None else None
                        if rpe_val is not None and rpe_val <= 0:
                            rpe_val = None
                        set_type = str(s.get("type") or s.get("kind") or "").lower()
                        is_warmup = 1 if (s.get("isWarmup") or s.get("warmup") or set_type == "warmup") else 0

                        if reps <= 0 and weight_kg <= 0:
                            continue

                        sets_out.append(
                            {
                                "exercise_id": ex_id or None,
                                "exercise_name": ex_name,
                                "muscle_group": muscle_group,
                                "set_index": s_idx,
                                "reps": reps,
                                "weight_kg": weight_kg,
                                "rpe": rpe_val,
                                "is_warmup": is_warmup,
                                "estimated_1rm": 0.0 if is_warmup else calculate_epley_1rm(weight_kg, reps),
                            }
                        )

        # Fallback if workout has flat 'sets' directly
        if not sets_out and isinstance(w.get("sets"), list):
            for s_idx, s in enumerate(w["sets"]):
                if not isinstance(s, dict):
                    continue
                ex_name = str(s.get("exerciseName") or s.get("exercise") or "Exercise")
                reps = _to_float(s.get("reps"), 0.0)
                weight_kg = _to_float(s.get("weightKg") or s.get("weight"), 0.0)
                is_warmup = 1 if s.get("isWarmup") else 0
                if reps <= 0 and weight_kg <= 0:
                    continue
                sets_out.append(
                    {
                        "exercise_id": s.get("exerciseId"),
                        "exercise_name": ex_name,
                        "muscle_group": map_muscle_group(ex_name, s.get("muscleGroup")),
                        "set_index": s_idx,
                        "reps": reps,
                        "weight_kg": weight_kg,
                        "rpe": _to_float(s.get("rpe")) if s.get("rpe") is not None else None,
                        "is_warmup": is_warmup,
                        "estimated_1rm": 0.0 if is_warmup else calculate_epley_1rm(weight_kg, reps),
                    }
                )

        working_sets = [s for s in sets_out if not s["is_warmup"]]
        total_volume = round(sum(s["reps"] * max(s["weight_kg"], 1.0) for s in working_sets), 1)
        total_sets = len(working_sets)
        rpes = [s["rpe"] for s in working_sets if s["rpe"] is not None]
        rpe_avg = round(sum(rpes) / len(rpes), 2) if rpes else None

        # Session Load: Foster sRPE * duration or volume-normalized load if no RPE
        eff_rpe = rpe_avg if rpe_avg is not None else 7.5
        if total_sets > 0:
            session_load = round((duration_min * eff_rpe) + (total_sets * 6.0), 1)
        else:
            session_load = round(duration_min * eff_rpe, 1)

        normalized_workouts.append(
            {
                "id": str(raw_id),
                "source": "opengym",
                "started_at": started_at,
                "date": date_str,
                "duration_min": duration_min,
                "title": title,
                "notes": notes,
                "total_volume_kg": total_volume,
                "total_sets": total_sets,
                "session_load": session_load,
                "rpe_avg": rpe_avg,
                "sets": sets_out,
                "raw_json": json.dumps(w, ensure_ascii=False),
            }
        )

    return normalized_workouts, body_logs


def persist_opengym_data(db_path: str, payload: Any, source_label: str = "opengym") -> dict[str, Any]:
    """Parse and upsert OpenGym workouts and body weight logs into SQLite."""
    workouts, body_logs = parse_opengym_payload(payload)
    now_iso = datetime.now(timezone.utc).isoformat()

    with get_conn(db_path) as conn:
        for w in workouts:
            conn.execute(
                """
                INSERT INTO workouts (id, source, started_at, date, duration_min, title, notes, total_volume_kg, total_sets, session_load, rpe_avg, raw_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    started_at=excluded.started_at,
                    date=excluded.date,
                    duration_min=excluded.duration_min,
                    title=excluded.title,
                    notes=excluded.notes,
                    total_volume_kg=excluded.total_volume_kg,
                    total_sets=excluded.total_sets,
                    session_load=excluded.session_load,
                    rpe_avg=excluded.rpe_avg,
                    raw_json=excluded.raw_json
                """,
                (
                    w["id"],
                    w["source"],
                    w["started_at"],
                    w["date"],
                    w["duration_min"],
                    w["title"],
                    w["notes"],
                    w["total_volume_kg"],
                    w["total_sets"],
                    w["session_load"],
                    w["rpe_avg"],
                    w["raw_json"],
                ),
            )
            conn.execute("DELETE FROM workout_sets WHERE workout_id = ?", (w["id"],))
            for s in w["sets"]:
                conn.execute(
                    """
                    INSERT INTO workout_sets (workout_id, exercise_id, exercise_name, muscle_group, set_index, reps, weight_kg, rpe, is_warmup, estimated_1rm)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        w["id"],
                        s["exercise_id"],
                        s["exercise_name"],
                        s["muscle_group"],
                        s["set_index"],
                        s["reps"],
                        s["weight_kg"],
                        s["rpe"],
                        s["is_warmup"],
                        s["estimated_1rm"],
                    ),
                )

        for date_str, weight_kg, bf_pct in body_logs:
            conn.execute(
                """
                INSERT INTO body_metrics (date, weight_kg, body_fat_pct, source)
                VALUES (?, ?, ?, 'opengym')
                ON CONFLICT(date) DO UPDATE SET
                    weight_kg=excluded.weight_kg,
                    body_fat_pct=COALESCE(excluded.body_fat_pct, body_metrics.body_fat_pct)
                """,
                (date_str, weight_kg, bf_pct),
            )

        conn.execute(
            """
            INSERT INTO sync_log (source, status, records_synced, message, synced_at)
            VALUES (?, 'ok', ?, ?, ?)
            """,
            (
                source_label,
                len(workouts),
                f"{len(workouts)} Workouts und {len(body_logs)} Gewichtseintraege synchronisiert.",
                now_iso,
            ),
        )

    return {
        "status": "ok",
        "workouts_synced": len(workouts),
        "body_logs_synced": len(body_logs),
        "synced_at": now_iso,
    }


def sync_from_opengym_dir(db_path: str, data_dir: str, preferred_user_id: str = "") -> dict[str, Any]:
    """Read DuarteSantos8/openGym DATA_DIR (state-*.json) in read-only mode."""
    base = Path(data_dir)
    if not base.exists() or not base.is_dir():
        msg = f"OpenGym-Verzeichnis nicht gefunden: {data_dir}"
        now_iso = datetime.now(timezone.utc).isoformat()
        with get_conn(db_path) as conn:
            conn.execute(
                "INSERT INTO sync_log (source, status, records_synced, message, synced_at) VALUES ('opengym_dir', 'skipped', 0, ?, ?)",
                (msg, now_iso),
            )
        return {"status": "skipped", "workouts_synced": 0, "body_logs_synced": 0, "message": msg}

    state_files = sorted(base.glob("state-*.json"))
    if preferred_user_id:
        specific = base / f"state-{preferred_user_id}.json"
        if specific.exists():
            state_files = [specific]

    # Fallback: check any .json export files if no state-*.json present
    if not state_files:
        candidates = [p for p in sorted(base.glob("*.json")) if p.name != "db.json"]
        state_files = candidates

    if not state_files:
        msg = f"Keine state-*.json Dateien in {data_dir} gefunden."
        now_iso = datetime.now(timezone.utc).isoformat()
        with get_conn(db_path) as conn:
            conn.execute(
                "INSERT INTO sync_log (source, status, records_synced, message, synced_at) VALUES ('opengym_dir', 'empty', 0, ?, ?)",
                (msg, now_iso),
            )
        return {"status": "empty", "workouts_synced": 0, "body_logs_synced": 0, "message": msg}

    total_workouts = 0
    total_body = 0
    files_read: list[str] = []

    for sf in state_files:
        try:
            content = json.loads(sf.read_text(encoding="utf-8"))
        except Exception as exc:
            now_iso = datetime.now(timezone.utc).isoformat()
            with get_conn(db_path) as conn:
                conn.execute(
                    "INSERT INTO sync_log (source, status, records_synced, message, synced_at) VALUES ('opengym_dir', 'error', 0, ?, ?)",
                    (f"Fehler beim Lesen von {sf.name}: {exc}", now_iso),
                )
            continue

        res = persist_opengym_data(db_path, content, source_label="opengym_dir")
        total_workouts += res["workouts_synced"]
        total_body += res["body_logs_synced"]
        files_read.append(sf.name)

    return {
        "status": "ok",
        "files": files_read,
        "workouts_synced": total_workouts,
        "body_logs_synced": total_body,
        "synced_at": datetime.now(timezone.utc).isoformat(),
    }
