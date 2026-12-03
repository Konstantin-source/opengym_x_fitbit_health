"""Read-only openGym DATA_DIR reader, exercise resolver, and PR/analytics engine."""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta
import json
import logging
from pathlib import Path
import re
from typing import Any, Optional

from app.config import settings

logger = logging.getLogger(__name__)

_CATALOG_PATH = Path(__file__).resolve().parent / "data" / "opengym_exercises.json"
_CATALOG_CACHE: Optional[dict[str, list[str]]] = None
_STATE_CACHE: dict[str, Any] = {"key": None, "index": None}

_UID_RE = re.compile(r"^[a-zA-Z0-9_-]+$")
_STATE_FILE_RE = re.compile(r"^state-([a-zA-Z0-9_-]+)\.json$")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_BODYPART_DE: dict[str, str] = {
    "chest": "Brust",
    "pectorals": "Brust",
    "back": "Rücken",
    "lats": "Rücken",
    "upper back": "Rücken",
    "traps": "Nacken",
    "neck": "Nacken",
    "shoulders": "Schultern",
    "delts": "Schultern",
    "upper arms": "Arme",
    "lower arms": "Arme",
    "arms": "Arme",
    "biceps": "Arme",
    "triceps": "Arme",
    "forearms": "Arme",
    "upper legs": "Beine",
    "lower legs": "Beine",
    "legs": "Beine",
    "quads": "Beine",
    "hamstrings": "Beine",
    "glutes": "Beine",
    "calves": "Beine",
    "adductors": "Beine",
    "abductors": "Beine",
    "waist": "Core",
    "abs": "Core",
    "core": "Core",
    "obliques": "Core",
    "cardio": "Cardio",
    "cardiovascular system": "Cardio",
}


def clear_cache() -> None:
    """Clears the in-memory parsed openGym state cache."""
    _STATE_CACHE["key"] = None
    _STATE_CACHE["index"] = None


def _load_catalog() -> dict[str, list[str]]:
    global _CATALOG_CACHE
    if _CATALOG_CACHE is None:
        try:
            if _CATALOG_PATH.is_file():
                _CATALOG_CACHE = json.loads(_CATALOG_PATH.read_text(encoding="utf-8"))
            else:
                _CATALOG_CACHE = {}
        except Exception as exc:
            logger.warning("Failed to load openGym catalog: %s", exc)
            _CATALOG_CACHE = {}
    return _CATALOG_CACHE


def _read_json_safe(path: Path) -> Optional[dict[str, Any]]:
    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
        return data if isinstance(data, dict) else None
    except Exception as exc:
        logger.warning("Failed to read openGym JSON %s: %s", path.name, exc)
        return None


def _to_num(val: Any) -> Optional[float]:
    if isinstance(val, bool) or val is None:
        return None
    try:
        num = float(val)
        return num if num == num else None  # reject NaN
    except (TypeError, ValueError):
        return None


def _fmt_de(val: float, decimals: int = 1) -> str:
    if decimals == 0 or float(val).is_integer():
        return f"{int(round(val)):,}".replace(",", ".")
    s = f"{val:.{decimals}f}".rstrip("0").rstrip(".")
    return s.replace(".", ",")


def _merged_into(ex_merged: dict[str, Any], ex_id: str) -> str:
    cur = str(ex_id)
    seen = {cur}
    for _ in range(16):
        node = ex_merged.get(cur)
        into = node.get("into") if isinstance(node, dict) else None
        if not into:
            return cur
        nxt = str(into)
        if nxt in seen:
            return cur
        seen.add(nxt)
        cur = nxt
    return cur


def _map_bodypart_de(bp: Optional[str], snapshot: Any = None) -> str:
    if bp:
        mapped = _BODYPART_DE.get(str(bp).strip().lower())
        if mapped:
            return mapped
    if isinstance(snapshot, dict) and snapshot:
        # Pick highest-weighted muscle in snapshot
        best_key = max(
            snapshot.keys(),
            key=lambda k: _to_num(snapshot.get(k)) or 0.0,
        )
        mapped = _BODYPART_DE.get(str(best_key).strip().lower())
        if mapped:
            return mapped
    elif isinstance(snapshot, str) and snapshot.strip():
        mapped = _BODYPART_DE.get(snapshot.strip().lower())
        if mapped:
            return mapped
    return "Sonstiges"


def _resolve_exercise_info(
    raw_id: Any,
    entry: dict[str, Any],
    state: dict[str, Any],
    custom_map: dict[str, dict[str, Any]],
    shown_names: dict[str, Any],
    ex_merged: dict[str, Any],
    catalog: dict[str, list[str]],
) -> tuple[str, str, str]:
    canon_id = _merged_into(ex_merged, str(raw_id or "").strip())
    custom = custom_map.get(canon_id) or custom_map.get(str(raw_id or "").strip())
    cat = catalog.get(canon_id) or catalog.get(str(raw_id or "").strip())

    shown = shown_names.get(canon_id) or shown_names.get(str(raw_id or "").strip())
    custom_name = ""
    if isinstance(custom, dict):
        custom_name = str(custom.get("n") or custom.get("name") or "").strip()
    entry_name = str(entry.get("n") or entry.get("name") or "").strip()
    cat_name = cat[0] if cat and len(cat) >= 1 else ""

    name = (
        (str(shown).strip() if isinstance(shown, str) and shown.strip() else "")
        or custom_name
        or entry_name
        or cat_name
        or canon_id
    )

    bp_raw = (
        (custom.get("bp") if isinstance(custom, dict) else None)
        or (cat[1] if cat and len(cat) >= 2 else None)
    )
    muscle_de = _map_bodypart_de(bp_raw, entry.get("muscleSnapshot"))
    return canon_id, name, muscle_de


def _is_warmup_set(s: dict[str, Any]) -> bool:
    phase = s.get("phase")
    if phase is not None and str(phase).strip() != "":
        return str(phase).strip().lower() == "warmup"
    return bool(s.get("warmup"))


def _has_numeric_work(s: dict[str, Any]) -> bool:
    if isinstance(s.get("sides"), dict):
        sides = s["sides"]
        return any(_has_numeric_work(sides.get(k) or {}) for k in ("L", "R") if isinstance(sides.get(k), dict))
    for key in ("w", "r", "sec", "min", "km"):
        if _to_num(s.get(key)) is not None:
            return True
    return False


def _set_is_done(s: dict[str, Any], fallback_done: bool) -> bool:
    if isinstance(s.get("sides"), dict):
        sides = s["sides"]
        l_side = sides.get("L") if isinstance(sides.get("L"), dict) else {}
        r_side = sides.get("R") if isinstance(sides.get("R"), dict) else {}
        if "done" in l_side or "done" in r_side:
            return bool(l_side.get("done") is True or r_side.get("done") is True)
        return fallback_done and _has_numeric_work(s)
    if "done" in s:
        return s.get("done") is True
    return fallback_done and _has_numeric_work(s)


def _extract_side_parts(s: dict[str, Any]) -> list[dict[str, Any]]:
    sides = s.get("sides")
    if isinstance(sides, dict) and (isinstance(sides.get("L"), dict) or isinstance(sides.get("R"), dict)):
        parts = []
        for side_key in ("L", "R"):
            side = sides.get(side_key)
            if isinstance(side, dict):
                if "done" not in side or side.get("done") is True:
                    parts.append(side)
        return parts
    return [s]


def _format_part_label(p: dict[str, Any]) -> str:
    w = _to_num(p.get("w"))
    r = _to_num(p.get("r"))
    sec = _to_num(p.get("sec"))
    mins = _to_num(p.get("min"))
    km = _to_num(p.get("km"))
    speed = _to_num(p.get("speed"))
    rpe = _to_num(p.get("rpe"))
    rir = _to_num(p.get("rir"))

    base = ""
    if mins is not None or (km is not None and km > 0) or speed is not None:
        chunks = []
        if mins is not None and mins > 0:
            chunks.append(f"{_fmt_de(mins, 1)} min")
        if km is not None and km > 0:
            chunks.append(f"{_fmt_de(km, 2)} km")
        if speed is not None and speed > 0:
            chunks.append(f"{_fmt_de(speed, 1)} km/h")
        base = " • ".join(chunks) if chunks else "Cardio"
    elif sec is not None and sec > 0 and r is None:
        if w is not None and w > 0:
            base = f"{_fmt_de(w, 1)} kg × {int(round(sec))}s"
        else:
            base = f"{int(round(sec))}s"
    elif r is not None:
        reps_i = int(round(r))
        if w is not None and w > 0:
            base = f"{_fmt_de(w, 1)} × {reps_i}"
        else:
            base = f"BW × {reps_i}"
    elif w is not None:
        base = f"{_fmt_de(w, 1)} kg"
    else:
        base = "Satz"

    if rir is not None:
        base += f" @RIR {_fmt_de(rir, 1)}"
    elif rpe is not None:
        base += f" @RPE {_fmt_de(rpe, 1)}"
    return base


def _format_set_label(s: dict[str, Any]) -> str:
    sides = s.get("sides")
    if isinstance(sides, dict) and isinstance(sides.get("L"), dict) and isinstance(sides.get("R"), dict):
        l_lbl = _format_part_label(sides["L"])
        r_lbl = _format_part_label(sides["R"])
        return l_lbl if l_lbl == r_lbl else f"L {l_lbl} / R {r_lbl}"
    return _format_part_label(s)


def _compute_e1rm(weight: Optional[float], reps: Optional[int]) -> Optional[float]:
    if weight is None or weight <= 0 or reps is None or reps < 1 or reps > 12:
        return None
    if reps == 1:
        return round(weight, 1)
    return round(weight * (1.0 + reps / 30.0), 1)


def _format_pr_summary(
    unit: str,
    weight: Optional[float],
    reps: Optional[int],
    e1rm: Optional[float],
    volume: float,
    pr_types: list[str],
    delta_weight: Optional[float],
    delta_e1rm: Optional[float],
    delta_volume: Optional[float],
) -> str:
    head = ""
    if weight is not None and weight > 0 and reps is not None:
        head = f"{_fmt_de(weight, 1)} {unit} × {reps}"
    elif weight is not None and weight > 0:
        head = f"{_fmt_de(weight, 1)} {unit}"
    elif reps is not None:
        head = f"BW × {reps}"
    elif volume > 0:
        head = f"{_fmt_de(volume, 0)} {unit} Vol."

    extras = []
    if delta_weight is not None and delta_weight > 0:
        extras.append(f"+{_fmt_de(delta_weight, 1)} {unit}")
    if e1rm is not None and ("e1rm" in pr_types or "weight" in pr_types or "pr" in pr_types):
        e_txt = f"e1RM {_fmt_de(e1rm, 1)} {unit}"
        if delta_e1rm is not None and delta_e1rm > 0 and not extras:
            e_txt += f" (+{_fmt_de(delta_e1rm, 1)} {unit})"
        extras.append(e_txt)
    elif delta_volume is not None and delta_volume > 0 and "volume" in pr_types:
        extras.append(f"+{_fmt_de(delta_volume, 0)} {unit} Vol.")

    if head and extras:
        return f"{head} ({' • '.join(extras)})"
    return head or (" • ".join(extras) if extras else "Neue Bestleistung")


def _build_index(
    state: dict[str, Any],
    uid: str,
    profile_name: str,
    available_profiles: list[dict[str, Any]],
) -> dict[str, Any]:
    catalog = _load_catalog()
    unit = "lb" if state.get("unit") == "lb" else "kg"
    custom_list = state.get("customEx") if isinstance(state.get("customEx"), list) else []
    custom_map = {
        str(c.get("id")): c
        for c in custom_list
        if isinstance(c, dict) and c.get("id") is not None
    }
    shown_names = state.get("exShownName") if isinstance(state.get("exShownName"), dict) else {}
    ex_merged = state.get("exMerged") if isinstance(state.get("exMerged"), dict) else {}

    raw_workouts = state.get("workouts") if isinstance(state.get("workouts"), list) else []
    parsed_raw: list[dict[str, Any]] = []

    for w in raw_workouts:
        if not isinstance(w, dict):
            continue
        d_raw = str(w.get("d") or "").strip()[:10]
        start_ms = _to_num(w.get("start"))
        end_ms = _to_num(w.get("end"))
        if not _ISO_DATE_RE.match(d_raw) and start_ms is not None:
            try:
                d_raw = datetime.fromtimestamp(start_ms / 1000.0).strftime("%Y-%m-%d")
            except Exception:
                continue
        if not _ISO_DATE_RE.match(d_raw):
            continue

        start_time = None
        if start_ms is not None and start_ms > 0:
            try:
                start_time = datetime.fromtimestamp(start_ms / 1000.0).strftime("%H:%M")
            except Exception:
                start_time = None

        duration_min: Optional[int] = None
        if start_ms is not None and end_ms is not None and end_ms > start_ms:
            duration_min = max(1, int(round((end_ms - start_ms) / 60000.0)))
        elif _to_num(w.get("durationMin")) is not None:
            duration_min = max(1, int(round(float(w["durationMin"]))))

        native_prs = {
            _merged_into(ex_merged, str(pid))
            for pid in (w.get("prs") if isinstance(w.get("prs"), list) else [])
            if pid is not None
        }

        entries_out: list[dict[str, Any]] = []
        muscle_counter: Counter[str] = Counter()
        w_sets = 0
        w_reps = 0
        w_vol = 0.0
        rpe_vals: list[float] = []
        rir_vals: list[float] = []

        for entry in (w.get("entries") if isinstance(w.get("entries"), list) else []):
            if not isinstance(entry, dict) or entry.get("id") is None:
                continue
            canon_id, ex_name, muscle_de = _resolve_exercise_info(
                entry.get("id"), entry, state, custom_map, shown_names, ex_merged, catalog
            )
            raw_sets = entry.get("sets") if isinstance(entry.get("sets"), list) else []
            any_done_key = any(
                isinstance(s, dict) and (
                    "done" in s
                    or (
                        isinstance(s.get("sides"), dict)
                        and (
                            (isinstance(s["sides"].get("L"), dict) and "done" in s["sides"]["L"])
                            or (isinstance(s["sides"].get("R"), dict) and "done" in s["sides"]["R"])
                        )
                    )
                )
                for s in raw_sets
            )
            fallback_done = not any_done_key

            working_sets: list[dict[str, Any]] = []
            warmup_count = 0
            ex_reps = 0
            ex_vol = 0.0
            max_weight: Optional[float] = None
            best_weight_reps: Optional[int] = None
            max_e1rm: Optional[float] = None
            best_e1rm_weight: Optional[float] = None
            best_e1rm_reps: Optional[int] = None

            for s in raw_sets:
                if not isinstance(s, dict):
                    continue
                if not _set_is_done(s, fallback_done):
                    continue
                if _is_warmup_set(s):
                    warmup_count += 1
                    continue

                parts = _extract_side_parts(s)
                if not parts:
                    continue

                set_vol = 0.0
                set_reps = 0
                set_best_w: Optional[float] = None
                set_best_r: Optional[int] = None

                for p in parts:
                    pw = _to_num(p.get("w"))
                    pr = _to_num(p.get("r"))
                    pr_int = int(round(pr)) if pr is not None and pr >= 0 else None
                    prpe = _to_num(p.get("rpe"))
                    prir = _to_num(p.get("rir"))
                    if prpe is not None:
                        rpe_vals.append(prpe)
                    if prir is not None:
                        rir_vals.append(prir)
                    if pr_int is not None:
                        set_reps += pr_int
                        if pw is not None and pw > 0:
                            set_vol += pw * pr_int
                    if pw is not None and pw > 0:
                        if set_best_w is None or pw > set_best_w or (pw == set_best_w and (pr_int or 0) > (set_best_r or 0)):
                            set_best_w = pw
                            set_best_r = pr_int
                        if max_weight is None or pw > max_weight or (pw == max_weight and (pr_int or 0) > (best_weight_reps or 0)):
                            max_weight = pw
                            best_weight_reps = pr_int
                    e1 = _compute_e1rm(pw, pr_int)
                    if e1 is not None and (max_e1rm is None or e1 > max_e1rm):
                        max_e1rm = e1
                        best_e1rm_weight = pw
                        best_e1rm_reps = pr_int

                ex_reps += set_reps
                ex_vol += set_vol
                working_sets.append(
                    {
                        "label": _format_set_label(s),
                        "weight": round(set_best_w, 2) if set_best_w is not None else None,
                        "reps": set_best_r if len(parts) == 1 else (set_reps if set_reps > 0 else None),
                    }
                )

            if not working_sets:
                continue

            ex_vol_round = round(ex_vol, 1)
            w_sets += len(working_sets)
            w_reps += ex_reps
            w_vol += ex_vol
            muscle_counter[muscle_de] += len(working_sets)

            entries_out.append(
                {
                    "id": canon_id,
                    "name": ex_name,
                    "muscle": muscle_de,
                    "sets": working_sets,
                    "working_sets": len(working_sets),
                    "warmup_sets": warmup_count,
                    "reps": ex_reps,
                    "volume": ex_vol_round,
                    "max_weight": round(max_weight, 2) if max_weight is not None else None,
                    "best_weight_reps": best_weight_reps,
                    "max_e1rm": max_e1rm,
                    "best_e1rm_weight": best_e1rm_weight,
                    "best_e1rm_reps": best_e1rm_reps,
                    "is_pr": False,
                    "pr_types": [],
                }
            )

        if not entries_out:
            continue

        muscles_sorted = dict(muscle_counter.most_common())
        parsed_raw.append(
            {
                "id": str(w.get("id") or f"{d_raw}_{int(start_ms or 0)}"),
                "name": str(w.get("name") or "").strip() or "Training",
                "date": d_raw,
                "start_ms": start_ms or 0,
                "start_time": start_time,
                "duration_min": duration_min,
                "unit": unit,
                "bodyweight": _to_num(w.get("bw")),
                "note": str(w.get("note") or "").strip(),
                "total_exercises": len(entries_out),
                "total_sets": w_sets,
                "total_reps": w_reps,
                "total_volume": round(w_vol, 1),
                "avg_rpe": round(sum(rpe_vals) / len(rpe_vals), 1) if rpe_vals else None,
                "avg_rir": round(sum(rir_vals) / len(rir_vals), 1) if rir_vals else None,
                "muscles": muscles_sorted,
                "exercises": entries_out,
                "_native_prs": native_prs,
                "prs": [],
            }
        )

    # Chronological PR detection
    parsed_raw.sort(key=lambda x: (x["date"], x["start_ms"], x["id"]))
    history: dict[str, dict[str, Any]] = {}

    for w in parsed_raw:
        native_prs: set[str] = w.pop("_native_prs")
        w.pop("start_ms", None)
        workout_prs: list[dict[str, Any]] = []

        for ex in w["exercises"]:
            ex_id = ex["id"]
            st_hist = history.get(ex_id)
            pr_types: list[str] = []
            delta_weight: Optional[float] = None
            delta_e1rm: Optional[float] = None
            delta_volume: Optional[float] = None

            ex_max_w = ex["max_weight"]
            ex_max_e1 = ex["max_e1rm"]
            ex_vol = ex["volume"]

            if st_hist is not None:
                if ex_max_w is not None and (st_hist["best_weight"] is None or ex_max_w > st_hist["best_weight"]):
                    if st_hist["best_weight"] is not None:
                        delta_weight = round(ex_max_w - st_hist["best_weight"], 2)
                    pr_types.append("weight")
                if ex_max_e1 is not None and (st_hist["best_e1rm"] is None or ex_max_e1 > st_hist["best_e1rm"]):
                    if st_hist["best_e1rm"] is not None:
                        delta_e1rm = round(ex_max_e1 - st_hist["best_e1rm"], 1)
                    pr_types.append("e1rm")
                best_prev_vol = st_hist["best_volume"]
                if ex_vol > best_prev_vol and (ex_vol - best_prev_vol) >= max(50.0, best_prev_vol * 0.05):
                    delta_volume = round(ex_vol - best_prev_vol, 1)
                    pr_types.append("volume")

            if ex_id in native_prs and not any(t in pr_types for t in ("weight", "e1rm")):
                pr_types.append("pr")

            if pr_types:
                ex["is_pr"] = True
                ex["pr_types"] = pr_types
                rep_weight = ex["best_e1rm_weight"] if ("e1rm" in pr_types and ex["best_e1rm_weight"] is not None) else ex_max_w
                rep_reps = ex["best_e1rm_reps"] if ("e1rm" in pr_types and ex["best_e1rm_reps"] is not None) else ex["best_weight_reps"]
                workout_prs.append(
                    {
                        "exercise_id": ex_id,
                        "exercise_name": ex["name"],
                        "pr_types": pr_types,
                        "weight": rep_weight,
                        "reps": rep_reps,
                        "e1rm": ex_max_e1,
                        "volume": ex_vol,
                        "delta_weight": delta_weight,
                        "delta_e1rm": delta_e1rm,
                        "delta_volume": delta_volume,
                        "summary": _format_pr_summary(
                            unit=unit,
                            weight=rep_weight,
                            reps=rep_reps,
                            e1rm=ex_max_e1,
                            volume=ex_vol,
                            pr_types=pr_types,
                            delta_weight=delta_weight,
                            delta_e1rm=delta_e1rm,
                            delta_volume=delta_volume,
                        ),
                    }
                )

            # Update running bests
            if st_hist is None:
                history[ex_id] = {
                    "best_weight": ex_max_w,
                    "best_e1rm": ex_max_e1,
                    "best_volume": ex_vol,
                }
            else:
                if ex_max_w is not None and (st_hist["best_weight"] is None or ex_max_w > st_hist["best_weight"]):
                    st_hist["best_weight"] = ex_max_w
                if ex_max_e1 is not None and (st_hist["best_e1rm"] is None or ex_max_e1 > st_hist["best_e1rm"]):
                    st_hist["best_e1rm"] = ex_max_e1
                if ex_vol > st_hist["best_volume"]:
                    st_hist["best_volume"] = ex_vol

        w["prs"] = workout_prs

    workouts_by_date: dict[str, list[dict[str, Any]]] = {}
    pr_dates: set[str] = set()
    for w in parsed_raw:
        workouts_by_date.setdefault(w["date"], []).append(w)
        if w["prs"]:
            pr_dates.add(w["date"])

    # Bodyweight entries
    target_w = _to_num(state.get("targetW"))
    bw_by_date: dict[str, dict[str, Any]] = {}
    raw_bw = state.get("bodyweight") if isinstance(state.get("bodyweight"), list) else []
    for item in raw_bw:
        if not isinstance(item, dict):
            continue
        d_str = str(item.get("d") or "").strip()[:10]
        w_val = _to_num(item.get("w"))
        if not _ISO_DATE_RE.match(d_str) or w_val is None or w_val <= 0:
            continue
        bw_by_date[d_str] = {
            "date": d_str,
            "weight": round(w_val, 1),
            "unit": unit,
            "target": round(target_w, 1) if target_w is not None else None,
            "delta_vs_goal": round(w_val - target_w, 1) if target_w is not None else None,
        }

    bw_dates_sorted = sorted(bw_by_date.keys())
    bw_latest = bw_by_date[bw_dates_sorted[-1]] if bw_dates_sorted else None

    return {
        "uid": uid,
        "profile_name": profile_name,
        "available_profiles": available_profiles,
        "unit": unit,
        "workouts": parsed_raw,
        "workouts_by_date": workouts_by_date,
        "workout_dates": set(workouts_by_date.keys()),
        "pr_dates": pr_dates,
        "bodyweight_by_date": bw_by_date,
        "bodyweight_latest": bw_latest,
    }


def _resolve_and_load() -> tuple[Optional[dict[str, Any]], dict[str, Any]]:
    """Resolves OPENGYM_DATA_DIR & state-<uid>.json, returning (index_or_none, status_meta)."""
    data_dir = settings.opengym_data_path
    if data_dir is None:
        return None, {
            "configured": False,
            "connected": False,
            "data_dir": None,
            "uid": None,
            "profile_name": None,
            "available_profiles": [],
            "workout_count": 0,
            "latest_workout_date": None,
            "unit": "kg",
            "bodyweight_latest": None,
            "error": None,
        }

    if not data_dir.exists() or not data_dir.is_dir():
        return None, {
            "configured": True,
            "connected": False,
            "data_dir": str(data_dir),
            "uid": None,
            "profile_name": None,
            "available_profiles": [],
            "workout_count": 0,
            "latest_workout_date": None,
            "unit": "kg",
            "bodyweight_latest": None,
            "error": f"Ordner nicht gefunden: {data_dir}",
        }

    db_data = _read_json_safe(data_dir / "db.json") or {}
    users_raw = db_data.get("users") if isinstance(db_data.get("users"), list) else []
    users_by_id: dict[str, dict[str, Any]] = {
        str(u["id"]): u
        for u in users_raw
        if isinstance(u, dict) and u.get("id") is not None
    }

    state_files: dict[str, Path] = {}
    try:
        for child in data_dir.iterdir():
            if not child.is_file():
                continue
            m = _STATE_FILE_RE.match(child.name)
            if m:
                state_files[m.group(1)] = child
    except Exception as exc:
        return None, {
            "configured": True,
            "connected": False,
            "data_dir": str(data_dir),
            "uid": None,
            "profile_name": None,
            "available_profiles": [],
            "workout_count": 0,
            "latest_workout_date": None,
            "unit": "kg",
            "bodyweight_latest": None,
            "error": f"Ordner nicht lesbar: {exc}",
        }

    available_profiles = [
        {
            "uid": uid_k,
            "name": str((users_by_id.get(uid_k) or {}).get("name") or uid_k),
            "admin": bool((users_by_id.get(uid_k) or {}).get("admin")),
        }
        for uid_k in sorted(state_files.keys())
    ]

    env_uid = (settings.OPENGYM_UID or "").strip()
    chosen_uid: Optional[str] = None
    if env_uid:
        if not _UID_RE.match(env_uid):
            return None, {
                "configured": True,
                "connected": False,
                "data_dir": str(data_dir),
                "uid": env_uid,
                "profile_name": None,
                "available_profiles": available_profiles,
                "workout_count": 0,
                "latest_workout_date": None,
                "unit": "kg",
                "bodyweight_latest": None,
                "error": "Ungültige OPENGYM_UID.",
            }
        chosen_uid = env_uid
    elif len(state_files) == 1:
        chosen_uid = next(iter(state_files.keys()))
    elif len(state_files) > 1:
        admin_uids = [
            uid_k for uid_k in state_files
            if bool((users_by_id.get(uid_k) or {}).get("admin"))
        ]
        if admin_uids:
            chosen_uid = sorted(admin_uids)[0]
        else:
            chosen_uid = max(state_files.keys(), key=lambda k: state_files[k].stat().st_mtime_ns)

    if not chosen_uid or chosen_uid not in state_files:
        return None, {
            "configured": True,
            "connected": False,
            "data_dir": str(data_dir),
            "uid": chosen_uid,
            "profile_name": None,
            "available_profiles": available_profiles,
            "workout_count": 0,
            "latest_workout_date": None,
            "unit": "kg",
            "bodyweight_latest": None,
            "error": "Keine state-<uid>.json im openGym-Ordner gefunden.",
        }

    state_path = state_files[chosen_uid]
    try:
        st = state_path.stat()
    except OSError as exc:
        return None, {
            "configured": True,
            "connected": False,
            "data_dir": str(data_dir),
            "uid": chosen_uid,
            "profile_name": None,
            "available_profiles": available_profiles,
            "workout_count": 0,
            "latest_workout_date": None,
            "unit": "kg",
            "bodyweight_latest": None,
            "error": str(exc),
        }

    cache_key = (str(state_path), st.st_mtime_ns, st.st_size)
    if _STATE_CACHE["key"] == cache_key and _STATE_CACHE["index"] is not None:
        idx = _STATE_CACHE["index"]
    else:
        state_data = _read_json_safe(state_path)
        if state_data is None:
            return None, {
                "configured": True,
                "connected": False,
                "data_dir": str(data_dir),
                "uid": chosen_uid,
                "profile_name": None,
                "available_profiles": available_profiles,
                "workout_count": 0,
                "latest_workout_date": None,
                "unit": "kg",
                "bodyweight_latest": None,
                "error": f"{state_path.name} konnte nicht als JSON gelesen werden.",
            }
        prof_name = str((users_by_id.get(chosen_uid) or {}).get("name") or chosen_uid)
        idx = _build_index(state_data, chosen_uid, prof_name, available_profiles)
        _STATE_CACHE["key"] = cache_key
        _STATE_CACHE["index"] = idx

    latest_date = idx["workouts"][-1]["date"] if idx["workouts"] else None
    return idx, {
        "configured": True,
        "connected": True,
        "data_dir": str(data_dir),
        "uid": idx["uid"],
        "profile_name": idx["profile_name"],
        "available_profiles": idx["available_profiles"],
        "workout_count": len(idx["workouts"]),
        "latest_workout_date": latest_date,
        "unit": idx["unit"],
        "bodyweight_latest": idx["bodyweight_latest"],
        "error": None,
    }


def get_status() -> dict[str, Any]:
    _, status = _resolve_and_load()
    return status


def get_workouts_for_date(date_str: str) -> list[dict[str, Any]]:
    idx, _ = _resolve_and_load()
    if not idx:
        return []
    return list(idx["workouts_by_date"].get(date_str, []))


def get_workouts_in_range(start_date: str, end_date: str) -> list[dict[str, Any]]:
    idx, _ = _resolve_and_load()
    if not idx:
        return []
    return [
        w for w in idx["workouts"]
        if start_date <= w["date"] <= end_date
    ]


def get_workouts_by_month(month_str: str) -> dict[str, list[dict[str, Any]]]:
    idx, _ = _resolve_and_load()
    if not idx:
        return {}
    return {
        d: list(ws)
        for d, ws in idx["workouts_by_date"].items()
        if d.startswith(month_str)
    }


def get_all_workout_dates_and_pr_dates() -> tuple[set[str], set[str]]:
    idx, _ = _resolve_and_load()
    if not idx:
        return set(), set()
    return set(idx["workout_dates"]), set(idx["pr_dates"])


def get_bodyweight_for_date(date_str: str) -> Optional[dict[str, Any]]:
    idx, _ = _resolve_and_load()
    if not idx:
        return None
    return idx["bodyweight_by_date"].get(date_str)


def get_period_summary(
    start_date: str,
    end_date: str,
    prev_start: Optional[str] = None,
    prev_end: Optional[str] = None,
) -> dict[str, Any]:
    idx, _ = _resolve_and_load()
    empty = {
        "connected": bool(idx),
        "sessions": 0,
        "total_duration_min": 0,
        "total_volume": 0.0,
        "volume_delta_pct": None,
        "total_sets": 0,
        "pr_count": 0,
        "prs": [],
        "muscles": {},
        "unit": idx["unit"] if idx else "kg",
        "bodyweight_latest": None,
        "bodyweight_delta": None,
    }
    if not idx:
        return empty

    workouts = [w for w in idx["workouts"] if start_date <= w["date"] <= end_date]
    total_duration = sum(w["duration_min"] or 0 for w in workouts)
    total_volume = round(sum(w["total_volume"] for w in workouts), 1)
    total_sets = sum(w["total_sets"] for w in workouts)

    muscles_counter: Counter[str] = Counter()
    prs_out: list[dict[str, Any]] = []
    for w in workouts:
        for m, cnt in w["muscles"].items():
            muscles_counter[m] += cnt
        for pr in w["prs"]:
            prs_out.append({**pr, "date": w["date"], "workout_name": w["name"]})

    volume_delta_pct: Optional[float] = None
    if prev_start and prev_end:
        prev_workouts = [w for w in idx["workouts"] if prev_start <= w["date"] <= prev_end]
        prev_vol = sum(w["total_volume"] for w in prev_workouts)
        if prev_vol > 0:
            volume_delta_pct = round(((total_volume - prev_vol) / prev_vol) * 100.0, 1)

    bw_in_period = [
        idx["bodyweight_by_date"][d]
        for d in sorted(idx["bodyweight_by_date"].keys())
        if start_date <= d <= end_date
    ]
    bw_latest = bw_in_period[-1] if bw_in_period else None
    bw_delta: Optional[float] = None
    if len(bw_in_period) >= 2:
        bw_delta = round(bw_in_period[-1]["weight"] - bw_in_period[0]["weight"], 1)
    elif bw_latest and prev_start and prev_end:
        prev_bw = [
            idx["bodyweight_by_date"][d]
            for d in sorted(idx["bodyweight_by_date"].keys())
            if prev_start <= d <= prev_end
        ]
        if prev_bw:
            bw_delta = round(bw_latest["weight"] - prev_bw[-1]["weight"], 1)

    return {
        "connected": True,
        "sessions": len(workouts),
        "total_duration_min": total_duration,
        "total_volume": total_volume,
        "volume_delta_pct": volume_delta_pct,
        "total_sets": total_sets,
        "pr_count": len(prs_out),
        "prs": prs_out,
        "muscles": dict(muscles_counter.most_common()),
        "unit": idx["unit"],
        "bodyweight_latest": bw_latest,
        "bodyweight_delta": bw_delta,
    }


def get_training_streak_weeks(
    reference_date: Optional[date] = None,
    min_sessions_per_week: int = 2,
) -> int:
    idx, _ = _resolve_and_load()
    if not idx or not idx["workouts"]:
        return 0

    week_counts: Counter[tuple[int, int]] = Counter()
    for w in idx["workouts"]:
        try:
            d = date.fromisoformat(w["date"])
            iso = d.isocalendar()
            week_counts[(iso.year, iso.week)] += 1
        except ValueError:
            continue

    ref = reference_date or date.today()
    monday = ref - timedelta(days=ref.weekday())
    cur_iso = monday.isocalendar()
    streak = 0

    if week_counts.get((cur_iso.year, cur_iso.week), 0) >= min_sessions_per_week:
        streak += 1

    check_monday = monday - timedelta(weeks=1)
    for _ in range(104):
        iso = check_monday.isocalendar()
        if week_counts.get((iso.year, iso.week), 0) >= min_sessions_per_week:
            streak += 1
            check_monday -= timedelta(weeks=1)
        else:
            break
    return streak


def get_overall_summary() -> dict[str, Any]:
    idx, status = _resolve_and_load()
    if not idx:
        return {
            "connected": False,
            "total_workouts": 0,
            "training_streak_weeks": 0,
            "recent_prs": [],
            "latest_workout": None,
            "bodyweight_latest": None,
            "unit": "kg",
            "status": status,
        }

    recent_prs: list[dict[str, Any]] = []
    for w in reversed(idx["workouts"]):
        for pr in w["prs"]:
            recent_prs.append({**pr, "date": w["date"], "workout_name": w["name"]})
            if len(recent_prs) >= 10:
                break
        if len(recent_prs) >= 10:
            break

    latest_w = idx["workouts"][-1] if idx["workouts"] else None
    return {
        "connected": True,
        "total_workouts": len(idx["workouts"]),
        "training_streak_weeks": get_training_streak_weeks(),
        "recent_prs": recent_prs,
        "latest_workout": latest_w,
        "bodyweight_latest": idx["bodyweight_latest"],
        "unit": idx["unit"],
        "status": status,
    }
