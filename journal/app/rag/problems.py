from datetime import date
import json
import logging
import math
import re
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field
from sqlmodel import Session, select

from app.config import settings
from app.llm import BudgetExceededError, generate_structured, is_gemini_available
from app.models.schemas import ProblemMentionEntity, ProblemThemeEntity, utc_now
from app.privacy import Pseudonymizer

logger = logging.getLogger(__name__)

ProblemCategory = Literal[
    "Arbeit & Uni",
    "Beziehungen",
    "Selbstwert",
    "Gesundheit",
    "Zukunft",
    "Gewohnheiten",
    "Sonstiges",
]

CATEGORY_COLORS: dict[str, str] = {
    "Arbeit & Uni": "#38bdf8",
    "Beziehungen": "#f472b6",
    "Selbstwert": "#a78bfa",
    "Gesundheit": "#34d399",
    "Zukunft": "#f59e0b",
    "Gewohnheiten": "#fb7185",
    "Sonstiges": "#94a3b8",
}

CATEGORY_EMOJIS: dict[str, str] = {
    "Arbeit & Uni": "💼",
    "Beziehungen": "💞",
    "Selbstwert": "🪞",
    "Gesundheit": "🩺",
    "Zukunft": "🧭",
    "Gewohnheiten": "🔁",
    "Sonstiges": "🫧",
}


class ExtractedProblemItem(BaseModel):
    matched_theme_id: Optional[int] = None
    title: str = Field(..., description="Kurzer, klarer Titel des Problem- oder Grübelthemas (max. 6 Wörter)")
    category: ProblemCategory = "Sonstiges"
    emoji: str = "🫧"
    summary: str = Field(default="", description="1-2 Sätze neutrale Zusammenfassung")
    quote: str = Field(default="", description="Kurzes Zitat oder Paraphrase aus dem Eintrag")
    own_part: str = Field(default="", description="Konstruktiver eigener Anteil / Hebel, ohne Schuldzuweisung")
    intensity: int = Field(default=5, ge=1, le=10)
    sentiment: Literal["heavy", "mixed", "lighter"] = "heavy"


class ProblemExtractionResult(BaseModel):
    problems: list[ExtractedProblemItem] = Field(default_factory=list, max_length=5)


class SubFactorDraft(BaseModel):
    title: str
    description: str = ""
    controllable: bool = True
    weight: int = Field(default=5, ge=1, le=10)


class ThinkingDirectionDraft(BaseModel):
    title: str
    prompt: str = ""
    kind: Literal["reflection", "action", "reframe", "boundary"] = "reflection"


class ProblemDecompositionResult(BaseModel):
    summary: str = ""
    sub_factors: list[SubFactorDraft] = Field(default_factory=list, max_length=6)
    thinking_directions: list[ThinkingDirectionDraft] = Field(default_factory=list, max_length=4)


EXTRACT_SYSTEM_PROMPT = """
Du analysierst einen pseudonymisierten Tagebuch-Text (Platzhalter wie [PERSON_1], [PRIVAT_1], [EMAIL_1], [TELEFON_1] unverändert beibehalten!).
Aufgabe: Erkenne ausschließlich echte Belastungen, Sorgen, innere Konflikte, wiederkehrende Stressoren oder Grübelthemen.
- Wenn der Eintrag nur positiv/neutral ist oder nur Alltag beschreibt, gib `problems: []` zurück.
- Matche gegen `existing_themes` über `matched_theme_id`, falls ein bestehendes Thema fortgeführt oder erneut berührt wird.
- Formuliere `own_part` einfühlsam, lösungsorientiert und ohne Vorwürfe (was liegt realistisch im eigenen Einflussbereich?).
- Behalte Platzhalter wie [PERSON_1] oder [PRIVAT_1] exakt so im Output bei, falls sie vorkommen.
"""

DECOMPOSE_SYSTEM_PROMPT = """
Du hilfst beim ruhigen, klaren Sortieren eines persönlichen Problemthemas im geschützten Gedanken-Tresor.
WICHTIG: Der Input ist lokal pseudonymisiert (z. B. [PERSON_1], [PRIVAT_1]). Behalte alle Platzhalter exakt bei.
Aufgabe:
1. Fasse den Kern in `summary` in 1-2 klaren, ruhigen Sätzen zusammen.
2. Zerlege das Thema in 2-5 greifbare `sub_factors` (unterscheide, was `controllable: true` vs. `false` ist).
3. Formuliere 2-4 hilfreiche `thinking_directions` (Reflexionsfragen, kleine konkrete nächste Schritte, gesunde Grenzen oder Perspektivwechsel).
Kein pathetisches Coaching-Sprech, sondern klar, menschlich und konkret auf Deutsch.
"""


def _normalize_people(people: Any) -> list[dict]:
    normalized: list[dict] = []
    for p in people or []:
        if isinstance(p, dict):
            normalized.append(p)
        else:
            aliases = getattr(p, "aliases", None)
            if aliases is None:
                try:
                    aliases = json.loads(getattr(p, "aliases_json", "[]") or "[]")
                except Exception:
                    aliases = []
            normalized.append({"id": getattr(p, "id", None), "name": getattr(p, "name", ""), "aliases": aliases})
    return normalized


def _normalize_themes(existing_themes: Any) -> list[dict]:
    normalized: list[dict] = []
    for t in existing_themes or []:
        if isinstance(t, dict):
            normalized.append(t)
        else:
            normalized.append({
                "id": getattr(t, "id", None),
                "title": getattr(t, "title", ""),
                "category": getattr(t, "category", "Sonstiges"),
                "summary": getattr(t, "summary", ""),
                "status": getattr(t, "status", "active"),
            })
    return normalized


_BURDEN_INDICATORS = (
    "stress",
    "sorge",
    "sorgen",
    "angst",
    "streit",
    "konflikt",
    "überfordert",
    "ueberfordert",
    "erschöpft",
    "erschoepft",
    "müde",
    "muede",
    "schlecht",
    "problem",
    "schwierig",
    "frustriert",
    "genervt",
    "traurig",
    "druck",
    "zweifel",
    "unsicher",
    "prokrastin",
    "aufschieb",
    "einsam",
    "enttäuscht",
    "enttaeuscht",
    "belastet",
    "deadline",
    "überstunden",
    "ueberstunden",
    "kopfschmerz",
    "schlafmangel",
    "krank",
    "versagt",
    "nicht gut genug",
    "schuld",
    "grübel",
    "gruebel",
    "verzweifelt",
    "krise",
    "panik",
)

_CATEGORY_RULES: list[tuple[str, tuple[str, ...], str]] = [
    (
        "Arbeit & Uni",
        ("arbeit", "job", "chef", "büro", "buero", "projekt", "deadline", "uni", "klausur", "prüfung", "pruefung", "lernen", "bachelor", "master", "vorlesung", "überstunden", "ueberstunden", "abgabe"),
        "Aufgaben in kleine Etappen teilen und klare Prioritäten setzen.",
    ),
    (
        "Beziehungen",
        ("streit", "konflikt", "beziehung", "partner", "freund", "freundin", "familie", "mama", "papa", "eltern", "einsam", "enttäuscht", "enttaeuscht", "missverständnis", "funkstille", "[person_"),
        "Ruhiges Gespräch suchen oder eigene Erwartung klar benennen.",
    ),
    (
        "Selbstwert",
        ("selbstzweifel", "zweifel", "versagt", "nicht gut genug", "imposter", "schuld", "scham", "unsicher", "überfordert", "ueberfordert", "versagen"),
        "Fakten vom inneren Kritiker trennen und eigene Fortschritte anerkennen.",
    ),
    (
        "Gesundheit",
        ("schlafmangel", "schlaf", "müde", "muede", "erschöpft", "erschoepft", "kopfschmerz", "krank", "schmerz", "erkältet", "erkaeltet", "burnout", "ausgebrannt"),
        "Erholung bewusst einplanen und körperliche Signale ernst nehmen.",
    ),
    (
        "Zukunft",
        ("zukunft", "ungewiss", "entscheidung", "karriere", "geld", "finanzen", "miete", "orientierungslos", "angst vor"),
        "Den nächsten überschaubaren Schritt klären statt alles auf einmal lösen zu wollen.",
    ),
    (
        "Gewohnheiten",
        ("prokrastin", "aufschieb", "abgelenkt", "disziplin", "routine", "handy", "social media", "zeitmanagement", "gewohnheit"),
        "Einstiegshürde senken: 10 Minuten Fokus ohne Ablenkung.",
    ),
]

_HIGH_INTENSITY_WORDS = ("überfordert", "ueberfordert", "angst", "panik", "burnout", "erschöpft", "erschoepft", "streit", "verzweifelt", "krise")
_LIGHTER_WORDS = ("besser", "erleichtert", "geklärt", "geklaert", "ruhiger", "gelöst", "geloest")


def _fallback_extract_problems(anon_text: str, anon_themes: list[dict]) -> ProblemExtractionResult:
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", anon_text) if s.strip()]
    items: list[ExtractedProblemItem] = []
    seen_keys: set[str] = set()

    for sent in sentences:
        low = sent.lower()
        # Avoid matching positive sleep statements like "gut geschlafen" without any burden word
        if not any(ind in low for ind in _BURDEN_INDICATORS):
            continue

        chosen_cat: ProblemCategory = "Sonstiges"
        chosen_own_part = "Beobachten, was konkret Energie zieht, und einen kleinen Schritt wählen."
        best_hits = 0

        for cat, kws, own_hint in _CATEGORY_RULES:
            hits = sum(1 for kw in kws if kw in low)
            if hits > best_hits:
                best_hits = hits
                chosen_cat = cat  # type: ignore[assignment]
                chosen_own_part = own_hint

        matched_theme_id: Optional[int] = None
        matched_title: Optional[str] = None
        for theme in anon_themes:
            t_title = (theme.get("title") or "").strip()
            t_words = [w for w in re.findall(r"\[[a-z0-9_]+\]|[a-zäöüß]{4,}", t_title.lower())]
            if t_words and any(w in low for w in t_words):
                matched_theme_id = theme.get("id")
                matched_title = t_title
                break

        dedup_key = f"id:{matched_theme_id}" if matched_theme_id is not None else f"cat:{chosen_cat}"
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        if matched_title:
            title = matched_title
        else:
            # Build a short descriptive title from the matched burden keyword or category
            hit_kw = next((ind for ind in _BURDEN_INDICATORS if ind in low), "")
            if chosen_cat == "Sonstiges" and hit_kw:
                title = f"Belastung: {hit_kw.capitalize()}"
            else:
                title = f"Druck im Bereich {chosen_cat}" if chosen_cat != "Sonstiges" else "Aktuelle Belastung"

        intensity = 7 if any(w in low for w in _HIGH_INTENSITY_WORDS) else 5
        sentiment: Literal["heavy", "mixed", "lighter"] = (
            "lighter" if any(w in low for w in _LIGHTER_WORDS) else "heavy"
        )

        items.append(
            ExtractedProblemItem(
                matched_theme_id=matched_theme_id,
                title=title[:80],
                category=chosen_cat,
                emoji=CATEGORY_EMOJIS.get(chosen_cat, "🫧"),
                summary=sent[:180],
                quote=sent[:220],
                own_part=chosen_own_part,
                intensity=intensity,
                sentiment=sentiment,
            )
        )
        if len(items) >= 3:
            break

    return ProblemExtractionResult(problems=items)


def _fallback_decompose(anon_title: str, anon_summary: str, anon_mentions: list[dict]) -> ProblemDecompositionResult:
    summary = anon_summary.strip() or f"Thema '{anon_title}' taucht wiederholt in deinen Gedanken auf."
    sub_factors = [
        SubFactorDraft(
            title="Auslöser & äußerer Druck",
            description="Situationen oder Erwartungen von außen, die das Thema akut anstoßen.",
            controllable=False,
            weight=6,
        ),
        SubFactorDraft(
            title="Eigene Reaktion & Grenzen",
            description="Wie du auf den Druck reagierst, Aufgaben schneidest oder Pausen schützt.",
            controllable=True,
            weight=7,
        ),
        SubFactorDraft(
            title="Gedankenschleifen",
            description="Wiederkehrende Bewertungen oder Sorgen rund um das Thema.",
            controllable=True,
            weight=5,
        ),
    ]
    if anon_mentions:
        latest = anon_mentions[0]
        if latest.get("own_part"):
            sub_factors.append(
                SubFactorDraft(
                    title="Direkter Hebel",
                    description=str(latest["own_part"])[:180],
                    controllable=True,
                    weight=8,
                )
            )
    thinking_directions = [
        ThinkingDirectionDraft(
            title="Einflusskreis klären",
            prompt="Welcher Teil dieses Themas liegt heute konkret in deiner Hand — und was darfst du bewusst loslassen?",
            kind="reflection",
        ),
        ThinkingDirectionDraft(
            title="Kleinster nächster Schritt",
            prompt="Was wäre ein 15-Minuten-Schritt, nach dem sich das Thema heute Abend spürbar leichter anfühlt?",
            kind="action",
        ),
        ThinkingDirectionDraft(
            title="Gesunde Grenze setzen",
            prompt="Wo kannst du dir selbst oder anderen gegenüber heute klarer Nein sagen?",
            kind="boundary",
        ),
    ]
    return ProblemDecompositionResult(
        summary=summary,
        sub_factors=sub_factors,
        thinking_directions=thinking_directions,
    )


def extract_problems_from_entry(
    entry_date: str,
    text: str,
    existing_themes: list[dict],
    people: list[dict],
    sensitive_terms: Optional[list[str]],
    session: Session,
    source: str = "journal",
) -> list[dict]:
    clean_text = (text or "").strip()
    if not clean_text:
        return []

    norm_people = _normalize_people(people)
    norm_themes = _normalize_themes(existing_themes)
    pseudo = Pseudonymizer(people=norm_people, sensitive_terms=sensitive_terms or [])

    anon_text = pseudo.anonymize(clean_text)
    anon_themes = [
        {
            "id": t.get("id"),
            "title": pseudo.anonymize(str(t.get("title") or "")),
            "category": t.get("category", "Sonstiges"),
            "summary": pseudo.anonymize(str(t.get("summary") or "")),
            "status": t.get("status", "active"),
        }
        for t in norm_themes
    ]

    raw_result: ProblemExtractionResult
    if not is_gemini_available():
        raw_result = _fallback_extract_problems(anon_text, anon_themes)
    else:
        prompt = (
            f"Datum: {entry_date}\n"
            f"Bestehende Problemthemen:\n{json.dumps(anon_themes, ensure_ascii=False)}\n\n"
            f"Pseudonymisierter Tagebucheintrag:\n\"\"\"\n{anon_text}\n\"\"\""
        )
        try:
            raw_result = generate_structured(
                prompt=prompt,
                schema_cls=ProblemExtractionResult,
                system_instruction=EXTRACT_SYSTEM_PROMPT,
                temperature=0.2,
                model=settings.GEMINI_MODEL,
                session=session,
                purpose="problem_extract",
            )
        except BudgetExceededError as be:
            logger.info("Problem extraction skipped Gemini due to budget: %s", be)
            raw_result = _fallback_extract_problems(anon_text, anon_themes)
        except Exception as e:
            logger.warning("Gemini problem extraction failed, using fallback: %s", e)
            raw_result = _fallback_extract_problems(anon_text, anon_themes)

    deanonymized: ProblemExtractionResult = pseudo.deanonymize_obj(raw_result)
    if not deanonymized.problems:
        return []

    all_db_themes = list(session.exec(select(ProblemThemeEntity)).all())
    by_title_lower = {t.title.strip().lower(): t for t in all_db_themes if t.title}

    persisted: list[dict] = []
    for item in deanonymized.problems:
        clean_title = (item.title or "").strip()[:120]
        if not clean_title:
            continue

        theme: Optional[ProblemThemeEntity] = None
        if item.matched_theme_id is not None:
            theme = session.get(ProblemThemeEntity, item.matched_theme_id)
        if theme is None:
            theme = by_title_lower.get(clean_title.lower())

        cat = item.category if item.category in CATEGORY_COLORS else "Sonstiges"
        is_new = theme is None
        if is_new:
            theme = ProblemThemeEntity(
                title=clean_title,
                category=cat,
                emoji=(item.emoji or CATEGORY_EMOJIS.get(cat, "🫧")).strip() or "🫧",
                color=CATEGORY_COLORS.get(cat, "#94a3b8"),
                summary=(item.summary or "").strip(),
                intensity=float(max(1, min(10, item.intensity))),
                status="active",
                first_seen_date=entry_date,
                last_seen_date=entry_date,
                mention_count=1,
            )
            session.add(theme)
            session.flush()
            by_title_lower[clean_title.lower()] = theme
        else:
            assert theme is not None
            existing_mention = session.exec(
                select(ProblemMentionEntity).where(
                    ProblemMentionEntity.theme_id == theme.id,
                    ProblemMentionEntity.entry_date == entry_date,
                    ProblemMentionEntity.source == source,
                )
            ).first()
            if not theme.first_seen_date or entry_date < theme.first_seen_date:
                theme.first_seen_date = entry_date
            if not theme.last_seen_date or entry_date >= theme.last_seen_date:
                theme.last_seen_date = entry_date
            theme.intensity = round(0.6 * float(theme.intensity) + 0.4 * float(item.intensity), 2)
            if not theme.summary and item.summary:
                theme.summary = item.summary.strip()
            if theme.status == "resolved" and item.sentiment == "heavy":
                theme.status = "active"
            if existing_mention is None:
                theme.mention_count = (theme.mention_count or 0) + 1
            theme.updated_at = utc_now()
            session.add(theme)

            if existing_mention is not None:
                existing_mention.quote = (item.quote or "").strip()
                existing_mention.own_part = (item.own_part or "").strip()
                existing_mention.intensity = int(max(1, min(10, item.intensity)))
                existing_mention.sentiment = item.sentiment
                session.add(existing_mention)
                persisted.append({
                    "theme_id": theme.id,
                    "title": theme.title,
                    "category": theme.category,
                    "quote": existing_mention.quote,
                    "own_part": existing_mention.own_part,
                    "intensity": existing_mention.intensity,
                    "sentiment": existing_mention.sentiment,
                    "is_new": False,
                })
                continue

        mention = ProblemMentionEntity(
            theme_id=theme.id,  # type: ignore[arg-type]
            entry_date=entry_date,
            quote=(item.quote or "").strip(),
            own_part=(item.own_part or "").strip(),
            intensity=int(max(1, min(10, item.intensity))),
            sentiment=item.sentiment,
            source=source,
        )
        session.add(mention)
        persisted.append({
            "theme_id": theme.id,
            "title": theme.title,
            "category": theme.category,
            "quote": mention.quote,
            "own_part": mention.own_part,
            "intensity": mention.intensity,
            "sentiment": mention.sentiment,
            "is_new": is_new,
        })

    session.commit()
    return persisted


def decompose_problem_theme(
    theme: ProblemThemeEntity,
    mentions: list[ProblemMentionEntity],
    people: list[dict],
    sensitive_terms: Optional[list[str]],
    session: Session,
) -> ProblemDecompositionResult:
    norm_people = _normalize_people(people)
    pseudo = Pseudonymizer(people=norm_people, sensitive_terms=sensitive_terms or [])

    anon_title = pseudo.anonymize(theme.title or "")
    anon_summary = pseudo.anonymize(theme.summary or "")
    anon_notes = pseudo.anonymize(theme.user_notes or "")
    anon_mentions = [
        {
            "entry_date": m.entry_date,
            "quote": pseudo.anonymize(m.quote or ""),
            "own_part": pseudo.anonymize(m.own_part or ""),
            "intensity": m.intensity,
            "sentiment": m.sentiment,
        }
        for m in (mentions or [])[:15]
    ]

    raw_result: ProblemDecompositionResult
    if not is_gemini_available():
        raw_result = _fallback_decompose(anon_title, anon_summary, anon_mentions)
    else:
        prompt = (
            f"Thema: {anon_title} (Kategorie: {theme.category}, Intensität: {theme.intensity}/10, Status: {theme.status})\n"
            f"Bisherige Zusammenfassung: {anon_summary}\n"
            f"Eigene Notizen: {anon_notes}\n"
            f"Bisherige Erwähnungen:\n{json.dumps(anon_mentions, ensure_ascii=False, indent=2)}\n"
        )
        try:
            raw_result = generate_structured(
                prompt=prompt,
                schema_cls=ProblemDecompositionResult,
                system_instruction=DECOMPOSE_SYSTEM_PROMPT,
                temperature=0.3,
                model=settings.GEMINI_MODEL,
                session=session,
                purpose="problem_decompose",
            )
        except BudgetExceededError as be:
            logger.info("Problem decomposition skipped Gemini due to budget: %s", be)
            raw_result = _fallback_decompose(anon_title, anon_summary, anon_mentions)
        except Exception as e:
            logger.warning("Gemini problem decomposition failed, using fallback: %s", e)
            raw_result = _fallback_decompose(anon_title, anon_summary, anon_mentions)

    result: ProblemDecompositionResult = pseudo.deanonymize_obj(raw_result)
    theme.sub_factors_json = json.dumps([sf.model_dump() for sf in result.sub_factors], ensure_ascii=False)
    theme.suggestions_json = json.dumps([td.model_dump() for td in result.thinking_directions], ensure_ascii=False)
    if result.summary and not theme.summary:
        theme.summary = result.summary.strip()
    theme.updated_at = utc_now()
    session.add(theme)
    session.commit()
    return result


def compute_theme_visual_metrics(
    theme: ProblemThemeEntity,
    latest_mention_sentiment: Optional[str] = None,
) -> dict[str, Any]:
    ref_date_str = (theme.last_seen_date or theme.first_seen_date or "").strip()
    days_since = 0
    if ref_date_str:
        try:
            ref_date = date.fromisoformat(ref_date_str[:10])
            days_since = max(0, (date.today() - ref_date).days)
        except ValueError:
            days_since = 0

    recency = math.exp(-days_since / 21.0)
    norm_intensity = max(0.0, min(1.0, float(theme.intensity or 5.0) / 10.0))
    mention_factor = min(1.0, 0.45 + 0.15 * max(0, int(theme.mention_count or 1) - 1))

    status_low = (theme.status or "active").lower()
    if status_low == "resolved":
        status_mult = 0.25
    elif status_low in ("paused", "fading", "archived"):
        status_mult = 0.55
    else:
        status_mult = 1.0

    raw_weight = (
        0.45 * recency
        + 0.35 * norm_intensity * (0.4 + 0.6 * recency)
        + 0.20 * mention_factor * (0.3 + 0.7 * recency)
    ) * status_mult

    if latest_mention_sentiment == "lighter":
        raw_weight *= 0.85
    elif latest_mention_sentiment == "heavy":
        raw_weight *= 1.05

    effective_weight = round(max(0.15, min(1.0, raw_weight)), 3)
    t = (effective_weight - 0.15) / (1.0 - 0.15)

    bubble_radius = round(26.0 + t * (66.0 - 26.0), 1)
    bubble_opacity = round(0.28 + t * (1.0 - 0.28), 3)
    ring_distance = round(275.0 - t * (275.0 - 85.0), 1)

    return {
        "days_since": days_since,
        "effective_weight": effective_weight,
        "bubble_radius": bubble_radius,
        "bubble_opacity": bubble_opacity,
        "ring_distance": ring_distance,
        "color": theme.color or CATEGORY_COLORS.get(theme.category, "#94a3b8"),
    }
