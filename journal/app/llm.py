from datetime import datetime, timezone
import logging
from typing import Any, Optional, Type, TypeVar
from pydantic import BaseModel
from sqlmodel import Session, select

from app.billing_bq import get_bigquery_billing_summary
from app.config import settings
from app.models.schemas import AiUsageEntity

try:
    from google import genai
    from google.genai import types
except ImportError:
    genai = None
    types = None

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


class BudgetExceededError(RuntimeError):
    """Raised when the monthly Gemini budget cap is reached."""


def is_gemini_available(api_key: Optional[str] = None) -> bool:
    key = api_key or settings.GEMINI_API_KEY
    return bool(key and key != "your_gemini_api_key_here" and genai is not None and types is not None)


def get_gemini_client(api_key: Optional[str] = None):
    key = api_key or settings.GEMINI_API_KEY
    if not is_gemini_available(key):
        return None
    return genai.Client(api_key=key)


def _current_month_key() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


def get_monthly_usage(session: Session, month_key: Optional[str] = None) -> dict[str, Any]:
    m_key = month_key or _current_month_key()
    rows = list(session.exec(select(AiUsageEntity).where(AiUsageEntity.month_key == m_key)).all())
    total_eur = round(sum(r.cost_eur for r in rows), 4)
    by_purpose: dict[str, dict[str, Any]] = {}
    for r in rows:
        bucket = by_purpose.setdefault(
            r.purpose,
            {"calls": 0, "input_tokens": 0, "output_tokens": 0, "audio_seconds": 0.0, "cost_eur": 0.0},
        )
        bucket["calls"] += 1
        bucket["input_tokens"] += r.input_tokens
        bucket["output_tokens"] += r.output_tokens
        bucket["audio_seconds"] = round(bucket["audio_seconds"] + r.audio_seconds, 1)
        bucket["cost_eur"] = round(bucket["cost_eur"] + r.cost_eur, 4)

    billing = get_bigquery_billing_summary(m_key, local_total_eur=total_eur)
    if billing.get("source") == "bigquery":
        total_eur = round(float(billing.get("month_ai_gross_eur") or 0.0) or total_eur, 4)

    cap = settings.MONTHLY_BUDGET_CAP_EUR
    warn = min(settings.MONTHLY_BUDGET_WARN_EUR, round(cap * 0.7, 2))
    reserve = min(settings.MONTHLY_BUDGET_RESERVE_EUR, round(cap * 0.9, 2))
    status = "ok"
    if total_eur >= cap:
        status = "blocked"
    elif total_eur >= reserve:
        status = "reserve_only"
    elif total_eur >= warn:
        status = "warning"

    return {
        "month": m_key,
        "total_eur": total_eur,
        "cap_eur": cap,
        "warn_eur": warn,
        "reserve_eur": reserve,
        "status": status,
        "calls_count": len(rows),
        "by_purpose": by_purpose,
        "billing": billing,
    }


def check_budget(session: Optional[Session], purpose: str) -> None:
    if session is None:
        return
    usage = get_monthly_usage(session)
    total = usage["total_eur"]
    if total >= settings.MONTHLY_BUDGET_CAP_EUR:
        raise BudgetExceededError(
            f"Monatsbudget von {settings.MONTHLY_BUDGET_CAP_EUR:.2f} € erreicht ({total:.2f} € verbraucht)."
        )
    if total >= usage["reserve_eur"] and purpose not in ("capture", "followup", "goal_manage", "win_manage", "kanban_manage"):
        raise BudgetExceededError(
            f"Budget-Reserve erreicht ({total:.2f} € / {settings.MONTHLY_BUDGET_CAP_EUR:.2f} €): "
            "Nur noch Tageseinträge, Ziele, Wins & Rückfragen erlaubt."
        )


def estimate_cost_eur(
    model: str,
    input_tokens: int,
    output_tokens: int,
    has_audio: bool = False,
) -> float:
    m_lower = (model or "").lower()
    is_flash = "flash" in m_lower or "lite" in m_lower
    if is_flash:
        in_rate = settings.FLASH_AUDIO_INPUT_EUR_PER_1M if has_audio else settings.FLASH_INPUT_EUR_PER_1M
        out_rate = settings.FLASH_OUTPUT_EUR_PER_1M
    else:
        in_rate = settings.PRO_INPUT_EUR_PER_1M
        out_rate = settings.PRO_OUTPUT_EUR_PER_1M
    cost = (input_tokens / 1_000_000.0) * in_rate + (output_tokens / 1_000_000.0) * out_rate
    return round(cost, 6)


def _record_usage(
    session: Optional[Session],
    purpose: str,
    model: str,
    response: Any,
    audio_seconds: float = 0.0,
) -> None:
    if session is None:
        return
    meta = getattr(response, "usage_metadata", None)
    in_tok = int(getattr(meta, "prompt_token_count", 0) or 0) if meta else 0
    cand_tok = int(getattr(meta, "candidates_token_count", 0) or 0) if meta else 0
    thoughts_tok = int(getattr(meta, "thoughts_token_count", 0) or 0) if meta else 0
    out_tok = cand_tok + thoughts_tok
    cost = estimate_cost_eur(model, in_tok, out_tok, has_audio=audio_seconds > 0)
    entry = AiUsageEntity(
        month_key=_current_month_key(),
        purpose=purpose,
        model=model,
        input_tokens=in_tok,
        output_tokens=out_tok,
        audio_seconds=audio_seconds,
        cost_eur=cost,
    )
    session.add(entry)
    session.commit()


def make_audio_part(audio_bytes: bytes, mime_type: str):
    if types is None:
        raise RuntimeError("google-genai types not available")
    clean_mime = (mime_type or "audio/webm").split(";")[0].strip().lower() or "audio/webm"
    return types.Part.from_bytes(data=audio_bytes, mime_type=clean_mime)


def generate_structured(
    prompt: Any,
    schema_cls: Type[T],
    system_instruction: Optional[str] = None,
    temperature: float = 0.2,
    model: Optional[str] = None,
    api_key: Optional[str] = None,
    session: Optional[Session] = None,
    purpose: str = "capture",
    audio_seconds: float = 0.0,
) -> T:
    """
    Calls Gemini with strict Pydantic response_schema enforcement, validates JSON,
    checks the monthly budget guard and records token usage.
    """
    check_budget(session, purpose)
    client = get_gemini_client(api_key)
    if client is None:
        raise RuntimeError("Gemini API key is not configured or google-genai is unavailable.")

    target_model = model or settings.GEMINI_MODEL
    config_kwargs: dict[str, Any] = {
        "response_mime_type": "application/json",
        "response_schema": schema_cls,
        "temperature": temperature,
    }
    if system_instruction:
        config_kwargs["system_instruction"] = system_instruction

    response = client.models.generate_content(
        model=target_model,
        contents=prompt,
        config=types.GenerateContentConfig(**config_kwargs),
    )
    _record_usage(session, purpose, target_model, response, audio_seconds=audio_seconds)
    return schema_cls.model_validate_json(response.text)


def generate_text(
    contents: Any,
    system_instruction: Optional[str] = None,
    temperature: float = 0.3,
    model: Optional[str] = None,
    api_key: Optional[str] = None,
    session: Optional[Session] = None,
    purpose: str = "general",
    audio_seconds: float = 0.0,
) -> str:
    check_budget(session, purpose)
    client = get_gemini_client(api_key)
    if client is None:
        raise RuntimeError("Gemini API key is not configured or google-genai is unavailable.")

    target_model = model or settings.GEMINI_MODEL
    config_kwargs: dict[str, Any] = {"temperature": temperature}
    if system_instruction:
        config_kwargs["system_instruction"] = system_instruction

    response = client.models.generate_content(
        model=target_model,
        contents=contents,
        config=types.GenerateContentConfig(**config_kwargs),
    )
    _record_usage(session, purpose, target_model, response, audio_seconds=audio_seconds)
    return (response.text or "").strip()
