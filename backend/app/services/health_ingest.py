"""Health data ingestion: Android Health Connect Webhook, Google Health API OAuth2 & JSON Import."""

from __future__ import annotations

import csv
import io
import json
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode

import httpx

from app.config import Settings
from app.database import get_conn

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_HEALTH_SCOPES = [
    "https://www.googleapis.com/auth/googlehealth.activity_and_fitness.readonly",
    "https://www.googleapis.com/auth/googlehealth.sleep.readonly",
    "https://www.googleapis.com/auth/googlehealth.health_metrics_and_measurements.readonly",
]


def _extract_date(ts: Any) -> str | None:
    if not ts:
        return None
    text = str(ts).strip()
    if len(text) >= 10 and text[4] == "-" and text[7] == "-":
        return text[:10]
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return dt.strftime("%Y-%m-%d")
    except ValueError:
        return None


def _duration_minutes(start: Any, end: Any) -> float | None:
    if not start or not end:
        return None
    try:
        s = datetime.fromisoformat(str(start).replace("Z", "+00:00"))
        e = datetime.fromisoformat(str(end).replace("Z", "+00:00"))
        mins = (e - s).total_seconds() / 60.0
        return round(mins, 1) if mins > 0 else None
    except Exception:
        return None


def _to_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _normalize_body_fat(raw: Any) -> float | None:
    """Normalize body fat percentage (supports 0..1 fractions or 3..70 percentages)."""
    val = _to_float(raw)
    if val is None or val <= 0:
        return None
    if val <= 1.0:
        val *= 100.0
    if 3.0 <= val <= 70.0:
        return round(val, 1)
    return None


def _upsert_health_days(db_path: str, daily_map: dict[str, dict[str, Any]], source: str) -> int:
    """Merge partial daily metrics into health_daily without clobbering existing fields."""
    if not daily_map:
        return 0

    now_iso = datetime.now(timezone.utc).isoformat()
    with get_conn(db_path) as conn:
        for date_str, fields in sorted(daily_map.items()):
            conn.execute(
                """
                INSERT INTO health_daily (
                    date, source, sleep_minutes, sleep_deep_min, sleep_rem_min, sleep_light_min,
                    sleep_score, hrv_rmssd, resting_hr, steps, active_minutes, calories_active,
                    spo2_pct, respiratory_rate, weight_kg, body_fat_pct, raw_json, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(date) DO UPDATE SET
                    source = excluded.source,
                    sleep_minutes = COALESCE(excluded.sleep_minutes, health_daily.sleep_minutes),
                    sleep_deep_min = COALESCE(excluded.sleep_deep_min, health_daily.sleep_deep_min),
                    sleep_rem_min = COALESCE(excluded.sleep_rem_min, health_daily.sleep_rem_min),
                    sleep_light_min = COALESCE(excluded.sleep_light_min, health_daily.sleep_light_min),
                    sleep_score = COALESCE(excluded.sleep_score, health_daily.sleep_score),
                    hrv_rmssd = COALESCE(excluded.hrv_rmssd, health_daily.hrv_rmssd),
                    resting_hr = COALESCE(excluded.resting_hr, health_daily.resting_hr),
                    steps = COALESCE(excluded.steps, health_daily.steps),
                    active_minutes = COALESCE(excluded.active_minutes, health_daily.active_minutes),
                    calories_active = COALESCE(excluded.calories_active, health_daily.calories_active),
                    spo2_pct = COALESCE(excluded.spo2_pct, health_daily.spo2_pct),
                    respiratory_rate = COALESCE(excluded.respiratory_rate, health_daily.respiratory_rate),
                    weight_kg = COALESCE(excluded.weight_kg, health_daily.weight_kg),
                    body_fat_pct = COALESCE(excluded.body_fat_pct, health_daily.body_fat_pct),
                    raw_json = COALESCE(excluded.raw_json, health_daily.raw_json),
                    updated_at = excluded.updated_at
                """,
                (
                    date_str,
                    source,
                    fields.get("sleep_minutes"),
                    fields.get("sleep_deep_min"),
                    fields.get("sleep_rem_min"),
                    fields.get("sleep_light_min"),
                    fields.get("sleep_score"),
                    fields.get("hrv_rmssd"),
                    fields.get("resting_hr"),
                    fields.get("steps"),
                    fields.get("active_minutes"),
                    fields.get("calories_active"),
                    fields.get("spo2_pct"),
                    fields.get("respiratory_rate"),
                    fields.get("weight_kg"),
                    fields.get("body_fat_pct"),
                    json.dumps(fields, ensure_ascii=False),
                    now_iso,
                ),
            )

        conn.execute(
            "INSERT INTO sync_log (source, status, records_synced, message, synced_at) VALUES (?, 'ok', ?, ?, ?)",
            (source, len(daily_map), f"{len(daily_map)} Tage Gesundheitssdaten aktualisiert.", now_iso),
        )
    return len(daily_map)


def _process_hc_record(record: dict[str, Any], daily: dict[str, dict[str, Any]]) -> None:
    """Normalize a single Health Connect record (mcnaveen/health-connect-webhook or standard HC JSON)."""
    rtype = str(
        record.get("recordType")
        or record.get("type")
        or record.get("dataType")
        or ""
    ).lower()

    date_str = (
        _extract_date(record.get("endTime"))
        or _extract_date(record.get("time"))
        or _extract_date(record.get("startTime"))
        or _extract_date(record.get("date"))
    )
    if not date_str:
        return
    bucket = daily[date_str]

    # SleepSession
    if "sleep" in rtype:
        mins = _to_float(record.get("durationMinutes") or record.get("sleepMinutes"))
        if mins is None:
            mins = _duration_minutes(record.get("startTime"), record.get("endTime"))
        if mins and mins > 0:
            bucket["sleep_minutes"] = round((bucket.get("sleep_minutes") or 0.0) + mins, 1)

        stages = record.get("stages") or []
        if isinstance(stages, list):
            for st in stages:
                if not isinstance(st, dict):
                    continue
                stage_name = str(st.get("stage") or st.get("type") or "").lower()
                st_mins = _duration_minutes(st.get("startTime"), st.get("endTime")) or 0.0
                if "deep" in stage_name or st.get("stage") == 5:
                    bucket["sleep_deep_min"] = round((bucket.get("sleep_deep_min") or 0.0) + st_mins, 1)
                elif "rem" in stage_name or st.get("stage") == 6:
                    bucket["sleep_rem_min"] = round((bucket.get("sleep_rem_min") or 0.0) + st_mins, 1)
                elif "light" in stage_name or st.get("stage") == 4:
                    bucket["sleep_light_min"] = round((bucket.get("sleep_light_min") or 0.0) + st_mins, 1)
        return

    # HeartRateVariabilityRmssd
    if "variability" in rtype or "hrv" in rtype:
        val = _to_float(record.get("heartRateVariabilityMillis") or record.get("rmssd") or record.get("value"))
        if val is not None and val > 0:
            bucket["hrv_rmssd"] = round(val, 1)
        return

    # RestingHeartRate
    if "restingheartrate" in rtype or "resting_hr" in rtype:
        val = _to_float(record.get("beatsPerMinute") or record.get("bpm") or record.get("value"))
        if val is not None and val > 0:
            bucket["resting_hr"] = round(val, 1)
        return

    # Steps
    if "step" in rtype:
        count = _to_float(record.get("count") or record.get("steps") or record.get("value"))
        if count is not None and count >= 0:
            bucket["steps"] = int((bucket.get("steps") or 0) + count)
        return

    # Calories
    if "calorie" in rtype:
        energy = record.get("energy")
        kcal = _to_float(
            (energy.get("inKilocalories") if isinstance(energy, dict) else None)
            or record.get("kilocalories")
            or record.get("kcal")
            or record.get("value")
        )
        if kcal is not None and kcal >= 0:
            bucket["calories_active"] = round((bucket.get("calories_active") or 0.0) + kcal, 1)
        return

    # SpO2
    if "oxygen" in rtype or "spo2" in rtype:
        pct = record.get("percentage")
        val = _to_float((pct.get("value") if isinstance(pct, dict) else pct) or record.get("value"))
        if val is not None and val > 0:
            if val <= 1.0:
                val *= 100.0
            bucket["spo2_pct"] = round(val, 1)
        return

    # RespiratoryRate
    if "respiratory" in rtype:
        val = _to_float(record.get("rate") or record.get("value"))
        if val is not None and val > 0:
            bucket["respiratory_rate"] = round(val, 1)
        return

    # Weight
    if "weight" in rtype:
        w = record.get("weight")
        kg = _to_float((w.get("inKilograms") if isinstance(w, dict) else None) or record.get("kilograms") or record.get("kg") or record.get("value"))
        if kg is not None and kg > 0:
            bucket["weight_kg"] = round(kg, 2)
        return

    # Body Fat
    if "bodyfat" in rtype or "body_fat" in rtype:
        bf_obj = record.get("bodyFat") if isinstance(record.get("bodyFat"), dict) else record
        pct = _normalize_body_fat(
            bf_obj.get("percentage") or bf_obj.get("value") or record.get("percentage") or record.get("value")
        )
        if pct is not None:
            bucket["body_fat_pct"] = pct


def _ingest_flat_day(entry: dict[str, Any], daily: dict[str, dict[str, Any]]) -> None:
    """Parse already-aggregated daily JSON objects."""
    date_str = _extract_date(entry.get("date") or entry.get("day") or entry.get("timestamp"))
    if not date_str:
        return
    b = daily[date_str]
    field_aliases = {
        "sleep_minutes": ("sleep_minutes", "sleepMinutes", "sleep_min"),
        "sleep_deep_min": ("sleep_deep_min", "sleepDeepMin", "deepSleepMinutes"),
        "sleep_rem_min": ("sleep_rem_min", "sleepRemMin", "remSleepMinutes"),
        "sleep_light_min": ("sleep_light_min", "sleepLightMin", "lightSleepMinutes"),
        "sleep_score": ("sleep_score", "sleepScore"),
        "hrv_rmssd": ("hrv_rmssd", "hrv", "rmssd"),
        "resting_hr": ("resting_hr", "restingHeartRate", "rhr"),
        "steps": ("steps", "stepCount"),
        "active_minutes": ("active_minutes", "activeMinutes"),
        "calories_active": ("calories_active", "activeCalories", "calories"),
        "spo2_pct": ("spo2_pct", "spo2"),
        "respiratory_rate": ("respiratory_rate", "respiratoryRate"),
        "weight_kg": ("weight_kg", "weightKg", "weight"),
        "body_fat_pct": ("body_fat_pct", "bodyFatPct", "body_fat", "bodyFat"),
    }
    for target, keys in field_aliases.items():
        for k in keys:
            if entry.get(k) is not None:
                if target == "body_fat_pct":
                    norm = _normalize_body_fat(entry.get(k))
                    if norm is not None:
                        b[target] = norm
                        break
                else:
                    val = _to_float(entry.get(k))
                    if val is not None:
                        b[target] = int(val) if target == "steps" else val
                        break

    if b.get("sleep_minutes") is None and entry.get("sleepHours") is not None:
        hrs = _to_float(entry.get("sleepHours"))
        if hrs is not None:
            b["sleep_minutes"] = round(hrs * 60.0, 1)


def ingest_health_payload(db_path: str, payload: Any, source: str = "health_connect") -> dict[str, Any]:
    """Ingest webhook or JSON health payloads (Health Connect records, grouped dicts, or flat daily arrays)."""
    daily: dict[str, dict[str, Any]] = defaultdict(dict)

    if isinstance(payload, list):
        for item in payload:
            if not isinstance(item, dict):
                continue
            if item.get("recordType") or item.get("type") or item.get("dataType"):
                _process_hc_record(item, daily)
            else:
                _ingest_flat_day(item, daily)
    elif isinstance(payload, dict):
        # Case 1: Single flat day object
        if payload.get("date") and not payload.get("records") and not payload.get("data"):
            _ingest_flat_day(payload, daily)
        # Case 2: Single Health Connect record
        elif payload.get("recordType") or payload.get("type"):
            _process_hc_record(payload, daily)
        else:
            # Case 3: { "records": [...] } or { "days": [...] }
            for list_key in ("records", "data", "days", "items"):
                items = payload.get(list_key)
                if isinstance(items, list):
                    for item in items:
                        if isinstance(item, dict):
                            if item.get("recordType") or item.get("type") or item.get("dataType"):
                                _process_hc_record(item, daily)
                            else:
                                _ingest_flat_day(item, daily)
                elif isinstance(items, dict):
                    # Grouped by recordType: { "data": { "Steps": [...], "SleepSession": [...] } }
                    for rtype_key, recs in items.items():
                        if isinstance(recs, list):
                            for rec in recs:
                                if isinstance(rec, dict):
                                    enriched = {"recordType": rtype_key, **rec}
                                    _process_hc_record(enriched, daily)

            # Case 4: Top-level grouped by Health Connect type (e.g. {"SleepSession": [...], "Steps": [...]})
            for key, val in payload.items():
                if key in ("records", "data", "days", "items"):
                    continue
                if isinstance(val, list):
                    for rec in val:
                        if isinstance(rec, dict):
                            enriched = rec if (rec.get("recordType") or rec.get("type")) else {"recordType": key, **rec}
                            _process_hc_record(enriched, daily)

    days_updated = _upsert_health_days(db_path, daily, source=source)
    return {
        "status": "ok",
        "days_updated": days_updated,
        "dates": sorted(daily.keys()),
        "source": source,
    }


def get_google_auth_url(settings: Settings) -> str:
    """Build Google OAuth 2.0 consent URL for Google Health API."""
    if not settings.google_client_id:
        raise ValueError("GOOGLE_CLIENT_ID ist nicht konfiguriert.")
    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": settings.google_redirect_uri,
        "response_type": "code",
        "scope": " ".join(GOOGLE_HEALTH_SCOPES),
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
    }
    return f"{GOOGLE_AUTH_URL}?{urlencode(params)}"


async def exchange_google_code(settings: Settings, code: str) -> dict[str, Any]:
    """Exchange authorization code for Google OAuth access & refresh tokens."""
    if not settings.google_client_id or not settings.google_client_secret:
        raise ValueError("GOOGLE_CLIENT_ID oder GOOGLE_CLIENT_SECRET fehlt.")

    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.post(
            GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "redirect_uri": settings.google_redirect_uri,
                "grant_type": "authorization_code",
            },
        )
        resp.raise_for_status()
        tokens = resp.json()

    expires_in = int(tokens.get("expires_in", 3600))
    expires_at = (datetime.now(timezone.utc) + timedelta(seconds=expires_in)).isoformat()
    with get_conn(settings.db_path) as conn:
        conn.execute(
            """
            INSERT INTO oauth_tokens (provider, access_token, refresh_token, expires_at, scope, needs_reauth, updated_at)
            VALUES ('google_health', ?, ?, ?, ?, 0, ?)
            ON CONFLICT(provider) DO UPDATE SET
                access_token = excluded.access_token,
                refresh_token = COALESCE(excluded.refresh_token, oauth_tokens.refresh_token),
                expires_at = excluded.expires_at,
                scope = excluded.scope,
                needs_reauth = 0,
                updated_at = excluded.updated_at
            """,
            (
                tokens.get("access_token"),
                tokens.get("refresh_token"),
                expires_at,
                tokens.get("scope", ""),
                datetime.now(timezone.utc).isoformat(),
            ),
        )
    return {"status": "connected", "expires_at": expires_at}


def _extract_google_dp_date(dp: dict[str, Any]) -> str | None:
    """Extract YYYY-MM-DD from Google Health v4 DataPoint interval or civilDate."""
    interval = dp.get("interval") or {}
    for candidate in (
        interval.get("civilEndTime"),
        interval.get("endTime"),
        interval.get("civilStartTime"),
        interval.get("startTime"),
        dp.get("endTime"),
        dp.get("civilEndTime"),
        dp.get("sampleTime"),
    ):
        d = _extract_date(candidate)
        if d:
            return d

    for sub_key in (
        "steps",
        "sleep",
        "dailyRestingHeartRate",
        "dailyHeartRateVariability",
        "dailyRespiratoryRate",
        "dailyOxygenSaturation",
        "weight",
        "bodyFat",
        "bodyFatPercentage",
    ):
        sub = dp.get(sub_key)
        if not isinstance(sub, dict):
            continue
        sub_iv = sub.get("interval") or {}
        for candidate in (
            sub_iv.get("civilEndTime"),
            sub_iv.get("endTime"),
            sub_iv.get("civilStartTime"),
            sub_iv.get("startTime"),
            sub.get("sampleTime"),
        ):
            d = _extract_date(candidate)
            if d:
                return d
        d_obj = sub.get("date") or sub.get("civilDate")
        if isinstance(d_obj, dict) and d_obj.get("year") and d_obj.get("month") and d_obj.get("day"):
            return f"{int(d_obj['year']):04d}-{int(d_obj['month']):02d}-{int(d_obj['day']):02d}"
        if isinstance(d_obj, str):
            d = _extract_date(d_obj)
            if d:
                return d

    for key in ("date", "civilDate"):
        d_obj = dp.get(key)
        if isinstance(d_obj, dict) and d_obj.get("year") and d_obj.get("month") and d_obj.get("day"):
            return f"{int(d_obj['year']):04d}-{int(d_obj['month']):02d}-{int(d_obj['day']):02d}"
        if isinstance(d_obj, str):
            d = _extract_date(d_obj)
            if d:
                return d
    return None


def parse_google_health_datapoints(
    metric_kind: str,
    data_points: list[dict[str, Any]],
    daily: dict[str, dict[str, Any]],
) -> None:
    """Normalize Google Health API v4 dataPoints into daily rollup dict."""
    for dp in data_points:
        if not isinstance(dp, dict):
            continue
        d_str = _extract_google_dp_date(dp)
        if not d_str:
            continue
        day_bucket = daily.setdefault(d_str, {})
        interval = dp.get("interval") or {}

        if metric_kind == "steps":
            steps_obj = dp.get("steps") if isinstance(dp.get("steps"), dict) else dp
            cnt = _to_float(steps_obj.get("count") or dp.get("count"))
            if cnt is not None and cnt >= 0:
                day_bucket["steps"] = int((day_bucket.get("steps") or 0) + cnt)

        elif metric_kind == "sleep":
            sleep_obj = dp.get("sleep") if isinstance(dp.get("sleep"), dict) else {}
            s_iv = sleep_obj.get("interval") or interval
            mins = _duration_minutes(
                s_iv.get("startTime") or s_iv.get("civilStartTime"),
                s_iv.get("endTime") or s_iv.get("civilEndTime"),
            )
            summary = sleep_obj.get("summary") or {}
            if not mins and summary.get("minutesAsleep") is not None:
                mins = _to_float(summary.get("minutesAsleep"))
            if mins and mins > 0:
                day_bucket["sleep_minutes"] = round((day_bucket.get("sleep_minutes") or 0.0) + mins, 1)

            stages = sleep_obj.get("stages") or dp.get("stages") or []
            if isinstance(stages, list):
                for st in stages:
                    if not isinstance(st, dict):
                        continue
                    st_iv = st.get("interval") or st
                    st_mins = _duration_minutes(
                        st_iv.get("startTime") or st_iv.get("civilStartTime"),
                        st_iv.get("endTime") or st_iv.get("civilEndTime"),
                    )
                    if not st_mins:
                        continue
                    stage_name = str(st.get("stage") or st.get("type") or "").upper()
                    if "DEEP" in stage_name:
                        day_bucket["sleep_deep_min"] = round((day_bucket.get("sleep_deep_min") or 0.0) + st_mins, 1)
                    elif "REM" in stage_name:
                        day_bucket["sleep_rem_min"] = round((day_bucket.get("sleep_rem_min") or 0.0) + st_mins, 1)
                    elif "LIGHT" in stage_name:
                        day_bucket["sleep_light_min"] = round((day_bucket.get("sleep_light_min") or 0.0) + st_mins, 1)

        elif metric_kind == "daily_hrv":
            hrv_obj = dp.get("dailyHeartRateVariability") if isinstance(dp.get("dailyHeartRateVariability"), dict) else dp
            val = _to_float(
                hrv_obj.get("averageHeartRateVariabilityMilliseconds")
                or hrv_obj.get("deepSleepRootMeanSquareOfSuccessiveDifferencesMilliseconds")
                or hrv_obj.get("rootMeanSquareOfSuccessiveDifferences")
                or hrv_obj.get("rmssd")
                or hrv_obj.get("rootMeanSquareOfSuccessiveDifferencesMilliseconds")
                or hrv_obj.get("deepSleepRootMeanSquareOfSuccessiveDifferences")
                or hrv_obj.get("rmssdMillis")
                or hrv_obj.get("value")
            )
            if val is not None and val > 0:
                day_bucket["hrv_rmssd"] = round(val, 1)

        elif metric_kind == "daily_rhr":
            rhr_obj = dp.get("dailyRestingHeartRate") if isinstance(dp.get("dailyRestingHeartRate"), dict) else dp
            val = _to_float(rhr_obj.get("beatsPerMinute") or rhr_obj.get("rate") or rhr_obj.get("value"))
            if val is not None and val > 0:
                day_bucket["resting_hr"] = round(val, 1)

        elif metric_kind == "daily_spo2":
            spo2_obj = dp.get("dailyOxygenSaturation") if isinstance(dp.get("dailyOxygenSaturation"), dict) else dp
            val = _to_float(spo2_obj.get("averagePercentage") or spo2_obj.get("percentage") or spo2_obj.get("value"))
            if val is not None and val > 0:
                if val <= 1.0:
                    val *= 100.0
                day_bucket["spo2_pct"] = round(val, 1)

        elif metric_kind == "daily_resp":
            resp_obj = dp.get("dailyRespiratoryRate") if isinstance(dp.get("dailyRespiratoryRate"), dict) else dp
            val = _to_float(
                resp_obj.get("breathsPerMinute")
                or resp_obj.get("fullSleepBreathingRate")
                or resp_obj.get("deepSleepBreathingRate")
                or resp_obj.get("rate")
                or resp_obj.get("value")
            )
            if val is not None and val > 0:
                day_bucket["respiratory_rate"] = round(val, 1)

        elif metric_kind == "weight":
            w_obj = dp.get("weight") if isinstance(dp.get("weight"), dict) else dp
            grams = _to_float(w_obj.get("weightGrams"))
            if grams is not None and grams > 0:
                day_bucket["weight_kg"] = round(grams / 1000.0, 2)
            else:
                val = _to_float(w_obj.get("weightKilograms") or w_obj.get("kilograms") or w_obj.get("kg") or w_obj.get("value"))
                if val is not None and val > 0:
                    day_bucket["weight_kg"] = round(val, 2)

        elif metric_kind == "body_fat":
            bf_obj = (
                dp.get("bodyFat")
                if isinstance(dp.get("bodyFat"), dict)
                else dp.get("bodyFatPercentage")
                if isinstance(dp.get("bodyFatPercentage"), dict)
                else dp
            )
            pct = _normalize_body_fat(
                bf_obj.get("percentage") or bf_obj.get("bodyFatPercentage") or bf_obj.get("value")
            )
            if pct is not None:
                day_bucket["body_fat_pct"] = pct


def _parse_steps_rollup_buckets(buckets: list[Any]) -> list[dict[str, Any]]:
    """Normalize Google Health API v4 :dailyRollUp buckets into dataPoints."""
    normalized_pts: list[dict[str, Any]] = []
    for b in buckets:
        if not isinstance(b, dict):
            continue
        rng = b.get("range") or {}
        st_obj = rng.get("start") or b.get("civilStartTime") or {}
        en_obj = rng.get("end") or b.get("civilEndTime") or {}
        st_date = (st_obj.get("date") if isinstance(st_obj, dict) else None) or b.get("date")
        en_date = en_obj.get("date") if isinstance(en_obj, dict) else None
        st = b.get("startTime") or (st_obj if isinstance(st_obj, str) else None)
        en = b.get("endTime") or (en_obj if isinstance(en_obj, str) else None)
        steps_obj = b.get("steps") if isinstance(b.get("steps"), dict) else {}
        steps_sum = (
            steps_obj.get("countSum")
            or steps_obj.get("count")
            or b.get("countSum")
            or b.get("count")
        )
        if steps_sum is None:
            continue
        pt: dict[str, Any] = {"steps": {"count": steps_sum}}
        if isinstance(st_date, dict):
            pt["date"] = st_date
        elif st:
            pt["interval"] = {"startTime": st, "endTime": en or st}
        elif en:
            pt["interval"] = {"endTime": en}
        elif isinstance(en_date, dict):
            pt["date"] = en_date
        normalized_pts.append(pt)
    return normalized_pts


def _build_step_windows(
    start_dt: datetime,
    end_dt: datetime,
    chunk_days: int = 2,
) -> list[tuple[str, str]]:
    """Build contiguous newest-first UTC ISO (start, end) windows for chunked step fetches."""
    windows: list[tuple[str, str]] = []
    cur_end = end_dt
    delta = timedelta(days=chunk_days)
    while cur_end > start_dt:
        cur_start = max(start_dt, cur_end - delta)
        windows.append(
            (
                cur_start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                cur_end.strftime("%Y-%m-%dT%H:%M:%SZ"),
            )
        )
        cur_end = cur_start
    return windows


async def _fetch_google_metric(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    metric_kind: str,
    data_type: str,
    filters_to_try: list[str],
    roll_up_body: dict[str, Any] | None = None,
    allow_unfiltered: bool = True,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fetch paginated Google Health API v4 dataPoints with fallback filters & diagnostics."""
    diag: dict[str, Any] = {
        "data_type": data_type,
        "status_code": None,
        "endpoint_used": None,
        "items_received": 0,
        "sample_keys": [],
        "error": None,
    }

    # Optional dailyRollUp (preferred for steps aggregation)
    if roll_up_body is not None:
        rollup_url = f"https://health.googleapis.com/v4/users/me/dataTypes/{data_type}/dataPoints:dailyRollUp"
        try:
            rr = await client.post(rollup_url, headers=headers, json=roll_up_body)
            diag["rollup_status"] = rr.status_code
            if rr.status_code == 200:
                rdata = rr.json()
                buckets = rdata.get("rollupDataPoints") or rdata.get("dataPoints") or []
                normalized_pts = _parse_steps_rollup_buckets(buckets)
                if normalized_pts:
                    diag["status_code"] = 200
                    diag["endpoint_used"] = "dailyRollUp"
                    diag["items_received"] = len(normalized_pts)
                    diag["sample_keys"] = sorted(normalized_pts[0].keys())
                    return normalized_pts, diag
            else:
                diag["rollup_error"] = rr.text[:220]
        except Exception as exc:
            diag["rollup_error"] = str(exc)

    urls_to_try = [
        f"https://health.googleapis.com/v4/users/me/dataTypes/{data_type}/dataPoints:reconcile",
        f"https://health.googleapis.com/v4/users/me/dataTypes/{data_type}/dataPoints",
    ]

    filter_candidates = [*filters_to_try, ""] if allow_unfiltered else list(filters_to_try)
    for url in urls_to_try:
        for f_expr in filter_candidates:
            collected: list[dict[str, Any]] = []
            page_token: str | None = None
            failed_status: int | None = None
            last_err: str | None = None

            for _page in range(15):
                params: dict[str, Any] = {"pageSize": 1000}
                if f_expr:
                    params["filter"] = f_expr
                if page_token:
                    params["pageToken"] = page_token

                resp = await client.get(url, headers=headers, params=params)
                diag["status_code"] = resp.status_code
                diag["endpoint_used"] = url.split("/")[-1]

                if resp.status_code == 401:
                    diag["error"] = "401 Unauthorized"
                    return [], diag
                if resp.status_code != 200:
                    failed_status = resp.status_code
                    last_err = resp.text[:220]
                    break

                payload = resp.json()
                pts = payload.get("dataPoints") or []
                collected.extend(pts)
                page_token = payload.get("nextPageToken")
                if not page_token:
                    break

            if failed_status is None:
                diag["items_received"] = len(collected)
                if collected and isinstance(collected[0], dict):
                    diag["sample_keys"] = sorted(collected[0].keys())
                    nested_keys: dict[str, list[str]] = {}
                    for k, v in collected[0].items():
                        if isinstance(v, dict):
                            nested_keys[k] = sorted(v.keys())
                    if nested_keys:
                        diag["sample_value_keys"] = nested_keys
                diag["error"] = None
                return collected, diag
            diag["error"] = last_err
            if failed_status not in (400, 404):
                break

    return [], diag


async def _fetch_steps_chunked(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    start_dt: datetime,
    end_dt: datetime,
    roll_up_body: dict[str, Any],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Try dailyRollUp first; fall back to newest-first 2-day chunks so minute records never truncate recent days."""
    diag: dict[str, Any] = {
        "data_type": "steps",
        "status_code": None,
        "endpoint_used": None,
        "items_received": 0,
        "sample_keys": [],
        "error": None,
    }

    rollup_url = "https://health.googleapis.com/v4/users/me/dataTypes/steps/dataPoints:dailyRollUp"
    try:
        rr = await client.post(rollup_url, headers=headers, json=roll_up_body)
        diag["rollup_status"] = rr.status_code
        if rr.status_code == 401:
            diag["status_code"] = 401
            diag["error"] = "401 Unauthorized"
            return [], diag
        if rr.status_code == 200:
            rdata = rr.json()
            buckets = rdata.get("rollupDataPoints") or rdata.get("dataPoints") or []
            normalized_pts = _parse_steps_rollup_buckets(buckets)
            if normalized_pts:
                diag["status_code"] = 200
                diag["endpoint_used"] = "dailyRollUp"
                diag["items_received"] = len(normalized_pts)
                diag["sample_keys"] = sorted(normalized_pts[0].keys())
                return normalized_pts, diag
        else:
            diag["rollup_error"] = rr.text[:220]
    except Exception as exc:
        diag["rollup_error"] = str(exc)

    windows = _build_step_windows(start_dt, end_dt, chunk_days=2)
    collected: list[dict[str, Any]] = []
    chunks_ok = 0
    for w_start_iso, w_end_iso in windows:
        w_filters = [
            f'steps.interval.start_time >= "{w_start_iso}" AND steps.interval.start_time < "{w_end_iso}"',
            f'interval.start_time >= "{w_start_iso}" AND interval.start_time < "{w_end_iso}"',
        ]
        pts, c_diag = await _fetch_google_metric(
            client,
            headers,
            "steps",
            "steps",
            w_filters,
            roll_up_body=None,
            allow_unfiltered=False,
        )
        if c_diag.get("status_code") == 401:
            diag["status_code"] = 401
            diag["error"] = "401 Unauthorized"
            return collected, diag
        if c_diag.get("status_code") == 200:
            chunks_ok += 1
            if not diag["sample_keys"] and c_diag.get("sample_keys"):
                diag["sample_keys"] = c_diag["sample_keys"]
            if c_diag.get("sample_value_keys") and "sample_value_keys" not in diag:
                diag["sample_value_keys"] = c_diag["sample_value_keys"]
        elif c_diag.get("error") and not diag["error"]:
            diag["error"] = c_diag["error"]
        collected.extend(pts)

    diag["endpoint_used"] = "reconcile_chunked"
    diag["chunks"] = len(windows)
    diag["chunks_ok"] = chunks_ok
    diag["items_received"] = len(collected)
    diag["status_code"] = 200 if chunks_ok > 0 else None
    return collected, diag


async def sync_google_health(settings: Settings, days: int = 14) -> dict[str, Any]:
    """Refresh token if needed and fetch recent daily rollups from Google Health API."""
    with get_conn(settings.db_path) as conn:
        row = conn.execute("SELECT * FROM oauth_tokens WHERE provider = 'google_health'").fetchone()

    if not row or not row["refresh_token"]:
        return {"status": "not_connected", "message": "Google Health Account ist noch nicht verbunden."}

    access_token = row["access_token"]
    refresh_token = row["refresh_token"]
    expires_at = row["expires_at"]

    needs_refresh = True
    if access_token and expires_at:
        try:
            exp_dt = datetime.fromisoformat(expires_at)
            if exp_dt > datetime.now(timezone.utc) + timedelta(minutes=2):
                needs_refresh = False
        except Exception:
            pass

    if needs_refresh:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                GOOGLE_TOKEN_URL,
                data={
                    "client_id": settings.google_client_id,
                    "client_secret": settings.google_client_secret,
                    "refresh_token": refresh_token,
                    "grant_type": "refresh_token",
                },
            )
            if resp.status_code in (400, 401):
                with get_conn(settings.db_path) as conn:
                    conn.execute("UPDATE oauth_tokens SET needs_reauth = 1 WHERE provider = 'google_health'")
                return {
                    "status": "needs_reauth",
                    "message": "Google OAuth Token abgelaufen (7-Tage Testing-Limit). Bitte neu verbinden.",
                }
            resp.raise_for_status()
            token_data = resp.json()
            access_token = token_data["access_token"]
            new_exp = (datetime.now(timezone.utc) + timedelta(seconds=int(token_data.get("expires_in", 3600)))).isoformat()
            with get_conn(settings.db_path) as conn:
                conn.execute(
                    "UPDATE oauth_tokens SET access_token = ?, expires_at = ?, needs_reauth = 0 WHERE provider = 'google_health'",
                    (access_token, new_exp),
                )

    end_dt = datetime.now(timezone.utc)
    start_dt = end_dt - timedelta(days=days)
    # Google Health steps dailyRollUp enforces max 90 days; chunked fallback uses <=60 days
    steps_days = min(days, 60)
    steps_start_dt = end_dt - timedelta(days=steps_days)
    end_excl = end_dt + timedelta(days=1)

    start_iso = start_dt.strftime("%Y-%m-%dT00:00:00Z")
    end_iso = end_dt.strftime("%Y-%m-%dT23:59:59Z")
    start_date_str = start_dt.strftime("%Y-%m-%d")
    end_date_str = end_dt.strftime("%Y-%m-%d")

    headers = {"Authorization": f"Bearer {access_token}"}
    daily: dict[str, dict[str, Any]] = defaultdict(dict)

    steps_rollup_body = {
        "range": {
            "start": {"date": {"year": steps_start_dt.year, "month": steps_start_dt.month, "day": steps_start_dt.day}},
            "end": {"date": {"year": end_excl.year, "month": end_excl.month, "day": end_excl.day}},
        },
        "windowSizeDays": 1,
        "pageSize": min(90, max(steps_days + 1, 30)),
    }

    metric_specs = [
        (
            "steps",
            "steps",
            [],
            steps_rollup_body,
        ),
        (
            "sleep",
            "sleep",
            [
                f'sleep.interval.end_time >= "{start_iso}" AND sleep.interval.end_time <= "{end_iso}"',
                f'interval.end_time >= "{start_iso}" AND interval.end_time <= "{end_iso}"',
            ],
            None,
        ),
        (
            "daily_hrv",
            "daily-heart-rate-variability",
            [
                f'daily_heart_rate_variability.date >= "{start_date_str}" AND daily_heart_rate_variability.date <= "{end_date_str}"',
                f'date >= "{start_date_str}" AND date <= "{end_date_str}"',
            ],
            None,
        ),
        (
            "daily_rhr",
            "daily-resting-heart-rate",
            [
                f'daily_resting_heart_rate.date >= "{start_date_str}" AND daily_resting_heart_rate.date <= "{end_date_str}"',
                f'date >= "{start_date_str}" AND date <= "{end_date_str}"',
            ],
            None,
        ),
        (
            "daily_resp",
            "daily-respiratory-rate",
            [
                f'daily_respiratory_rate.date >= "{start_date_str}" AND daily_respiratory_rate.date <= "{end_date_str}"',
                f'date >= "{start_date_str}" AND date <= "{end_date_str}"',
            ],
            None,
        ),
        (
            "daily_spo2",
            "daily-oxygen-saturation",
            [f'date >= "{start_date_str}" AND date <= "{end_date_str}"'],
            None,
        ),
        (
            "weight",
            "weight",
            [
                f'weight.sample_time >= "{start_iso}" AND weight.sample_time <= "{end_iso}"',
                f'interval.start_time >= "{start_iso}" AND interval.start_time <= "{end_iso}"',
            ],
            None,
        ),
        (
            "body_fat",
            "body-fat",
            [
                f'body_fat.sample_time >= "{start_iso}" AND body_fat.sample_time <= "{end_iso}"',
                f'interval.start_time >= "{start_iso}" AND interval.start_time <= "{end_iso}"',
            ],
            None,
        ),
    ]

    diagnostics: dict[str, Any] = {}
    async with httpx.AsyncClient(timeout=25.0) as client:
        for metric_kind, data_type, filters_to_try, rollup_body in metric_specs:
            try:
                if metric_kind == "steps":
                    pts, diag = await _fetch_steps_chunked(
                        client, headers, steps_start_dt, end_dt, rollup_body or {}
                    )
                else:
                    pts, diag = await _fetch_google_metric(
                        client, headers, metric_kind, data_type, filters_to_try, rollup_body
                    )
                diagnostics[data_type] = diag
                if diag.get("status_code") == 401:
                    with get_conn(settings.db_path) as conn:
                        conn.execute("UPDATE oauth_tokens SET needs_reauth = 1 WHERE provider = 'google_health'")
                    return {
                        "status": "needs_reauth",
                        "message": "Google Health API Token abgelehnt – bitte neu verbinden.",
                        "diagnostics": diagnostics,
                    }
                if pts:
                    parse_google_health_datapoints(metric_kind, pts, daily)
            except Exception as exc:
                diagnostics[data_type] = {"data_type": data_type, "error": str(exc)}

    updated = _upsert_health_days(settings.db_path, daily, source="google_health")
    diag_summary = ", ".join(
        f"{dt}:{info.get('items_received', 0)}({info.get('status_code')})"
        for dt, info in diagnostics.items()
    )
    return {
        "status": "ok",
        "days_updated": updated,
        "message": f"{updated} Tage aktualisiert [{diag_summary}]",
        "diagnostics": diagnostics,
    }


def _parse_flexible_date(raw: str) -> str | None:
    text = (raw or "").strip()
    if not text:
        return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}.*", text):
        return text[:10]
    m_de = re.match(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})", text)
    if m_de:
        d, m, y = int(m_de.group(1)), int(m_de.group(2)), int(m_de.group(3))
        if 1 <= m <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{m:02d}-{d:02d}"
    m_us = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})", text)
    if m_us:
        m, d, y = int(m_us.group(1)), int(m_us.group(2)), int(m_us.group(3))
        if 1 <= m <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{m:02d}-{d:02d}"
    return _extract_date(text)


def _parse_de_float(raw: Any) -> float | None:
    if raw is None:
        return None
    cleaned = re.sub(r"[^\d,.\-]", "", str(raw).strip())
    if not cleaned:
        return None
    if "," in cleaned and "." not in cleaned:
        cleaned = cleaned.replace(",", ".")
    elif "," in cleaned and "." in cleaned:
        cleaned = cleaned.replace(".", "").replace(",", ".")
    return _to_float(cleaned)


def _upsert_body_metrics_rows(db_path: str, rows: list[tuple[str, float | None, float | None]], source: str) -> None:
    if not rows:
        return
    with get_conn(db_path) as conn:
        for d_str, w_kg, bf_pct in rows:
            conn.execute(
                """
                INSERT INTO body_metrics (date, weight_kg, body_fat_pct, source)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(date) DO UPDATE SET
                    weight_kg = COALESCE(excluded.weight_kg, body_metrics.weight_kg),
                    body_fat_pct = COALESCE(excluded.body_fat_pct, body_metrics.body_fat_pct),
                    source = excluded.source
                """,
                (d_str, w_kg, bf_pct, source),
            )


def import_weight_csv(db_path: str, csv_text: str, source: str = "weight_csv") -> dict[str, Any]:
    """Parse Insmart/Fitbit/generic weight CSV (comma or semicolon, DE/ISO dates) and store."""
    cleaned = (csv_text or "").lstrip("\ufeff").strip()
    if not cleaned:
        return {"status": "ok", "days_updated": 0, "message": "Leere CSV-Datei."}

    first_line = cleaned.splitlines()[0]
    delimiter = ";" if first_line.count(";") >= first_line.count(",") else ","
    reader = csv.DictReader(io.StringIO(cleaned), delimiter=delimiter)
    if not reader.fieldnames:
        return {"status": "ok", "days_updated": 0, "message": "Keine Spaltenköpfe erkannt."}

    headers_norm = {h: h.strip().lower() for h in reader.fieldnames if h}
    date_col = next(
        (h for h, n in headers_norm.items() if any(k in n for k in ("datum", "date", "time", "zeit", "tag"))),
        reader.fieldnames[0],
    )
    weight_col = next(
        (h for h, n in headers_norm.items() if any(k in n for k in ("gewicht", "weight", "kg", "masse"))),
        None,
    )
    bf_col = next(
        (h for h, n in headers_norm.items() if any(k in n for k in ("fett", "fat", "kfa"))),
        None,
    )
    if not weight_col and not bf_col:
        return {"status": "ok", "days_updated": 0, "message": "Keine Gewicht/KFA-Spalte erkannt."}

    daily: dict[str, dict[str, Any]] = {}
    body_rows: list[tuple[str, float | None, float | None]] = []
    for row in reader:
        d_str = _parse_flexible_date(str(row.get(date_col) or ""))
        if not d_str:
            continue
        w_val = _parse_de_float(row.get(weight_col)) if weight_col else None
        if w_val is not None and not (25.0 <= w_val <= 300.0):
            w_val = None
        bf_raw = _parse_de_float(row.get(bf_col)) if bf_col else None
        bf_val = _normalize_body_fat(bf_raw) if bf_raw is not None else None
        if w_val is None and bf_val is None:
            continue
        bucket = daily.setdefault(d_str, {})
        if w_val is not None:
            bucket["weight_kg"] = round(w_val, 2)
        if bf_val is not None:
            bucket["body_fat_pct"] = bf_val
        body_rows.append((d_str, bucket.get("weight_kg"), bucket.get("body_fat_pct")))

    updated = _upsert_health_days(db_path, daily, source=source)
    _upsert_body_metrics_rows(db_path, body_rows, source=source)
    return {
        "status": "ok",
        "days_updated": updated,
        "message": f"{updated} Tage aus CSV importiert.",
    }


def upsert_single_weight_entry(
    db_path: str,
    date_str: str,
    weight_kg: float,
    body_fat_pct: float | None = None,
) -> dict[str, Any]:
    """Insert or update a single manual weight / body-fat measurement."""
    d_norm = _parse_flexible_date(date_str)
    if not d_norm:
        raise ValueError("Ungültiges Datum (erwartet YYYY-MM-DD).")
    w_clean = round(float(weight_kg), 2)
    bf_clean = _normalize_body_fat(body_fat_pct) if body_fat_pct is not None else None
    bucket: dict[str, Any] = {"weight_kg": w_clean}
    if bf_clean is not None:
        bucket["body_fat_pct"] = bf_clean
    _upsert_health_days(db_path, {d_norm: bucket}, source="manual_weight")
    _upsert_body_metrics_rows(db_path, [(d_norm, w_clean, bf_clean)], source="manual_weight")
    return {
        "status": "ok",
        "date": d_norm,
        "weight_kg": w_clean,
        "body_fat_pct": bf_clean,
        "message": f"{d_norm}: {w_clean} kg gespeichert.",
    }
