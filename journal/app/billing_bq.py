"""Optional Google Cloud BigQuery Billing Export reader with auto-aggregating monthly credits."""

from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from app.config import settings

logger = logging.getLogger(__name__)

_TABLE_RE = re.compile(r"^[A-Za-z0-9_\-]+\.[A-Za-z0-9_]+\.[A-Za-z0-9_]+$")
_CACHE_TTL_SEC = 1800  # 30 minutes
_cache: dict[str, tuple[float, dict[str, Any]]] = {}


def _compute_granted_credits_eur(month_key: str) -> float:
    start_val = float(settings.GCP_STARTING_CREDIT_EUR or 0.0)
    monthly_val = float(settings.GCP_MONTHLY_CREDIT_EUR or 0.0)
    start_month = (settings.GCP_CREDIT_START_MONTH or "").strip()

    if start_month and re.fullmatch(r"\d{4}-\d{2}", start_month) and re.fullmatch(r"\d{4}-\d{2}", month_key):
        sy, sm = int(start_month[:4]), int(start_month[5:7])
        cy, cm = int(month_key[:4]), int(month_key[5:7])
        months_inclusive = max(1, (cy - sy) * 12 + (cm - sm) + 1)
        return round(start_val + months_inclusive * monthly_val, 2)

    return round(start_val + monthly_val, 2)


def _fallback_summary(month_key: str, local_total_eur: float, error: str | None = None) -> dict[str, Any]:
    granted = _compute_granted_credits_eur(month_key)
    used_est = round(float(local_total_eur or 0.0), 4)
    avail = round(max(0.0, granted - used_est), 2)
    return {
        "source": "local_estimate",
        "month_gross_eur": used_est,
        "month_ai_gross_eur": used_est,
        "month_account_gross_eur": used_est,
        "month_credits_used_eur": used_est,
        "month_net_eur": 0.0,
        "total_credits_granted_eur": granted,
        "total_credits_used_eur": used_est,
        "available_credit_eur": avail,
        "currency": "EUR",
        "by_service": [],
        "error": error,
    }


def get_bigquery_billing_summary(month_key: str, local_total_eur: float = 0.0) -> dict[str, Any]:
    """Query BigQuery Standard Usage Billing Export for current month spend & remaining credit."""
    table = (settings.BIGQUERY_BILLING_TABLE or "").strip()
    sa_path_str = (settings.GCP_SERVICE_ACCOUNT_JSON or "").strip()

    if not table or not sa_path_str:
        return _fallback_summary(month_key, local_total_eur, error=None)

    sa_path = Path(sa_path_str)
    if not sa_path.is_file():
        return _fallback_summary(month_key, local_total_eur, error=f"Service-Account JSON nicht gefunden ({sa_path_str})")

    if not _TABLE_RE.match(table):
        return _fallback_summary(month_key, local_total_eur, error="Ungültiger BIGQUERY_BILLING_TABLE Name")

    now_mono = time.monotonic()
    cached = _cache.get(month_key)
    if cached and (now_mono - cached[0]) < _CACHE_TTL_SEC:
        return cached[1]

    try:
        from google.auth.transport.requests import Request as GoogleAuthRequest
        from google.oauth2 import service_account

        creds = service_account.Credentials.from_service_account_file(
            str(sa_path),
            scopes=["https://www.googleapis.com/auth/bigquery.readonly"],
        )
        creds.refresh(GoogleAuthRequest())
        project_id = creds.project_id or table.split(".", 1)[0]
        invoice_month = month_key.replace("-", "")
        start_month_str = (settings.GCP_CREDIT_START_MONTH or "").strip()
        min_invoice_month = start_month_str.replace("-", "") if re.fullmatch(r"\d{4}-\d{2}", start_month_str) else "190001"

        sql = (
            "SELECT "
            "  COALESCE(SUM(CASE WHEN invoice.month = @cur_month THEN cost ELSE 0 END), 0) AS month_account_gross, "
            "  COALESCE(SUM(CASE WHEN invoice.month = @cur_month AND ("
            "    LOWER(COALESCE(service.description, '')) LIKE '%gemini%' OR "
            "    LOWER(COALESCE(service.description, '')) LIKE '%generative language%' OR "
            "    LOWER(COALESCE(service.description, '')) LIKE '%vertex%'"
            "  ) THEN cost ELSE 0 END), 0) AS month_ai_gross, "
            "  COALESCE(SUM(CASE WHEN invoice.month = @cur_month THEN "
            "    (SELECT IFNULL(SUM(c.amount), 0) FROM UNNEST(credits) c) ELSE 0 END), 0) AS month_credits, "
            "  COALESCE(SUM(CASE WHEN invoice.month >= @min_month THEN "
            "    (SELECT IFNULL(SUM(c.amount), 0) FROM UNNEST(credits) c) ELSE 0 END), 0) AS total_credits, "
            "  ANY_VALUE(currency) AS currency "
            f"FROM `{table}`"
        )
        svc_sql = (
            "SELECT "
            "  COALESCE(service.description, 'Unbekannt') AS svc, "
            "  COALESCE(SUM(cost), 0) AS gross, "
            "  COALESCE(SUM((SELECT IFNULL(SUM(c.amount), 0) FROM UNNEST(credits) c)), 0) AS credits "
            f"FROM `{table}` "
            "WHERE invoice.month = @cur_month "
            "GROUP BY svc "
            "HAVING ABS(gross) > 0.00001 OR ABS(credits) > 0.00001 "
            "ORDER BY ABS(gross) DESC "
            "LIMIT 8"
        )
        params = [
            {"name": "cur_month", "parameterType": {"type": "STRING"}, "parameterValue": {"value": invoice_month}},
            {"name": "min_month", "parameterType": {"type": "STRING"}, "parameterValue": {"value": min_invoice_month}},
        ]
        url = f"https://bigquery.googleapis.com/bigquery/v2/projects/{project_id}/queries"
        headers = {"Authorization": f"Bearer {creds.token}"}
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(
                url,
                headers=headers,
                json={"query": sql, "useLegacySql": False, "parameterMode": "NAMED", "queryParameters": params},
            )
            resp.raise_for_status()
            data = resp.json()

            by_service: list[dict[str, Any]] = []
            try:
                svc_resp = client.post(
                    url,
                    headers=headers,
                    json={"query": svc_sql, "useLegacySql": False, "parameterMode": "NAMED", "queryParameters": params[:1]},
                )
                if svc_resp.is_success:
                    for r in svc_resp.json().get("rows") or []:
                        f = r.get("f") or []
                        if len(f) < 3:
                            continue
                        g_eur = round(float(f[1].get("v") or 0.0), 4)
                        c_eur = round(abs(float(f[2].get("v") or 0.0)), 4)
                        by_service.append({
                            "service": str(f[0].get("v") or "Unbekannt"),
                            "gross_eur": g_eur,
                            "credits_eur": c_eur,
                            "net_eur": round(max(0.0, g_eur - c_eur), 4),
                        })
            except Exception as svc_exc:
                logger.debug("BigQuery service breakdown failed: %s", svc_exc)

        rows = data.get("rows") or []
        if not rows:
            summary = _fallback_summary(
                month_key,
                local_total_eur,
                error="BigQuery-Export noch leer (Google braucht nach Einrichtung ein paar Stunden).",
            )
            _cache[month_key] = (now_mono, summary)
            return summary

        cells = rows[0].get("f") or []
        month_account_gross = round(float(cells[0].get("v") or 0.0), 4)
        month_ai_gross = round(float(cells[1].get("v") or 0.0), 4)
        month_credits_raw = float(cells[2].get("v") or 0.0)
        total_credits_raw = float(cells[3].get("v") or 0.0)
        currency = str(cells[4].get("v") or "EUR")

        effective_ai_gross = month_ai_gross if month_ai_gross > 0 else round(float(local_total_eur or 0.0), 4)
        month_credits_used = round(abs(month_credits_raw), 4)
        total_credits_used = round(abs(total_credits_raw), 4)
        month_net = round(max(0.0, month_account_gross - month_credits_used), 4)

        granted = _compute_granted_credits_eur(month_key)
        available = round(max(0.0, granted - total_credits_used), 2)

        summary = {
            "source": "bigquery",
            "month_gross_eur": effective_ai_gross,
            "month_ai_gross_eur": effective_ai_gross,
            "month_account_gross_eur": month_account_gross,
            "month_credits_used_eur": month_credits_used,
            "month_net_eur": month_net,
            "total_credits_granted_eur": granted,
            "total_credits_used_eur": total_credits_used,
            "available_credit_eur": available,
            "currency": currency,
            "by_service": by_service,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "error": None,
        }
        _cache[month_key] = (now_mono, summary)
        return summary
    except Exception as exc:
        logger.warning("BigQuery billing query failed: %s", exc)
        return _fallback_summary(month_key, local_total_eur, error=f"BigQuery noch nicht bereit: {exc}")
