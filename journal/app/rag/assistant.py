from datetime import date
import json
import logging
import re
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field

from app.config import settings
from app.llm import BudgetExceededError, generate_structured, is_gemini_available, make_audio_part

logger = logging.getLogger(__name__)

CategoryLiteral = Literal["Sport", "Karriere", "Uni", "Sozial", "Persönlich", "Projekt", "Gesundheit"]
WinColorLiteral = Literal["amber", "emerald", "sky", "rose", "violet", "slate"]
KanbanStatusLiteral = Literal["todo", "in_progress", "done"]


# --- Schemas for Voice/Text Goal Assistant ---

class GoalActionDraft(BaseModel):
    action: Literal["create", "update", "archive", "unarchive", "delete"] = "create"
    goal_id: Optional[str] = None
    title: str = ""
    emoji: str = "🎯"
    color: str = "#38bdf8"
    category: CategoryLiteral = "Persönlich"
    kind: Literal["hours", "count"] = "count"
    target_per_week: float = Field(default=3.0, ge=0.5, le=168.0)
    aliases: list[str] = Field(default_factory=list)
    deadline: Optional[str] = None  # YYYY-MM-DD
    reason: str = Field(default="", description="Kurze verständliche Zusammenfassung der Aktion auf Deutsch")


class GoalCommandResult(BaseModel):
    transcript: str = Field(..., description="Wörtliches Transkript der Spracheingabe oder bereinigter Eingabetext")
    summary: str = Field(..., description="Kurze, freundliche Zusammenfassung auf Deutsch, was erkannt wurde")
    actions: list[GoalActionDraft] = Field(default_factory=list, max_length=8)


# --- Schemas for Voice/Text Win Assistant ---

class WinActionDraft(BaseModel):
    action: Literal["create", "update", "delete"] = "create"
    win_id: Optional[int] = None
    win_date: Optional[str] = None  # YYYY-MM-DD
    title: str = Field(default="", description="Kurzer, stolzer Titel für die Pinnwand (max. 8 Wörter)")
    description: str = Field(default="", description="1-2 Sätze Kontext")
    category: CategoryLiteral = "Persönlich"
    size: Literal["small", "medium", "big"] = "medium"
    emoji: str = "🏆"
    color: WinColorLiteral = "amber"
    quote: str = Field(default="", description="Prägnanter Originalsatz oder Gefühl")
    goal_id: Optional[str] = None
    person_ids: list[int] = Field(default_factory=list)
    is_favorite: Optional[bool] = None
    reason: str = Field(default="", description="Kurze verständliche Zusammenfassung der Aktion auf Deutsch")


class WinCommandResult(BaseModel):
    transcript: str = Field(..., description="Wörtliches Transkript der Spracheingabe oder bereinigter Eingabetext")
    summary: str = Field(..., description="Kurze, freundliche Zusammenfassung auf Deutsch, was erkannt wurde")
    actions: list[WinActionDraft] = Field(default_factory=list, max_length=8)


# --- Schemas for Voice/Text Kanban Todo Assistant ---

class KanbanActionDraft(BaseModel):
    action: Literal["create", "move", "update", "delete"] = "create"
    card_id: Optional[int] = None
    title: str = ""
    description: str = ""
    status: KanbanStatusLiteral = "todo"
    label_id: Optional[int] = None
    duration_hours: Optional[float] = Field(default=None, ge=0.25, le=24.0)
    reason: str = Field(default="", description="Kurze verständliche Zusammenfassung der Aktion auf Deutsch")


class KanbanCommandResult(BaseModel):
    transcript: str = Field(..., description="Wörtliches Transkript der Spracheingabe oder bereinigter Eingabetext")
    summary: str = Field(..., description="Kurze, freundliche Zusammenfassung auf Deutsch, was erkannt wurde")
    actions: list[KanbanActionDraft] = Field(default_factory=list, max_length=10)


GOAL_ASSISTANT_PROMPT = """
Du bist der Ziel-Assistent in 'Journal', einem persönlichen Lebens-Tagebuch auf Deutsch.
Der Nutzer spricht oder tippt ein, welche Ziele er neu anlegen, ändern, archivieren, reaktivieren oder löschen möchte.

REGELN:
- Transkribiere bei Audio die Eingabe sauber als `transcript`.
- Prüfe die bestehenden aktiven und archivierten Ziele genau, bevor du Aktionen vorschlägst:
  - `create`: Neues Ziel anlegen. Wähle passendes `emoji`, passende `color` (Hex wie #38bdf8, #10b981, #f59e0b, #818cf8, #f472b6, #2dd4bf), `category`, `kind` ('hours' bei Stunden/Minuten pro Woche, 'count' bei Häufigkeit wie "3x pro Woche" oder "jeden Tag" = 7), `target_per_week`, und 3-6 sinnvolle deutsche `aliases` (Kleinbuchstaben) für die spätere KI-Erkennung im Tagebuch.
  - `update`: Bestehendes Ziel anpassen (setze `goal_id` exakt auf die existierende ID!). Übernehme alle unveränderten Felder aus dem bestehenden Ziel und ändere nur das Gewünschte (z. B. neues Wochenziel, neuer Titel, neue Deadline, neue Aliase).
  - `archive`: Ziel pausieren / archivieren (setze `goal_id` und `title` des bestehenden Ziels).
  - `unarchive`: Archiviertes Ziel wieder aktivieren (setze `goal_id` und `title`).
  - `delete`: Nur verwenden, wenn der Nutzer explizit „endgültig löschen“ oder „komplett löschen“ sagt; bei normalem „entfernen/pausieren/archivieren“ nutze `archive`.
- Mehrere Ziele oder Änderungen in einer Sprachnotiz sind ausdrücklich erlaubt -> erstelle für jedes Ziel eine eigene Aktion in `actions`.
- Wenn "täglich" oder "jeden Tag" gesagt wird: bei `count` -> `target_per_week = 7`, bei z. B. "jeden Tag 30 Minuten" -> `kind = "hours"`, `target_per_week = 3.5`.
- Erfinde keine Ziele, die nicht erwähnt wurden.
"""

WIN_ASSISTANT_PROMPT = """
Du bist der Pinnwand-Assistent (Wins) in 'Journal', einem persönlichen Lebens-Tagebuch auf Deutsch.
Der Nutzer spricht oder tippt Erfolge, Meilensteine oder Verwaltungsbefehle für seine Win-Pinnwand ein.

REGELN:
- Transkribiere bei Audio die Eingabe sauber als `transcript`.
- Unterstützte Aktionen:
  - `create`: Neuen Win anpinnen! Formuliere einen kurzen, stolzen `title` (max. 7-8 Wörter), 1-2 Sätze `description` (nur echte Fakten aus der Eingabe), ein prägnantes `quote` (falls passend im Originalton), `category`, `size` ('small' | 'medium' | 'big'), `emoji`, `color` ('amber' | 'emerald' | 'sky' | 'rose' | 'violet' | 'slate'), `win_date` (YYYY-MM-DD, Standard ist das heutige Datum, außer der Nutzer nennt z. B. „gestern“ oder ein konkretes Datum). Verknüpfe passende `goal_id` und `person_ids` aus dem Kontext, wenn sie erwähnt werden. Setze `is_favorite: true`, wenn der Nutzer es als Favorit / Hall of Fame / riesigen Meilenstein bezeichnet.
  - `update`: Bestehenden Win bearbeiten (setze `win_id` exakt auf die bestehende ID!). Übernehme unveränderte Felder aus dem bestehenden Win und ändere nur das Gewünschte (z. B. `is_favorite: true` für "in die Hall of Fame", neuer Titel, neue Beschreibung, Zitat, Farbe, Kategorie, Datum).
  - `delete`: Bestehenden Win von der Pinnwand löschen (setze `win_id` und `title`).
- Mehrere Wins oder Änderungen in einer Sprachnotiz sind ausdrücklich erlaubt -> erstelle für jeden Win eine eigene Aktion in `actions`.
- Kein Coaching-Sprech, keine erfundenen Details!
"""

KANBAN_ASSISTANT_PROMPT = """
Du bist der Todo- & Kanban-Assistent in 'PulseJournal' auf Deutsch.
Der Nutzer spricht oder tippt ein, welche Aufgaben (Todos) er neu anlegen, in einen anderen Status verschieben ('todo' | 'in_progress' | 'done'), umbenennen oder löschen möchte.

REGELN:
- Transkribiere bei Audio die Eingabe sauber als `transcript`.
- Prüfe immer zuerst die Liste der bestehenden Karten (`cards`), ob bereits eine passende Karte existiert:
  - `move`: Wenn eine bestehende Karte erledigt wurde ("habe X erledigt / abgehakt / fertig"), setze `card_id` auf deren exakte ID, `status: "done"` und übernehme `title` & `label_id`! Wenn der Nutzer an etwas arbeitet ("bin an X dran / arbeite an X / in progress"), setze `status: "in_progress"`. Wenn etwas wieder offen ist, `status: "todo"`.
  - `create`: Wenn eine neue Aufgabe genannt wird ("ich muss noch...", "auf die Liste...", "Todo: ..."), erstelle eine neue Karte mit prägnantem `title` (max. 8 Wörter), optional kurzer `description`, passender `label_id` aus `labels` (falls thematisch passend), `duration_hours` (in Stunden, z. B. `0.5` bei "halbe Stunde / 30 Min", `1.0` als Standard, `2.5` bei "zweieinhalb Stunden", oder `null` falls keine Zeit genannt wurde) und `status` (Standard `'todo'`, oder `'in_progress'`/`'done'`, falls direkt so gesagt).
  - `update`: Wenn Titel, Beschreibung, Zeit (`duration_hours`) oder Label einer bestehenden Karte angepasst werden sollen (`card_id` setzen).
  - `delete`: Nur wenn der Nutzer ausdrücklich sagt, dass ein Todo gelöscht / entfernt werden soll (`card_id` setzen).
- Mehrere Todos oder Statusänderungen in einer einzigen Sprachnotiz sind ausdrücklich erlaubt -> erstelle für jede Aufgabe eine eigene Aktion in `actions`.
- Erfinde keine Aufgaben, die nicht gesagt wurden.
"""


def _guess_category_and_style(text_lower: str) -> tuple[CategoryLiteral, str, str, WinColorLiteral]:
    if any(k in text_lower for k in ("gym", "sport", "lauf", "jogg", "train", "kraft", "fitness", "rad", "schwimm", "yoga", "bankdrück", "km")):
        return "Sport", "🏋️", "#10b981", "emerald"
    if any(k in text_lower for k in ("uni", "studium", "lern", "klausur", "prüfung", "thesis", "bachelor", "master", "lesen", "buch")):
        return "Uni", "📚", "#818cf8", "violet"
    if any(k in text_lower for k in ("arbeit", "job", "büro", "karriere", "gehalt", "präsentation", "projektarbeit", "kunde", "team")):
        return "Karriere", "💼", "#38bdf8", "sky"
    if any(k in text_lower for k in ("freund", "familie", "mama", "papa", "partner", "treff", "urlaub", "trip", "essen", "anruf")):
        return "Sozial", "🫶", "#f472b6", "rose"
    if any(k in text_lower for k in ("schlaf", "gesund", "medit", "wasser", "ernähr", "arzt", "spazier", "dehnen")):
        return "Gesundheit", "🌿", "#14b8a6", "emerald"
    if any(k in text_lower for k in ("code", "coding", "homelab", "server", "app", "projekt", "git", "bastel", "docker", "website")):
        return "Projekt", "🛠️", "#f59e0b", "sky"
    return "Persönlich", "🎯", "#38bdf8", "amber"


def _find_matching_goal(lower: str, goals: list[dict]) -> Optional[dict]:
    best: Optional[dict] = None
    best_len = 0
    for g in goals:
        candidates = [g["title"].lower()] + [a.lower() for a in g.get("aliases", [])]
        for c in candidates:
            if c and len(c) >= 3 and c in lower and len(c) > best_len:
                best = g
                best_len = len(c)
    return best


def _extract_target_and_kind(lower: str) -> tuple[Literal["hours", "count"], float]:
    # Check daily minutes: e.g. "jeden tag 30 minuten"
    m_min = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:min|minute|minuten)\b", lower)
    if m_min and any(k in lower for k in ("jeden tag", "täglich", "pro tag")):
        mins = float(m_min.group(1).replace(",", "."))
        return "hours", max(0.5, round((mins * 7) / 60.0, 1))

    # Check hours: e.g. "10 stunden" or "5h"
    m_hrs = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:h|std|stunde|stunden)\b", lower)
    if m_hrs:
        hrs = float(m_hrs.group(1).replace(",", "."))
        if any(k in lower for k in ("jeden tag", "täglich", "pro tag")):
            hrs = round(hrs * 7, 1)
        return "hours", max(0.5, min(168.0, hrs))

    # Check count: e.g. "3x" or "4 mal"
    m_cnt = re.search(r"(\d+)\s*(?:x|×|mal)\b", lower)
    if m_cnt:
        return "count", max(1.0, float(m_cnt.group(1)))

    if any(k in lower for k in ("jeden tag", "täglich")):
        return "count", 7.0

    return "count", 3.0


def _fallback_goal_command(text: str, goals: list[dict]) -> GoalCommandResult:
    clean = (text or "").strip()
    lower = clean.lower()
    matched = _find_matching_goal(lower, goals)

    if matched and any(k in lower for k in ("endgültig lösch", "komplett lösch", "permanent lösch")):
        return GoalCommandResult(
            transcript=clean,
            summary=f"Ziel „{matched['title']}“ zum endgültigen Löschen vorgemerkt.",
            actions=[
                GoalActionDraft(
                    action="delete",
                    goal_id=matched["goal_id"],
                    title=matched["title"],
                    emoji=matched.get("emoji", "🎯"),
                    color=matched.get("color", "#38bdf8"),
                    category=matched.get("category", "Persönlich"),
                    kind=matched.get("kind", "count"),
                    target_per_week=matched.get("target_per_week", 3.0),
                    aliases=matched.get("aliases", []),
                    deadline=matched.get("deadline"),
                    reason="Ziel endgültig löschen",
                )
            ],
        )

    if matched and not matched.get("is_active", True) and any(k in lower for k in ("reaktivier", "aktivier", "wiederherstell")):
        return GoalCommandResult(
            transcript=clean,
            summary=f"Archiviertes Ziel „{matched['title']}“ wird wieder aktiviert.",
            actions=[
                GoalActionDraft(
                    action="unarchive",
                    goal_id=matched["goal_id"],
                    title=matched["title"],
                    emoji=matched.get("emoji", "🎯"),
                    color=matched.get("color", "#38bdf8"),
                    category=matched.get("category", "Persönlich"),
                    kind=matched.get("kind", "count"),
                    target_per_week=matched.get("target_per_week", 3.0),
                    aliases=matched.get("aliases", []),
                    deadline=matched.get("deadline"),
                    reason="Ziel reaktivieren",
                )
            ],
        )

    if matched and any(k in lower for k in ("archivier", "pausier", "lösch", "entfern", "stopp")):
        return GoalCommandResult(
            transcript=clean,
            summary=f"Ziel „{matched['title']}“ wird archiviert.",
            actions=[
                GoalActionDraft(
                    action="archive",
                    goal_id=matched["goal_id"],
                    title=matched["title"],
                    emoji=matched.get("emoji", "🎯"),
                    color=matched.get("color", "#38bdf8"),
                    category=matched.get("category", "Persönlich"),
                    kind=matched.get("kind", "count"),
                    target_per_week=matched.get("target_per_week", 3.0),
                    aliases=matched.get("aliases", []),
                    deadline=matched.get("deadline"),
                    reason="Ziel archivieren",
                )
            ],
        )

    if matched and any(k in lower for k in ("erhöh", "reduzier", "änder", "anpass", "setz", "auf ")):
        kind, target = _extract_target_and_kind(lower)
        # Keep existing kind if user only changed number without unit
        if not re.search(r"(?:h|std|stunde|stunden|min|x|×|mal)\b", lower):
            kind = matched.get("kind", "count")
            m_num = re.search(r"auf\s+(\d+(?:[.,]\d+)?)", lower)
            if m_num:
                target = max(0.5, float(m_num.group(1).replace(",", ".")))
        return GoalCommandResult(
            transcript=clean,
            summary=f"Ziel „{matched['title']}“ auf {target} {'h' if kind == 'hours' else '×'}/Woche anpassen.",
            actions=[
                GoalActionDraft(
                    action="update",
                    goal_id=matched["goal_id"],
                    title=matched["title"],
                    emoji=matched.get("emoji", "🎯"),
                    color=matched.get("color", "#38bdf8"),
                    category=matched.get("category", "Persönlich"),
                    kind=kind,
                    target_per_week=target,
                    aliases=matched.get("aliases", []),
                    deadline=matched.get("deadline"),
                    reason=f"Wochenziel auf {target} {'h' if kind == 'hours' else '×'} anpassen",
                )
            ],
        )

    # Default: create new goal
    cat, emoji, color, _ = _guess_category_and_style(lower)
    kind, target = _extract_target_and_kind(lower)
    # Clean boilerplate prefixes to form a crisp title
    title = re.sub(
        r"^(?:neues?\s+ziel\s*:?\s*|ich\s+(?:möchte|will)\s+(?:ab\s+(?:jetzt|sofort)\s+)?|ziel\s*:?\s*)",
        "",
        clean,
        flags=re.IGNORECASE,
    ).strip(" .!")
    if len(title) > 55:
        title = title[:55].rsplit(" ", 1)[0]
    title = title or "Neues Ziel"
    words = [w.lower() for w in re.findall(r"[A-Za-zÄÖÜäöüß]{4,}", title)]
    aliases = list(dict.fromkeys(words[:4]))

    return GoalCommandResult(
        transcript=clean,
        summary=f"Neues Ziel „{title}“ ({target:g} {'h' if kind == 'hours' else '×'}/Woche) erkannt.",
        actions=[
            GoalActionDraft(
                action="create",
                title=title,
                emoji=emoji,
                color=color,
                category=cat,
                kind=kind,
                target_per_week=target,
                aliases=aliases,
                reason=f"Neues Ziel ({target:g} {'h' if kind == 'hours' else '×'}/Woche)",
            )
        ],
    )


def parse_goal_command(
    goals: list[dict],
    session: Any,
    text: Optional[str] = None,
    audio_bytes: Optional[bytes] = None,
    audio_mime: str = "audio/webm",
    audio_seconds: float = 0.0,
) -> tuple[GoalCommandResult, Optional[str]]:
    if not is_gemini_available():
        if audio_bytes and not text:
            raise RuntimeError("Audio-Verarbeitung benötigt einen konfigurierten GEMINI_API_KEY.")
        return _fallback_goal_command(text or "", goals), "Offline-Modus (kein Gemini API-Key)"

    ctx = (
        f"Heutiges Datum: {date.today().isoformat()}\n"
        f"Bestehende Ziele (aktiv & archiviert):\n{json.dumps(goals, ensure_ascii=False)}\n"
    )
    try:
        if audio_bytes:
            prompt: Any = [
                f"{ctx}\nAnalysiere diese Sprachnotiz und leite alle gewünschten Ziel-Aktionen (create, update, archive, unarchive, delete) ab.",
                make_audio_part(audio_bytes, audio_mime),
            ]
        else:
            prompt = f"{ctx}\nNutzereingabe:\n\"\"\"\n{text or ''}\n\"\"\""

        res = generate_structured(
            prompt=prompt,
            schema_cls=GoalCommandResult,
            system_instruction=GOAL_ASSISTANT_PROMPT,
            temperature=0.2,
            model=settings.GEMINI_MODEL,
            session=session,
            purpose="goal_manage",
            audio_seconds=audio_seconds,
        )
        return res, None
    except BudgetExceededError as be:
        if audio_bytes and not text:
            raise
        return _fallback_goal_command(text or "", goals), str(be)
    except Exception as e:
        logger.warning("Gemini goal assistant failed: %s", e)
        if audio_bytes and not text:
            raise RuntimeError(f"Audio-Analyse fehlgeschlagen: {e}")
        return _fallback_goal_command(text or "", goals), f"Fallback aktiv: {e}"


def _find_matching_win(lower: str, wins: list[dict]) -> Optional[dict]:
    best: Optional[dict] = None
    best_score = 0
    for w in wins:
        t = (w.get("title") or "").lower()
        if t and t in lower and len(t) > best_score:
            best = w
            best_score = len(t)
            continue
        # Token overlap for partial references
        tokens = [tok for tok in re.findall(r"[a-zäöüß0-9]{4,}", t)]
        hits = sum(1 for tok in tokens if tok in lower)
        if hits >= 2 or (len(tokens) == 1 and hits == 1):
            score = hits * 5
            if score > best_score:
                best = w
                best_score = score
    if not best and wins and any(k in lower for k in ("letzten win", "letzte win", "neuesten win")):
        return wins[0]
    return best


def _fallback_win_command(text: str, wins: list[dict], goals: list[dict], people: list[dict]) -> WinCommandResult:
    clean = (text or "").strip()
    lower = clean.lower()
    today_str = date.today().isoformat()
    matched_win = _find_matching_win(lower, wins)

    if matched_win and any(k in lower for k in ("lösch", "entfern", "runternehm", "wegnehm")):
        return WinCommandResult(
            transcript=clean,
            summary=f"Win „{matched_win['title']}“ wird gelöscht.",
            actions=[
                WinActionDraft(
                    action="delete",
                    win_id=matched_win["id"],
                    win_date=matched_win.get("win_date"),
                    title=matched_win["title"],
                    emoji=matched_win.get("emoji", "🏆"),
                    category=matched_win.get("category", "Persönlich"),
                    reason="Win von der Pinnwand löschen",
                )
            ],
        )

    if matched_win and any(k in lower for k in ("favorit", "hall of fame", "stern", "highlight")):
        is_fav = not any(k in lower for k in ("nicht mehr", "entfern", "raus", "kein favorit"))
        return WinCommandResult(
            transcript=clean,
            summary=f"Win „{matched_win['title']}“ {'als Favorit markieren' if is_fav else 'aus Favoriten entfernen'}.",
            actions=[
                WinActionDraft(
                    action="update",
                    win_id=matched_win["id"],
                    win_date=matched_win.get("win_date"),
                    title=matched_win["title"],
                    description=matched_win.get("description", ""),
                    category=matched_win.get("category", "Persönlich"),
                    size=matched_win.get("size", "medium"),
                    emoji=matched_win.get("emoji", "🏆"),
                    color=matched_win.get("color", "amber"),
                    quote=matched_win.get("quote", ""),
                    goal_id=matched_win.get("goal_id"),
                    is_favorite=is_fav,
                    reason="In die Hall of Fame aufnehmen" if is_fav else "Aus Hall of Fame entfernen",
                )
            ],
        )

    # Default: create new Win
    cat, emoji, _, win_color = _guess_category_and_style(lower)
    if emoji == "🎯":
        emoji = "🏆"
    matched_goal = _find_matching_goal(lower, goals)
    matched_people = [
        p["id"]
        for p in people
        if p.get("id") is not None
        and any(n and re.search(rf"\b{re.escape(n)}\b", lower) for n in ([p["name"].lower()] + [a.lower() for a in p.get("aliases", [])]))
    ]
    cleaned_title = re.sub(
        r"^(?:neuer?\s+win\s*:?\s*|win\s*:?\s*|pinne?\s+(?:an\s*:?\s*)?)",
        "",
        clean,
        flags=re.IGNORECASE,
    ).strip()
    first_sentence = re.split(r"[.!?]\s+", cleaned_title)[0].strip() if cleaned_title else "Neuer Win"
    title = first_sentence[:60].strip() or "Neuer Win"
    is_fav = any(k in lower for k in ("favorit", "hall of fame", "mega", "riesig", "bestleistung", "rekord"))
    size: Literal["small", "medium", "big"] = "big" if is_fav else "medium"

    return WinCommandResult(
        transcript=clean,
        summary=f"Neuer Win „{title}“ zum Anpinnen vorbereitet.",
        actions=[
            WinActionDraft(
                action="create",
                win_date=today_str,
                title=title,
                description=cleaned_title if cleaned_title != title else "",
                category=cat,
                size=size,
                emoji=emoji,
                color=win_color,
                quote=f"„{first_sentence}“" if len(first_sentence) <= 90 else "",
                goal_id=matched_goal["goal_id"] if matched_goal else None,
                person_ids=matched_people,
                is_favorite=is_fav,
                reason=f"Neuer Win ({cat})",
            )
        ],
    )


def parse_win_command(
    wins: list[dict],
    goals: list[dict],
    people: list[dict],
    session: Any,
    text: Optional[str] = None,
    audio_bytes: Optional[bytes] = None,
    audio_mime: str = "audio/webm",
    audio_seconds: float = 0.0,
) -> tuple[WinCommandResult, Optional[str]]:
    if not is_gemini_available():
        if audio_bytes and not text:
            raise RuntimeError("Audio-Verarbeitung benötigt einen konfigurierten GEMINI_API_KEY.")
        return _fallback_win_command(text or "", wins, goals, people), "Offline-Modus (kein Gemini API-Key)"

    compact_wins = [
        {
            "id": w["id"],
            "win_date": w["win_date"],
            "title": w["title"],
            "description": w.get("description", ""),
            "quote": w.get("quote", ""),
            "category": w["category"],
            "is_favorite": w["is_favorite"],
            "color": w["color"],
            "size": w["size"],
            "emoji": w["emoji"],
            "goal_id": w.get("goal_id"),
        }
        for w in wins[:40]
    ]
    compact_goals = [
        {"goal_id": g["goal_id"], "title": g["title"], "aliases": g.get("aliases", [])}
        for g in goals
    ]
    compact_people = [
        {"id": p["id"], "name": p["name"], "aliases": p.get("aliases", [])}
        for p in people
    ]
    ctx = (
        f"Heutiges Datum: {date.today().isoformat()}\n"
        f"Bestehende Wins (neueste zuerst):\n{json.dumps(compact_wins, ensure_ascii=False)}\n\n"
        f"Aktive Ziele:\n{json.dumps(compact_goals, ensure_ascii=False)}\n\n"
        f"Bekannte Personen:\n{json.dumps(compact_people, ensure_ascii=False)}\n"
    )

    try:
        if audio_bytes:
            prompt: Any = [
                f"{ctx}\nAnalysiere diese Sprachnotiz und leite alle gewünschten Pinnwand/Win-Aktionen (create, update, delete) ab.",
                make_audio_part(audio_bytes, audio_mime),
            ]
        else:
            prompt = f"{ctx}\nNutzereingabe:\n\"\"\"\n{text or ''}\n\"\"\""

        res = generate_structured(
            prompt=prompt,
            schema_cls=WinCommandResult,
            system_instruction=WIN_ASSISTANT_PROMPT,
            temperature=0.2,
            model=settings.GEMINI_MODEL,
            session=session,
            purpose="win_manage",
            audio_seconds=audio_seconds,
        )
        return res, None
    except BudgetExceededError as be:
        if audio_bytes and not text:
            raise
        return _fallback_win_command(text or "", wins, goals, people), str(be)
    except Exception as e:
        logger.warning("Gemini win assistant failed: %s", e)
        if audio_bytes and not text:
            raise RuntimeError(f"Audio-Analyse fehlgeschlagen: {e}")
        return _fallback_win_command(text or "", wins, goals, people), f"Fallback aktiv: {e}"


def _find_matching_card(lower: str, cards: list[dict]) -> Optional[dict]:
    best: Optional[dict] = None
    best_score = 0
    for c in cards:
        title = (c.get("title") or "").strip().lower()
        if not title:
            continue
        if title in lower and len(title) > best_score:
            best = c
            best_score = len(title)
            continue
        words = [w for w in re.findall(r"[A-Za-zÄÖÜäöüß0-9]{4,}", title)]
        hits = sum(1 for w in words if w in lower)
        if words and hits >= max(1, (len(words) + 1) // 2) and hits * 10 > best_score:
            best = c
            best_score = hits * 10
    return best


def _extract_kanban_duration_hours(lower: str) -> Optional[float]:
    if any(k in lower for k in ("halbe stunde", "halben stunde", "30 min", "30min")):
        return 0.5
    if any(k in lower for k in ("zweieinhalb", "zwei einhalb", "2,5 stund", "2.5 stund", "2,5h", "2.5h")):
        return 2.5
    if any(k in lower for k in ("anderthalb", "eineinhalb", "1,5 stund", "1.5 stund", "1,5h", "1.5h")):
        return 1.5
    m_hrs = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:h|std|stunde|stunden)\b", lower)
    if m_hrs:
        val = float(m_hrs.group(1).replace(",", "."))
        return max(0.25, min(24.0, round(val, 2)))
    m_min = re.search(r"(\d+)\s*(?:min|minute|minuten)\b", lower)
    if m_min:
        val = float(m_min.group(1)) / 60.0
        return max(0.25, min(24.0, round(val, 2)))
    return None


def _fallback_kanban_command(text: str, cards: list[dict], labels: list[dict]) -> KanbanCommandResult:
    clean = (text or "").strip()
    lower = clean.lower()
    matched = _find_matching_card(lower, cards)
    default_label_id = labels[0]["id"] if labels else None
    parsed_duration = _extract_kanban_duration_hours(lower)

    if matched and any(k in lower for k in ("lösch", "entfern")):
        return KanbanCommandResult(
            transcript=clean,
            summary=f"Todo „{matched['title']}“ zum Löschen vorgemerkt.",
            actions=[
                KanbanActionDraft(
                    action="delete",
                    card_id=matched["id"],
                    title=matched["title"],
                    status=matched.get("status", "todo"),
                    label_id=matched.get("label_id"),
                    reason="Todo löschen",
                )
            ],
        )

    if matched and any(k in lower for k in ("erledig", "fertig", "abgehak", "geschafft", "done")):
        return KanbanCommandResult(
            transcript=clean,
            summary=f"Todo „{matched['title']}“ wird auf Done verschoben.",
            actions=[
                KanbanActionDraft(
                    action="move",
                    card_id=matched["id"],
                    title=matched["title"],
                    status="done",
                    label_id=matched.get("label_id"),
                    reason="Als erledigt markieren (Done)",
                )
            ],
        )

    if matched and any(k in lower for k in ("arbeit", "dran", "angefang", "progress", "begonnen")):
        return KanbanCommandResult(
            transcript=clean,
            summary=f"Todo „{matched['title']}“ wird auf In Progress verschoben.",
            actions=[
                KanbanActionDraft(
                    action="move",
                    card_id=matched["id"],
                    title=matched["title"],
                    status="in_progress",
                    label_id=matched.get("label_id"),
                    reason="Auf In Progress setzen",
                )
            ],
        )

    title = re.sub(
        r"^(?:neues?\s+todo\s*:?\s*|todo\s*:?\s*|aufgabe\s*:?\s*|ich\s+muss\s+(?:noch\s+)?)",
        "",
        clean,
        flags=re.IGNORECASE,
    ).strip(" .!")
    if len(title) > 70:
        title = title[:70].rsplit(" ", 1)[0]
    title = title or "Neues Todo"
    return KanbanCommandResult(
        transcript=clean,
        summary=f"Neues Todo „{title}“ erkannt.",
        actions=[
            KanbanActionDraft(
                action="create",
                title=title,
                status="todo",
                label_id=default_label_id,
                duration_hours=parsed_duration,
                reason="Neues Todo anlegen",
            )
        ],
    )


def parse_kanban_command(
    cards: list[dict],
    labels: list[dict],
    session: Any,
    text: Optional[str] = None,
    audio_bytes: Optional[bytes] = None,
    audio_mime: str = "audio/webm",
    audio_seconds: float = 0.0,
) -> tuple[KanbanCommandResult, Optional[str]]:
    if not is_gemini_available():
        if audio_bytes and not text:
            raise RuntimeError("Audio-Verarbeitung benötigt einen konfigurierten GEMINI_API_KEY.")
        return _fallback_kanban_command(text or "", cards, labels), "Offline-Modus (kein Gemini API-Key)"

    compact_cards = [
        {
            "id": c["id"],
            "title": c["title"],
            "status": c["status"],
            "label_id": c.get("label_id"),
            "label_name": c.get("label_name"),
            "duration_hours": c.get("duration_hours", 1.0),
        }
        for c in cards[:60]
    ]
    compact_labels = [{"id": l["id"], "name": l["name"]} for l in labels]
    ctx = (
        f"Heutiges Datum: {date.today().isoformat()}\n"
        f"Verfügbare Labels:\n{json.dumps(compact_labels, ensure_ascii=False)}\n\n"
        f"Bestehende Kanban-Karten:\n{json.dumps(compact_cards, ensure_ascii=False)}\n"
    )
    try:
        if audio_bytes:
            prompt: Any = [
                f"{ctx}\nAnalysiere diese Sprachnotiz und leite alle gewünschten Todo-/Kanban-Aktionen (create, move, update, delete) ab.",
                make_audio_part(audio_bytes, audio_mime),
            ]
        else:
            prompt = f"{ctx}\nNutzereingabe:\n\"\"\"\n{text or ''}\n\"\"\""

        res = generate_structured(
            prompt=prompt,
            schema_cls=KanbanCommandResult,
            system_instruction=KANBAN_ASSISTANT_PROMPT,
            temperature=0.2,
            model=settings.GEMINI_MODEL,
            session=session,
            purpose="kanban_manage",
            audio_seconds=audio_seconds,
        )
        return res, None
    except BudgetExceededError as be:
        if audio_bytes and not text:
            raise
        return _fallback_kanban_command(text or "", cards, labels), str(be)
    except Exception as e:
        logger.warning("Gemini kanban assistant failed: %s", e)
        if audio_bytes and not text:
            raise RuntimeError(f"Audio-Analyse fehlgeschlagen: {e}")
        return _fallback_kanban_command(text or "", cards, labels), f"Fallback aktiv: {e}"
