#!/usr/bin/env python3
"""Builds compact offline German openGym exercise catalog (app/data/opengym_exercises.json)."""

import json
from pathlib import Path
import urllib.request

BASE_URL = "https://raw.githubusercontent.com/DuarteSantos8/openGym/main/"
OUT_PATH = Path(__file__).resolve().parent.parent / "app" / "data" / "opengym_exercises.json"


def fetch_text(rel_path: str) -> str:
    req = urllib.request.Request(
        BASE_URL + rel_path,
        headers={"User-Agent": "Journal-OpenGym-Catalog-Builder/1.0"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8")


def extract_exercises_array(js_text: str) -> list[dict]:
    marker = "export const EXERCISES ="
    idx = js_text.find(marker)
    if idx == -1:
        raise ValueError("Could not find 'export const EXERCISES =' in library-data.js")
    start = js_text.find("[", idx)
    if start == -1:
        raise ValueError("Could not find '[' after EXERCISES export")
    end = js_text.rfind("]")
    if end == -1 or end <= start:
        raise ValueError("Could not find closing ']' for EXERCISES array")
    return json.loads(js_text[start : end + 1])


def main() -> None:
    print("Fetching openGym library-data.js...")
    lib_js = fetch_text("api/coach/core/library-data.js")
    exercises = extract_exercises_array(lib_js)
    print(f"Parsed {len(exercises)} exercises from library-data.js")

    print("Fetching openGym German translations (catalogue/i18n/de.json)...")
    de_map = json.loads(fetch_text("catalogue/i18n/de.json"))
    print(f"Parsed {len(de_map)} German translation entries")

    catalog: dict[str, list[str]] = {}
    for ex in exercises:
        ex_id = str(ex.get("id", "")).strip()
        if not ex_id:
            continue
        de_entry = de_map.get(ex_id)
        de_name = de_entry.get("name", "").strip() if isinstance(de_entry, dict) else ""
        en_name = str(ex.get("n", "")).strip()
        name = de_name or (en_name[:1].upper() + en_name[1:] if en_name else ex_id)
        bp = str(ex.get("bp", "")).strip()
        tg = str(ex.get("tg", "")).strip()
        catalog[ex_id] = [name, bp, tg]

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(
        json.dumps(catalog, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    print(f"Wrote {len(catalog)} exercises to {OUT_PATH} ({OUT_PATH.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
