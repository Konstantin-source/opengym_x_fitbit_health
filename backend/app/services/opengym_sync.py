"""Read-only connector for DuarteSantos8/openGym DATA_DIR and JSON exports."""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from app.database import get_conn

OPENGYM_CATALOGUE_BASE = "https://raw.githubusercontent.com/DuarteSantos8/openGym/main/catalogue"
_DE_I18N_CACHE: dict[str, str] | None = None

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
    "upper-chest": "chest",
    "brust": "chest",
    "lats": "back",
    "upper back": "back",
    "upper-back": "back",
    "middle back": "back",
    "mid-back": "back",
    "lower back": "back",
    "lower-back": "back",
    "traps": "back",
    "back": "back",
    "rücken": "back",
    "quadriceps": "quads",
    "quads": "quads",
    "legs": "quads",
    "beine": "quads",
    "adductors": "quads",
    "hamstrings": "hamstrings",
    "glutes": "glutes",
    "abductors": "glutes",
    "shoulders": "shoulders",
    "delts": "shoulders",
    "deltoids": "shoulders",
    "front-delts": "shoulders",
    "front delts": "shoulders",
    "side-delts": "shoulders",
    "lateral-delts": "shoulders",
    "rear-delts": "shoulders",
    "rear delts": "shoulders",
    "schulter": "shoulders",
    "biceps": "biceps",
    "bizeps": "biceps",
    "forearms": "biceps",
    "triceps": "triceps",
    "trizeps": "triceps",
    "calves": "calves",
    "waden": "calves",
    "abdominals": "core",
    "abs": "core",
    "obliques": "core",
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
    for key in ("exercises", "customExercises", "customEx", "exerciseCatalogue", "catalogue"):
        items = payload.get(key)
        if isinstance(items, dict):
            for ex_id, ex in items.items():
                if isinstance(ex, dict):
                    name = str(ex.get("n") or ex.get("name") or ex.get("title") or ex_id)
                    muscle = _extract_muscle_field(ex)
                    lookup[str(ex_id)] = (name, muscle)
        elif isinstance(items, list):
            for ex in items:
                if isinstance(ex, dict):
                    ex_id = str(ex.get("id") or ex.get("exerciseId") or ex.get("slug") or ex.get("n") or ex.get("name") or "")
                    name = str(ex.get("n") or ex.get("name") or ex.get("title") or ex_id)
                    muscle = _extract_muscle_field(ex)
                    if ex_id:
                        lookup[ex_id] = (name, muscle)
    # Also scan exOverrides if present
    overrides = payload.get("exOverrides")
    if isinstance(overrides, dict):
        for ex_id, ex in overrides.items():
            if isinstance(ex, dict) and str(ex_id) not in lookup:
                name = str(ex.get("n") or ex.get("name") or ex.get("title") or ex_id)
                muscle = _extract_muscle_field(ex)
                lookup[str(ex_id)] = (name, muscle)
    return lookup


def _extract_muscle_field(ex: dict[str, Any]) -> str | None:
    mmap = ex.get("muscleMap")
    if isinstance(mmap, dict):
        prim = mmap.get("primaries")
        if isinstance(prim, list) and prim:
            return str(prim[0])
    for key in ("muscleGroup", "primaryMuscle", "muscle", "target", "bodyPart", "category"):
        val = ex.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    muscles = ex.get("primaryMuscles") or ex.get("muscles")
    if isinstance(muscles, list) and muscles:
        return str(muscles[0])
    return None


def _load_de_i18n(client: httpx.Client) -> dict[str, str]:
    """Download and cache openGym German exercise name translations."""
    global _DE_I18N_CACHE
    if _DE_I18N_CACHE is not None:
        return _DE_I18N_CACHE
    try:
        r = client.get(f"{OPENGYM_CATALOGUE_BASE}/i18n/de.json")
        if r.status_code == 200:
            raw = r.json()
            if isinstance(raw, dict):
                _DE_I18N_CACHE = {
                    str(k): str(v.get("name") or "")
                    for k, v in raw.items()
                    if isinstance(v, dict) and v.get("name")
                }
                return _DE_I18N_CACHE
    except Exception:
        pass
    _DE_I18N_CACHE = {}
    return _DE_I18N_CACHE


def resolve_opengym_catalogue_ids(
    db_path: str,
    exercise_ids: set[str],
    fetch_remote: bool = True,
) -> dict[str, tuple[str, str | None]]:
    """Resolve openGym catalogue IDs (e.g. '0314', '2267') via SQLite cache + GitHub catalogue."""
    clean_ids = {eid.strip() for eid in exercise_ids if eid and eid.strip()}
    if not clean_ids:
        return {}

    resolved: dict[str, tuple[str, str | None]] = {}
    with get_conn(db_path) as conn:
        placeholders = ",".join("?" for _ in clean_ids)
        rows = conn.execute(
            f"SELECT id, name_de, name_en, muscle_group FROM exercise_catalogue WHERE id IN ({placeholders})",
            list(clean_ids),
        ).fetchall()
        for r in rows:
            name = r["name_de"] or r["name_en"] or r["id"]
            resolved[r["id"]] = (name, r["muscle_group"])

    missing = sorted(cid for cid in clean_ids if cid not in resolved)
    if not missing or not fetch_remote:
        return resolved

    try:
        with httpx.Client(timeout=8.0) as client:
            de_names = _load_de_i18n(client)
            to_store: list[tuple[str, str | None, str | None, str]] = []
            for cid in missing[:60]:
                try:
                    resp = client.get(f"{OPENGYM_CATALOGUE_BASE}/exercises/{cid}.json")
                    if resp.status_code != 200:
                        continue
                    ex_data = resp.json()
                    if not isinstance(ex_data, dict):
                        continue
                    name_en = str(ex_data.get("name") or cid).strip()
                    name_de = de_names.get(cid) or None
                    explicit_m = _extract_muscle_field(ex_data)
                    mg = map_muscle_group(name_en, explicit_m)
                    display_name = name_de or name_en.title()
                    resolved[cid] = (display_name, mg)
                    to_store.append((cid, name_de, name_en, mg))
                except Exception:
                    continue

            if to_store:
                with get_conn(db_path) as conn:
                    conn.executemany(
                        """
                        INSERT INTO exercise_catalogue (id, name_de, name_en, muscle_group)
                        VALUES (?, ?, ?, ?)
                        ON CONFLICT(id) DO UPDATE SET
                            name_de=COALESCE(excluded.name_de, exercise_catalogue.name_de),
                            name_en=COALESCE(excluded.name_en, exercise_catalogue.name_en),
                            muscle_group=excluded.muscle_group
                        """,
                        to_store,
                    )
    except Exception:
        pass

    return resolved


_DATE_KEYS = (
    "d",
    "date",
    "start",
    "started",
    "startedAt",
    "startTime",
    "end",
    "ended",
    "endedAt",
    "completedAt",
    "finishedAt",
    "ts",
    "startMs",
    "createdAt",
    "timestamp",
)


def _score_workout_list(items: list[dict[str, Any]], key_name: str) -> tuple[int, int]:
    """Score candidate arrays so actual logged workout history beats undated templates."""
    dated_count = 0
    logged_set_count = 0
    for item in items:
        if any(item.get(k) not in (None, "") for k in _DATE_KEYS):
            dated_count += 1
        exs = item.get("exercises") or item.get("items") or item.get("blocks") or item.get("entries") or []
        if isinstance(exs, list):
            for ex in exs:
                if isinstance(ex, dict) and isinstance(ex.get("sets"), list):
                    for s in ex["sets"]:
                        if isinstance(s, dict) and (
                            _to_float(s.get("reps") or s.get("repCount") or s.get("r"), 0) > 0
                            or _to_float(s.get("weightKg") or s.get("weight") or s.get("kg") or s.get("w"), 0) > 0
                        ):
                            logged_set_count += 1
                            break
    bonus = 5 if key_name in ("history", "workoutHistory", "sessions", "logs", "completedWorkouts") else 0
    return (dated_count * 10 + logged_set_count * 2 + bonus, len(items))


def _extract_workouts_list(payload: Any) -> list[dict[str, Any]]:
    """Defensively locate the best logged-workout array in OpenGym state JSON or exports."""
    if isinstance(payload, list):
        return [w for w in payload if isinstance(w, dict)]
    if not isinstance(payload, dict):
        return []

    candidates: list[tuple[tuple[int, int], list[dict[str, Any]]]] = []

    def _collect(obj: dict[str, Any]) -> None:
        for key in ("history", "workoutHistory", "sessions", "logs", "completedWorkouts", "workouts"):
            val = obj.get(key)
            items: list[dict[str, Any]] = []
            if isinstance(val, list):
                items = [w for w in val if isinstance(w, dict)]
            elif isinstance(val, dict):
                items = [
                    {"id": k, **v} if isinstance(v, dict) else {"id": k}
                    for k, v in val.items()
                ]
            if items:
                candidates.append((_score_workout_list(items, key), items))

    _collect(payload)
    for wrapper in ("state", "data"):
        nested = payload.get(wrapper)
        if isinstance(nested, dict):
            _collect(nested)

    if not candidates:
        return []
    candidates.sort(key=lambda c: c[0], reverse=True)
    return candidates[0][1]


def _extract_body_logs(payload: dict[str, Any], unit_lb: bool = False) -> list[tuple[str, float, float | None]]:
    """Extract (date, weight_kg, body_fat_pct) from OpenGym body weight logs."""
    results: list[tuple[str, float, float | None]] = []
    lb_factor = 0.45359237 if unit_lb else 1.0
    for key in ("bodyWeight", "bodyWeights", "bodyweight", "weightLogs", "weights", "measurements"):
        items = payload.get(key)
        if not isinstance(items, list):
            continue
        for entry in items:
            if not isinstance(entry, dict):
                continue
            raw_date = entry.get("d") or entry.get("date") or entry.get("timestamp") or entry.get("createdAt") or entry.get("loggedAt")
            _, date_str = _parse_iso_dt(raw_date)
            bf = entry.get("bodyFat") or entry.get("bodyFatPct") or entry.get("fatPct")
            bf_val = _to_float(bf) if bf is not None else None

            # openGym v2+: multiple weigh-ins per day under entry.ins = [{w, at}]
            if isinstance(entry.get("ins"), list) and entry["ins"]:
                weights = [_to_float(x.get("w") or x.get("weight"), 0.0) for x in entry["ins"] if isinstance(x, dict)]
                weights = [w for w in weights if w > 0]
                if weights:
                    avg_w = round((sum(weights) / len(weights)) * lb_factor, 2)
                    results.append((date_str, avg_w, bf_val))
                    continue

            weight = _to_float(
                entry.get("weightKg")
                or entry.get("weight_kg")
                or entry.get("weight")
                or entry.get("kg")
                or entry.get("w")
                or entry.get("value"),
                0.0,
            )
            if weight <= 0:
                continue
            results.append((date_str, round(weight * lb_factor, 2), bf_val))
    return results


def _collect_exercise_ids(raw_workouts: list[dict[str, Any]]) -> set[str]:
    ids: set[str] = set()
    for w in raw_workouts:
        exs = w.get("exercises") or w.get("items") or w.get("blocks") or w.get("entries") or w.get("performedExercises") or []
        if isinstance(exs, list):
            for ex in exs:
                if isinstance(ex, dict):
                    ex_id = str(ex.get("exerciseId") or ex.get("exId") or ex.get("id") or ex.get("slug") or "").strip()
                    if ex_id and not (ex.get("name") or ex.get("exerciseName") or ex.get("title")):
                        ids.add(ex_id)
    return ids


def parse_opengym_payload(
    payload: Any,
    extra_lookup: dict[str, tuple[str, str | None]] | None = None,
) -> tuple[list[dict[str, Any]], list[tuple[str, float, float | None]]]:
    """Normalize OpenGym state/export payload into workout dicts and body logs."""
    ex_lookup = _build_exercise_lookup(payload) if isinstance(payload, dict) else {}
    if extra_lookup:
        for k, v in extra_lookup.items():
            ex_lookup.setdefault(k, v)

    unit_lb = isinstance(payload, dict) and str(payload.get("unit") or "").lower() == "lb"
    lb_factor = 0.45359237 if unit_lb else 1.0
    effort_mode = str(payload.get("effort") or "").lower() if isinstance(payload, dict) else ""

    raw_workouts = _extract_workouts_list(payload)
    body_logs = _extract_body_logs(payload, unit_lb=unit_lb) if isinstance(payload, dict) else []

    normalized_workouts: list[dict[str, Any]] = []
    for idx, w in enumerate(raw_workouts):
        day_raw = w.get("d") or w.get("date")
        started_raw = (
            w.get("start")
            or w.get("started")
            or w.get("startedAt")
            or w.get("startTime")
            or w.get("startMs")
            or day_raw
            or w.get("completedAt")
            or w.get("finishedAt")
            or w.get("ts")
            or w.get("createdAt")
            or w.get("timestamp")
        )
        started_at, date_str = _parse_iso_dt(started_raw)
        if day_raw and re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(day_raw).strip()):
            date_str = str(day_raw).strip()

        ended_raw = w.get("end") or w.get("ended") or w.get("endedAt") or w.get("endTime") or w.get("finishedAt") or w.get("completedAt")
        duration_min = _to_float(w.get("durationMin") or w.get("durationMinutes"), 0.0)
        if duration_min <= 0 and (w.get("duration") or w.get("durationSec") or w.get("durationMs")):
            raw_dur = _to_float(w.get("duration") or w.get("durationSec") or w.get("durationMs"), 0.0)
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
        raw_exercises = w.get("exercises") or w.get("items") or w.get("blocks") or w.get("entries") or w.get("performedExercises") or []

        def _append_set_item(
            ex_id_val: str,
            ex_name_val: str,
            mg_val: str,
            s_idx_val: int,
            s_dict: dict[str, Any],
            force_warmup: int = 0,
        ) -> None:
            if s_dict.get("completed") is False or s_dict.get("done") is False:
                return
            reps = _to_float(s_dict.get("reps") or s_dict.get("repCount") or s_dict.get("r") or s_dict.get("count"), 0.0)
            raw_w = _to_float(
                s_dict.get("weightKg")
                or s_dict.get("weight_kg")
                or s_dict.get("weight")
                or s_dict.get("kg")
                or s_dict.get("w")
                or s_dict.get("load"),
                0.0,
            )
            weight_kg = round(raw_w * lb_factor, 2)
            rpe = s_dict.get("rpe") or s_dict.get("RPE")
            rpe_val = _to_float(rpe, 0.0) if rpe is not None else None
            if rpe_val is None and (s_dict.get("rir") is not None or s_dict.get("RIR") is not None):
                rir_val = _to_float(s_dict.get("rir") if s_dict.get("rir") is not None else s_dict.get("RIR"), -1.0)
                if 0 <= rir_val <= 6:
                    rpe_val = round(max(5.0, min(10.0, 10.0 - rir_val)), 1)
            if rpe_val is None and s_dict.get("e") is not None:
                e_val = _to_float(s_dict.get("e"), -1.0)
                if effort_mode == "rir" or 0 <= e_val <= 5:
                    if 0 <= e_val <= 6:
                        rpe_val = round(max(5.0, min(10.0, 10.0 - e_val)), 1)
                elif 5.0 <= e_val <= 10.0:
                    rpe_val = round(e_val, 1)
            if rpe_val is not None and rpe_val <= 0:
                rpe_val = None
            set_type = str(s_dict.get("type") or s_dict.get("kind") or "").lower()
            is_warmup = 1 if (force_warmup or s_dict.get("isWarmup") or s_dict.get("warmup") or s_dict.get("wu") or set_type == "warmup") else 0

            if reps <= 0 and weight_kg <= 0:
                return
            effective_reps = reps
            if not is_warmup and rpe_val is not None and 5.0 <= rpe_val <= 10.0:
                rir_adj = max(0.0, min(5.0, 10.0 - rpe_val))
                effective_reps = reps + rir_adj
            sets_out.append(
                {
                    "exercise_id": ex_id_val or None,
                    "exercise_name": ex_name_val,
                    "muscle_group": mg_val,
                    "set_index": s_idx_val,
                    "reps": reps,
                    "weight_kg": weight_kg,
                    "rpe": rpe_val,
                    "is_warmup": is_warmup,
                    "estimated_1rm": 0.0 if is_warmup else calculate_epley_1rm(weight_kg, effective_reps),
                }
            )

        if isinstance(raw_exercises, list):
            for ex in raw_exercises:
                if not isinstance(ex, dict):
                    continue
                ex_id = str(ex.get("exerciseId") or ex.get("exId") or ex.get("id") or ex.get("slug") or "")
                looked_name, looked_muscle = ex_lookup.get(ex_id, ("", None))
                ex_name = str(ex.get("name") or ex.get("exerciseName") or ex.get("title") or looked_name or ex_id or "Exercise").strip()
                explicit_muscle = _extract_muscle_field(ex) or looked_muscle
                muscle_group = map_muscle_group(ex_name, explicit_muscle)

                raw_sets = ex.get("sets") or []
                if isinstance(raw_sets, list):
                    for s_idx, s in enumerate(raw_sets):
                        if not isinstance(s, dict):
                            continue
                        if isinstance(s.get("sides"), dict):
                            wu_flag = 1 if (s.get("isWarmup") or s.get("warmup") or s.get("wu") or str(s.get("type") or "").lower() == "warmup") else 0
                            for side_key in ("L", "R"):
                                side_obj = s["sides"].get(side_key)
                                if isinstance(side_obj, dict):
                                    _append_set_item(ex_id, ex_name, muscle_group, s_idx, side_obj, force_warmup=wu_flag)
                        else:
                            _append_set_item(ex_id, ex_name, muscle_group, s_idx, s)

        # Fallback if workout has flat 'sets' directly
        if not sets_out and isinstance(w.get("sets"), list):
            for s_idx, s in enumerate(w["sets"]):
                if not isinstance(s, dict):
                    continue
                ex_name = str(s.get("exerciseName") or s.get("exercise") or "Exercise")
                mg = map_muscle_group(ex_name, s.get("muscleGroup"))
                _append_set_item(str(s.get("exerciseId") or ""), ex_name, mg, s_idx, s)

        # Skip undated routine templates that have no logged sets
        if started_raw in (None, "") and not sets_out:
            continue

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


def persist_opengym_data(
    db_path: str,
    payload: Any,
    source_label: str = "opengym",
    replace_source_workouts: bool = False,
    fetch_remote_catalogue: bool = True,
) -> dict[str, Any]:
    """Parse and upsert OpenGym workouts and body weight logs into SQLite."""
    raw_workouts = _extract_workouts_list(payload)
    ex_ids = _collect_exercise_ids(raw_workouts)
    extra_lookup = resolve_opengym_catalogue_ids(db_path, ex_ids, fetch_remote=fetch_remote_catalogue)
    workouts, body_logs = parse_opengym_payload(payload, extra_lookup=extra_lookup)
    now_iso = datetime.now(timezone.utc).isoformat()

    with get_conn(db_path) as conn:
        if replace_source_workouts and workouts:
            fresh_ids = [w["id"] for w in workouts]
            placeholders = ",".join("?" for _ in fresh_ids)
            conn.execute(
                f"DELETE FROM workouts WHERE source = 'opengym' AND id NOT IN ({placeholders})",
                fresh_ids,
            )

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

        res = persist_opengym_data(
            db_path,
            content,
            source_label="opengym_dir",
            replace_source_workouts=(len(state_files) == 1),
        )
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


def inspect_opengym_dir(data_dir: str) -> dict[str, Any]:
    """Return anonymized structural metadata of OpenGym DATA_DIR for debugging schema mismatches."""
    base = Path(data_dir)
    if not base.exists() or not base.is_dir():
        return {"exists": False, "data_dir": data_dir, "files": []}

    files_info: list[dict[str, Any]] = []
    for p in sorted(base.glob("*.json")):
        if p.name == "db.json":
            files_info.append({"name": p.name, "size_bytes": p.stat().st_size, "skipped": True})
            continue
        entry: dict[str, Any] = {"name": p.name, "size_bytes": p.stat().st_size}
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                entry["top_keys"] = sorted(data.keys())
                counts: dict[str, Any] = {}
                samples: dict[str, Any] = {}
                for k, v in data.items():
                    if isinstance(v, list):
                        counts[k] = len(v)
                        if v and isinstance(v[0], dict):
                            samples[k] = sorted(v[0].keys())
                            # Inspect nested exercises/sets keys for the first item
                            ex_list = v[0].get("exercises") or v[0].get("items") or []
                            if isinstance(ex_list, list) and ex_list and isinstance(ex_list[0], dict):
                                samples[f"{k}[0].exercises[0]"] = sorted(ex_list[0].keys())
                                st_list = ex_list[0].get("sets") or []
                                if isinstance(st_list, list) and st_list and isinstance(st_list[0], dict):
                                    samples[f"{k}[0].exercises[0].sets[0]"] = sorted(st_list[0].keys())
                    elif isinstance(v, dict):
                        counts[k] = f"dict({len(v)})"
                entry["counts"] = counts
                entry["sample_keys"] = samples
            elif isinstance(data, list):
                entry["top_type"] = f"list({len(data)})"
        except Exception as exc:
            entry["error"] = str(exc)
        files_info.append(entry)

    return {"exists": True, "data_dir": data_dir, "files": files_info}
