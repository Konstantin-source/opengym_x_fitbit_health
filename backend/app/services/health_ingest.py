"""Health data ingestion: Android Health Connect Webhook, Google Health API OAuth2 & JSON Import."""

from __future__ import annotations

import json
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
                    spo2_pct, respiratory_rate, weight_kg, raw_json, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
    }
    for target, keys in field_aliases.items():
        for k in keys:
            if entry.get(k) is not None:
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

    # Query Google Health API v4 dataPoints / daily rollups (gracefully handle endpoint differences)
    end_dt = datetime.now(timezone.utc)
    start_dt = end_dt - timedelta(days=days)
    headers = {"Authorization": f"Bearer {access_token}"}
    daily: dict[str, dict[str, Any]] = defaultdict(dict)

    endpoints = [
        ("steps", "https://health.googleapis.com/v4/users/me/dataTypes/steps/dataPoints", False),
        ("sleep", "https://health.googleapis.com/v4/users/me/dataTypes/sleep/dataPoints", False),
        ("daily_hrv", "https://health.googleapis.com/v4/users/me/dataTypes/daily-heart-rate-variability/dataPoints", True),
        ("daily_rhr", "https://health.googleapis.com/v4/users/me/dataTypes/daily-resting-heart-rate/dataPoints", True),
    ]

    def _extract_dp_date(dp: dict[str, Any]) -> str | None:
        interval = dp.get("interval") or {}
        d_str = _extract_date(interval.get("endTime") or dp.get("endTime"))
        if d_str:
            return d_str
        for key in ("date", "civilDate"):
            d_obj = dp.get(key)
            if isinstance(d_obj, dict) and d_obj.get("year") and d_obj.get("month") and d_obj.get("day"):
                return f"{int(d_obj['year']):04d}-{int(d_obj['month']):02d}-{int(d_obj['day']):02d}"
            if isinstance(d_obj, str):
                return _extract_date(d_obj)
        # Sometimes nested inside dailyRestingHeartRate / dailyHeartRateVariability
        for sub_key in ("dailyRestingHeartRate", "dailyHeartRateVariability"):
            sub = dp.get(sub_key)
            if isinstance(sub, dict) and isinstance(sub.get("date"), dict):
                d_obj = sub["date"]
                if d_obj.get("year") and d_obj.get("month") and d_obj.get("day"):
                    return f"{int(d_obj['year']):04d}-{int(d_obj['month']):02d}-{int(d_obj['day']):02d}"
        return None

    start_date_str = start_dt.strftime("%Y-%m-%d")
    end_date_str = end_dt.strftime("%Y-%m-%d")

    async with httpx.AsyncClient(timeout=20.0) as client:
        for metric_kind, url, is_daily in endpoints:
            try:
                filter_expr = (
                    f'date >= "{start_date_str}" AND date <= "{end_date_str}"'
                    if is_daily
                    else f'interval.endTime >= "{start_dt.isoformat()}" AND interval.endTime <= "{end_dt.isoformat()}"'
                )
                r = await client.get(url, headers=headers, params={"filter": filter_expr})
                if r.status_code != 200 and is_daily:
                    r = await client.get(url, headers=headers)
                if r.status_code == 401:
                    with get_conn(settings.db_path) as conn:
                        conn.execute("UPDATE oauth_tokens SET needs_reauth = 1 WHERE provider = 'google_health'")
                    return {"status": "needs_reauth", "message": "Google Health API Token abgelehnt – bitte neu verbinden."}
                if r.status_code != 200:
                    continue
                data = r.json()
                for dp in data.get("dataPoints", []):
                    d_str = _extract_dp_date(dp)
                    if not d_str:
                        continue
                    interval = dp.get("interval") or {}
                    if metric_kind == "steps":
                        steps_obj = dp.get("steps") if isinstance(dp.get("steps"), dict) else dp
                        cnt = _to_float(steps_obj.get("count") or dp.get("count"))
                        if cnt:
                            daily[d_str]["steps"] = int((daily[d_str].get("steps") or 0) + cnt)
                    elif metric_kind == "sleep":
                        mins = _duration_minutes(interval.get("startTime"), interval.get("endTime"))
                        if not mins and isinstance(dp.get("sleep"), dict):
                            s_iv = dp["sleep"].get("interval") or {}
                            mins = _duration_minutes(s_iv.get("startTime"), s_iv.get("endTime"))
                        if mins:
                            daily[d_str]["sleep_minutes"] = round((daily[d_str].get("sleep_minutes") or 0) + mins, 1)
                    elif metric_kind == "daily_hrv":
                        hrv_obj = dp.get("dailyHeartRateVariability") if isinstance(dp.get("dailyHeartRateVariability"), dict) else dp
                        val = _to_float(
                            hrv_obj.get("rmssd")
                            or hrv_obj.get("rootMeanSquareOfSuccessiveDifferencesMilliseconds")
                            or hrv_obj.get("rmssdMillis")
                            or hrv_obj.get("value")
                        )
                        if val:
                            daily[d_str]["hrv_rmssd"] = round(val, 1)
                    elif metric_kind == "daily_rhr":
                        rhr_obj = dp.get("dailyRestingHeartRate") if isinstance(dp.get("dailyRestingHeartRate"), dict) else dp
                        val = _to_float(rhr_obj.get("beatsPerMinute") or rhr_obj.get("value"))
                        if val:
                            daily[d_str]["resting_hr"] = round(val, 1)
            except Exception:
                continue

    updated = _upsert_health_days(settings.db_path, daily, source="google_health")
    return {"status": "ok", "days_updated": updated}
