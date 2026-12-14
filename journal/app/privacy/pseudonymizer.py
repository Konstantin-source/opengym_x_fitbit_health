import json
import re
from typing import Any, Optional

from pydantic import BaseModel

_EMAIL_RE = re.compile(
    r"(?<!\w)[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}(?!\w)"
)
_PHONE_CANDIDATE_RE = re.compile(
    r"(?<!\w)(?:\+?\d[\d\s\-/().]{5,}\d)(?!\w)"
)
_DATE_LIKE_RE = re.compile(
    r"^(?:\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4})$"
)
_DECIMAL_LIKE_RE = re.compile(r"^\d+[.,]\d{1,2}$")
_PLACEHOLDER_RE = re.compile(r"\[(?:PERSON|PRIVAT|EMAIL|TELEFON)_\d+\]", re.IGNORECASE)


def _extract_aliases(raw_aliases: Any) -> list[str]:
    if isinstance(raw_aliases, str):
        try:
            parsed = json.loads(raw_aliases)
            if isinstance(parsed, list):
                return [str(a).strip() for a in parsed if str(a).strip()]
        except Exception:
            return []
    if isinstance(raw_aliases, (list, tuple, set)):
        return [str(a).strip() for a in raw_aliases if str(a).strip()]
    return []


class Pseudonymizer:
    """
    Reversible local pseudonymizer that strips PII (names, aliases, custom sensitive
    terms, emails, phone numbers) before sending text to external LLMs and restores
    canonical values locally on the response.
    """

    def __init__(
        self,
        people: list[dict],
        sensitive_terms: Optional[list[str]] = None,
    ) -> None:
        self._token_to_canonical: dict[str, str] = {}
        self._variant_to_token: dict[str, str] = {}
        self._email_to_token: dict[str, str] = {}
        self._phone_to_token: dict[str, str] = {}

        self._people_count = 0
        self._terms_count = 0
        self._replacement_count = 0

        ordered_variants: list[tuple[str, str]] = []
        seen_variants_lower: set[str] = set()

        # 1. Map each person (canonical name + aliases) -> [PERSON_k]
        person_idx = 0
        for p in people or []:
            if isinstance(p, dict):
                name = str(p.get("name") or "").strip()
                aliases = _extract_aliases(p.get("aliases") or p.get("aliases_json"))
            else:
                name = str(getattr(p, "name", "") or "").strip()
                aliases = _extract_aliases(getattr(p, "aliases", None) or getattr(p, "aliases_json", None))

            if not name:
                continue

            person_idx += 1
            token = f"[PERSON_{person_idx}]"
            self._token_to_canonical[token] = name
            self._people_count += 1

            candidates = [name] + aliases
            # Longest variants first within the person
            candidates_sorted = sorted(
                {c.strip() for c in candidates if c and c.strip()},
                key=len,
                reverse=True,
            )
            for v in candidates_sorted:
                if v != name and len(v) < 2:
                    continue
                v_low = v.lower()
                if v_low not in seen_variants_lower:
                    seen_variants_lower.add(v_low)
                    self._variant_to_token[v_low] = token
                    ordered_variants.append((v, token))

        # 2. Map custom sensitive terms (length >= 2) -> [PRIVAT_k]
        clean_terms: list[str] = []
        seen_terms_lower: set[str] = set()
        for raw_term in sensitive_terms or []:
            term = str(raw_term or "").strip()
            if len(term) < 2:
                continue
            t_low = term.lower()
            if t_low in seen_terms_lower or t_low in seen_variants_lower:
                continue
            seen_terms_lower.add(t_low)
            clean_terms.append(term)

        clean_terms.sort(key=len, reverse=True)
        for term in clean_terms:
            self._terms_count += 1
            token = f"[PRIVAT_{self._terms_count}]"
            self._token_to_canonical[token] = term
            t_low = term.lower()
            seen_variants_lower.add(t_low)
            self._variant_to_token[t_low] = token
            ordered_variants.append((term, token))

        # Sort ALL variants globally longest-first so longer names/terms always win
        ordered_variants.sort(key=lambda item: len(item[0]), reverse=True)

        if ordered_variants:
            escaped = "|".join(re.escape(v) for v, _ in ordered_variants)
            self._entity_re: Optional[re.Pattern[str]] = re.compile(
                rf"\[(?:PERSON|PRIVAT|EMAIL|TELEFON)_\d+\]|(?<!\w)(?:{escaped})(?!\w)",
                re.IGNORECASE,
            )
        else:
            self._entity_re = None

    def _scrub_emails(self, text: str) -> str:
        def _repl(match: re.Match[str]) -> str:
            raw = match.group(0)
            key = raw.lower()
            token = self._email_to_token.get(key)
            if token is None:
                token = f"[EMAIL_{len(self._email_to_token) + 1}]"
                self._email_to_token[key] = token
                self._token_to_canonical[token] = raw
            self._replacement_count += 1
            return token

        return _EMAIL_RE.sub(_repl, text)

    def _scrub_phones(self, text: str) -> str:
        def _repl(match: re.Match[str]) -> str:
            raw = match.group(0).strip()
            if _DATE_LIKE_RE.match(raw) or _DECIMAL_LIKE_RE.match(raw):
                return match.group(0)
            digits = [c for c in raw if c.isdigit()]
            if len(digits) < 7:
                return match.group(0)
            has_sep = any(sep in raw for sep in (" ", "-", "/", "(", ")", "."))
            if not has_sep and not raw.startswith("+"):
                return match.group(0)

            norm_key = "".join(digits)
            if raw.startswith("+"):
                norm_key = "+" + norm_key
            token = self._phone_to_token.get(norm_key)
            if token is None:
                token = f"[TELEFON_{len(self._phone_to_token) + 1}]"
                self._phone_to_token[norm_key] = token
                self._token_to_canonical[token] = raw
            self._replacement_count += 1
            return token

        return _PHONE_CANDIDATE_RE.sub(_repl, text)

    def anonymize(self, text: str) -> str:
        if not text:
            return text
        out = self._scrub_emails(text)
        out = self._scrub_phones(out)
        if self._entity_re is not None:
            def _repl(match: re.Match[str]) -> str:
                matched = match.group(0)
                if _PLACEHOLDER_RE.fullmatch(matched):
                    return matched
                token = self._variant_to_token.get(matched.lower())
                if token is None:
                    return matched
                self._replacement_count += 1
                return token

            out = self._entity_re.sub(_repl, out)
        return out

    def deanonymize(self, text: str) -> str:
        if not text:
            return text

        def _repl(match: re.Match[str]) -> str:
            key = match.group(0).upper()
            return self._token_to_canonical.get(key, match.group(0))

        return _PLACEHOLDER_RE.sub(_repl, text)

    def deanonymize_obj(self, obj: Any) -> Any:
        if isinstance(obj, str):
            return self.deanonymize(obj)
        if isinstance(obj, list):
            return [self.deanonymize_obj(item) for item in obj]
        if isinstance(obj, tuple):
            return tuple(self.deanonymize_obj(item) for item in obj)
        if isinstance(obj, dict):
            return {
                (self.deanonymize(k) if isinstance(k, str) else k): self.deanonymize_obj(v)
                for k, v in obj.items()
            }
        if isinstance(obj, BaseModel):
            updates = {
                field_name: self.deanonymize_obj(getattr(obj, field_name))
                for field_name in obj.model_fields
            }
            return obj.model_copy(update=updates)
        return obj

    def stats(self) -> dict[str, int]:
        return {
            "people_count": self._people_count,
            "sensitive_terms_count": self._terms_count,
            "emails_scrubbed": len(self._email_to_token),
            "phones_scrubbed": len(self._phone_to_token),
            "total_replacements": self._replacement_count,
        }
