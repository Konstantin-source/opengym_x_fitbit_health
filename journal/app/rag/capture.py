import json
import logging
import re
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field

from app.config import settings
from app.llm import BudgetExceededError, generate_structured, is_gemini_available, make_audio_part

logger = logging.getLogger(__name__)


# --- Strict Structured Output Schemas ---

class GoalLogDraft(BaseModel):
    goal_id: str
    hours: Optional[float] = Field(default=None, ge=0.0, le=24.0)
    count: Optional[int] = Field(default=None, ge=0, le=20)
    note: str = ""


class PersonMentionDraft(BaseModel):
    name: str
    matched_person_id: Optional[int] = None
    suggested_circle: Literal["Partner·in", "Familie", "Enge Freunde", "Freunde", "Kolleg·innen"] = "Freunde"
    kind: Literal["persönlich", "Call", "Nachricht", "Gruppe"] = "persönlich"
    summary: str = ""
    vibe: int = Field(default=1, ge=-1, le=1)


class PersonConnectionDraft(BaseModel):
    person_a: str
    person_b: str
    context: str = ""


class WinCandidateDraft(BaseModel):
    title: str = Field(..., description="Kurzer, stolzer Titel für die Pinnwand (max. 7 Wörter)")
    description: str = Field(default="", description="1-2 Sätze Kontext")
    category: Literal["Sport", "Karriere", "Uni", "Sozial", "Persönlich", "Projekt", "Gesundheit"] = "Persönlich"
    size: Literal["small", "medium", "big"] = "medium"
    emoji: str = "🏆"
    quote: str = Field(default="", description="Prägnanter Originalsatz aus dem Eintrag")
    goal_id: Optional[str] = None
    person_names: list[str] = Field(default_factory=list)


class NewGoalSuggestionDraft(BaseModel):
    title: str
    emoji: str = "🎯"
    color: str = "#38bdf8"
    kind: Literal["hours", "count"] = "count"
    target_per_week: float = 2.0
    category: str = "Persönlich"
    aliases: list[str] = Field(default_factory=list)


class KanbanActionSuggestion(BaseModel):
    action: Literal["create", "move"] = "create"
    card_id: Optional[int] = None
    title: str = ""
    description: str = ""
    status: Literal["todo", "in_progress", "done"] = "todo"
    label_id: Optional[int] = None
    duration_hours: Optional[float] = Field(default=None, ge=0.25, le=24.0)
    reason: str = ""


class CaptureResult(BaseModel):
    transcript: str = Field(..., description="Wörtliches Transkript der Eingabe auf Deutsch")
    prose: str = Field(..., description="Saubere Tagebuch-Prosa in Ich-Form (Stufe mittel: gut lesbar, Originalton, keine neuen Fakten)")
    title: str = Field(..., description="Prägnanter Tagestitel für den Kalender (max. 8 Wörter)")
    mood: int = Field(default=7, ge=1, le=10)
    energy: int = Field(default=7, ge=1, le=10)
    sleep_hours: Optional[float] = Field(default=None, ge=0.0, le=24.0)
    emotions: list[str] = Field(default_factory=list, max_length=6)
    highlights: list[str] = Field(default_factory=list, max_length=5)
    lowlights: list[str] = Field(default_factory=list, max_length=5)
    goal_logs: list[GoalLogDraft] = Field(default_factory=list)
    people: list[PersonMentionDraft] = Field(default_factory=list)
    person_connections: list[PersonConnectionDraft] = Field(default_factory=list)
    win_candidates: list[WinCandidateDraft] = Field(default_factory=list, max_length=3)
    new_goal_suggestions: list[NewGoalSuggestionDraft] = Field(default_factory=list, max_length=2)
    kanban_actions: list[KanbanActionSuggestion] = Field(default_factory=list, max_length=6)
    followup_questions: list[str] = Field(default_factory=list, max_length=2)


SYSTEM_PROMPT = """
Du bist das Herzstück von 'Journal', einem persönlichen, einfühlsamen und klaren Lebens-Tagebuch auf Deutsch.
Deine Aufgabe: Aus einer Sprachnotiz oder einem Text-Eintrag einen strukturierten Tagebucheintrag machen.

REGELN FÜR PROSA (Stufe 'mittel'):
- Schreibe in der Ich-Form, Vergangenheit, natürliches Deutsch.
- Glätte Füllwörter ('ähm', 'halt', 'irgendwie'), Wiederholungen und Satzabbrüche.
- Gliedere in 1–3 gut lesbare Absätze.
- WICHTIG: Behalte den Tonfall, Wortschatz und Humor der Person zu 100 % bei. Erfinde KEINE Fakten, keine Gefühle und keine Details, die nicht gesagt wurden. Kein Coaching-Sprech!

REGELN FÜR ZIELE:
- Ordne Aktivitäten den passenden `goal_id` aus der Liste der aktiven Ziele zu. Ziele sind Einzahlungskonten (keine starren Wochenquoten).
- Schätze für `hours` immer grob passend zum Aufwand (S ≈ 0.4 für kurzen Impuls/kleine Erledigung, M ≈ 1.25 für einen soliden 1–2h Block wie Gym/Treffen, L ≈ 3.5 für einen großen Block wie Arbeitstag/längeres Projekt), wenn keine genaue Dauer genannt wurde.
- Setze `count` auf 1 (pro Einzahlung) und schreibe eine kurze, prägnante `note` (was genau dafür gemacht wurde).
- Schlage in `new_goal_suggestions` ein neues Ziel vor, wenn der Nutzer ausdrücklich ein neues Ziel / einen neuen Vorsatz erwähnt (z. B. „Ich will ab jetzt 3x pro Woche joggen“, „Neues Ziel: ...“) oder etwas klar Wichtiges noch gar nicht durch aktive Ziele abgedeckt ist. Gib passende `aliases` (Kleinbuchstaben) mit an.

REGELN FÜR MENSCHEN:
- Erkenne alle erwähnten Personen (auch Vornamen, Spitznamen, 'Mama', 'Papa').
- Matche gegen die bekannte Personenliste über Name oder Aliase und setze `matched_person_id`. Ist die Person neu, setze `matched_person_id: null`.
- Schreibe `summary` immer in Ich-Form (z. B. „Kurz bei ihr vorbeigeschaut“ statt „Geht kurz zu ihr rüber“).
- Fülle `person_connections` DANN, wenn im Text/Audio ausdrücklich gesagt wird oder klar hervorgeht, dass zwei Personen miteinander zu tun haben (z. B. sich gemeinsam getroffen haben, zusammen bei derselben Aktivität/Gruppe waren, sich kennen oder eindeutig zur selben Familie gehören, wie Eltern/Mama/Papa und Geschwister/Schwestern/Brüder).
- WICHTIG: Verbinde NIEMALS zwei fremde/unabhängige Personen nur deshalb, weil beide am selben Tag getrennt erwähnt werden (z. B. „Morgens mit Mama telefoniert, abends mit Alex trainiert“ -> `person_connections: []`)!

REGELN FÜR WINS (Pinnwand-Vorschläge):
- Schlage NUR echte Erfolge, Meilensteine, persönliche Bestleistungen, überwundene Hürden oder besonders schöne soziale Momente vor (0 bis max. 3). Nicht jeder Alltagstag braucht einen Win.

REGELN FÜR ERLEDIGTE KANBAN-TICKETS:
- Wenn für das Datum erledigte Kanban-Tickets (`done_tasks`) vorliegen, sind sie ein wichtiger, faktischer Teil der Tagesleistung!
- Berücksichtige Titel, Beschreibung und Label beim Tagesrating (`mood`, `energy`), ordne sie bei passendem Fach/Label aktiven Zielen (`goal_logs`) zu, nenne die wichtigsten erledigten Punkte kurz in `highlights` und schlage bei größeren oder besonders wichtigen abgeschlossenen Tickets passende `win_candidates` vor.
- Falls im Audio auf diese Aufgaben Bezug genommen wird, verbinde den Ticket-Kontext nahtlos; erfinde in `prose` aber keine Gefühle oder Details, die der Nutzer nicht selbst gesagt hat.

REGELN FÜR TODOS / KANBAN-BOARD (`kanban_actions`):
- Prüfe die offenen Kanban-Karten (`open_tasks`):
  - Wenn der Nutzer sagt, dass er eine offene Aufgabe erledigt/abgehakt/fertiggestellt hat -> schlage `action: "move"`, `card_id: <id>`, `status: "done"`, `title: <titel>`, `label_id: <label_id>` vor.
  - Wenn der Nutzer sagt, dass er an einer offenen Aufgabe arbeitet / angefangen hat -> `action: "move"`, `card_id: <id>`, `status: "in_progress"`.
  - Wenn der Nutzer ausdrücklich eine neue Aufgabe / ein Todo nennt („ich muss noch…“, „Todo: …“, „auf meine Liste…“) -> schlage `action: "create"`, `status: "todo"` (oder `"in_progress"`/`"done"`, falls entsprechend gesagt), prägnanter `title` und optional passende `label_id` aus `kanban_labels` vor.
- Schlage nur echte Todos/Statusänderungen vor, keine bloßen Beiläufigkeiten.

REGELN FÜR OPENGYM-TRAININGS:
- Wenn für das Datum Trainingsdaten aus openGym (`workouts`) vorliegen, nutze sie als faktischen Kontext: ordne passende Sport-/Gym-Ziele in `goal_logs` zu (`1` bei `count`-Zielen, oder `round(duration_min / 60 * 2) / 2` Stunden bei `hours`-Zielen, falls vorhanden), erwähne bemerkenswerte Sessions/PRs bei Bedarf kurz in `highlights`, und schlage bei echten persönlichen Bestleistungen (`prs`) einen prägnanten Sport-Win in `win_candidates` vor (`category: "Sport"`, `emoji: "🏆"`).
- WICHTIG: Erfinde in `prose` KEINE Gefühle oder Details zum Training, die der Nutzer nicht selbst gesagt hat.

REGELN FÜR RÜCKFRAGEN:
- Stelle 0 bis maximal 2 kurze, persönliche und konkrete Rückfragen, wenn etwas Spannendes nur angerissen wurde oder die Stimmung/Begegnung noch Raum für eine schöne Erinnerung bietet. Wenn der Eintrag schon rund ist, stelle 0 Fragen.
"""


def _fmt_vol(val: float) -> str:
    return f"{int(round(val)):,}".replace(",", ".")


def _fallback_capture(
    text: str,
    goals: list[dict],
    people: list[dict],
    mood_override: Optional[int] = None,
    sleep_override: Optional[float] = None,
    done_tasks: Optional[list[dict]] = None,
    workouts: Optional[list[dict]] = None,
    bodyweight: Optional[dict] = None,
) -> CaptureResult:
    clean_text = (text or "").strip()
    lower = clean_text.lower()

    goal_logs = []
    matched_goal_ids: set[str] = set()
    for g in goals:
        kws = [g["title"].lower()] + [a.lower() for a in g.get("aliases", [])]
        if any(kw and kw in lower for kw in kws):
            matched_goal_ids.add(g["goal_id"])
            if g["kind"] == "count":
                goal_logs.append(GoalLogDraft(goal_id=g["goal_id"], count=1))
            else:
                # Look for explicit hours like "2h" or "3 Stunden"
                m = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:h|std|stunde|stunden)\b", lower)
                hrs = float(m.group(1).replace(",", ".")) if m else 2.0
                goal_logs.append(GoalLogDraft(goal_id=g["goal_id"], hours=min(12.0, hrs)))

    sport_kw_re = re.compile(r"\b(gym|training|kraftsport|sport|workout|fitness|opengym|pumpen|krafttraining)\b", re.I)
    if workouts:
        total_min = sum((w.get("duration_min") or 60) for w in workouts)
        for g in goals:
            if g["goal_id"] in matched_goal_ids:
                continue
            g_text = " ".join([g.get("title", ""), g.get("category", "")] + list(g.get("aliases", []))).lower()
            if g.get("category") == "Sport" or sport_kw_re.search(g_text):
                matched_goal_ids.add(g["goal_id"])
                if g["kind"] == "count":
                    goal_logs.append(GoalLogDraft(goal_id=g["goal_id"], count=len(workouts), note=workouts[0].get("name", "")))
                else:
                    hrs = max(0.5, min(12.0, round((total_min / 60.0) * 2.0) / 2.0))
                    goal_logs.append(GoalLogDraft(goal_id=g["goal_id"], hours=hrs, note=workouts[0].get("name", "")))
                break

    matched_people = []
    matched_name_variants: list[tuple[str, list[str]]] = []
    for p in people:
        names = [p["name"].lower()] + [a.lower() for a in p.get("aliases", [])]
        if any(n and re.search(rf"\b{re.escape(n)}\b", lower) for n in names):
            matched_people.append(
                PersonMentionDraft(
                    name=p["name"],
                    matched_person_id=p["id"],
                    suggested_circle=p.get("circle", "Freunde"),
                    kind="persönlich",
                    summary="Im Eintrag erwähnt",
                    vibe=1,
                )
            )
            matched_name_variants.append((p["name"], [n for n in names if n]))

    person_connections: list[PersonConnectionDraft] = []
    for i in range(len(matched_name_variants)):
        name_a, vars_a = matched_name_variants[i]
        for j in range(i + 1, len(matched_name_variants)):
            name_b, vars_b = matched_name_variants[j]
            connected = False
            for na in vars_a:
                for nb in vars_b:
                    for first, second in ((na, nb), (nb, na)):
                        f_esc, s_esc = re.escape(first), re.escape(second)
                        patterns = [
                            rf"\b(?:mit|zusammen\s+mit|gemeinsam\s+mit|bei)\s+{f_esc}\s+(?:und|&)\s+{s_esc}\b",
                            rf"\b{f_esc}\s+(?:und|&)\s+{s_esc}\s+(?:zusammen|gemeinsam|kennen|waren|sind|haben)\b",
                            rf"\b{f_esc}\s+(?:und|&)\s+{s_esc}\b[^.!?\n]{{0,35}}\b(?:zusammen|gemeinsam|treffen|getroffen|gegessen|gelernt|unterwegs)\b",
                            rf"\b(?:zusammen|gemeinsam)\b[^.!?\n]{{0,35}}\b{f_esc}\s+(?:und|&)\s+{s_esc}\b",
                        ]
                        if any(re.search(pat, lower) for pat in patterns):
                            connected = True
                            break
                    if connected:
                        break
                if connected:
                    break
            if connected:
                person_connections.append(
                    PersonConnectionDraft(person_a=name_a, person_b=name_b, context="Gemeinsam erwähnt")
                )

    first_sentence = re.split(r"[.!?]\s+", clean_text)[0][:60] if clean_text else "Tageseintrag"
    has_prs = any(w.get("prs") for w in (workouts or []))
    mood_val = mood_override if mood_override is not None else (8 if any(w in lower for w in ["super", "geil", "stolz", "gut", "spaß"]) else 6)
    if mood_override is None and (done_tasks or has_prs):
        mood_val = max(mood_val, 7)

    highlights = [first_sentence] if clean_text else []
    for w in (workouts or [])[:2]:
        parts = []
        if w.get("duration_min"):
            parts.append(f"{w['duration_min']} min")
        if w.get("total_volume"):
            parts.append(f"{_fmt_vol(w['total_volume'])} {w.get('unit', 'kg')}")
        meta = f" ({', '.join(parts)})" if parts else ""
        highlights.append(f"🏋️ {w.get('name', 'Training')}{meta}")
    for dt in (done_tasks or [])[:3]:
        lbl = f"[{dt['label_name']}] " if dt.get("label_name") else ""
        highlights.append(f"✓ {lbl}{dt.get('title', '')}".strip())

    win_candidates: list[WinCandidateDraft] = []
    sport_goal_id = next(
        (
            gl.goal_id for gl in goal_logs
            if any(g["goal_id"] == gl.goal_id and (g.get("category") == "Sport" or sport_kw_re.search(g.get("title", ""))) for g in goals)
        ),
        None,
    )
    for w in (workouts or []):
        for pr in (w.get("prs") or []):
            if len(win_candidates) >= 2:
                break
            best_part = ""
            if pr.get("weight") and pr.get("reps"):
                best_part = f"{_fmt_vol(pr['weight']) if float(pr['weight']).is_integer() else pr['weight']}{w.get('unit', 'kg')} × {pr['reps']}"
            elif pr.get("weight"):
                best_part = f"{pr['weight']}{w.get('unit', 'kg')}"
            win_title = f"PR: {pr.get('exercise_name', 'Übung')} {best_part}".strip()
            win_candidates.append(
                WinCandidateDraft(
                    title=win_title[:70],
                    description=f"Neue Bestleistung im Training '{w.get('name', 'Training')}' (openGym).",
                    category="Sport",
                    size="medium",
                    emoji="🏆",
                    quote=pr.get("summary", ""),
                    goal_id=sport_goal_id,
                    person_names=[],
                )
            )

    new_goal_suggestions = []
    m_new_goal = re.search(r"neues\s+ziel\s*:?\s*([^.!?\n]+)", clean_text, flags=re.IGNORECASE)
    if m_new_goal:
        g_raw = m_new_goal.group(1).strip()
        if g_raw:
            m_cnt = re.search(r"(\d+)\s*(?:x|×|mal)\b", g_raw.lower())
            m_hrs = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:h|std|stunde|stunden)\b", g_raw.lower())
            if m_hrs:
                g_kind, g_target = "hours", max(0.5, float(m_hrs.group(1).replace(",", ".")))
            elif m_cnt:
                g_kind, g_target = "count", max(1.0, float(m_cnt.group(1)))
            else:
                g_kind, g_target = "count", 3.0
            new_goal_suggestions.append(
                NewGoalSuggestionDraft(
                    title=g_raw[:50],
                    emoji="🎯",
                    color="#38bdf8",
                    kind=g_kind,
                    target_per_week=g_target,
                    category="Persönlich",
                    aliases=[w.lower() for w in re.findall(r"[A-Za-zÄÖÜäöüß]{4,}", g_raw)[:3]],
                )
            )

    return CaptureResult(
        transcript=clean_text,
        prose=clean_text,
        title=first_sentence,
        mood=mood_val,
        energy=mood_val,
        sleep_hours=sleep_override,
        emotions=["fokussiert"] if goal_logs else [],
        highlights=highlights[:5],
        lowlights=[],
        goal_logs=goal_logs,
        people=matched_people,
        person_connections=person_connections,
        win_candidates=win_candidates,
        new_goal_suggestions=new_goal_suggestions,
        followup_questions=[],
    )


def _build_context_block(
    entry_date: str,
    goals: list[dict],
    people: list[dict],
    recent_titles: list[dict],
    done_tasks: Optional[list[dict]] = None,
    workouts: Optional[list[dict]] = None,
    bodyweight: Optional[dict] = None,
    open_tasks: Optional[list[dict]] = None,
    kanban_labels: Optional[list[dict]] = None,
) -> str:
    goals_ctx = [
        {
            "goal_id": g["goal_id"],
            "title": g["title"],
            "kind": g["kind"],
            "target_per_week": g["target_per_week"],
            "aliases": g.get("aliases", []),
        }
        for g in goals
    ]
    people_ctx = [
        {"id": p["id"], "name": p["name"], "aliases": p.get("aliases", []), "circle": p.get("circle", "Freunde")}
        for p in people
    ]
    done_ctx = [
        {
            "title": t.get("title", ""),
            **({"description": (t.get("description") or "").strip()} if (t.get("description") or "").strip() else {}),
            "label": t.get("label_name") or "Ohne Label",
        }
        for t in (done_tasks or [])
    ]
    done_block = (
        f"Heute erledigte Kanban-Tickets (auf 'Done' gestellt):\n{json.dumps(done_ctx, ensure_ascii=False)}\n\n"
        if done_ctx
        else ""
    )
    workouts_ctx = [
        {
            "name": w.get("name"),
            "duration_min": w.get("duration_min"),
            "total_sets": w.get("total_sets"),
            "total_volume": w.get("total_volume"),
            "unit": w.get("unit", "kg"),
            "muscles": w.get("muscles", {}),
            "prs": [{"exercise": pr.get("exercise_name"), "summary": pr.get("summary")} for pr in (w.get("prs") or [])],
            "note": w.get("note") or None,
        }
        for w in (workouts or [])
    ]
    workout_block = (
        f"Heute geloggte openGym-Trainings:\n{json.dumps(workouts_ctx, ensure_ascii=False)}\n\n"
        if workouts_ctx
        else ""
    )
    bw_block = (
        f"Heute geloggtes Körpergewicht: {bodyweight['weight']} {bodyweight.get('unit', 'kg')}\n\n"
        if bodyweight
        else ""
    )
    open_tasks_block = (
        f"Aktuell offene Kanban-Todos (todo / in_progress):\n{json.dumps(open_tasks, ensure_ascii=False)}\n\n"
        if open_tasks
        else ""
    )
    labels_block = (
        f"Kanban-Labels:\n{json.dumps(kanban_labels, ensure_ascii=False)}\n\n"
        if kanban_labels
        else ""
    )
    return (
        f"Datum: {entry_date}\n"
        f"Aktive Ziele:\n{json.dumps(goals_ctx, ensure_ascii=False)}\n\n"
        f"Bekannte Personen:\n{json.dumps(people_ctx, ensure_ascii=False)}\n\n"
        f"{done_block}"
        f"{open_tasks_block}"
        f"{labels_block}"
        f"{workout_block}"
        f"{bw_block}"
        f"Letzte Tage (nur als Kontext für Anschlussfragen):\n{json.dumps(recent_titles, ensure_ascii=False)}\n"
    )


def capture_entry(
    entry_date: str,
    goals: list[dict],
    people: list[dict],
    recent_titles: list[dict],
    session: Any,
    text: Optional[str] = None,
    audio_bytes: Optional[bytes] = None,
    audio_mime: str = "audio/webm",
    audio_seconds: float = 0.0,
    mood_hint: Optional[int] = None,
    sleep_hint: Optional[float] = None,
    done_tasks: Optional[list[dict]] = None,
    workouts: Optional[list[dict]] = None,
    bodyweight: Optional[dict] = None,
    open_tasks: Optional[list[dict]] = None,
    kanban_labels: Optional[list[dict]] = None,
) -> tuple[CaptureResult, Optional[str]]:
    """
    Runs a single multimodal (or text) Gemini call to transcribe, polish prose,
    and extract goals, people, mood, wins, and follow-up questions.
    Returns (CaptureResult, warning_message).
    """
    ctx = _build_context_block(
        entry_date,
        goals,
        people,
        recent_titles,
        done_tasks=done_tasks,
        workouts=workouts,
        bodyweight=bodyweight,
        open_tasks=open_tasks,
        kanban_labels=kanban_labels,
    )
    hints = ""
    if mood_hint is not None:
        hints += f"\nVom Nutzer voreingestellte Stimmung: {mood_hint}/10"
    if sleep_hint is not None:
        hints += f"\nVom Nutzer voreingestellter Schlaf: {sleep_hint}h"

    if not is_gemini_available():
        if audio_bytes and not text:
            raise RuntimeError("Audio-Verarbeitung benötigt einen konfigurierten GEMINI_API_KEY.")
        return _fallback_capture(
            text or "", goals, people, mood_hint, sleep_hint, done_tasks=done_tasks, workouts=workouts, bodyweight=bodyweight
        ), "Offline-Modus (kein Gemini API-Key)"

    try:
        if audio_bytes:
            prompt_parts: Any = [
                f"{ctx}{hints}\n\nAufgabe: Transkribiere diese Sprachnotiz exakt als `transcript`, glätte sie als `prose` und fülle alle Felder im Schema aus.",
                make_audio_part(audio_bytes, audio_mime),
            ]
        else:
            prompt_parts = f"{ctx}{hints}\n\nTagebuch-Eingabe:\n\"\"\"\n{text or ''}\n\"\"\""

        result = generate_structured(
            prompt=prompt_parts,
            schema_cls=CaptureResult,
            system_instruction=SYSTEM_PROMPT,
            temperature=0.2,
            model=settings.GEMINI_MODEL,
            session=session,
            purpose="capture",
            audio_seconds=audio_seconds,
        )
        if sleep_hint is not None and result.sleep_hours is None:
            result.sleep_hours = sleep_hint
        return result, None
    except BudgetExceededError as be:
        if audio_bytes and not text:
            raise
        return _fallback_capture(
            text or "", goals, people, mood_hint, sleep_hint, done_tasks=done_tasks, workouts=workouts, bodyweight=bodyweight
        ), str(be)
    except Exception as e:
        logger.warning("Gemini capture failed: %s", e)
        if audio_bytes and not text:
            raise RuntimeError(f"Audio-Analyse fehlgeschlagen: {e}")
        return _fallback_capture(
            text or "", goals, people, mood_hint, sleep_hint, done_tasks=done_tasks, workouts=workouts, bodyweight=bodyweight
        ), f"Fallback aktiv: {e}"


def merge_followup(
    entry_date: str,
    existing_draft: CaptureResult,
    question: str,
    goals: list[dict],
    people: list[dict],
    session: Any,
    answer_text: Optional[str] = None,
    audio_bytes: Optional[bytes] = None,
    audio_mime: str = "audio/webm",
    audio_seconds: float = 0.0,
    done_tasks: Optional[list[dict]] = None,
    workouts: Optional[list[dict]] = None,
    bodyweight: Optional[dict] = None,
) -> tuple[CaptureResult, str]:
    """
    Merges a user's answer to a follow-up question into the existing CaptureResult draft.
    Returns (updated_CaptureResult, transcript_of_answer).
    """
    if not is_gemini_available():
        ans = (answer_text or "").strip()
        if not ans:
            raise RuntimeError("Audio-Antwort benötigt einen GEMINI_API_KEY.")
        updated = existing_draft.model_copy(deep=True)
        updated.transcript = f"{updated.transcript}\n\n[Rückfrage: {question}]\n{ans}".strip()
        updated.prose = f"{updated.prose}\n\n{ans}".strip()
        updated.followup_questions = []
        return updated, ans

    ctx = _build_context_block(
        entry_date, goals, people, [], done_tasks=done_tasks, workouts=workouts, bodyweight=bodyweight
    )
    base_prompt = (
        f"{ctx}\n"
        f"Bisheriger Entwurf:\n{existing_draft.model_dump_json(indent=2)}\n\n"
        f"Gestellte Rückfrage an den Nutzer:\n\"{question}\"\n\n"
        "Arbeite die folgende Antwort harmonisch in `prose`, `transcript` (anhängen), `highlights`, `goal_logs`, `people`, `person_connections` (nur explizite Verbindungen!) und `win_candidates` ein. "
        "Setze `followup_questions` auf [] (es sei denn, es bleibt maximal 1 wirklich wichtige Frage offen)."
    )

    if audio_bytes:
        prompt: Any = [base_prompt + "\n\nDie Antwort liegt als Sprachnotiz bei:", make_audio_part(audio_bytes, audio_mime)]
    else:
        prompt = base_prompt + f"\n\nAntwort des Nutzers:\n\"\"\"\n{answer_text or ''}\n\"\"\""

    updated = generate_structured(
        prompt=prompt,
        schema_cls=CaptureResult,
        system_instruction=SYSTEM_PROMPT,
        temperature=0.2,
        model=settings.GEMINI_MODEL,
        session=session,
        purpose="followup",
        audio_seconds=audio_seconds,
    )
    ans_snippet = answer_text or "(Sprachantwort eingearbeitet)"
    return updated, ans_snippet


def merge_addendum(
    entry_date: str,
    existing_draft: CaptureResult,
    goals: list[dict],
    people: list[dict],
    session: Any,
    addendum_text: Optional[str] = None,
    audio_bytes: Optional[bytes] = None,
    audio_mime: str = "audio/webm",
    audio_seconds: float = 0.0,
    done_tasks: Optional[list[dict]] = None,
    workouts: Optional[list[dict]] = None,
    bodyweight: Optional[dict] = None,
    open_tasks: Optional[list[dict]] = None,
    kanban_labels: Optional[list[dict]] = None,
) -> CaptureResult:
    """
    Merges a later addendum on the same day into an existing entry without overwriting it.
    """
    if not is_gemini_available():
        add_txt = (addendum_text or "").strip()
        if not add_txt:
            raise RuntimeError("Audio-Nachtrag benötigt einen GEMINI_API_KEY.")
        updated = existing_draft.model_copy(deep=True)
        updated.transcript = f"{updated.transcript}\n\n[Nachtrag]\n{add_txt}".strip()
        updated.prose = f"{updated.prose}\n\n{add_txt}".strip()
        return updated

    ctx = _build_context_block(
        entry_date,
        goals,
        people,
        [],
        done_tasks=done_tasks,
        workouts=workouts,
        bodyweight=bodyweight,
        open_tasks=open_tasks,
        kanban_labels=kanban_labels,
    )
    base_prompt = (
        f"{ctx}\n"
        f"Bestehender Tageseintrag:\n{existing_draft.model_dump_json(indent=2)}\n\n"
        "Der Nutzer fügt am selben Tag einen NACHTRAG hinzu. "
        "Kombiniere den bestehenden Eintrag und den Nachtrag zu einer runden `prose`, hänge den Nachtrag an `transcript` an "
        "und aktualisiere `title`, `mood`, `energy`, `goal_logs`, `people`, `person_connections` (nur explizite Verbindungen zwischen Personen!), `win_candidates` und `kanban_actions` (neue Todos / Status-Updates), ohne Bisheriges zu verlieren."
    )

    if audio_bytes:
        prompt: Any = [base_prompt + "\n\nNachtrag als Sprachnotiz:", make_audio_part(audio_bytes, audio_mime)]
    else:
        prompt = base_prompt + f"\n\nNachtrag:\n\"\"\"\n{addendum_text or ''}\n\"\"\""

    return generate_structured(
        prompt=prompt,
        schema_cls=CaptureResult,
        system_instruction=SYSTEM_PROMPT,
        temperature=0.2,
        model=settings.GEMINI_MODEL,
        session=session,
        purpose="capture",
        audio_seconds=audio_seconds,
    )
