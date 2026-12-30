import asyncio
import base64
import calendar
from datetime import date, datetime, timezone
import json
import logging
import re
import threading
import time
from typing import Any, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from app import opengym, vision as vision_mod
from app.config import settings
from app.analytics.insights import (
    compute_diary_streak,
    compute_goal_progress,
    compute_milestone_candidates,
    compute_what_helps_me,
    get_iso_week_key,
)
from app.coaching.review import (
    get_on_this_day,
    get_or_generate_month_review,
    get_or_generate_week_review,
)
from app.db.database import engine, get_session
from app.llm import BudgetExceededError, check_budget, get_gemini_client, get_monthly_usage, types
from app.models.schemas import AiUsageEntity
from app.media import (
    compress_audio_clip,
    delete_media_file,
    resolve_media_path,
    save_audio_clip,
    save_win_photo,
)
from app.models.schemas import (
    AudioJobEntity,
    EntryEntity,
    GoalEntity,
    GoalLogEntity,
    InteractionEntity,
    KanbanCardEntity,
    KanbanLabelEntity,
    KanbanSettingsEntity,
    NoteEntity,
    PersonEntity,
    PersonRelationEntity,
    VisionBoardEntity,
    VisionBoardPageEntity,
    VisionItemEntity,
    WinEntity,
    WinPhotoEntity,
)
from app.rag.assistant import (
    GoalActionDraft,
    KanbanActionDraft,
    WinActionDraft,
    parse_goal_command,
    parse_kanban_command,
    parse_win_command,
)
from app.rag.chat import answer_chat_question, get_chat_status
from app.rag.capture import (
    CaptureResult,
    GoalLogDraft,
    KanbanActionSuggestion,
    PersonConnectionDraft,
    PersonMentionDraft,
    capture_entry,
    merge_addendum,
    merge_followup,
)

logger = logging.getLogger(__name__)
router = APIRouter()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _slugify(title: str, prefix: str = "g_") -> str:
    clean = (
        title.lower()
        .replace(" ", "_")
        .replace("ä", "ae")
        .replace("ö", "oe")
        .replace("ü", "ue")
        .replace("ß", "ss")
    )
    clean = re.sub(r"[^a-z0-9_]", "", clean)
    return f"{prefix}{clean[:24] or 'item'}"


def _serialize_goal(g: GoalEntity) -> dict:
    return {
        "goal_id": g.goal_id,
        "title": g.title,
        "emoji": g.emoji,
        "color": g.color,
        "category": g.category,
        "kind": g.kind,
        "target_per_week": g.target_per_week,
        "aliases": json.loads(g.aliases_json or "[]"),
        "deadline": g.deadline,
        "is_active": g.is_active,
    }


def _serialize_person(p: PersonEntity) -> dict:
    return {
        "id": p.id,
        "name": p.name,
        "aliases": json.loads(p.aliases_json or "[]"),
        "circle": p.circle,
        "color": p.color,
        "notes": p.notes,
        "reconnect_every_days": p.reconnect_every_days,
    }


def _get_recent_titles(session: Session, exclude_date: str, limit: int = 3) -> list[dict]:
    rows = list(
        session.exec(
            select(EntryEntity).where(
                EntryEntity.status == "confirmed",
                EntryEntity.entry_date != exclude_date,
            )
        ).all()
    )
    rows.sort(key=lambda x: x.entry_date, reverse=True)
    return [{"date": r.entry_date, "title": r.title, "mood": r.mood} for r in rows[:limit]]


def _get_done_tasks_for_date(session: Session, entry_date: str) -> list[dict]:
    labels_map = {lbl.id: lbl for lbl in session.exec(select(KanbanLabelEntity)).all()}
    cards = list(
        session.exec(
            select(KanbanCardEntity).where(
                KanbanCardEntity.status == "done",
                KanbanCardEntity.done_date == entry_date,
            )
        ).all()
    )
    cards.sort(key=lambda c: (c.position, c.id or 0))
    return [
        {
            "id": c.id,
            "title": c.title,
            "description": c.description,
            "label_id": c.label_id,
            "label_name": labels_map[c.label_id].name if c.label_id in labels_map else None,
            "label_color": labels_map[c.label_id].color if c.label_id in labels_map else "#64748b",
            "duration_hours": round(float(c.duration_hours or 1.0), 2),
            "done_date": c.done_date,
        }
        for c in cards
    ]


def _serialize_audio_job(job: AudioJobEntity) -> dict:
    return {
        "id": job.id,
        "entry_date": job.entry_date,
        "clip_id": job.clip_id,
        "audio_path": job.audio_path,
        "audio_mime": job.audio_mime,
        "audio_seconds": job.audio_seconds,
        "mode": job.mode,
        "status": job.status,
        "error_message": job.error_message,
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "updated_at": job.updated_at.isoformat() if job.updated_at else None,
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
    }


def _get_audio_jobs_for_date(session: Session, entry_date: str) -> list[dict]:
    jobs = list(
        session.exec(
            select(AudioJobEntity).where(AudioJobEntity.entry_date == entry_date)
        ).all()
    )
    jobs.sort(key=lambda j: (j.created_at or _utc_now(), j.id or 0))
    return [_serialize_audio_job(j) for j in jobs]


def _parse_pending_draft(e: EntryEntity) -> Optional[dict]:
    if not e.review_pending or not e.draft_payload_json or e.draft_payload_json == "{}":
        return None
    try:
        return CaptureResult.model_validate_json(e.draft_payload_json).model_dump()
    except Exception:
        return None


def _serialize_entry(e: EntryEntity, session: Session) -> dict:
    logs = list(session.exec(select(GoalLogEntity).where(GoalLogEntity.entry_date == e.entry_date)).all())
    interactions = list(session.exec(select(InteractionEntity).where(InteractionEntity.entry_date == e.entry_date)).all())
    relations = list(session.exec(select(PersonRelationEntity).where(PersonRelationEntity.entry_date == e.entry_date)).all())
    goals_map = {g.goal_id: g for g in session.exec(select(GoalEntity)).all()}
    people_map = {p.id: p for p in session.exec(select(PersonEntity)).all()}
    wins = list(session.exec(select(WinEntity).where(WinEntity.win_date == e.entry_date)).all())
    done_tasks = _get_done_tasks_for_date(session, e.entry_date)
    audio_jobs = _get_audio_jobs_for_date(session, e.entry_date)
    pending_draft = _parse_pending_draft(e)

    return {
        "entry_date": e.entry_date,
        "raw_transcript": e.raw_transcript,
        "prose": e.prose,
        "title": e.title,
        "mood": e.mood,
        "energy": e.energy,
        "sleep_hours": e.sleep_hours,
        "emotions": json.loads(e.emotions_json or "[]"),
        "highlights": json.loads(e.highlights_json or "[]"),
        "lowlights": json.loads(e.lowlights_json or "[]"),
        "followup_qas": json.loads(e.followup_qas_json or "[]"),
        "pending_questions": json.loads(e.pending_questions_json or "[]"),
        "audio_clips": json.loads(e.audio_clips_json or "[]"),
        "audio_jobs": audio_jobs,
        "status": e.status,
        "review_pending": bool(e.review_pending),
        "pending_draft": pending_draft,
        "goal_logs": [
            {
                "goal_id": l.goal_id,
                "title": goals_map[l.goal_id].title if l.goal_id in goals_map else l.goal_id,
                "emoji": goals_map[l.goal_id].emoji if l.goal_id in goals_map else "🎯",
                "color": goals_map[l.goal_id].color if l.goal_id in goals_map else "#38bdf8",
                "kind": goals_map[l.goal_id].kind if l.goal_id in goals_map else "hours",
                "hours": l.hours,
                "count": l.count,
                "note": l.note,
            }
            for l in logs
        ],
        "interactions": [
            {
                "id": i.id,
                "person_id": i.person_id,
                "name": people_map[i.person_id].name if i.person_id in people_map else "Unbekannt",
                "circle": people_map[i.person_id].circle if i.person_id in people_map else "Freunde",
                "color": people_map[i.person_id].color if i.person_id in people_map else "#10b981",
                "kind": i.kind,
                "summary": i.summary,
                "vibe": i.vibe,
            }
            for i in interactions
        ],
        "person_connections": [
            {
                "person_a": people_map[r.person_a_id].name if r.person_a_id in people_map else str(r.person_a_id),
                "person_b": people_map[r.person_b_id].name if r.person_b_id in people_map else str(r.person_b_id),
                "context": r.context,
            }
            for r in relations
            if r.person_a_id in people_map and r.person_b_id in people_map
        ],
        "wins": [
            {"id": w.id, "title": w.title, "emoji": w.emoji, "category": w.category, "color": w.color}
            for w in wins
        ],
        "done_tasks": done_tasks,
        "workouts": opengym.get_workouts_for_date(e.entry_date),
        "bodyweight": opengym.get_bodyweight_for_date(e.entry_date),
    }


VALID_CIRCLES = {"Partner·in", "Familie", "Enge Freunde", "Freunde", "Kolleg·innen"}
VALID_INTERACTION_KINDS = {"persönlich", "Call", "Nachricht", "Gruppe"}


def _build_draft_from_entry(e: EntryEntity, session: Session) -> CaptureResult:
    """Reconstructs an up-to-date CaptureResult from persisted DB state so addendums preserve manual edits."""
    logs = list(session.exec(select(GoalLogEntity).where(GoalLogEntity.entry_date == e.entry_date)).all())
    interactions = list(session.exec(select(InteractionEntity).where(InteractionEntity.entry_date == e.entry_date)).all())
    relations = list(session.exec(select(PersonRelationEntity).where(PersonRelationEntity.entry_date == e.entry_date)).all())
    people_map = {p.id: p for p in session.exec(select(PersonEntity)).all()}

    goal_drafts = [
        GoalLogDraft(
            goal_id=l.goal_id,
            hours=max(0.0, min(24.0, float(l.hours))) if l.hours is not None else None,
            count=max(0, min(20, int(l.count))) if l.count is not None else None,
            note=l.note or "",
        )
        for l in logs
    ]

    people_drafts = []
    for inter in interactions:
        p = people_map.get(inter.person_id)
        circle = p.circle if (p and p.circle in VALID_CIRCLES) else "Freunde"
        kind = inter.kind if inter.kind in VALID_INTERACTION_KINDS else "persönlich"
        people_drafts.append(
            PersonMentionDraft(
                name=p.name if p else "Unbekannt",
                matched_person_id=inter.person_id,
                suggested_circle=circle,
                kind=kind,
                summary=inter.summary or "",
                vibe=max(-1, min(1, int(inter.vibe))),
            )
        )

    conn_drafts = [
        PersonConnectionDraft(
            person_a=people_map[r.person_a_id].name,
            person_b=people_map[r.person_b_id].name,
            context=r.context or "",
        )
        for r in relations
        if r.person_a_id in people_map and r.person_b_id in people_map
    ]

    emotions = [str(x) for x in json.loads(e.emotions_json or "[]") if str(x).strip()][:6]
    highlights = [str(x) for x in json.loads(e.highlights_json or "[]") if str(x).strip()][:5]
    lowlights = [str(x) for x in json.loads(e.lowlights_json or "[]") if str(x).strip()][:5]

    return CaptureResult(
        transcript=e.raw_transcript or e.prose or "",
        prose=e.prose or e.raw_transcript or "",
        title=e.title or "Tageseintrag",
        mood=max(1, min(10, int(e.mood))),
        energy=max(1, min(10, int(e.energy))),
        sleep_hours=e.sleep_hours,
        emotions=emotions,
        highlights=highlights,
        lowlights=lowlights,
        goal_logs=goal_drafts,
        people=people_drafts,
        person_connections=conn_drafts,
        win_candidates=[],
        new_goal_suggestions=[],
        followup_questions=[],
    )


# --- 1. Capture & Entry Pipeline ---

@router.post("/entries/capture")
async def post_capture_entry(
    entry_date: str = Form(...),
    text: Optional[str] = Form(None),
    audio_file: Optional[UploadFile] = File(None),
    audio_seconds: float = Form(0.0),
    mood_hint: Optional[int] = Form(None),
    sleep_hint: Optional[float] = Form(None),
    mode: str = Form("new"),  # 'new' | 'addendum'
    session: Session = Depends(get_session),
):
    audio_bytes: Optional[bytes] = None
    audio_mime = "audio/webm"
    new_clip: Optional[dict] = None

    if audio_file is not None:
        audio_bytes = await audio_file.read()
        if audio_bytes:
            audio_mime = audio_file.content_type or "audio/webm"
            new_clip = save_audio_clip(entry_date, audio_bytes, audio_mime, audio_seconds)
            comp = compress_audio_clip(new_clip["path"], audio_mime, audio_seconds)
            new_clip["path"] = comp["path"]
            new_clip["mime"] = comp["mime"]
            new_clip["duration_s"] = comp["duration_s"]
            audio_mime = comp["mime"]
            audio_seconds = comp["duration_s"]
            audio_bytes = resolve_media_path(new_clip["path"]).read_bytes()

    if not audio_bytes and not (text and text.strip()):
        raise HTTPException(status_code=400, detail="Bitte Text eingeben oder Sprachnotiz aufnehmen.")

    goals = [_serialize_goal(g) for g in session.exec(select(GoalEntity).where(GoalEntity.is_active == True)).all()]
    people = [_serialize_person(p) for p in session.exec(select(PersonEntity)).all()]
    recent_titles = _get_recent_titles(session, entry_date)
    done_tasks = _get_done_tasks_for_date(session, entry_date)
    workouts = opengym.get_workouts_for_date(entry_date)
    bodyweight = opengym.get_bodyweight_for_date(entry_date)

    existing = session.get(EntryEntity, entry_date)
    warning: Optional[str] = None

    try:
        if mode == "addendum" and existing:
            if existing.status == "confirmed" or not existing.draft_payload_json or existing.draft_payload_json == "{}":
                prev_draft = _build_draft_from_entry(existing, session)
            else:
                prev_draft = CaptureResult.model_validate_json(existing.draft_payload_json)
            open_tasks, kanban_labels = _load_open_kanban_tasks_and_labels(session)
            result = merge_addendum(
                entry_date=entry_date,
                existing_draft=prev_draft,
                goals=goals,
                people=people,
                session=session,
                addendum_text=text,
                audio_bytes=audio_bytes,
                audio_mime=audio_mime,
                audio_seconds=audio_seconds,
                done_tasks=done_tasks,
                workouts=workouts,
                bodyweight=bodyweight,
                open_tasks=open_tasks,
                kanban_labels=kanban_labels,
            )
        else:
            open_tasks, kanban_labels = _load_open_kanban_tasks_and_labels(session)
            result, warning = capture_entry(
                entry_date=entry_date,
                goals=goals,
                people=people,
                recent_titles=recent_titles,
                session=session,
                text=text,
                audio_bytes=audio_bytes,
                audio_mime=audio_mime,
                audio_seconds=audio_seconds,
                mood_hint=mood_hint,
                sleep_hint=sleep_hint,
                done_tasks=done_tasks,
                workouts=workouts,
                bodyweight=bodyweight,
                open_tasks=open_tasks,
                kanban_labels=kanban_labels,
            )
    except BudgetExceededError as be:
        raise HTTPException(status_code=402, detail=str(be))
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))

    clips = json.loads(existing.audio_clips_json) if (existing and mode == "addendum") else []
    if new_clip:
        clips.append(new_clip)

    if not existing:
        existing = EntryEntity(entry_date=entry_date)
        session.add(existing)

    existing.raw_transcript = result.transcript
    existing.prose = result.prose
    existing.title = result.title
    existing.mood = result.mood
    existing.energy = result.energy
    existing.sleep_hours = result.sleep_hours
    existing.emotions_json = json.dumps(result.emotions, ensure_ascii=False)
    existing.highlights_json = json.dumps(result.highlights, ensure_ascii=False)
    existing.lowlights_json = json.dumps(result.lowlights, ensure_ascii=False)
    existing.pending_questions_json = json.dumps(result.followup_questions, ensure_ascii=False)
    existing.draft_payload_json = result.model_dump_json()
    existing.audio_clips_json = json.dumps(clips, ensure_ascii=False)
    existing.status = "confirmed"
    existing.review_pending = True
    existing.updated_at = _utc_now()
    _sync_entry_relations_from_result(entry_date, result, session)
    session.commit()
    _schedule_problem_extraction(entry_date, session.get_bind())

    return {
        "entry_date": entry_date,
        "draft": result.model_dump(),
        "audio_clips": clips,
        "warning": warning,
    }


class ReanalyzeEntryRequest(BaseModel):
    text: Optional[str] = None
    source: str = "auto"  # 'auto' | 'prose' | 'transcript'


@router.post("/entries/{entry_date}/reanalyze")
def reanalyze_existing_entry(
    entry_date: str,
    payload: Optional[ReanalyzeEntryRequest] = None,
    session: Session = Depends(get_session),
):
    """Re-runs Gemini analysis on an existing entry's written/edited text or transcript and returns a fresh draft for review."""
    existing = session.get(EntryEntity, entry_date)
    if not existing:
        raise HTTPException(status_code=404, detail="Kein Eintrag für dieses Datum gefunden.")

    custom_text = (payload.text or "").strip() if payload and payload.text else ""
    source = (payload.source or "auto") if payload else "auto"
    if custom_text:
        source_text = custom_text
    elif source == "transcript" and (existing.raw_transcript or "").strip():
        source_text = existing.raw_transcript.strip()
    elif (existing.prose or "").strip():
        source_text = existing.prose.strip()
    else:
        source_text = (existing.raw_transcript or "").strip()

    if not source_text:
        raise HTTPException(status_code=400, detail="Dieser Eintrag enthält keinen Text zum Analysieren.")

    goals = [_serialize_goal(g) for g in session.exec(select(GoalEntity).where(GoalEntity.is_active == True)).all()]
    people = [_serialize_person(p) for p in session.exec(select(PersonEntity)).all()]
    recent_titles = _get_recent_titles(session, entry_date)
    done_tasks = _get_done_tasks_for_date(session, entry_date)
    workouts = opengym.get_workouts_for_date(entry_date)
    bodyweight = opengym.get_bodyweight_for_date(entry_date)
    open_tasks, kanban_labels = _load_open_kanban_tasks_and_labels(session)

    try:
        result, warning = capture_entry(
            entry_date=entry_date,
            goals=goals,
            people=people,
            recent_titles=recent_titles,
            session=session,
            text=source_text,
            mood_hint=existing.mood,
            sleep_hint=existing.sleep_hours,
            done_tasks=done_tasks,
            workouts=workouts,
            bodyweight=bodyweight,
            open_tasks=open_tasks,
            kanban_labels=kanban_labels,
        )
    except BudgetExceededError as be:
        raise HTTPException(status_code=402, detail=str(be))
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))

    existing.draft_payload_json = result.model_dump_json()
    existing.updated_at = _utc_now()
    session.add(existing)
    session.commit()

    return {
        "entry_date": entry_date,
        "draft": result.model_dump(),
        "audio_clips": json.loads(existing.audio_clips_json or "[]"),
        "warning": warning,
    }


@router.post("/entries/{entry_date}/followup")
async def post_entry_followup(
    entry_date: str,
    question: str = Form(...),
    answer_text: Optional[str] = Form(None),
    audio_file: Optional[UploadFile] = File(None),
    audio_seconds: float = Form(0.0),
    session: Session = Depends(get_session),
):
    entry = session.get(EntryEntity, entry_date)
    if not entry:
        raise HTTPException(status_code=404, detail="Eintrag nicht gefunden.")

    audio_bytes: Optional[bytes] = None
    audio_mime = "audio/webm"
    new_clip: Optional[dict] = None
    if audio_file is not None:
        audio_bytes = await audio_file.read()
        if audio_bytes:
            audio_mime = audio_file.content_type or "audio/webm"
            new_clip = save_audio_clip(entry_date, audio_bytes, audio_mime, audio_seconds)
            comp = compress_audio_clip(new_clip["path"], audio_mime, audio_seconds)
            new_clip["path"] = comp["path"]
            new_clip["mime"] = comp["mime"]
            new_clip["duration_s"] = comp["duration_s"]
            audio_mime = comp["mime"]
            audio_seconds = comp["duration_s"]
            audio_bytes = resolve_media_path(new_clip["path"]).read_bytes()

    if not audio_bytes and not (answer_text and answer_text.strip()):
        raise HTTPException(status_code=400, detail="Bitte Antwort eingeben oder einsprechen.")

    prev_draft = CaptureResult.model_validate_json(entry.draft_payload_json)
    goals = [_serialize_goal(g) for g in session.exec(select(GoalEntity).where(GoalEntity.is_active == True)).all()]
    people = [_serialize_person(p) for p in session.exec(select(PersonEntity)).all()]
    done_tasks = _get_done_tasks_for_date(session, entry_date)
    workouts = opengym.get_workouts_for_date(entry_date)
    bodyweight = opengym.get_bodyweight_for_date(entry_date)

    try:
        updated, ans_snippet = merge_followup(
            entry_date=entry_date,
            existing_draft=prev_draft,
            question=question,
            goals=goals,
            people=people,
            session=session,
            answer_text=answer_text,
            audio_bytes=audio_bytes,
            audio_mime=audio_mime,
            audio_seconds=audio_seconds,
            done_tasks=done_tasks,
            workouts=workouts,
            bodyweight=bodyweight,
        )
    except BudgetExceededError as be:
        raise HTTPException(status_code=402, detail=str(be))
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))

    qas = json.loads(entry.followup_qas_json or "[]")
    qas.append({"question": question, "answer": ans_snippet})
    clips = json.loads(entry.audio_clips_json or "[]")
    if new_clip:
        clips.append(new_clip)

    entry.raw_transcript = updated.transcript
    entry.prose = updated.prose
    entry.title = updated.title
    entry.mood = updated.mood
    entry.energy = updated.energy
    entry.sleep_hours = updated.sleep_hours
    entry.emotions_json = json.dumps(updated.emotions, ensure_ascii=False)
    entry.highlights_json = json.dumps(updated.highlights, ensure_ascii=False)
    entry.lowlights_json = json.dumps(updated.lowlights, ensure_ascii=False)
    entry.followup_qas_json = json.dumps(qas, ensure_ascii=False)
    entry.pending_questions_json = json.dumps(updated.followup_questions, ensure_ascii=False)
    entry.draft_payload_json = updated.model_dump_json()
    entry.audio_clips_json = json.dumps(clips, ensure_ascii=False)
    entry.updated_at = _utc_now()
    if entry.status == "confirmed":
        _sync_entry_relations_from_result(entry_date, updated, session)
    session.commit()

    return {
        "entry_date": entry_date,
        "draft": updated.model_dump(),
        "audio_clips": clips,
        "followup_qas": qas,
    }


class ConfirmGoalLog(BaseModel):
    goal_id: str
    hours: Optional[float] = None
    count: Optional[int] = None
    note: str = ""


class ConfirmPersonMention(BaseModel):
    name: str
    matched_person_id: Optional[int] = None
    circle: str = "Freunde"
    kind: str = "persönlich"
    summary: str = ""
    vibe: int = 1
    create_if_new: bool = True


class ConfirmWinItem(BaseModel):
    title: str
    description: str = ""
    category: str = "Persönlich"
    size: str = "medium"
    emoji: str = "🏆"
    color: str = "amber"
    quote: str = ""
    goal_id: Optional[str] = None
    person_names: list[str] = []


class ConfirmNewGoalItem(BaseModel):
    title: str
    emoji: str = "🎯"
    color: str = "#38bdf8"
    category: str = "Persönlich"
    kind: str = "count"
    target_per_week: float = 3.0
    aliases: list[str] = []
    deadline: Optional[str] = None


class ConfirmPersonConnection(BaseModel):
    person_a: str
    person_b: str
    context: str = ""


class ConfirmEntryRequest(BaseModel):
    prose: str
    raw_transcript: Optional[str] = None
    title: str
    mood: int
    energy: int
    sleep_hours: Optional[float] = None
    emotions: list[str] = []
    highlights: list[str] = []
    lowlights: list[str] = []
    goal_logs: list[ConfirmGoalLog] = []
    people: list[ConfirmPersonMention] = []
    person_connections: list[ConfirmPersonConnection] = []
    accepted_wins: list[ConfirmWinItem] = []
    accepted_new_goals: list[ConfirmNewGoalItem] = []
    kanban_actions: list[KanbanActionSuggestion] = []


def _replace_entry_relations(
    entry_date: str,
    goal_logs: Optional[list[ConfirmGoalLog]],
    people: Optional[list[ConfirmPersonMention]],
    session: Session,
    person_connections: Optional[list[ConfirmPersonConnection]] = None,
) -> dict[str, int]:
    """Replaces GoalLogEntity, InteractionEntity, and/or explicit PersonRelationEntity rows for entry_date."""
    if goal_logs is not None:
        for old_log in session.exec(select(GoalLogEntity).where(GoalLogEntity.entry_date == entry_date)).all():
            session.delete(old_log)
        for gl in goal_logs:
            session.add(
                GoalLogEntity(
                    entry_date=entry_date,
                    goal_id=gl.goal_id,
                    hours=gl.hours,
                    count=gl.count,
                    note=gl.note,
                )
            )

    palette = ["#38bdf8", "#10b981", "#f59e0b", "#ec4899", "#8b5cf6", "#14b8a6"]
    all_people_rows = list(session.exec(select(PersonEntity)).all())
    person_id_by_name: dict[str, int] = {
        p.name.lower(): p.id for p in all_people_rows if p.id is not None
    }
    alias_lookup: dict[str, int] = dict(person_id_by_name)
    for p in all_people_rows:
        if p.id is None:
            continue
        for al in json.loads(p.aliases_json or "[]"):
            if str(al).strip():
                alias_lookup[str(al).strip().lower()] = p.id

    if people is not None:
        for old_inter in session.exec(select(InteractionEntity).where(InteractionEntity.entry_date == entry_date)).all():
            session.delete(old_inter)

        for pm in people:
            pid = pm.matched_person_id
            if pid is None:
                pid = alias_lookup.get(pm.name.strip().lower())
            if pid is None and pm.create_if_new and pm.name.strip():
                new_p = PersonEntity(
                    name=pm.name.strip(),
                    circle=pm.circle if pm.circle in VALID_CIRCLES else "Freunde",
                    color=palette[len(person_id_by_name) % len(palette)],
                )
                session.add(new_p)
                session.flush()
                pid = new_p.id
                if pid is not None:
                    person_id_by_name[new_p.name.lower()] = pid
                    alias_lookup[new_p.name.lower()] = pid
            if pid is not None:
                session.add(
                    InteractionEntity(
                        entry_date=entry_date,
                        person_id=pid,
                        kind=pm.kind if pm.kind in VALID_INTERACTION_KINDS else "persönlich",
                        summary=pm.summary,
                        vibe=max(-1, min(1, pm.vibe)),
                    )
                )

    if person_connections is not None:
        for old_rel in session.exec(select(PersonRelationEntity).where(PersonRelationEntity.entry_date == entry_date)).all():
            session.delete(old_rel)
        seen_pairs: set[tuple[int, int]] = set()
        for conn in person_connections:
            id_a = alias_lookup.get(conn.person_a.strip().lower())
            id_b = alias_lookup.get(conn.person_b.strip().lower())
            if id_a is None or id_b is None or id_a == id_b:
                continue
            pair = (min(id_a, id_b), max(id_a, id_b))
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)
            session.add(
                PersonRelationEntity(
                    person_a_id=pair[0],
                    person_b_id=pair[1],
                    entry_date=entry_date,
                    context=conn.context.strip(),
                    source="ai",
                )
            )

    return person_id_by_name


def _sync_entry_relations_from_result(entry_date: str, result: CaptureResult, session: Session) -> dict[str, int]:
    return _replace_entry_relations(
        entry_date=entry_date,
        goal_logs=[
            ConfirmGoalLog(goal_id=gl.goal_id, hours=gl.hours, count=gl.count, note=gl.note)
            for gl in (result.goal_logs or [])
        ],
        people=[
            ConfirmPersonMention(
                name=p.name,
                matched_person_id=p.matched_person_id,
                circle=p.suggested_circle,
                kind=p.kind,
                summary=p.summary,
                vibe=p.vibe,
                create_if_new=True,
            )
            for p in (result.people or [])
        ],
        session=session,
        person_connections=[
            ConfirmPersonConnection(person_a=c.person_a, person_b=c.person_b, context=c.context)
            for c in (result.person_connections or [])
        ],
    )


_date_locks_guard = threading.Lock()
_date_locks: dict[str, threading.Lock] = {}


def _schedule_problem_extraction(entry_date: str, bind: Any = None) -> None:
    """Runs pseudonymized problem/worry extraction in a background daemon thread."""
    target_bind = bind or engine

    def _worker():
        try:
            from app.models.schemas import ProblemThemeEntity, VaultConfigEntity
            from app.rag.problems import extract_problems_from_entry

            with Session(target_bind) as session:
                entry = session.get(EntryEntity, entry_date)
                if not entry:
                    return
                text = (entry.raw_transcript or entry.prose or "").strip()
                if not text:
                    return
                cfg = session.get(VaultConfigEntity, 1)
                sensitive_terms = json.loads(cfg.sensitive_terms_json or "[]") if cfg else []
                people = [_serialize_person(p) for p in session.exec(select(PersonEntity)).all()]
                themes = [
                    {"id": t.id, "title": t.title, "category": t.category, "summary": t.summary, "status": t.status}
                    for t in session.exec(select(ProblemThemeEntity)).all()
                ]
                extract_problems_from_entry(
                    entry_date=entry_date,
                    text=text,
                    existing_themes=themes,
                    people=people,
                    sensitive_terms=sensitive_terms,
                    session=session,
                    source="journal",
                )
                if not cfg:
                    cfg = VaultConfigEntity(id=1)
                    session.add(cfg)
                analyzed = set(json.loads(cfg.analyzed_dates_json or "[]"))
                analyzed.add(entry_date)
                cfg.analyzed_dates_json = json.dumps(sorted(analyzed), ensure_ascii=False)
                session.commit()
        except Exception:
            logger.exception("Background problem extraction failed for %s", entry_date)

    threading.Thread(target=_worker, name=f"problem-extract-{entry_date}", daemon=True).start()


def _get_date_lock(entry_date: str) -> threading.Lock:
    with _date_locks_guard:
        lock = _date_locks.get(entry_date)
        if lock is None:
            lock = threading.Lock()
            _date_locks[entry_date] = lock
        return lock


def _merge_unreviewed_suggestions(prev_draft_json: str, result: CaptureResult) -> CaptureResult:
    """Preserves unreviewed Win & New Goal suggestions from an earlier same-day audio."""
    if not prev_draft_json or prev_draft_json == "{}":
        return result
    try:
        prev = CaptureResult.model_validate_json(prev_draft_json)
    except Exception:
        return result

    merged_wins = list(result.win_candidates or [])
    seen_wins = {w.title.strip().lower() for w in merged_wins if w.title.strip()}
    for w in (prev.win_candidates or []):
        key = w.title.strip().lower()
        if key and key not in seen_wins and len(merged_wins) < 3:
            merged_wins.append(w)
            seen_wins.add(key)

    merged_goals = list(result.new_goal_suggestions or [])
    seen_goals = {g.title.strip().lower() for g in merged_goals if g.title.strip()}
    for g in (prev.new_goal_suggestions or []):
        key = g.title.strip().lower()
        if key and key not in seen_goals and len(merged_goals) < 2:
            merged_goals.append(g)
            seen_goals.add(key)

    result.win_candidates = merged_wins
    result.new_goal_suggestions = merged_goals

    merged_kanban = list(result.kanban_actions or [])
    seen_kanban = {(k.action, k.card_id, k.title.strip().lower()) for k in merged_kanban}
    for k in (prev.kanban_actions or []):
        k_key = (k.action, k.card_id, k.title.strip().lower())
        if k_key not in seen_kanban and len(merged_kanban) < 6:
            merged_kanban.append(k)
            seen_kanban.add(k_key)
    result.kanban_actions = merged_kanban
    return result


def process_audio_job(job_id: int, bind: Any = None) -> None:
    """
    Background worker for a saved AudioJobEntity:
    1. Compresses the audio file to 24 kbps Mono AAC (.m4a) via ffmpeg.
    2. Loads current goals, people, done Kanban tickets (incl. description), and openGym workouts.
    3. Runs Gemini capture (or addendum merge if an entry already exists for entry_date).
    4. Immediately persists the entry as 'confirmed' with review_pending=True so it is
       visible right away in Calendar/Streak while Wins, New Goals & Follow-ups remain
       optionally reviewable.
    """
    target_bind = bind or engine
    with Session(target_bind) as probe_session:
        job = probe_session.get(AudioJobEntity, job_id)
        if not job or job.status == "done":
            return
        entry_date = job.entry_date

    with _get_date_lock(entry_date):
        with Session(target_bind) as session:
            job = session.get(AudioJobEntity, job_id)
            if not job or job.status == "done":
                return
            job.status = "processing"
            job.error_message = ""
            job.updated_at = _utc_now()
            session.commit()
            rel_path = job.audio_path
            mime_type = job.audio_mime
            duration_s = job.audio_seconds
            clip_id = job.clip_id
            job_mode = job.mode

        try:
            comp = compress_audio_clip(rel_path, mime_type, duration_s)
            final_rel_path = comp["path"]
            final_mime = comp["mime"]
            final_duration = comp["duration_s"]
            audio_bytes = resolve_media_path(final_rel_path).read_bytes()

            with Session(target_bind) as session:
                job = session.get(AudioJobEntity, job_id)
                if not job:
                    return
                job.audio_path = final_rel_path
                job.audio_mime = final_mime
                job.audio_seconds = final_duration
                job.updated_at = _utc_now()
                session.commit()

                goals = [_serialize_goal(g) for g in session.exec(select(GoalEntity).where(GoalEntity.is_active == True)).all()]
                people = [_serialize_person(p) for p in session.exec(select(PersonEntity)).all()]
                recent_titles = _get_recent_titles(session, entry_date)
                done_tasks = _get_done_tasks_for_date(session, entry_date)
                workouts = opengym.get_workouts_for_date(entry_date)
                bodyweight = opengym.get_bodyweight_for_date(entry_date)

                existing = session.get(EntryEntity, entry_date)
                has_existing_content = bool(
                    existing and ((existing.prose or "").strip() or (existing.raw_transcript or "").strip())
                )
                use_addendum = bool(
                    existing and (job_mode == "addendum" or (job_mode == "auto" and has_existing_content))
                )
                prev_unreviewed_json = (
                    existing.draft_payload_json
                    if (existing and existing.review_pending)
                    else ""
                )

                if use_addendum and existing is not None:
                    prev_draft = _build_draft_from_entry(existing, session)
                    open_tasks, kanban_labels = _load_open_kanban_tasks_and_labels(session)
                    result = merge_addendum(
                        entry_date=entry_date,
                        existing_draft=prev_draft,
                        goals=goals,
                        people=people,
                        session=session,
                        audio_bytes=audio_bytes,
                        audio_mime=final_mime,
                        audio_seconds=final_duration,
                        done_tasks=done_tasks,
                        workouts=workouts,
                        bodyweight=bodyweight,
                        open_tasks=open_tasks,
                        kanban_labels=kanban_labels,
                    )
                    if prev_unreviewed_json:
                        result = _merge_unreviewed_suggestions(prev_unreviewed_json, result)
                else:
                    open_tasks, kanban_labels = _load_open_kanban_tasks_and_labels(session)
                    result, _warning = capture_entry(
                        entry_date=entry_date,
                        goals=goals,
                        people=people,
                        recent_titles=recent_titles,
                        session=session,
                        audio_bytes=audio_bytes,
                        audio_mime=final_mime,
                        audio_seconds=final_duration,
                        done_tasks=done_tasks,
                        workouts=workouts,
                        bodyweight=bodyweight,
                        open_tasks=open_tasks,
                        kanban_labels=kanban_labels,
                    )

                existing = session.get(EntryEntity, entry_date)
                if not existing:
                    existing = EntryEntity(entry_date=entry_date)
                    session.add(existing)

                clips = json.loads(existing.audio_clips_json or "[]")
                clip_entry = {
                    "id": clip_id,
                    "path": final_rel_path,
                    "mime": final_mime,
                    "duration_s": round(float(final_duration or 0.0), 1),
                }
                if not any(c.get("id") == clip_id for c in clips):
                    clips.append(clip_entry)
                else:
                    clips = [clip_entry if c.get("id") == clip_id else c for c in clips]

                existing.raw_transcript = result.transcript
                existing.prose = result.prose
                existing.title = result.title or "Tageseintrag"
                existing.mood = max(1, min(10, int(result.mood)))
                existing.energy = max(1, min(10, int(result.energy)))
                existing.sleep_hours = result.sleep_hours
                existing.emotions_json = json.dumps(result.emotions, ensure_ascii=False)
                existing.highlights_json = json.dumps(result.highlights, ensure_ascii=False)
                existing.lowlights_json = json.dumps(result.lowlights, ensure_ascii=False)
                existing.pending_questions_json = json.dumps(result.followup_questions, ensure_ascii=False)
                existing.draft_payload_json = result.model_dump_json()
                existing.audio_clips_json = json.dumps(clips, ensure_ascii=False)
                existing.status = "confirmed"
                existing.review_pending = True
                existing.updated_at = _utc_now()

                _sync_entry_relations_from_result(entry_date, result, session)

                job = session.get(AudioJobEntity, job_id)
                if job:
                    job.status = "done"
                    job.error_message = ""
                    job.finished_at = _utc_now()
                    job.updated_at = _utc_now()

                session.commit()
                _schedule_problem_extraction(entry_date, target_bind)
        except Exception as exc:
            logger.exception("Audio background job %s failed: %s", job_id, exc)
            try:
                with Session(target_bind) as err_session:
                    job = err_session.get(AudioJobEntity, job_id)
                    if job:
                        job.status = "error"
                        job.error_message = str(exc)[:500]
                        job.updated_at = _utc_now()
                        err_session.commit()
            except Exception:
                logger.exception("Failed to record error state for audio job %s", job_id)


def resume_pending_audio_jobs(bind: Any = None) -> int:
    """Resets any interrupted processing jobs on startup and resumes queued jobs in a daemon thread."""
    target_bind = bind or engine
    with Session(target_bind) as session:
        pending = list(
            session.exec(
                select(AudioJobEntity).where(AudioJobEntity.status.in_(["queued", "processing"]))
            ).all()
        )
        if not pending:
            return 0
        pending.sort(key=lambda j: (j.created_at or _utc_now(), j.id or 0))
        job_ids: list[int] = []
        for j in pending:
            if j.status == "processing":
                j.status = "queued"
                j.updated_at = _utc_now()
            if j.id is not None:
                job_ids.append(j.id)
        session.commit()

    def _runner():
        for jid in job_ids:
            process_audio_job(jid, target_bind)

    t = threading.Thread(target=_runner, name="audio-job-resumer", daemon=True)
    t.start()
    return len(job_ids)


@router.post("/entries/capture-audio", status_code=202)
async def post_capture_audio_async(
    background_tasks: BackgroundTasks,
    entry_date: str = Form(...),
    audio_file: UploadFile = File(...),
    audio_seconds: float = Form(0.0),
    mode: str = Form("auto"),  # 'auto' | 'new' | 'addendum'
    session: Session = Depends(get_session),
):
    """
    Immediately saves the uploaded audio file and queues background processing
    (ffmpeg 24 kbps compression + Gemini transcription/analysis with done Kanban tickets).
    """
    audio_bytes = await audio_file.read()
    if not audio_bytes:
        raise HTTPException(status_code=400, detail="Audiodatei ist leer.")

    audio_mime = audio_file.content_type or "audio/webm"
    try:
        saved_clip = save_audio_clip(entry_date, audio_bytes, audio_mime, audio_seconds)
    except ValueError as ve:
        raise HTTPException(status_code=413, detail=str(ve))

    job = AudioJobEntity(
        entry_date=entry_date,
        clip_id=saved_clip["id"],
        audio_path=saved_clip["path"],
        audio_mime=saved_clip["mime"],
        audio_seconds=saved_clip["duration_s"],
        mode=mode if mode in ("auto", "new", "addendum") else "auto",
        status="queued",
    )
    session.add(job)
    session.commit()
    session.refresh(job)

    bind = session.get_bind()
    if job.id is not None:
        background_tasks.add_task(process_audio_job, job.id, bind)

    return {
        "entry_date": entry_date,
        "job": _serialize_audio_job(job),
    }


@router.get("/audio-jobs")
def list_audio_jobs(entry_date: Optional[str] = None, session: Session = Depends(get_session)):
    stmt = select(AudioJobEntity)
    if entry_date:
        stmt = stmt.where(AudioJobEntity.entry_date == entry_date)
    jobs = list(session.exec(stmt).all())
    jobs.sort(key=lambda j: (j.created_at or _utc_now(), j.id or 0), reverse=True)

    review_entries = list(
        session.exec(
            select(EntryEntity).where(EntryEntity.review_pending == True)
        ).all()
    )
    review_entries.sort(key=lambda e: e.entry_date, reverse=True)

    pending_reviews = []
    for e in review_entries:
        pd = _parse_pending_draft(e) or {}
        pending_reviews.append({
            "entry_date": e.entry_date,
            "title": e.title or "Tageseintrag",
            "win_candidates_count": len(pd.get("win_candidates") or []),
            "new_goals_count": len(pd.get("new_goal_suggestions") or []),
            "followup_count": len(pd.get("followup_questions") or []),
        })

    return {
        "jobs": [_serialize_audio_job(j) for j in jobs[:30]],
        "active_count": sum(1 for j in jobs if j.status in ("queued", "processing")),
        "error_count": sum(1 for j in jobs if j.status == "error"),
        "pending_reviews": pending_reviews,
    }


@router.post("/audio-jobs/{job_id}/retry")
def retry_audio_job(
    job_id: int,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
):
    job = session.get(AudioJobEntity, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Audio-Job nicht gefunden.")
    if job.status in ("queued", "processing"):
        return {"job": _serialize_audio_job(job)}
    if not resolve_media_path(job.audio_path).exists():
        raise HTTPException(status_code=404, detail="Gespeicherte Audiodatei nicht mehr vorhanden.")

    job.status = "queued"
    job.error_message = ""
    job.finished_at = None
    job.updated_at = _utc_now()
    session.commit()
    session.refresh(job)

    background_tasks.add_task(process_audio_job, job.id, session.get_bind())
    return {"job": _serialize_audio_job(job)}


@router.delete("/audio-jobs/{job_id}")
def delete_audio_job(job_id: int, session: Session = Depends(get_session)):
    job = session.get(AudioJobEntity, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Audio-Job nicht gefunden.")
    if job.status == "processing":
        raise HTTPException(status_code=409, detail="Audio wird gerade verarbeitet und kann nicht gelöscht werden.")

    entry = session.get(EntryEntity, job.entry_date)
    referenced = False
    if entry:
        clips = json.loads(entry.audio_clips_json or "[]")
        referenced = any(c.get("id") == job.clip_id or c.get("path") == job.audio_path for c in clips)
    if not referenced:
        delete_media_file(job.audio_path)

    session.delete(job)
    session.commit()
    return {"status": "deleted", "id": job_id}


@router.post("/entries/{entry_date}/dismiss-review")
def dismiss_entry_review(entry_date: str, session: Session = Depends(get_session)):
    entry = session.get(EntryEntity, entry_date)
    if not entry:
        raise HTTPException(status_code=404, detail="Eintrag nicht gefunden.")
    entry.review_pending = False
    entry.pending_questions_json = "[]"
    entry.draft_payload_json = _build_draft_from_entry(entry, session).model_dump_json()
    entry.updated_at = _utc_now()
    session.commit()
    return {"status": "dismissed", "entry_date": entry_date}


@router.post("/entries/{entry_date}/confirm")
def confirm_entry(entry_date: str, payload: ConfirmEntryRequest, session: Session = Depends(get_session)):
    entry = session.get(EntryEntity, entry_date)
    if not entry:
        entry = EntryEntity(
            entry_date=entry_date,
            raw_transcript=payload.raw_transcript if payload.raw_transcript is not None else payload.prose,
        )
        session.add(entry)
    elif payload.raw_transcript is not None:
        entry.raw_transcript = payload.raw_transcript

    entry.prose = payload.prose.strip()
    entry.title = payload.title.strip() or "Tageseintrag"
    entry.mood = max(1, min(10, payload.mood))
    entry.energy = max(1, min(10, payload.energy))
    entry.sleep_hours = payload.sleep_hours
    entry.emotions_json = json.dumps(payload.emotions, ensure_ascii=False)
    entry.highlights_json = json.dumps(payload.highlights, ensure_ascii=False)
    entry.lowlights_json = json.dumps(payload.lowlights, ensure_ascii=False)
    entry.pending_questions_json = "[]"
    entry.status = "confirmed"
    entry.review_pending = False
    entry.updated_at = _utc_now()

    person_id_by_name = _replace_entry_relations(
        entry_date,
        payload.goal_logs,
        payload.people,
        session,
        person_connections=payload.person_connections,
    )

    # Create accepted Wins
    created_win_ids: list[int] = []
    for w in payload.accepted_wins:
        p_ids = [person_id_by_name[n.lower()] for n in w.person_names if n.lower() in person_id_by_name]
        win_obj = WinEntity(
            win_date=entry_date,
            title=w.title.strip(),
            description=w.description.strip(),
            category=w.category,
            size=w.size,
            emoji=w.emoji or "🏆",
            color=w.color or "amber",
            goal_id=w.goal_id,
            person_ids_json=json.dumps(p_ids),
            source="ai",
            quote=w.quote.strip(),
            pinned=True,
        )
        session.add(win_obj)
        session.flush()
        if win_obj.id is not None:
            created_win_ids.append(win_obj.id)

    # Create accepted new Goals
    created_goal_ids: list[str] = []
    for ng in payload.accepted_new_goals:
        clean_title = ng.title.strip()
        if not clean_title:
            continue
        gid = _slugify(clean_title)
        if session.get(GoalEntity, gid):
            gid = f"{gid[:18]}_{int(time.time()) % 10000}_{len(created_goal_ids)}"
        goal_obj = GoalEntity(
            goal_id=gid,
            title=clean_title,
            emoji=ng.emoji or "🎯",
            color=ng.color or "#38bdf8",
            category=ng.category or "Persönlich",
            kind="count" if ng.kind == "count" else "hours",
            target_per_week=max(0.5, float(ng.target_per_week)),
            aliases_json=json.dumps([a.strip().lower() for a in ng.aliases if a.strip()], ensure_ascii=False),
            deadline=ng.deadline,
            is_active=True,
        )
        session.add(goal_obj)
        created_goal_ids.append(gid)

    kanban_applied = _apply_kanban_actions(
        session,
        payload.kanban_actions,
        default_done_date=entry_date,
    )

    session.flush()
    entry.draft_payload_json = _build_draft_from_entry(entry, session).model_dump_json()
    session.commit()
    _schedule_problem_extraction(entry_date, session.get_bind())

    streak = compute_diary_streak(session)
    milestones = compute_milestone_candidates(session, entry_date)
    return {
        "status": "confirmed",
        "entry_date": entry_date,
        "streak_days": streak,
        "created_win_ids": created_win_ids,
        "created_goal_ids": created_goal_ids,
        "kanban_applied": kanban_applied,
        "milestone_candidates": milestones,
    }


@router.get("/entries/{entry_date}")
def get_entry(entry_date: str, session: Session = Depends(get_session)):
    entry = session.get(EntryEntity, entry_date)
    if not entry:
        return {
            "exists": False,
            "entry_date": entry_date,
            "done_tasks": _get_done_tasks_for_date(session, entry_date),
            "workouts": opengym.get_workouts_for_date(entry_date),
            "bodyweight": opengym.get_bodyweight_for_date(entry_date),
            "audio_jobs": _get_audio_jobs_for_date(session, entry_date),
            "review_pending": False,
            "pending_draft": None,
        }
    return {"exists": True, **_serialize_entry(entry, session)}


class EntryPatchRequest(BaseModel):
    prose: Optional[str] = None
    raw_transcript: Optional[str] = None
    title: Optional[str] = None
    mood: Optional[int] = None
    energy: Optional[int] = None
    sleep_hours: Optional[float] = None
    clear_sleep_hours: bool = False
    emotions: Optional[list[str]] = None
    highlights: Optional[list[str]] = None
    lowlights: Optional[list[str]] = None
    goal_logs: Optional[list[ConfirmGoalLog]] = None
    people: Optional[list[ConfirmPersonMention]] = None
    person_connections: Optional[list[ConfirmPersonConnection]] = None
    delete_audio_clip_ids: Optional[list[str]] = None


@router.patch("/entries/{entry_date}")
def patch_entry(entry_date: str, payload: EntryPatchRequest, session: Session = Depends(get_session)):
    entry = session.get(EntryEntity, entry_date)
    if not entry:
        raise HTTPException(status_code=404, detail="Eintrag nicht gefunden.")

    if payload.prose is not None:
        entry.prose = payload.prose
    if payload.raw_transcript is not None:
        entry.raw_transcript = payload.raw_transcript
    if payload.title is not None:
        entry.title = payload.title.strip() or "Tageseintrag"
    if payload.mood is not None:
        entry.mood = max(1, min(10, payload.mood))
    if payload.energy is not None:
        entry.energy = max(1, min(10, payload.energy))
    if payload.clear_sleep_hours:
        entry.sleep_hours = None
    elif payload.sleep_hours is not None:
        entry.sleep_hours = payload.sleep_hours

    if payload.emotions is not None:
        entry.emotions_json = json.dumps([x.strip() for x in payload.emotions if x.strip()][:6], ensure_ascii=False)
    if payload.highlights is not None:
        entry.highlights_json = json.dumps([x.strip() for x in payload.highlights if x.strip()][:5], ensure_ascii=False)
    if payload.lowlights is not None:
        entry.lowlights_json = json.dumps([x.strip() for x in payload.lowlights if x.strip()][:5], ensure_ascii=False)

    if payload.goal_logs is not None or payload.people is not None or payload.person_connections is not None:
        _replace_entry_relations(
            entry_date,
            payload.goal_logs,
            payload.people,
            session,
            person_connections=payload.person_connections,
        )

    if payload.delete_audio_clip_ids:
        del_ids = set(payload.delete_audio_clip_ids)
        clips = json.loads(entry.audio_clips_json or "[]")
        kept_clips = []
        for clip in clips:
            if clip.get("id") in del_ids:
                delete_media_file(clip.get("path", ""))
            else:
                kept_clips.append(clip)
        entry.audio_clips_json = json.dumps(kept_clips, ensure_ascii=False)

    entry.updated_at = _utc_now()
    session.flush()
    rebuilt_draft = _build_draft_from_entry(entry, session)
    if entry.review_pending and entry.draft_payload_json:
        rebuilt_draft = _merge_unreviewed_suggestions(entry.draft_payload_json, rebuilt_draft)
    entry.draft_payload_json = rebuilt_draft.model_dump_json()
    session.commit()
    return _serialize_entry(entry, session)


@router.delete("/entries/{entry_date}")
def delete_entry(entry_date: str, session: Session = Depends(get_session)):
    entry = session.get(EntryEntity, entry_date)
    if not entry:
        raise HTTPException(status_code=404, detail="Eintrag nicht gefunden.")
    for clip in json.loads(entry.audio_clips_json or "[]"):
        delete_media_file(clip.get("path", ""))
    for job in session.exec(select(AudioJobEntity).where(AudioJobEntity.entry_date == entry_date)).all():
        delete_media_file(job.audio_path)
        session.delete(job)
    for gl in session.exec(select(GoalLogEntity).where(GoalLogEntity.entry_date == entry_date)).all():
        session.delete(gl)
    for inter in session.exec(select(InteractionEntity).where(InteractionEntity.entry_date == entry_date)).all():
        session.delete(inter)
    for rel in session.exec(select(PersonRelationEntity).where(PersonRelationEntity.entry_date == entry_date)).all():
        session.delete(rel)
    session.delete(entry)
    session.commit()
    return {"status": "deleted", "entry_date": entry_date}


# --- 2. Calendar ---

@router.get("/calendar")
def get_calendar(month: Optional[str] = None, session: Session = Depends(get_session)):
    target_month = month or date.today().strftime("%Y-%m")
    try:
        year_num, month_num = map(int, target_month.split("-"))
        num_days = calendar.monthrange(year_num, month_num)[1]
        first_weekday = date(year_num, month_num, 1).weekday()
    except (ValueError, IndexError):
        raise HTTPException(status_code=400, detail="Ungültiges Monatsformat (YYYY-MM).")

    entries = {
        e.entry_date: e
        for e in session.exec(select(EntryEntity).where(EntryEntity.status == "confirmed")).all()
        if e.entry_date.startswith(target_month)
    }
    goals_map = {g.goal_id: g for g in session.exec(select(GoalEntity)).all()}
    people_map = {p.id: p for p in session.exec(select(PersonEntity)).all()}

    goal_logs_by_date: dict[str, list[dict]] = {}
    for gl in session.exec(select(GoalLogEntity)).all():
        if gl.entry_date.startswith(target_month):
            g = goals_map.get(gl.goal_id)
            goal_logs_by_date.setdefault(gl.entry_date, []).append({
                "goal_id": gl.goal_id,
                "title": g.title if g else gl.goal_id,
                "emoji": g.emoji if g else "🎯",
                "color": g.color if g else "#38bdf8",
                "hours": gl.hours,
                "count": gl.count,
            })

    people_by_date: dict[str, list[dict]] = {}
    for inter in session.exec(select(InteractionEntity)).all():
        if inter.entry_date.startswith(target_month) and inter.person_id in people_map:
            p = people_map[inter.person_id]
            people_by_date.setdefault(inter.entry_date, []).append({
                "id": p.id,
                "name": p.name,
                "initials": p.name[:2].upper(),
                "color": p.color,
            })

    win_dates = {
        w.win_date
        for w in session.exec(select(WinEntity).where(WinEntity.pinned == True)).all()
        if w.win_date.startswith(target_month)
    }
    workouts_by_date = opengym.get_workouts_by_month(target_month)

    days = []
    for d_num in range(1, num_days + 1):
        dt_str = f"{year_num:04d}-{month_num:02d}-{d_num:02d}"
        e = entries.get(dt_str)
        day_workouts = workouts_by_date.get(dt_str, [])
        pr_cnt = sum(len(w.get("prs") or []) for w in day_workouts)
        days.append({
            "date": dt_str,
            "day_number": d_num,
            "has_entry": bool(e),
            "title": e.title if e else None,
            "mood": e.mood if e else None,
            "energy": e.energy if e else None,
            "sleep_hours": e.sleep_hours if e else None,
            "has_win": dt_str in win_dates,
            "goals": goal_logs_by_date.get(dt_str, []),
            "people": people_by_date.get(dt_str, []),
            "has_workout": bool(day_workouts),
            "workout_count": len(day_workouts),
            "workout_names": [w.get("name", "Training") for w in day_workouts],
            "has_pr": pr_cnt > 0,
            "pr_count": pr_cnt,
            "workout_volume": round(sum(w.get("total_volume") or 0.0 for w in day_workouts), 1),
        })

    return {
        "month": f"{year_num:04d}-{month_num:02d}",
        "first_weekday": first_weekday,
        "days": days,
        "streak_days": compute_diary_streak(session),
        "filter_options": {
            "goals": [{"goal_id": g.goal_id, "title": g.title, "emoji": g.emoji} for g in goals_map.values() if g.is_active],
            "people": [{"id": p.id, "name": p.name, "color": p.color} for p in people_map.values()],
        },
    }


# --- 3. Goals ---

class GoalPayload(BaseModel):
    title: str
    emoji: str = "🎯"
    color: str = "#38bdf8"
    category: str = "Persönlich"
    kind: str = "hours"  # hours | count
    target_per_week: float = 3.0
    aliases: list[str] = []
    deadline: Optional[str] = None


@router.get("/goals")
def list_goals(include_archived: bool = False, session: Session = Depends(get_session)):
    stmt = select(GoalEntity) if include_archived else select(GoalEntity).where(GoalEntity.is_active == True)
    rows = session.exec(stmt).all()
    return [_serialize_goal(g) for g in rows]


@router.get("/goals/progress")
def get_goals_progress(week: Optional[str] = None, session: Session = Depends(get_session)):
    return compute_goal_progress(session, week)


@router.post("/goals/assistant")
async def post_goals_assistant(
    text: Optional[str] = Form(None),
    audio_file: Optional[UploadFile] = File(None),
    audio_seconds: float = Form(0.0),
    session: Session = Depends(get_session),
):
    audio_bytes: Optional[bytes] = None
    audio_mime = "audio/webm"
    if audio_file is not None:
        audio_bytes = await audio_file.read()
        if audio_bytes:
            audio_mime = audio_file.content_type or "audio/webm"

    if not audio_bytes and not (text and text.strip()):
        raise HTTPException(status_code=400, detail="Bitte Text eingeben oder Sprachnotiz aufnehmen.")

    all_goals = [_serialize_goal(g) for g in session.exec(select(GoalEntity)).all()]
    try:
        result, warning = parse_goal_command(
            goals=all_goals,
            session=session,
            text=text,
            audio_bytes=audio_bytes,
            audio_mime=audio_mime,
            audio_seconds=audio_seconds,
        )
    except BudgetExceededError as be:
        raise HTTPException(status_code=402, detail=str(be))
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))

    return {
        "transcript": result.transcript,
        "summary": result.summary,
        "actions": [a.model_dump() for a in result.actions],
        "warning": warning,
    }


class ApplyGoalActionsRequest(BaseModel):
    actions: list[GoalActionDraft] = []


@router.post("/goals/apply-actions")
def apply_goal_actions(payload: ApplyGoalActionsRequest, session: Session = Depends(get_session)):
    created: list[str] = []
    updated: list[str] = []
    archived: list[str] = []
    unarchived: list[str] = []
    deleted: list[str] = []

    for act in payload.actions:
        if act.action == "create":
            title = act.title.strip()
            if not title:
                continue
            gid = _slugify(title)
            if session.get(GoalEntity, gid):
                gid = f"{gid[:18]}_{int(time.time()) % 10000}_{len(created)}"
            entity = GoalEntity(
                goal_id=gid,
                title=title,
                emoji=act.emoji or "🎯",
                color=act.color or "#38bdf8",
                category=act.category or "Persönlich",
                kind="count" if act.kind == "count" else "hours",
                target_per_week=max(0.5, float(act.target_per_week)),
                aliases_json=json.dumps([a.strip().lower() for a in act.aliases if a.strip()], ensure_ascii=False),
                deadline=act.deadline or None,
                is_active=True,
            )
            session.add(entity)
            created.append(gid)
        elif act.action == "update" and act.goal_id:
            entity = session.get(GoalEntity, act.goal_id)
            if not entity:
                continue
            if act.title.strip():
                entity.title = act.title.strip()
            if act.emoji:
                entity.emoji = act.emoji
            if act.color:
                entity.color = act.color
            if act.category:
                entity.category = act.category
            entity.kind = "count" if act.kind == "count" else "hours"
            entity.target_per_week = max(0.5, float(act.target_per_week))
            if act.aliases:
                entity.aliases_json = json.dumps([a.strip().lower() for a in act.aliases if a.strip()], ensure_ascii=False)
            entity.deadline = act.deadline or None
            updated.append(entity.goal_id)
        elif act.action == "archive" and act.goal_id:
            entity = session.get(GoalEntity, act.goal_id)
            if entity:
                entity.is_active = False
                archived.append(entity.goal_id)
        elif act.action == "unarchive" and act.goal_id:
            entity = session.get(GoalEntity, act.goal_id)
            if entity:
                entity.is_active = True
                unarchived.append(entity.goal_id)
        elif act.action == "delete" and act.goal_id:
            entity = session.get(GoalEntity, act.goal_id)
            if entity:
                for gl in session.exec(select(GoalLogEntity).where(GoalLogEntity.goal_id == entity.goal_id)).all():
                    session.delete(gl)
                session.delete(entity)
                deleted.append(entity.goal_id)

    session.commit()
    return {
        "status": "ok",
        "created": created,
        "updated": updated,
        "archived": archived,
        "unarchived": unarchived,
        "deleted": deleted,
    }


@router.post("/goals")
def create_goal(payload: GoalPayload, session: Session = Depends(get_session)):
    gid = _slugify(payload.title)
    if session.get(GoalEntity, gid):
        gid = f"{gid[:18]}_{int(time.time()) % 10000}"
    entity = GoalEntity(
        goal_id=gid,
        title=payload.title.strip(),
        emoji=payload.emoji or "🎯",
        color=payload.color or "#38bdf8",
        category=payload.category,
        kind="count" if payload.kind == "count" else "hours",
        target_per_week=max(0.5, float(payload.target_per_week)),
        aliases_json=json.dumps([a.strip().lower() for a in payload.aliases if a.strip()]),
        deadline=payload.deadline,
        is_active=True,
    )
    session.add(entity)
    session.commit()
    session.refresh(entity)
    return _serialize_goal(entity)


@router.patch("/goals/{goal_id}")
def update_goal(goal_id: str, payload: GoalPayload, session: Session = Depends(get_session)):
    entity = session.get(GoalEntity, goal_id)
    if not entity:
        raise HTTPException(status_code=404, detail="Ziel nicht gefunden.")
    entity.title = payload.title.strip()
    entity.emoji = payload.emoji
    entity.color = payload.color
    entity.category = payload.category
    entity.kind = "count" if payload.kind == "count" else "hours"
    entity.target_per_week = max(0.5, float(payload.target_per_week))
    entity.aliases_json = json.dumps([a.strip().lower() for a in payload.aliases if a.strip()])
    entity.deadline = payload.deadline
    session.commit()
    session.refresh(entity)
    return _serialize_goal(entity)


@router.post("/goals/{goal_id}/restore")
def restore_goal(goal_id: str, session: Session = Depends(get_session)):
    entity = session.get(GoalEntity, goal_id)
    if not entity:
        raise HTTPException(status_code=404, detail="Ziel nicht gefunden.")
    entity.is_active = True
    session.commit()
    session.refresh(entity)
    return _serialize_goal(entity)


@router.delete("/goals/{goal_id}")
def delete_goal(goal_id: str, permanent: bool = False, session: Session = Depends(get_session)):
    entity = session.get(GoalEntity, goal_id)
    if not entity:
        raise HTTPException(status_code=404, detail="Ziel nicht gefunden.")
    if permanent:
        for gl in session.exec(select(GoalLogEntity).where(GoalLogEntity.goal_id == goal_id)).all():
            session.delete(gl)
        session.delete(entity)
        session.commit()
        return {"status": "deleted", "goal_id": goal_id}
    entity.is_active = False
    session.commit()
    return {"status": "archived", "goal_id": goal_id}


class GoalDepositPayload(BaseModel):
    tier: str = "M"
    note: Optional[str] = None
    entry_date: Optional[str] = None


@router.post("/goals/{goal_id}/deposit")
def deposit_goal(goal_id: str, payload: GoalDepositPayload, session: Session = Depends(get_session)):
    entity = session.get(GoalEntity, goal_id)
    if not entity:
        raise HTTPException(status_code=404, detail="Ziel nicht gefunden.")

    tier = (payload.tier or "M").strip().upper()
    tier_map = {
        "S": (0.4, 1),
        "M": (1.25, 2),
        "L": (3.5, 3),
    }
    if tier not in tier_map:
        raise HTTPException(status_code=400, detail="Ungültige Größe (S, M oder L).")

    target_date = (payload.entry_date or date.today().isoformat()).strip()
    try:
        date.fromisoformat(target_date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Ungültiges Datum.") from exc

    hours_val, points_val = tier_map[tier]
    note_val = (payload.note or "").strip() or f"Schnell-Einzahlung ({tier})"

    log = GoalLogEntity(
        goal_id=goal_id,
        entry_date=target_date,
        hours=hours_val,
        count=1,
        note=note_val,
    )
    session.add(log)
    session.commit()
    session.refresh(log)

    return {
        "status": "ok",
        "log_id": log.id,
        "goal_id": goal_id,
        "entry_date": target_date,
        "tier": tier,
        "points": points_val,
        "hours": hours_val,
        "note": note_val,
    }


# --- 4. People & Social Radar ---

class PersonPayload(BaseModel):
    name: str
    aliases: list[str] = []
    circle: str = "Freunde"
    color: str = "#10b981"
    notes: str = ""
    reconnect_every_days: Optional[int] = None


def _build_enriched_people(session: Session) -> tuple[list[dict], list[InteractionEntity]]:
    people = list(session.exec(select(PersonEntity)).all())
    interactions = list(session.exec(select(InteractionEntity)).all())
    today = date.today()
    month_prefix = today.strftime("%Y-%m")

    enriched = []
    for p in people:
        p_inters = [i for i in interactions if i.person_id == p.id]
        p_inters.sort(key=lambda x: x.entry_date, reverse=True)
        last_date = p_inters[0].entry_date if p_inters else None
        days_since = (today - date.fromisoformat(last_date)).days if last_date else None
        month_count = sum(1 for i in p_inters if i.entry_date.startswith(month_prefix))
        avg_vibe = round(sum(i.vibe for i in p_inters) / len(p_inters), 2) if p_inters else 0
        overdue = bool(
            p.reconnect_every_days and (days_since is None or days_since >= p.reconnect_every_days)
        )
        enriched.append({
            **_serialize_person(p),
            "last_contact": last_date,
            "days_since": days_since,
            "last_summary": p_inters[0].summary if p_inters else "",
            "month_count": month_count,
            "total_count": len(p_inters),
            "avg_vibe": avg_vibe,
            "overdue_reconnect": overdue,
        })

    enriched.sort(key=lambda x: (not x["overdue_reconnect"], x["days_since"] if x["days_since"] is not None else 9999))
    return enriched, interactions


@router.get("/people")
def list_people(session: Session = Depends(get_session)):
    enriched, _ = _build_enriched_people(session)
    return enriched


@router.get("/people/network")
def get_people_network(session: Session = Depends(get_session)):
    enriched, _ = _build_enriched_people(session)
    valid_ids = {p["id"] for p in enriched if p["id"] is not None}

    # Build person-to-person edges ONLY from explicit PersonRelationEntity rows and co-tagged Wins
    pair_stats: dict[tuple[int, int], dict[str, Any]] = {}

    def ensure_pair(a: int, b: int) -> Optional[dict[str, Any]]:
        if a == b or a not in valid_ids or b not in valid_ids:
            return None
        key = (a, b) if a < b else (b, a)
        return pair_stats.setdefault(
            key,
            {"weight": 0, "shared_occasions": 0, "shared_wins": 0, "contexts": [], "last_date": ""},
        )

    # 1. Explicit person-to-person relations (AI-extracted explicit togetherness or manual links)
    for rel in session.exec(select(PersonRelationEntity)).all():
        st = ensure_pair(rel.person_a_id, rel.person_b_id)
        if st is None:
            continue
        st["shared_occasions"] += 1
        st["weight"] += 1
        ctx = (rel.context or "").strip()
        if ctx and ctx not in st["contexts"] and len(st["contexts"]) < 3:
            st["contexts"].append(ctx)
        if rel.entry_date and rel.entry_date > st["last_date"]:
            st["last_date"] = rel.entry_date

    # 2. Explicitly co-tagged Wins
    for win in session.exec(select(WinEntity).where(WinEntity.pinned == True)).all():
        pids = sorted({pid for pid in json.loads(win.person_ids_json or "[]") if pid in valid_ids})
        for i in range(len(pids)):
            for j in range(i + 1, len(pids)):
                st = ensure_pair(pids[i], pids[j])
                if st is None:
                    continue
                st["shared_wins"] += 1
                st["weight"] += 2
                if win.win_date and win.win_date > st["last_date"]:
                    st["last_date"] = win.win_date

    links = [
        {
            "source": a,
            "target": b,
            "weight": st["weight"],
            "shared_occasions": st["shared_occasions"],
            "shared_wins": st["shared_wins"],
            "contexts": st["contexts"],
            "last_date": st["last_date"],
        }
        for (a, b), st in sorted(pair_stats.items(), key=lambda x: x[1]["weight"], reverse=True)
    ]

    return {"nodes": enriched, "links": links}


class PersonConnectionCreate(BaseModel):
    person_a_id: int
    person_b_id: int
    context: str = ""


@router.post("/people/connections")
def create_person_connection(payload: PersonConnectionCreate, session: Session = Depends(get_session)):
    if payload.person_a_id == payload.person_b_id:
        raise HTTPException(status_code=400, detail="Zwei verschiedene Personen erforderlich.")
    pa = session.get(PersonEntity, payload.person_a_id)
    pb = session.get(PersonEntity, payload.person_b_id)
    if not pa or not pb:
        raise HTTPException(status_code=404, detail="Person nicht gefunden.")

    a_id = min(payload.person_a_id, payload.person_b_id)
    b_id = max(payload.person_a_id, payload.person_b_id)
    ctx = payload.context.strip()

    existing_manual = session.exec(
        select(PersonRelationEntity).where(
            PersonRelationEntity.person_a_id == a_id,
            PersonRelationEntity.person_b_id == b_id,
            PersonRelationEntity.source == "manual",
            PersonRelationEntity.context == ctx,
        )
    ).first()
    if existing_manual:
        return {
            "id": existing_manual.id,
            "person_a_id": a_id,
            "person_b_id": b_id,
            "context": existing_manual.context,
        }

    rel = PersonRelationEntity(
        person_a_id=a_id,
        person_b_id=b_id,
        entry_date=None,
        context=ctx,
        source="manual",
    )
    session.add(rel)
    session.commit()
    session.refresh(rel)
    return {
        "id": rel.id,
        "person_a_id": a_id,
        "person_b_id": b_id,
        "context": rel.context,
    }


@router.post("/people/connections/family")
def connect_family_members(session: Session = Depends(get_session)):
    """Connects all people in the 'Familie' circle with each other (skipping existing links)."""
    family_people = list(
        session.exec(select(PersonEntity).where(PersonEntity.circle == "Familie")).all()
    )
    if len(family_people) < 2:
        return {"status": "ok", "created": 0, "family_count": len(family_people)}

    existing_pairs = {
        (min(r.person_a_id, r.person_b_id), max(r.person_a_id, r.person_b_id))
        for r in session.exec(select(PersonRelationEntity)).all()
    }
    created = 0
    for i in range(len(family_people)):
        for j in range(i + 1, len(family_people)):
            a_id = min(family_people[i].id, family_people[j].id)
            b_id = max(family_people[i].id, family_people[j].id)
            if (a_id, b_id) in existing_pairs:
                continue
            session.add(
                PersonRelationEntity(
                    person_a_id=a_id,
                    person_b_id=b_id,
                    context="Familie",
                    source="manual",
                )
            )
            existing_pairs.add((a_id, b_id))
            created += 1
    if created:
        session.commit()
    return {"status": "ok", "created": created, "family_count": len(family_people)}


@router.delete("/people/connections")
def delete_person_connection(person_a_id: int, person_b_id: int, session: Session = Depends(get_session)):
    a_id = min(person_a_id, person_b_id)
    b_id = max(person_a_id, person_b_id)
    rels = list(
        session.exec(
            select(PersonRelationEntity).where(
                PersonRelationEntity.person_a_id == a_id,
                PersonRelationEntity.person_b_id == b_id,
            )
        ).all()
    )
    for rel in rels:
        session.delete(rel)
    session.commit()
    return {"status": "deleted", "person_a_id": a_id, "person_b_id": b_id, "removed": len(rels)}


@router.post("/people")
def create_person(payload: PersonPayload, session: Session = Depends(get_session)):
    p = PersonEntity(
        name=payload.name.strip(),
        aliases_json=json.dumps([a.strip().lower() for a in payload.aliases if a.strip()]),
        circle=payload.circle,
        color=payload.color,
        notes=payload.notes,
        reconnect_every_days=payload.reconnect_every_days,
    )
    session.add(p)
    session.commit()
    session.refresh(p)
    return _serialize_person(p)


@router.patch("/people/{person_id}")
def update_person(person_id: int, payload: PersonPayload, session: Session = Depends(get_session)):
    p = session.get(PersonEntity, person_id)
    if not p:
        raise HTTPException(status_code=404, detail="Person nicht gefunden.")
    p.name = payload.name.strip()
    p.aliases_json = json.dumps([a.strip().lower() for a in payload.aliases if a.strip()])
    p.circle = payload.circle
    p.color = payload.color
    p.notes = payload.notes
    p.reconnect_every_days = payload.reconnect_every_days
    session.commit()
    session.refresh(p)
    return _serialize_person(p)


class MergePeopleRequest(BaseModel):
    source_id: int
    target_id: int


@router.post("/people/merge")
def merge_people(req: MergePeopleRequest, session: Session = Depends(get_session)):
    if req.source_id == req.target_id:
        raise HTTPException(status_code=400, detail="Quelle und Ziel müssen verschieden sein.")
    src = session.get(PersonEntity, req.source_id)
    tgt = session.get(PersonEntity, req.target_id)
    if not src or not tgt:
        raise HTTPException(status_code=404, detail="Person nicht gefunden.")

    for inter in session.exec(select(InteractionEntity).where(InteractionEntity.person_id == req.source_id)).all():
        inter.person_id = req.target_id

    tgt_aliases = set(json.loads(tgt.aliases_json or "[]"))
    tgt_aliases.add(src.name.lower())
    tgt_aliases.update(json.loads(src.aliases_json or "[]"))
    tgt.aliases_json = json.dumps(sorted(tgt_aliases), ensure_ascii=False)

    if src.notes and src.notes not in tgt.notes:
        tgt.notes = f"{tgt.notes}\n{src.notes}".strip()

    for win in session.exec(select(WinEntity)).all():
        pids = json.loads(win.person_ids_json or "[]")
        if req.source_id in pids:
            pids = [req.target_id if x == req.source_id else x for x in pids]
            win.person_ids_json = json.dumps(sorted(set(pids)))

    seen_rel_keys: set[tuple[int, int, Optional[str], str]] = set()
    for rel in session.exec(select(PersonRelationEntity)).all():
        a_id = req.target_id if rel.person_a_id == req.source_id else rel.person_a_id
        b_id = req.target_id if rel.person_b_id == req.source_id else rel.person_b_id
        if a_id == b_id:
            session.delete(rel)
            continue
        rel.person_a_id = min(a_id, b_id)
        rel.person_b_id = max(a_id, b_id)
        dedup_key = (rel.person_a_id, rel.person_b_id, rel.entry_date, rel.source)
        if dedup_key in seen_rel_keys:
            session.delete(rel)
        else:
            seen_rel_keys.add(dedup_key)

    session.delete(src)
    session.commit()
    return {"status": "merged", "target_id": req.target_id}


@router.delete("/people/{person_id}")
def delete_person(person_id: int, session: Session = Depends(get_session)):
    p = session.get(PersonEntity, person_id)
    if not p:
        raise HTTPException(status_code=404, detail="Person nicht gefunden.")
    for inter in session.exec(select(InteractionEntity).where(InteractionEntity.person_id == person_id)).all():
        session.delete(inter)
    for rel in session.exec(
        select(PersonRelationEntity).where(
            (PersonRelationEntity.person_a_id == person_id) | (PersonRelationEntity.person_b_id == person_id)
        )
    ).all():
        session.delete(rel)
    for win in session.exec(select(WinEntity)).all():
        pids = json.loads(win.person_ids_json or "[]")
        if person_id in pids:
            win.person_ids_json = json.dumps([x for x in pids if x != person_id])
    session.delete(p)
    session.commit()
    return {"status": "deleted", "person_id": person_id}


@router.get("/people/{person_id}/timeline")
def get_person_timeline(person_id: int, session: Session = Depends(get_session)):
    p = session.get(PersonEntity, person_id)
    if not p:
        raise HTTPException(status_code=404, detail="Person nicht gefunden.")
    inters = list(session.exec(select(InteractionEntity).where(InteractionEntity.person_id == person_id)).all())
    inters.sort(key=lambda x: x.entry_date, reverse=True)
    wins = [
        {"id": w.id, "title": w.title, "emoji": w.emoji, "win_date": w.win_date}
        for w in session.exec(select(WinEntity).where(WinEntity.pinned == True)).all()
        if person_id in json.loads(w.person_ids_json or "[]")
    ]
    return {
        "person": _serialize_person(p),
        "interactions": [
            {"id": i.id, "entry_date": i.entry_date, "kind": i.kind, "summary": i.summary, "vibe": i.vibe}
            for i in inters
        ],
        "wins": wins,
    }


# --- 5. Pinboard / Wins & Photos ---

def _serialize_win(w: WinEntity, photos: list[WinPhotoEntity], people_map: dict[int, PersonEntity], goals_map: dict[str, GoalEntity]) -> dict:
    p_ids = json.loads(w.person_ids_json or "[]")
    cover = next((ph for ph in photos if ph.id == w.cover_photo_id), None) or (photos[0] if photos else None)
    goal = goals_map.get(w.goal_id) if w.goal_id else None
    return {
        "id": w.id,
        "win_date": w.win_date,
        "title": w.title,
        "description": w.description,
        "category": w.category,
        "size": w.size,
        "emoji": w.emoji,
        "color": w.color,
        "goal_id": w.goal_id,
        "goal_title": goal.title if goal else None,
        "goal_emoji": goal.emoji if goal else None,
        "people": [
            {"id": pid, "name": people_map[pid].name, "color": people_map[pid].color}
            for pid in p_ids if pid in people_map
        ],
        "source": w.source,
        "quote": w.quote,
        "pinned": w.pinned,
        "is_favorite": w.is_favorite,
        "board_x": w.board_x,
        "board_y": w.board_y,
        "cover_photo_id": cover.id if cover else None,
        "cover_thumb_url": f"{settings.base_path_prefix}/api/media/{cover.thumb_path}" if cover else None,
        "photos": [
            {
                "id": ph.id,
                "url": f"{settings.base_path_prefix}/api/media/{ph.file_path}",
                "thumb_url": f"{settings.base_path_prefix}/api/media/{ph.thumb_path}",
                "width": ph.width,
                "height": ph.height,
                "caption": ph.caption,
                "sort_order": ph.sort_order,
            }
            for ph in sorted(photos, key=lambda x: (x.sort_order, x.id or 0))
        ],
    }


@router.get("/wins")
def list_wins(
    category: Optional[str] = None,
    month: Optional[str] = None,
    favorite_only: bool = False,
    q: Optional[str] = None,
    session: Session = Depends(get_session),
):
    wins = list(session.exec(select(WinEntity).where(WinEntity.pinned == True)).all())
    all_photos = list(session.exec(select(WinPhotoEntity)).all())
    photos_by_win: dict[int, list[WinPhotoEntity]] = {}
    for ph in all_photos:
        photos_by_win.setdefault(ph.win_id, []).append(ph)

    people_map = {p.id: p for p in session.exec(select(PersonEntity)).all()}
    goals_map = {g.goal_id: g for g in session.exec(select(GoalEntity)).all()}

    filtered = []
    for w in wins:
        if category and w.category != category:
            continue
        if month and not w.win_date.startswith(month):
            continue
        if favorite_only and not w.is_favorite:
            continue
        if q and q.lower() not in f"{w.title} {w.description} {w.quote}".lower():
            continue
        filtered.append(_serialize_win(w, photos_by_win.get(w.id or -1, []), people_map, goals_map))

    filtered.sort(key=lambda x: x["win_date"], reverse=True)
    current_year = date.today().strftime("%Y")
    current_month = date.today().strftime("%Y-%m")
    return {
        "wins": filtered,
        "stats": {
            "total": len(wins),
            "this_year": sum(1 for w in wins if w.win_date.startswith(current_year)),
            "this_month": sum(1 for w in wins if w.win_date.startswith(current_month)),
            "favorites": sum(1 for w in wins if w.is_favorite),
        },
    }


class WinPayload(BaseModel):
    win_date: Optional[str] = None
    title: str
    description: str = ""
    category: str = "Persönlich"
    size: str = "medium"
    emoji: str = "🏆"
    color: str = "amber"
    goal_id: Optional[str] = None
    person_ids: list[int] = []
    quote: str = ""
    is_favorite: bool = False
    source: str = "manual"


@router.post("/wins")
def create_win(payload: WinPayload, session: Session = Depends(get_session)):
    w = WinEntity(
        win_date=payload.win_date or date.today().isoformat(),
        title=payload.title.strip(),
        description=payload.description.strip(),
        category=payload.category,
        size=payload.size,
        emoji=payload.emoji or "🏆",
        color=payload.color or "amber",
        goal_id=payload.goal_id,
        person_ids_json=json.dumps(payload.person_ids),
        source=payload.source,
        quote=payload.quote.strip(),
        pinned=True,
        is_favorite=payload.is_favorite,
    )
    session.add(w)
    session.commit()
    session.refresh(w)
    people_map = {p.id: p for p in session.exec(select(PersonEntity)).all()}
    goals_map = {g.goal_id: g for g in session.exec(select(GoalEntity)).all()}
    return _serialize_win(w, [], people_map, goals_map)


class WinPatchPayload(BaseModel):
    win_date: Optional[str] = None
    title: Optional[str] = None
    description: Optional[str] = None
    category: Optional[str] = None
    size: Optional[str] = None
    emoji: Optional[str] = None
    color: Optional[str] = None
    quote: Optional[str] = None
    goal_id: Optional[str] = None
    person_ids: Optional[list[int]] = None
    is_favorite: Optional[bool] = None
    cover_photo_id: Optional[int] = None
    board_x: Optional[float] = None
    board_y: Optional[float] = None
    reset_position: bool = False


@router.post("/wins/assistant")
async def post_wins_assistant(
    text: Optional[str] = Form(None),
    audio_file: Optional[UploadFile] = File(None),
    audio_seconds: float = Form(0.0),
    session: Session = Depends(get_session),
):
    audio_bytes: Optional[bytes] = None
    audio_mime = "audio/webm"
    if audio_file is not None:
        audio_bytes = await audio_file.read()
        if audio_bytes:
            audio_mime = audio_file.content_type or "audio/webm"

    if not audio_bytes and not (text and text.strip()):
        raise HTTPException(status_code=400, detail="Bitte Text eingeben oder Sprachnotiz aufnehmen.")

    all_wins = list(session.exec(select(WinEntity).where(WinEntity.pinned == True)).all())
    all_wins.sort(key=lambda x: x.win_date, reverse=True)
    people_map = {p.id: p for p in session.exec(select(PersonEntity)).all()}
    goals_map = {g.goal_id: g for g in session.exec(select(GoalEntity)).all()}
    serialized_wins = [_serialize_win(w, [], people_map, goals_map) for w in all_wins]
    active_goals = [_serialize_goal(g) for g in goals_map.values() if g.is_active]
    people_list = [_serialize_person(p) for p in people_map.values()]

    try:
        result, warning = parse_win_command(
            wins=serialized_wins,
            goals=active_goals,
            people=people_list,
            session=session,
            text=text,
            audio_bytes=audio_bytes,
            audio_mime=audio_mime,
            audio_seconds=audio_seconds,
        )
    except BudgetExceededError as be:
        raise HTTPException(status_code=402, detail=str(be))
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))

    return {
        "transcript": result.transcript,
        "summary": result.summary,
        "actions": [a.model_dump() for a in result.actions],
        "warning": warning,
    }


class ApplyWinActionsRequest(BaseModel):
    actions: list[WinActionDraft] = []


@router.post("/wins/apply-actions")
def apply_win_actions(payload: ApplyWinActionsRequest, session: Session = Depends(get_session)):
    created_ids: list[int] = []
    updated_ids: list[int] = []
    deleted_ids: list[int] = []

    for act in payload.actions:
        if act.action == "create":
            title = act.title.strip()
            if not title:
                continue
            w = WinEntity(
                win_date=act.win_date or date.today().isoformat(),
                title=title,
                description=act.description.strip(),
                category=act.category or "Persönlich",
                size=act.size or "medium",
                emoji=act.emoji or "🏆",
                color=act.color or "amber",
                goal_id=act.goal_id or None,
                person_ids_json=json.dumps(act.person_ids or []),
                source="ai",
                quote=act.quote.strip(),
                pinned=True,
                is_favorite=bool(act.is_favorite),
            )
            session.add(w)
            session.commit()
            session.refresh(w)
            if w.id is not None:
                created_ids.append(w.id)
        elif act.action == "update" and act.win_id is not None:
            w = session.get(WinEntity, act.win_id)
            if not w:
                continue
            if act.win_date:
                w.win_date = act.win_date
            if act.title.strip():
                w.title = act.title.strip()
            if act.description is not None:
                w.description = act.description.strip()
            if act.category:
                w.category = act.category
            if act.size:
                w.size = act.size
            if act.emoji:
                w.emoji = act.emoji
            if act.color:
                w.color = act.color
            if act.quote is not None:
                w.quote = act.quote.strip()
            if act.goal_id is not None:
                w.goal_id = act.goal_id or None
            if act.is_favorite is not None:
                w.is_favorite = act.is_favorite
            session.commit()
            updated_ids.append(act.win_id)
        elif act.action == "delete" and act.win_id is not None:
            w = session.get(WinEntity, act.win_id)
            if not w:
                continue
            for ph in session.exec(select(WinPhotoEntity).where(WinPhotoEntity.win_id == act.win_id)).all():
                delete_media_file(ph.file_path)
                delete_media_file(ph.thumb_path)
                session.delete(ph)
            session.delete(w)
            session.commit()
            deleted_ids.append(act.win_id)

    return {
        "status": "ok",
        "created_win_ids": created_ids,
        "updated_win_ids": updated_ids,
        "deleted_win_ids": deleted_ids,
    }


@router.patch("/wins/{win_id}")
def update_win(win_id: int, payload: WinPatchPayload, session: Session = Depends(get_session)):
    w = session.get(WinEntity, win_id)
    if not w:
        raise HTTPException(status_code=404, detail="Win nicht gefunden.")
    for field in ("win_date", "title", "description", "category", "size", "emoji", "color", "quote", "is_favorite", "cover_photo_id"):
        val = getattr(payload, field)
        if val is not None:
            setattr(w, field, val)
    if payload.reset_position:
        w.board_x = None
        w.board_y = None
    else:
        if payload.board_x is not None:
            w.board_x = float(payload.board_x)
        if payload.board_y is not None:
            w.board_y = float(payload.board_y)
    if "goal_id" in payload.model_fields_set:
        w.goal_id = payload.goal_id or None
    if payload.person_ids is not None:
        w.person_ids_json = json.dumps(payload.person_ids)
    session.commit()
    session.refresh(w)
    photos = list(session.exec(select(WinPhotoEntity).where(WinPhotoEntity.win_id == win_id)).all())
    people_map = {p.id: p for p in session.exec(select(PersonEntity)).all()}
    goals_map = {g.goal_id: g for g in session.exec(select(GoalEntity)).all()}
    return _serialize_win(w, photos, people_map, goals_map)


class WinPositionItem(BaseModel):
    id: int
    board_x: Optional[float] = None
    board_y: Optional[float] = None


class WinPositionsBatchPayload(BaseModel):
    positions: list[WinPositionItem] = []


@router.post("/wins/positions")
def batch_update_win_positions(payload: WinPositionsBatchPayload, session: Session = Depends(get_session)):
    updated = 0
    for item in payload.positions:
        w = session.get(WinEntity, item.id)
        if not w:
            continue
        w.board_x = float(item.board_x) if item.board_x is not None else None
        w.board_y = float(item.board_y) if item.board_y is not None else None
        updated += 1
    session.commit()
    return {"status": "ok", "updated": updated}


@router.delete("/wins/{win_id}")
def delete_win(win_id: int, session: Session = Depends(get_session)):
    w = session.get(WinEntity, win_id)
    if not w:
        raise HTTPException(status_code=404, detail="Win nicht gefunden.")
    for ph in session.exec(select(WinPhotoEntity).where(WinPhotoEntity.win_id == win_id)).all():
        delete_media_file(ph.file_path)
        delete_media_file(ph.thumb_path)
        session.delete(ph)
    session.delete(w)
    session.commit()
    return {"status": "deleted", "win_id": win_id}


@router.post("/wins/{win_id}/photos")
async def upload_win_photo(
    win_id: int,
    file: UploadFile = File(...),
    caption: str = Form(""),
    session: Session = Depends(get_session),
):
    w = session.get(WinEntity, win_id)
    if not w:
        raise HTTPException(status_code=404, detail="Win nicht gefunden.")
    img_bytes = await file.read()
    if not img_bytes:
        raise HTTPException(status_code=400, detail="Leere Bilddatei.")
    try:
        saved = save_win_photo(img_bytes, w.win_date)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=422, detail=f"Bild konnte nicht verarbeitet werden: {e}")

    existing_count = len(list(session.exec(select(WinPhotoEntity).where(WinPhotoEntity.win_id == win_id)).all()))
    ph = WinPhotoEntity(
        win_id=win_id,
        file_path=saved["file_path"],
        thumb_path=saved["thumb_path"],
        width=saved["width"],
        height=saved["height"],
        caption=caption.strip(),
        sort_order=existing_count,
    )
    session.add(ph)
    session.commit()
    session.refresh(ph)
    if w.cover_photo_id is None:
        w.cover_photo_id = ph.id
        session.commit()

    return {
        "id": ph.id,
        "url": f"{settings.base_path_prefix}/api/media/{ph.file_path}",
        "thumb_url": f"{settings.base_path_prefix}/api/media/{ph.thumb_path}",
        "width": ph.width,
        "height": ph.height,
        "caption": ph.caption,
    }


@router.delete("/wins/{win_id}/photos/{photo_id}")
def delete_win_photo(win_id: int, photo_id: int, session: Session = Depends(get_session)):
    ph = session.get(WinPhotoEntity, photo_id)
    if not ph or ph.win_id != win_id:
        raise HTTPException(status_code=404, detail="Foto nicht gefunden.")
    delete_media_file(ph.file_path)
    delete_media_file(ph.thumb_path)
    w = session.get(WinEntity, win_id)
    if w and w.cover_photo_id == photo_id:
        w.cover_photo_id = None
    session.delete(ph)
    session.commit()
    return {"status": "deleted", "photo_id": photo_id}


@router.get("/media/{rel_path:path}")
def serve_media(rel_path: str):
    try:
        target = resolve_media_path(rel_path)
    except ValueError:
        raise HTTPException(status_code=403, detail="Zugriff verweigert.")
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="Datei nicht gefunden.")
    return FileResponse(target)


@router.get("/search")
def global_quick_search(q: str = "", limit: int = 5, session: Session = Depends(get_session)):
    """Fast local SQLite search across entries, kanban cards, people, goals, and wins (excludes PIN-protected vault)."""
    term = (q or "").strip().lower()
    if len(term) < 2:
        return {"query": q, "results": []}
    cap = max(1, min(10, int(limit or 5)))
    results: list[dict[str, Any]] = []

    # 1. Diary entries
    entries = list(session.exec(select(EntryEntity).where(EntryEntity.status == "confirmed")).all())
    entries.sort(key=lambda e: e.entry_date, reverse=True)
    e_hits = 0
    for e in entries:
        hay = f"{e.title or ''} {e.prose or ''} {e.entry_date or ''}".lower()
        if term in hay:
            snippet = (e.prose or "").strip().replace("\n", " ")[:90]
            results.append({
                "type": "entry",
                "emoji": "📅",
                "title": e.title or e.entry_date,
                "subtitle": f"{e.entry_date} · {snippet}" if snippet else e.entry_date,
                "to": {"path": "/", "query": {"date": e.entry_date}},
            })
            e_hits += 1
            if e_hits >= cap:
                break

    # 2. Kanban cards
    cards = list(session.exec(select(KanbanCardEntity)).all())
    c_hits = 0
    for c in cards:
        hay = f"{c.title or ''} {c.description or ''}".lower()
        if term in hay:
            status_label = {"todo": "Todo", "in_progress": "In Arbeit", "done": "Erledigt"}.get(c.status, c.status)
            results.append({
                "type": "kanban",
                "emoji": "🗂️",
                "title": c.title,
                "subtitle": f"Kanban · {status_label}",
                "to": "/kanban",
            })
            c_hits += 1
            if c_hits >= cap:
                break

    # 3. People
    people = list(session.exec(select(PersonEntity)).all())
    p_hits = 0
    for p in people:
        hay = f"{p.name or ''} {p.aliases_json or ''} {p.notes or ''} {p.circle or ''}".lower()
        if term in hay:
            results.append({
                "type": "person",
                "emoji": "👤",
                "title": p.name,
                "subtitle": p.circle or "Mensch",
                "to": "/people",
            })
            p_hits += 1
            if p_hits >= cap:
                break

    # 4. Goals
    goals = list(session.exec(select(GoalEntity).where(GoalEntity.is_active == True)).all())
    g_hits = 0
    for g in goals:
        hay = f"{g.title or ''} {g.category or ''} {g.aliases_json or ''}".lower()
        if term in hay:
            results.append({
                "type": "goal",
                "emoji": g.emoji or "🎯",
                "title": g.title,
                "subtitle": f"Ziel · {g.category}",
                "to": "/goals",
            })
            g_hits += 1
            if g_hits >= cap:
                break

    # 5. Wins
    wins = list(session.exec(select(WinEntity).where(WinEntity.pinned == True)).all())
    wins.sort(key=lambda w: w.win_date or "", reverse=True)
    w_hits = 0
    for w in wins:
        hay = f"{w.title or ''} {w.quote or ''} {w.description or ''}".lower()
        if term in hay:
            results.append({
                "type": "win",
                "emoji": w.emoji or "🏆",
                "title": w.title,
                "subtitle": f"Pinnwand · {w.win_date}",
                "to": "/wins",
            })
            w_hits += 1
            if w_hits >= cap:
                break

    # 6. Notes
    notes = list(session.exec(select(NoteEntity)).all())
    notes.sort(key=lambda n: (not n.is_pinned, -(n.updated_at.timestamp() if n.updated_at else 0)))
    n_hits = 0
    for n in notes:
        hay = f"{n.title or ''} {n.content or ''} {n.tags_json or ''}".lower()
        if term in hay:
            snippet = (n.content or "").strip().replace("\n", " ")[:90]
            results.append({
                "type": "note",
                "emoji": "📝",
                "title": n.title or (snippet[:45] if snippet else "Notiz"),
                "subtitle": snippet if n.title and snippet else "Notiz",
                "to": {"path": "/notes", "query": {"id": str(n.id)}},
            })
            n_hits += 1
            if n_hits >= cap:
                break

    return {"query": q, "results": results}


# --- 6. Review, Insights & Usage ---

@router.get("/review/week")
def get_week_review(week: Optional[str] = None, session: Session = Depends(get_session)):
    return get_or_generate_week_review(session, week, force_refresh=False)


@router.post("/review/week/refresh")
def refresh_week_review(week: Optional[str] = None, session: Session = Depends(get_session)):
    return get_or_generate_week_review(session, week, force_refresh=True)


@router.get("/review/month")
def get_month_review(month: Optional[str] = None, session: Session = Depends(get_session)):
    return get_or_generate_month_review(session, month, force_refresh=False)


@router.post("/review/month/refresh")
def refresh_month_review(month: Optional[str] = None, session: Session = Depends(get_session)):
    return get_or_generate_month_review(session, month, force_refresh=True)


@router.get("/insights")
def get_insights(session: Session = Depends(get_session)):
    return compute_what_helps_me(session)


class ChatTurn(BaseModel):
    role: str = "user"
    content: str = ""


class ChatRequest(BaseModel):
    message: str
    history: list[ChatTurn] = Field(default_factory=list)


@router.get("/chat/status")
def chat_status(session: Session = Depends(get_session)):
    return get_chat_status(session)


@router.post("/chat")
def post_chat(payload: ChatRequest, session: Session = Depends(get_session)):
    msg = (payload.message or "").strip()
    if not msg:
        raise HTTPException(status_code=400, detail="Bitte gib eine Frage ein.")
    try:
        return answer_chat_question(
            session=session,
            message=msg,
            history=[m.model_dump() for m in payload.history],
        )
    except BudgetExceededError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/on-this-day")
def get_memory_card(session: Session = Depends(get_session)):
    return {"memory": get_on_this_day(session)}


@router.get("/usage")
def get_usage(month: Optional[str] = None, session: Session = Depends(get_session)):
    return get_monthly_usage(session, month)


@router.post("/system/clear-demo")
def trigger_clear_demo(session: Session = Depends(get_session)):
    from scripts.seed_data import purge_demo_data
    removed = purge_demo_data(session)
    return {"status": "ok", "removed": removed, "message": "Demo-Testdaten entfernt."}


@router.post("/system/reset")
def trigger_reset_all(session: Session = Depends(get_session)):
    from scripts.seed_data import reset_all_data
    reset_all_data(session)
    return {"status": "ok", "message": "Alle Daten wurden vollständig zurückgesetzt."}


@router.post("/system/seed")
def trigger_seed(session: Session = Depends(get_session)):
    from scripts.seed_data import seed_demo_data
    seed_demo_data(reset=True)
    return {"status": "ok", "message": "Demo-Daten (6 Wochen, Ziele, Personen, Wins) neu generiert."}


# --- 7. Kanban Board (Trello Migration & Daily Done Tracking) ---

DEFAULT_KANBAN_LABELS = [
    ("IT-Sec", "#eab308"),
    ("Mobile Comp", "#10b981"),
    ("Software Engineering", "#ec4899"),
    ("Privat", "#3b82f6"),
    ("PTP", "#a855f7"),
    ("Cloud & Virt", "#f97316"),
    ("Comp. Intelligence", "#f59e0b"),
    ("Bachelor", "#ef4444"),
]


def _ensure_default_kanban_labels(session: Session) -> list[KanbanLabelEntity]:
    settings_row = _get_or_create_kanban_settings(session)
    labels = list(session.exec(select(KanbanLabelEntity)).all())
    if not labels and not settings_row.labels_initialized:
        for idx, (name, color) in enumerate(DEFAULT_KANBAN_LABELS):
            lbl = KanbanLabelEntity(name=name, color=color, sort_order=idx)
            session.add(lbl)
        settings_row.labels_initialized = True
        session.add(settings_row)
        session.commit()
        labels = list(session.exec(select(KanbanLabelEntity)).all())
    elif labels and not settings_row.labels_initialized:
        settings_row.labels_initialized = True
        session.add(settings_row)
        session.commit()
    labels.sort(key=lambda l: (l.sort_order, l.id or 0))
    return labels


DEFAULT_KANBAN_DURATION_OPTIONS = [0.5, 1.0, 2.5]
DEFAULT_KANBAN_DURATION_HOURS = 1.0


def _normalize_duration_hours(value: Optional[float], fallback: float = DEFAULT_KANBAN_DURATION_HOURS) -> float:
    if value is None:
        return round(float(fallback), 2)
    try:
        num = float(value)
    except (TypeError, ValueError):
        return round(float(fallback), 2)
    if num <= 0:
        return round(float(fallback), 2)
    return round(max(0.25, min(24.0, num)), 2)


def _get_or_create_kanban_settings(session: Session) -> KanbanSettingsEntity:
    row = session.get(KanbanSettingsEntity, 1)
    if not row:
        row = KanbanSettingsEntity(
            id=1,
            default_duration_hours=DEFAULT_KANBAN_DURATION_HOURS,
            duration_options_json=json.dumps(DEFAULT_KANBAN_DURATION_OPTIONS),
        )
        session.add(row)
        session.commit()
        session.refresh(row)
    return row


def _serialize_kanban_settings(row: KanbanSettingsEntity) -> dict:
    try:
        raw_opts = json.loads(row.duration_options_json or "[]")
    except Exception:
        raw_opts = []
    options: list[float] = []
    for item in raw_opts:
        norm = _normalize_duration_hours(item, fallback=0.0)
        if norm > 0 and norm not in options:
            options.append(norm)
    if len(options) < 3:
        for fallback_opt in DEFAULT_KANBAN_DURATION_OPTIONS:
            if fallback_opt not in options:
                options.append(fallback_opt)
            if len(options) >= 3:
                break
    options = options[:5]
    default_h = _normalize_duration_hours(row.default_duration_hours, DEFAULT_KANBAN_DURATION_HOURS)
    if default_h not in options:
        default_h = options[1] if len(options) > 1 else options[0]
    return {
        "default_duration_hours": default_h,
        "duration_options": options,
    }


def _serialize_kanban_label(lbl: KanbanLabelEntity) -> dict:
    return {"id": lbl.id, "name": lbl.name, "color": lbl.color, "sort_order": lbl.sort_order}


def _serialize_kanban_card(c: KanbanCardEntity, labels_map: dict[int, KanbanLabelEntity]) -> dict:
    lbl = labels_map.get(c.label_id) if c.label_id else None
    return {
        "id": c.id,
        "title": c.title,
        "description": c.description,
        "status": c.status,
        "label_id": c.label_id,
        "label_name": lbl.name if lbl else None,
        "label_color": lbl.color if lbl else "#64748b",
        "duration_hours": _normalize_duration_hours(c.duration_hours, DEFAULT_KANBAN_DURATION_HOURS),
        "position": c.position,
        "done_date": c.done_date,
        "cloned_from_id": c.cloned_from_id,
    }


def _apply_status_transition(
    session: Session,
    card: KanbanCardEntity,
    new_status: str,
    done_date: Optional[str] = None,
    auto_clone: bool = True,
) -> Optional[KanbanCardEntity]:
    """Handles done_date assignment and auto-cloning into Todo when moving to 'done'."""
    prev_status = card.status
    card.status = new_status
    cloned: Optional[KanbanCardEntity] = None

    if new_status == "done" and prev_status != "done":
        card.done_date = done_date or date.today().isoformat()
        if auto_clone:
            todo_cards = list(session.exec(select(KanbanCardEntity).where(KanbanCardEntity.status == "todo")).all())
            next_pos = max((c.position for c in todo_cards), default=-1) + 1
            base_title = (card.title or "").strip()
            if base_title.lower().startswith("nächster schritt:"):
                clone_title = base_title
            else:
                clone_title = f"Nächster Schritt: {base_title}" if base_title else "Nächster Schritt"
            cloned = KanbanCardEntity(
                title=clone_title[:160],
                description="",
                status="todo",
                label_id=card.label_id,
                duration_hours=_normalize_duration_hours(card.duration_hours, DEFAULT_KANBAN_DURATION_HOURS),
                position=next_pos,
                cloned_from_id=card.id,
            )
            session.add(cloned)
    elif new_status == "done" and done_date:
        card.done_date = done_date
    elif new_status != "done" and prev_status == "done":
        card.done_date = None

    return cloned


def _load_open_kanban_tasks_and_labels(session: Session) -> tuple[list[dict], list[dict]]:
    labels = _ensure_default_kanban_labels(session)
    labels_map = {l.id: l.name for l in labels}
    open_cards = list(
        session.exec(
            select(KanbanCardEntity).where(KanbanCardEntity.status.in_(["todo", "in_progress"]))
        ).all()
    )
    open_cards.sort(key=lambda c: (c.position, c.id or 0))
    tasks = [
        {
            "id": c.id,
            "title": c.title,
            "status": c.status,
            "label_id": c.label_id,
            "label_name": labels_map.get(c.label_id) if c.label_id else None,
            "duration_hours": _normalize_duration_hours(c.duration_hours, DEFAULT_KANBAN_DURATION_HOURS),
        }
        for c in open_cards[:50]
    ]
    lbl_list = [{"id": l.id, "name": l.name} for l in labels]
    return tasks, lbl_list


def _apply_kanban_actions(
    session: Session,
    actions: list[KanbanActionDraft | KanbanActionSuggestion],
    default_done_date: Optional[str] = None,
) -> dict[str, int]:
    created = 0
    moved = 0
    updated = 0
    deleted = 0
    now_dt = _utc_now()
    done_dt = default_done_date or date.today().isoformat()
    ksettings = _serialize_kanban_settings(_get_or_create_kanban_settings(session))
    default_duration = ksettings["default_duration_hours"]

    for act in actions:
        act_type = act.action
        target_status = act.status if act.status in ("todo", "in_progress", "done") else "todo"
        act_duration = getattr(act, "duration_hours", None)

        if act_type == "create":
            title = (act.title or "").strip()
            if not title:
                continue
            col_cards = list(
                session.exec(select(KanbanCardEntity).where(KanbanCardEntity.status == target_status)).all()
            )
            next_pos = max((c.position for c in col_cards), default=-1) + 1
            card = KanbanCardEntity(
                title=title[:180],
                description=(act.description or "").strip(),
                status=target_status,
                label_id=act.label_id,
                duration_hours=_normalize_duration_hours(act_duration, default_duration),
                position=next_pos,
                done_date=done_dt if target_status == "done" else None,
                created_at=now_dt,
                updated_at=now_dt,
            )
            session.add(card)
            created += 1

        elif act_type in ("move", "update") and act.card_id:
            card = session.get(KanbanCardEntity, act.card_id)
            if not card:
                continue
            if (act.title or "").strip():
                card.title = act.title.strip()[:180]
            if (act.description or "").strip():
                card.description = act.description.strip()
            if act.label_id is not None:
                card.label_id = act.label_id
            if act_duration is not None:
                card.duration_hours = _normalize_duration_hours(act_duration, default_duration)
            if card.status != target_status:
                col_cards = list(
                    session.exec(select(KanbanCardEntity).where(KanbanCardEntity.status == target_status)).all()
                )
                card.position = max((c.position for c in col_cards), default=-1) + 1
                _apply_status_transition(
                    session,
                    card,
                    target_status,
                    done_date=done_dt,
                    auto_clone=False,
                )
                moved += 1
            else:
                updated += 1
            card.updated_at = now_dt

        elif act_type == "delete" and act.card_id:
            card = session.get(KanbanCardEntity, act.card_id)
            if card:
                session.delete(card)
                deleted += 1

    return {"created": created, "moved": moved, "updated": updated, "deleted": deleted}


@router.get("/kanban/board")
def get_kanban_board(session: Session = Depends(get_session)):
    labels = _ensure_default_kanban_labels(session)
    labels_map = {l.id: l for l in labels}
    settings_row = _get_or_create_kanban_settings(session)
    cards = list(session.exec(select(KanbanCardEntity)).all())
    cards.sort(key=lambda c: (c.position, c.id or 0))
    today_str = date.today().isoformat()
    done_today_cards = [c for c in cards if c.status == "done" and c.done_date == today_str]
    done_today_count = len(done_today_cards)
    done_today_hours = round(
        sum(_normalize_duration_hours(c.duration_hours, DEFAULT_KANBAN_DURATION_HOURS) for c in done_today_cards),
        2,
    )
    archived_done_count = sum(1 for c in cards if c.status == "done" and c.done_date != today_str)
    return {
        "today": today_str,
        "labels": [_serialize_kanban_label(l) for l in labels],
        "cards": [_serialize_kanban_card(c, labels_map) for c in cards],
        "done_today_count": done_today_count,
        "done_today_hours": done_today_hours,
        "archived_done_count": archived_done_count,
        "duration_settings": _serialize_kanban_settings(settings_row),
    }


class KanbanSettingsUpdate(BaseModel):
    default_duration_hours: float = Field(default=1.0, ge=0.25, le=24.0)
    duration_options: list[float] = Field(default_factory=lambda: [0.5, 1.0, 2.5])


@router.patch("/kanban/settings")
def update_kanban_settings(payload: KanbanSettingsUpdate, session: Session = Depends(get_session)):
    options: list[float] = []
    for raw in payload.duration_options:
        norm = _normalize_duration_hours(raw, fallback=0.0)
        if norm > 0 and norm not in options:
            options.append(norm)
    if len(options) < 2:
        raise HTTPException(status_code=400, detail="Bitte mindestens 2 unterschiedliche Zeit-Optionen angeben.")
    options = options[:5]

    default_h = _normalize_duration_hours(payload.default_duration_hours, options[0])
    if default_h not in options:
        options.append(default_h)
        options = options[:5]

    row = _get_or_create_kanban_settings(session)
    row.default_duration_hours = default_h
    row.duration_options_json = json.dumps(options)
    row.updated_at = _utc_now()
    session.add(row)
    session.commit()
    session.refresh(row)
    return _serialize_kanban_settings(row)


@router.post("/kanban/assistant")
async def post_kanban_assistant(
    text: Optional[str] = Form(None),
    audio_file: Optional[UploadFile] = File(None),
    audio_seconds: float = Form(0.0),
    session: Session = Depends(get_session),
):
    audio_bytes: Optional[bytes] = None
    audio_mime = "audio/webm"
    if audio_file is not None:
        audio_bytes = await audio_file.read()
        if audio_bytes:
            audio_mime = audio_file.content_type or "audio/webm"

    if not audio_bytes and not (text and text.strip()):
        raise HTTPException(status_code=400, detail="Bitte Text eingeben oder Sprachnotiz aufnehmen.")

    labels = _ensure_default_kanban_labels(session)
    labels_map = {l.id: l for l in labels}
    cards = list(session.exec(select(KanbanCardEntity)).all())
    cards.sort(key=lambda c: (c.position, c.id or 0))
    serialized_cards = [_serialize_kanban_card(c, labels_map) for c in cards]
    serialized_labels = [_serialize_kanban_label(l) for l in labels]

    try:
        result, warning = parse_kanban_command(
            cards=serialized_cards,
            labels=serialized_labels,
            session=session,
            text=text,
            audio_bytes=audio_bytes,
            audio_mime=audio_mime,
            audio_seconds=audio_seconds,
        )
    except BudgetExceededError as be:
        raise HTTPException(status_code=402, detail=str(be))
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))

    return {
        "transcript": result.transcript,
        "summary": result.summary,
        "actions": [a.model_dump() for a in result.actions],
        "warning": warning,
    }


class ApplyKanbanActionsRequest(BaseModel):
    actions: list[KanbanActionDraft] = []


@router.post("/kanban/apply-actions")
def apply_kanban_actions(payload: ApplyKanbanActionsRequest, session: Session = Depends(get_session)):
    counts = _apply_kanban_actions(session, payload.actions)
    session.commit()
    return {"status": "ok", **counts}


@router.get("/kanban/done-by-date")
def get_kanban_done_by_date(date_str: Optional[str] = None, session: Session = Depends(get_session)):
    target = date_str or date.today().isoformat()
    return {"date": target, "tasks": _get_done_tasks_for_date(session, target)}


class KanbanLabelCreate(BaseModel):
    name: str
    color: str = "#38bdf8"


@router.post("/kanban/labels")
def create_kanban_label(payload: KanbanLabelCreate, session: Session = Depends(get_session)):
    labels = _ensure_default_kanban_labels(session)
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Label-Name darf nicht leer sein.")
    lbl = KanbanLabelEntity(name=name, color=payload.color or "#38bdf8", sort_order=len(labels))
    session.add(lbl)
    session.commit()
    session.refresh(lbl)
    return _serialize_kanban_label(lbl)


class KanbanLabelUpdate(BaseModel):
    name: Optional[str] = None
    color: Optional[str] = None


@router.patch("/kanban/labels/{label_id}")
def update_kanban_label(label_id: int, payload: KanbanLabelUpdate, session: Session = Depends(get_session)):
    lbl = session.get(KanbanLabelEntity, label_id)
    if not lbl:
        raise HTTPException(status_code=404, detail="Label nicht gefunden.")
    if payload.name is not None:
        name = payload.name.strip()
        if not name:
            raise HTTPException(status_code=400, detail="Label-Name darf nicht leer sein.")
        lbl.name = name
    if payload.color is not None and payload.color.strip():
        lbl.color = payload.color.strip()
    session.add(lbl)
    session.commit()
    session.refresh(lbl)
    return _serialize_kanban_label(lbl)


@router.delete("/kanban/labels/{label_id}")
def delete_kanban_label(label_id: int, session: Session = Depends(get_session)):
    lbl = session.get(KanbanLabelEntity, label_id)
    if not lbl:
        raise HTTPException(status_code=404, detail="Label nicht gefunden.")
    for c in session.exec(select(KanbanCardEntity).where(KanbanCardEntity.label_id == label_id)).all():
        c.label_id = None
    session.delete(lbl)
    session.commit()
    return {"status": "deleted"}


class KanbanCardCreate(BaseModel):
    title: str
    description: str = ""
    status: str = "todo"
    label_id: Optional[int] = None
    duration_hours: Optional[float] = Field(default=None, ge=0.25, le=24.0)
    cloned_from_id: Optional[int] = None


@router.post("/kanban/cards")
def create_kanban_card(payload: KanbanCardCreate, session: Session = Depends(get_session)):
    _ensure_default_kanban_labels(session)
    ksettings = _serialize_kanban_settings(_get_or_create_kanban_settings(session))
    status = payload.status if payload.status in ("todo", "in_progress", "done") else "todo"
    existing_in_col = list(session.exec(select(KanbanCardEntity).where(KanbanCardEntity.status == status)).all())
    next_pos = max((c.position for c in existing_in_col), default=-1) + 1
    card = KanbanCardEntity(
        title=payload.title.strip() or "Neue Aufgabe",
        description=payload.description.strip(),
        status=status,
        label_id=payload.label_id,
        duration_hours=_normalize_duration_hours(payload.duration_hours, ksettings["default_duration_hours"]),
        position=next_pos,
        done_date=date.today().isoformat() if status == "done" else None,
        cloned_from_id=payload.cloned_from_id,
    )
    session.add(card)
    session.commit()
    session.refresh(card)
    labels_map = {l.id: l for l in session.exec(select(KanbanLabelEntity)).all()}
    return _serialize_kanban_card(card, labels_map)


class KanbanCardUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    status: Optional[str] = None
    label_id: Optional[int] = None
    duration_hours: Optional[float] = Field(default=None, ge=0.25, le=24.0)
    position: Optional[int] = None
    done_date: Optional[str] = None
    auto_clone: bool = True


@router.patch("/kanban/cards/{card_id}")
def update_kanban_card(card_id: int, payload: KanbanCardUpdate, session: Session = Depends(get_session)):
    card = session.get(KanbanCardEntity, card_id)
    if not card:
        raise HTTPException(status_code=404, detail="Karte nicht gefunden.")

    if payload.title is not None:
        card.title = payload.title.strip() or card.title
    if payload.description is not None:
        card.description = payload.description.strip()
    if "label_id" in payload.model_fields_set:
        card.label_id = payload.label_id
    if payload.duration_hours is not None:
        card.duration_hours = _normalize_duration_hours(payload.duration_hours, card.duration_hours or DEFAULT_KANBAN_DURATION_HOURS)
    if payload.position is not None:
        card.position = payload.position

    cloned: Optional[KanbanCardEntity] = None
    if payload.status is not None and payload.status in ("todo", "in_progress", "done"):
        cloned = _apply_status_transition(
            session, card, payload.status, done_date=payload.done_date, auto_clone=payload.auto_clone
        )
    elif payload.done_date is not None and card.status == "done":
        card.done_date = payload.done_date

    card.updated_at = _utc_now()
    session.commit()
    session.refresh(card)
    if cloned:
        session.refresh(cloned)

    labels_map = {l.id: l for l in session.exec(select(KanbanLabelEntity)).all()}
    return {
        "card": _serialize_kanban_card(card, labels_map),
        "cloned_card": _serialize_kanban_card(cloned, labels_map) if cloned else None,
    }


class KanbanReorderItem(BaseModel):
    id: int
    status: str
    position: int


class KanbanReorderRequest(BaseModel):
    updates: list[KanbanReorderItem]
    auto_clone: bool = True


@router.post("/kanban/cards/reorder")
def reorder_kanban_cards(payload: KanbanReorderRequest, session: Session = Depends(get_session)):
    cloned_cards: list[KanbanCardEntity] = []
    for item in payload.updates:
        card = session.get(KanbanCardEntity, item.id)
        if not card:
            continue
        card.position = item.position
        if item.status in ("todo", "in_progress", "done"):
            cloned = _apply_status_transition(session, card, item.status, auto_clone=payload.auto_clone)
            if cloned:
                cloned_cards.append(cloned)
        card.updated_at = _utc_now()

    session.commit()
    for c in cloned_cards:
        session.refresh(c)

    labels_map = {l.id: l for l in session.exec(select(KanbanLabelEntity)).all()}
    return {
        "status": "ok",
        "cloned_cards": [_serialize_kanban_card(c, labels_map) for c in cloned_cards],
    }


@router.delete("/kanban/cards/{card_id}")
def delete_kanban_card(card_id: int, session: Session = Depends(get_session)):
    card = session.get(KanbanCardEntity, card_id)
    if not card:
        raise HTTPException(status_code=404, detail="Karte nicht gefunden.")
    session.delete(card)
    session.commit()
    return {"status": "deleted"}


@router.post("/kanban/import-trello")
def import_trello_json(payload: dict[str, Any], session: Session = Depends(get_session)):
    """Imports lists, labels and open cards from a Trello board JSON export."""
    labels = _ensure_default_kanban_labels(session)
    labels_by_name = {l.name.lower(): l for l in labels}

    trello_color_hex = {
        "yellow": "#eab308",
        "green": "#10b981",
        "pink": "#ec4899",
        "blue": "#3b82f6",
        "purple": "#a855f7",
        "orange": "#f97316",
        "red": "#ef4444",
        "sky": "#38bdf8",
        "lime": "#84cc16",
        "black": "#64748b",
    }

    trello_label_map: dict[str, int] = {}
    for tl in payload.get("labels", []):
        name = (tl.get("name") or "").strip()
        if not name:
            continue
        existing_lbl = labels_by_name.get(name.lower())
        if not existing_lbl:
            raw_col = (tl.get("color") or "").split("_")[0]
            existing_lbl = KanbanLabelEntity(
                name=name,
                color=trello_color_hex.get(raw_col, "#38bdf8"),
                sort_order=len(labels_by_name),
            )
            session.add(existing_lbl)
            session.commit()
            session.refresh(existing_lbl)
            labels_by_name[name.lower()] = existing_lbl
        trello_label_map[tl["id"]] = existing_lbl.id

    list_status_map: dict[str, str] = {}
    for lst in payload.get("lists", []):
        if lst.get("closed"):
            continue
        lname = (lst.get("name") or "").lower()
        if "done" in lname or "erledigt" in lname:
            list_status_map[lst["id"]] = "done"
        elif "progress" in lname or "arbeit" in lname:
            list_status_map[lst["id"]] = "in_progress"
        else:
            list_status_map[lst["id"]] = "todo"

    imported = 0
    for idx, tc in enumerate(payload.get("cards", [])):
        if tc.get("closed"):
            continue
        status = list_status_map.get(tc.get("idList", ""), "todo")
        lbl_id = None
        for lid in tc.get("idLabels", []):
            if lid in trello_label_map:
                lbl_id = trello_label_map[lid]
                break
        card = KanbanCardEntity(
            title=(tc.get("name") or "Ohne Titel").strip()[:160],
            description=(tc.get("desc") or "").strip(),
            status=status,
            label_id=lbl_id,
            position=idx,
            done_date=date.today().isoformat() if status == "done" else None,
        )
        session.add(card)
        imported += 1

    session.commit()
    return {"status": "ok", "imported_cards": imported}


# --- 8. openGym Training Integration (Read-Only) ---

@router.get("/opengym/status")
def get_opengym_status():
    return opengym.get_status()


@router.get("/opengym/workouts")
def get_opengym_workouts(
    date: Optional[str] = None,
    start: Optional[str] = None,
    end: Optional[str] = None,
    month: Optional[str] = None,
):
    if date:
        return {"workouts": opengym.get_workouts_for_date(date), "bodyweight": opengym.get_bodyweight_for_date(date)}
    if start and end:
        return {"workouts": opengym.get_workouts_in_range(start, end)}
    if month:
        by_date = opengym.get_workouts_by_month(month)
        flat = [w for d in sorted(by_date.keys()) for w in by_date[d]]
        return {"workouts": flat}
    return {"workouts": opengym.get_workouts_in_range("1900-01-01", "2999-12-31")}


@router.get("/opengym/summary")
def get_opengym_summary():
    return opengym.get_overall_summary()


# --- 9. Gemini Live Real-Time Voice Coach ---

@router.websocket("/live/ws")
async def live_coach_ws(websocket: WebSocket, entry_date: Optional[str] = None):
    """Bidirectional WebSocket relay between browser PCM audio and Gemini Live API."""
    await websocket.accept()
    target_date = entry_date or date.today().isoformat()

    with Session(engine) as session:
        try:
            check_budget(session, "live_coach")
        except BudgetExceededError as be:
            await websocket.send_json({"type": "error", "message": str(be)})
            await websocket.close(code=1008)
            return

        client = get_gemini_client()
        if client is None or types is None:
            await websocket.send_json({"type": "error", "message": "GEMINI_API_KEY ist nicht konfiguriert."})
            await websocket.close(code=1008)
            return

        goals = [g.title for g in session.exec(select(GoalEntity).where(GoalEntity.is_active == True)).all()]
        open_tasks, _ = _load_open_kanban_tasks_and_labels(session)
        todo_titles = [t["title"] for t in open_tasks[:10]]
        recent_entries = [
            f"{e.entry_date}: {e.title}"
            for e in sorted(
                session.exec(select(EntryEntity).where(EntryEntity.status == "confirmed")).all(),
                key=lambda x: x.entry_date,
                reverse=True,
            )[:5]
        ]

    workouts = opengym.get_workouts_for_date(target_date)
    workout_note = ", ".join(w.get("name", "Training") for w in workouts) if workouts else ""

    sys_prompt = (
        "Du bist ein einfühlsamer, lockerer und klarer Sprach-Coach in 'PulseJournal' auf Deutsch.\n"
        "Du führst ein kurzes, natürliches Gespräch über den gesamten Tag, Gedanken, Gefühle, Alltag, Ziele, Kontakte und Todos "
        "(NICHT nur über Sport – Sport nur aufgreifen, wenn es passt oder der Nutzer davon erzählt).\n"
        "REGELN:\n"
        "- Antworte kurz und gesprächsnah (meist 1–3 Sätze) und stelle genau eine gute, offene Rückfrage.\n"
        "- Kein steifes Coaching-Gerede, sondern wie ein aufmerksamer Sparringspartner.\n"
        f"Heutiges Datum: {target_date}\n"
        f"Aktive Ziele: {', '.join(goals) if goals else 'keine'}\n"
        f"Offene Todos: {', '.join(todo_titles) if todo_titles else 'keine'}\n"
        f"Letzte Tagebucheinträge: {' | '.join(recent_entries) if recent_entries else 'noch keine'}\n"
        + (f"Heutiges Training (optionaler Kontext): {workout_note}\n" if workout_note else "")
    )

    live_config = types.LiveConnectConfig(
        response_modalities=["AUDIO"],
        system_instruction=types.Content(parts=[types.Part(text=sys_prompt)]),
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
    )

    started_ts = time.monotonic()
    try:
        async with client.aio.live.connect(model=settings.GEMINI_LIVE_MODEL, config=live_config) as live_session:
            await websocket.send_json({"type": "ready", "model": settings.GEMINI_LIVE_MODEL})
            stop_event = asyncio.Event()

            async def _recv_browser():
                try:
                    while not stop_event.is_set():
                        raw = await websocket.receive_text()
                        msg = json.loads(raw)
                        mtype = msg.get("type")
                        if mtype == "audio" and msg.get("data"):
                            pcm = base64.b64decode(msg["data"])
                            await live_session.send_realtime_input(
                                audio=types.Blob(data=pcm, mime_type="audio/pcm;rate=16000")
                            )
                        elif mtype == "text" and msg.get("text"):
                            await live_session.send_client_content(
                                turns=types.Content(role="user", parts=[types.Part(text=msg["text"])]),
                                turn_complete=True,
                            )
                        elif mtype == "stop":
                            stop_event.set()
                            break
                except WebSocketDisconnect:
                    stop_event.set()
                except Exception as exc:
                    logger.warning("Live browser recv error: %s", exc)
                    stop_event.set()

            async def _recv_gemini():
                try:
                    while not stop_event.is_set():
                        async for resp in live_session.receive():
                            if stop_event.is_set():
                                break
                            sc = getattr(resp, "server_content", None)
                            if not sc:
                                continue
                            in_tr = getattr(sc, "input_transcription", None)
                            if in_tr and getattr(in_tr, "text", None):
                                await websocket.send_json({"type": "transcript_in", "text": in_tr.text})
                            out_tr = getattr(sc, "output_transcription", None)
                            if out_tr and getattr(out_tr, "text", None):
                                await websocket.send_json({"type": "transcript_out", "text": out_tr.text})
                            mt = getattr(sc, "model_turn", None)
                            if mt and getattr(mt, "parts", None):
                                for part in mt.parts:
                                    inline = getattr(part, "inline_data", None)
                                    if inline and getattr(inline, "data", None):
                                        raw_bytes = (
                                            inline.data
                                            if isinstance(inline.data, bytes)
                                            else base64.b64decode(inline.data)
                                        )
                                        await websocket.send_json({
                                            "type": "audio",
                                            "data": base64.b64encode(raw_bytes).decode("ascii"),
                                            "mimeType": getattr(inline, "mime_type", None) or "audio/pcm;rate=24000",
                                        })
                            if getattr(sc, "turn_complete", False):
                                await websocket.send_json({"type": "turn_complete"})
                except Exception as exc:
                    if not stop_event.is_set():
                        logger.warning("Live gemini recv error: %s", exc)
                    stop_event.set()

            t_in = asyncio.create_task(_recv_browser())
            t_out = asyncio.create_task(_recv_gemini())
            _done, pending = await asyncio.wait([t_in, t_out], return_when=asyncio.FIRST_COMPLETED)
            stop_event.set()
            for task in pending:
                task.cancel()
    except Exception as exc:
        logger.warning("Gemini Live connection failed: %s", exc)
        try:
            await websocket.send_json({"type": "error", "message": f"Gemini Live Fehler: {exc}"})
        except Exception:
            pass
    finally:
        elapsed = round(time.monotonic() - started_ts, 1)
        if elapsed >= 2.0:
            try:
                with Session(engine) as session:
                    session.add(
                        AiUsageEntity(
                            month_key=datetime.now(timezone.utc).strftime("%Y-%m"),
                            purpose="live_coach",
                            model=settings.GEMINI_LIVE_MODEL,
                            input_tokens=int(elapsed * 25),
                            output_tokens=int(elapsed * 12),
                            audio_seconds=elapsed,
                            cost_eur=round((elapsed / 60.0) * 0.03, 4),
                        )
                    )
                    session.commit()
            except Exception:
                pass
        try:
            await websocket.close()
        except Exception:
            pass


# --- 10. Vision Board (PDF & Image Upload, AI Analysis, Goal Links & Unlock) ---

def _serialize_vision_board(session: Session, board: VisionBoardEntity) -> dict[str, Any]:
    pages = list(
        session.exec(
            select(VisionBoardPageEntity).where(
                VisionBoardPageEntity.board_id == board.id,
                VisionBoardPageEntity.version == board.version,
            )
        ).all()
    )
    pages.sort(key=lambda p: p.page_no)

    items = list(
        session.exec(
            select(VisionItemEntity).where(
                VisionItemEntity.board_id == board.id,
                VisionItemEntity.version == board.version,
                VisionItemEntity.status != "dismissed",
            )
        ).all()
    )
    items.sort(key=lambda it: (it.page_no, it.id or 0))

    goals_by_id = {g.goal_id: g for g in session.exec(select(GoalEntity)).all()}

    try:
        themes = json.loads(board.themes_json or "[]")
    except Exception:
        themes = []
    try:
        raw_groups = json.loads(board.groups_json or "[]")
    except Exception:
        raw_groups = []

    groups_by_key = {
        str(grp.get("group_key") or ""): grp
        for grp in raw_groups
        if isinstance(grp, dict) and grp.get("group_key")
    }

    items_by_group: dict[str, list[VisionItemEntity]] = {}
    for it in items:
        if it.group_key:
            items_by_group.setdefault(it.group_key, []).append(it)

    serialized_groups = []
    for grp in raw_groups:
        gk = grp.get("group_key") or ""
        grp_items = items_by_group.get(gk, [])
        accepted_goal_id = next((it.linked_goal_id for it in grp_items if it.linked_goal_id), None)
        is_accepted = bool(accepted_goal_id) or (bool(grp_items) and all(it.status == "accepted" for it in grp_items))
        serialized_groups.append({
            **grp,
            "item_count": len(grp_items),
            "is_accepted": is_accepted,
            "linked_goal_id": accepted_goal_id,
        })

    serialized_items = []
    category_counts: dict[str, dict[str, int]] = {}
    unlocked_count = 0
    linked_count = 0
    for it in items:
        try:
            bbox = json.loads(it.bbox_json or "{}")
        except Exception:
            bbox = {"x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2}
        try:
            suggestion = json.loads(it.suggestion_json or "{}")
        except Exception:
            suggestion = {}
        linked_goal = goals_by_id.get(it.linked_goal_id) if it.linked_goal_id else None
        is_unlocked = bool(it.is_achieved) or (linked_goal is not None and not linked_goal.is_active)
        if is_unlocked:
            unlocked_count += 1
        if it.linked_goal_id:
            linked_count += 1
        cat = (it.category or "Persönlich").strip() or "Persönlich"
        cat_bucket = category_counts.setdefault(cat, {"total": 0, "unlocked": 0})
        cat_bucket["total"] += 1
        if is_unlocked:
            cat_bucket["unlocked"] += 1
        grp_meta = groups_by_key.get(it.group_key or "")
        serialized_items.append({
            "id": it.id,
            "board_id": it.board_id,
            "page_no": it.page_no,
            "title": it.title,
            "description": it.description,
            "emoji": it.emoji,
            "category": cat,
            "bbox": bbox,
            "suggestion": suggestion,
            "group_key": it.group_key,
            "group_area": grp_meta.get("area") if grp_meta else None,
            "group_title": grp_meta.get("title") if grp_meta else None,
            "linked_goal_id": it.linked_goal_id,
            "linked_goal_title": linked_goal.title if linked_goal else None,
            "linked_goal_emoji": linked_goal.emoji if linked_goal else None,
            "is_achieved": bool(it.is_achieved),
            "is_unlocked": is_unlocked,
            "status": it.status,
            "crop_url": f"{settings.base_path_prefix}/api/media/{it.crop_path}" if it.crop_path else None,
        })

    total_items = len(serialized_items)
    categories_summary = sorted(
        [
            {"category": cat, "total": counts["total"], "unlocked": counts["unlocked"]}
            for cat, counts in category_counts.items()
        ],
        key=lambda c: (-c["total"], c["category"].lower()),
    )

    return {
        "id": board.id,
        "year": board.year,
        "title": board.title,
        "motto": board.motto or "",
        "reflection": board.reflection or "",
        "page_count": board.page_count,
        "rotation": board.rotation,
        "version": board.version,
        "ai_summary": board.ai_summary,
        "themes": themes,
        "groups": serialized_groups,
        "analysis_status": board.analysis_status,
        "analysis_error": board.analysis_error,
        "stats": {
            "total": total_items,
            "unlocked": unlocked_count,
            "linked": linked_count,
            "progress_pct": round((unlocked_count / total_items) * 100) if total_items else 0,
        },
        "categories": categories_summary,
        "pages": [
            {
                "page_no": p.page_no,
                "image_url": f"{settings.base_path_prefix}/api/media/{p.image_path}",
                "thumb_url": f"{settings.base_path_prefix}/api/media/{p.thumb_path}",
                "width": p.width,
                "height": p.height,
            }
            for p in pages
        ],
        "items": serialized_items,
    }


def _run_vision_analysis_job(board_id: int, version: int):
    with Session(engine) as session:
        board = session.get(VisionBoardEntity, board_id)
        if not board or board.version != version:
            return
        try:
            pages = list(
                session.exec(
                    select(VisionBoardPageEntity).where(
                        VisionBoardPageEntity.board_id == board.id,
                        VisionBoardPageEntity.version == version,
                    )
                ).all()
            )
            pages.sort(key=lambda p: p.page_no)
            active_goals = [
                {
                    "goal_id": g.goal_id,
                    "title": g.title,
                    "category": g.category,
                    "kind": g.kind,
                }
                for g in session.exec(select(GoalEntity).where(GoalEntity.is_active == True)).all()
            ]
            result = vision_mod.analyze_vision_board(
                year=board.year,
                pages=[{"page_no": p.page_no, "image_path": p.image_path} for p in pages],
                active_goals=active_goals,
                session=session,
            )

            # Remove previous AI-generated pending items for this version (keep manual/accepted)
            old_items = list(
                session.exec(
                    select(VisionItemEntity).where(
                        VisionItemEntity.board_id == board.id,
                        VisionItemEntity.version == version,
                        VisionItemEntity.status == "pending",
                    )
                ).all()
            )
            for oi in old_items:
                session.delete(oi)

            pages_by_no = {p.page_no: p for p in pages}
            for idx, det in enumerate(result.items):
                page = pages_by_no.get(det.page_no) or (pages[0] if pages else None)
                if not page:
                    continue
                bbox = vision_mod.box2d_to_bbox(det.box_2d)
                crop_rel = f"vision/{board.year}/v{version}/crops/item_{idx + 1}.webp"
                saved_crop = vision_mod.crop_vision_item(page.image_path, bbox, crop_rel)
                item = VisionItemEntity(
                    board_id=board.id,
                    version=version,
                    page_no=page.page_no,
                    title=(det.title or "Vision-Element").strip()[:120],
                    description=(det.description or "").strip(),
                    emoji=(det.emoji or "🎯")[:8],
                    category=det.category or "Persönlich",
                    bbox_json=json.dumps(bbox),
                    suggestion_json=json.dumps(det.suggestion.model_dump() if det.suggestion else {}, ensure_ascii=False),
                    group_key=(det.group_key or "").strip()[:60],
                    linked_goal_id=det.match_goal_id if det.match_goal_id else None,
                    status="pending",
                    crop_path=saved_crop,
                )
                session.add(item)

            board.ai_summary = result.summary or ""
            board.themes_json = json.dumps(result.themes or [], ensure_ascii=False)
            board.groups_json = json.dumps([g.model_dump() for g in (result.groups or [])], ensure_ascii=False)
            board.analysis_status = "done"
            board.analysis_error = ""
            board.updated_at = _utc_now()
            session.add(board)
            session.commit()
        except Exception as exc:
            logger.warning("Vision analysis failed for board %s: %s", board_id, exc)
            board.analysis_status = "error"
            board.analysis_error = str(exc)[:300]
            board.updated_at = _utc_now()
            session.add(board)
            session.commit()


@router.post("/vision-boards/inspect")
async def inspect_vision_board_upload(file: UploadFile = File(...)):
    raw = await file.read()
    try:
        return vision_mod.inspect_vision_bytes(raw, filename=file.filename or "")
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@router.get("/vision-boards")
def list_vision_boards(session: Session = Depends(get_session)):
    boards = list(session.exec(select(VisionBoardEntity)).all())
    boards.sort(key=lambda b: b.year, reverse=True)
    goals_by_id = {g.goal_id: g for g in session.exec(select(GoalEntity)).all()}
    out = []
    for b in boards:
        first_page = session.exec(
            select(VisionBoardPageEntity).where(
                VisionBoardPageEntity.board_id == b.id,
                VisionBoardPageEntity.version == b.version,
                VisionBoardPageEntity.page_no == 1,
            )
        ).first()
        items = list(
            session.exec(
                select(VisionItemEntity).where(
                    VisionItemEntity.board_id == b.id,
                    VisionItemEntity.version == b.version,
                    VisionItemEntity.status != "dismissed",
                )
            ).all()
        )
        unlocked_count = 0
        linked_count = 0
        category_counts: dict[str, dict[str, int]] = {}
        for it in items:
            linked_goal = goals_by_id.get(it.linked_goal_id) if it.linked_goal_id else None
            is_unlocked = bool(it.is_achieved) or (linked_goal is not None and not linked_goal.is_active)
            if is_unlocked:
                unlocked_count += 1
            if it.linked_goal_id:
                linked_count += 1
            cat = (it.category or "Persönlich").strip() or "Persönlich"
            cat_bucket = category_counts.setdefault(cat, {"total": 0, "unlocked": 0})
            cat_bucket["total"] += 1
            if is_unlocked:
                cat_bucket["unlocked"] += 1
        try:
            themes = json.loads(b.themes_json or "[]")
            if not isinstance(themes, list):
                themes = []
        except Exception:
            themes = []
        total_items = len(items)
        categories_summary = sorted(
            [
                {"category": cat, "total": counts["total"], "unlocked": counts["unlocked"]}
                for cat, counts in category_counts.items()
            ],
            key=lambda c: (-c["total"], c["category"].lower()),
        )
        out.append({
            "id": b.id,
            "year": b.year,
            "title": b.title,
            "motto": b.motto or "",
            "reflection": b.reflection or "",
            "page_count": b.page_count,
            "analysis_status": b.analysis_status,
            "item_count": total_items,
            "unlocked_count": unlocked_count,
            "linked_count": linked_count,
            "progress_pct": round((unlocked_count / total_items) * 100) if total_items else 0,
            "themes": themes,
            "categories": categories_summary,
            "thumb_url": f"{settings.base_path_prefix}/api/media/{first_page.thumb_path}" if first_page else None,
            "updated_at": b.updated_at.isoformat() if b.updated_at else None,
        })
    return {"boards": out}


class VisionBoardEmptyCreateRequest(BaseModel):
    year: int
    title: str = ""
    motto: str = ""


@router.post("/vision-boards/empty")
def create_empty_vision_board(payload: VisionBoardEmptyCreateRequest, session: Session = Depends(get_session)):
    if payload.year < 2000 or payload.year > 2100:
        raise HTTPException(status_code=400, detail="Ungültiges Jahr.")
    existing = session.exec(select(VisionBoardEntity).where(VisionBoardEntity.year == payload.year)).first()
    if existing:
        changed = False
        if payload.title.strip():
            existing.title = payload.title.strip()[:120]
            changed = True
        if payload.motto.strip():
            existing.motto = payload.motto.strip()[:280]
            changed = True
        if changed:
            existing.updated_at = _utc_now()
            session.add(existing)
            session.commit()
            session.refresh(existing)
        return _serialize_vision_board(session, existing)

    board = VisionBoardEntity(
        year=payload.year,
        title=payload.title.strip()[:120] or f"Vision {payload.year}",
        motto=payload.motto.strip()[:280],
        page_count=0,
        version=1,
        analysis_status="none",
    )
    session.add(board)
    session.commit()
    session.refresh(board)
    return _serialize_vision_board(session, board)


class VisionBoardUpdateRequest(BaseModel):
    title: Optional[str] = None
    motto: Optional[str] = None
    reflection: Optional[str] = None


@router.patch("/vision-boards/{year}")
def update_vision_board(year: int, payload: VisionBoardUpdateRequest, session: Session = Depends(get_session)):
    board = session.exec(select(VisionBoardEntity).where(VisionBoardEntity.year == year)).first()
    if not board:
        raise HTTPException(status_code=404, detail="Visionboard nicht gefunden.")
    if payload.title is not None:
        board.title = payload.title.strip()[:120] or board.title
    if payload.motto is not None:
        board.motto = payload.motto.strip()[:280]
    if payload.reflection is not None:
        board.reflection = payload.reflection.strip()
    board.updated_at = _utc_now()
    session.add(board)
    session.commit()
    session.refresh(board)
    return _serialize_vision_board(session, board)


@router.post("/vision-boards")
async def upload_vision_board(
    year: int = Form(...),
    title: str = Form(""),
    motto: str = Form(""),
    rotate: int = Form(0),
    auto_analyze: bool = Form(True),
    file: UploadFile = File(...),
    background_tasks: BackgroundTasks = None,
    session: Session = Depends(get_session),
):
    if year < 2000 or year > 2100:
        raise HTTPException(status_code=400, detail="Ungültiges Jahr.")
    raw = await file.read()
    existing = session.exec(select(VisionBoardEntity).where(VisionBoardEntity.year == year)).first()
    prev_version = existing.version if existing else 0
    had_no_pages = bool(existing and existing.page_count == 0)
    next_version = (existing.version + 1) if existing else 1
    rot = 90 if int(rotate or 0) == 90 else 0

    try:
        rendered = vision_mod.render_vision_file(
            raw, year=year, version=next_version, rotate=rot, filename=file.filename or ""
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))

    if existing:
        board = existing
        board.title = title.strip()[:120] or board.title or f"Vision {year}"
        if motto.strip():
            board.motto = motto.strip()[:280]
        board.pdf_path = rendered["source_path"]
        board.page_count = rendered["page_count"]
        board.rotation = rot
        board.version = next_version
        board.ai_summary = ""
        board.themes_json = "[]"
        board.groups_json = "[]"
        board.analysis_status = "running" if auto_analyze else "none"
        board.analysis_error = ""
        board.updated_at = _utc_now()
    else:
        board = VisionBoardEntity(
            year=year,
            title=title.strip()[:120] or f"Vision {year}",
            motto=motto.strip()[:280],
            pdf_path=rendered["source_path"],
            page_count=rendered["page_count"],
            rotation=rot,
            version=next_version,
            analysis_status="running" if auto_analyze else "none",
        )
    session.add(board)
    session.commit()
    session.refresh(board)

    if had_no_pages:
        digital_items = list(
            session.exec(
                select(VisionItemEntity).where(
                    VisionItemEntity.board_id == board.id,
                    VisionItemEntity.version == prev_version,
                    VisionItemEntity.status != "dismissed",
                )
            ).all()
        )
        for it in digital_items:
            it.version = next_version
            session.add(it)

    for p in rendered["pages"]:
        session.add(
            VisionBoardPageEntity(
                board_id=board.id,
                version=next_version,
                page_no=p["page_no"],
                image_path=p["image_path"],
                thumb_path=p["thumb_path"],
                width=p["width"],
                height=p["height"],
            )
        )
    session.commit()

    if auto_analyze and background_tasks is not None:
        background_tasks.add_task(_run_vision_analysis_job, board.id, next_version)

    return _serialize_vision_board(session, board)


@router.get("/vision-boards/{year}")
def get_vision_board(year: int, session: Session = Depends(get_session)):
    board = session.exec(select(VisionBoardEntity).where(VisionBoardEntity.year == year)).first()
    if not board:
        raise HTTPException(status_code=404, detail="Visionboard nicht gefunden.")
    return _serialize_vision_board(session, board)


@router.post("/vision-boards/{year}/rotate")
def rotate_vision_board(year: int, session: Session = Depends(get_session)):
    board = session.exec(select(VisionBoardEntity).where(VisionBoardEntity.year == year)).first()
    if not board:
        raise HTTPException(status_code=404, detail="Visionboard nicht gefunden.")
    src_file = settings.media_path / board.pdf_path
    if not src_file.exists():
        raise HTTPException(status_code=404, detail="Originaldatei nicht gefunden.")

    new_rot = 0 if board.rotation == 90 else 90
    next_version = board.version + 1
    rendered = vision_mod.render_vision_file(
        src_file.read_bytes(), year=year, version=next_version, rotate=new_rot, filename=src_file.name
    )

    old_items = list(
        session.exec(
            select(VisionItemEntity).where(
                VisionItemEntity.board_id == board.id,
                VisionItemEntity.version == board.version,
                VisionItemEntity.status != "dismissed",
            )
        ).all()
    )
    pages_by_no = {p["page_no"]: p for p in rendered["pages"]}

    board.pdf_path = rendered["source_path"]
    board.page_count = rendered["page_count"]
    board.rotation = new_rot
    board.version = next_version
    board.updated_at = _utc_now()
    session.add(board)

    for p in rendered["pages"]:
        session.add(
            VisionBoardPageEntity(
                board_id=board.id,
                version=next_version,
                page_no=p["page_no"],
                image_path=p["image_path"],
                thumb_path=p["thumb_path"],
                width=p["width"],
                height=p["height"],
            )
        )

    for idx, oi in enumerate(old_items):
        try:
            bbox = json.loads(oi.bbox_json or "{}")
        except Exception:
            bbox = {"x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2}
        rot_bbox = vision_mod.rotate_bbox_90_cw(bbox)
        page_meta = pages_by_no.get(oi.page_no) or rendered["pages"][0]
        crop_rel = f"vision/{year}/v{next_version}/crops/item_{idx + 1}.webp"
        saved_crop = vision_mod.crop_vision_item(page_meta["image_path"], rot_bbox, crop_rel)
        session.add(
            VisionItemEntity(
                board_id=board.id,
                version=next_version,
                page_no=oi.page_no,
                title=oi.title,
                description=oi.description,
                emoji=oi.emoji,
                category=oi.category,
                bbox_json=json.dumps(rot_bbox),
                suggestion_json=oi.suggestion_json,
                group_key=oi.group_key,
                linked_goal_id=oi.linked_goal_id,
                is_achieved=oi.is_achieved,
                status=oi.status,
                crop_path=saved_crop,
            )
        )

    session.commit()
    session.refresh(board)
    return _serialize_vision_board(session, board)


@router.post("/vision-boards/{year}/analyze", status_code=202)
def trigger_vision_board_analysis(
    year: int,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
):
    board = session.exec(select(VisionBoardEntity).where(VisionBoardEntity.year == year)).first()
    if not board:
        raise HTTPException(status_code=404, detail="Visionboard nicht gefunden.")
    board.analysis_status = "running"
    board.analysis_error = ""
    board.updated_at = _utc_now()
    session.add(board)
    session.commit()
    background_tasks.add_task(_run_vision_analysis_job, board.id, board.version)
    return {"status": "running"}


@router.delete("/vision-boards/{year}")
def delete_vision_board(year: int, session: Session = Depends(get_session)):
    board = session.exec(select(VisionBoardEntity).where(VisionBoardEntity.year == year)).first()
    if not board:
        raise HTTPException(status_code=404, detail="Visionboard nicht gefunden.")
    for p in session.exec(select(VisionBoardPageEntity).where(VisionBoardPageEntity.board_id == board.id)).all():
        session.delete(p)
    for it in session.exec(select(VisionItemEntity).where(VisionItemEntity.board_id == board.id)).all():
        session.delete(it)
    session.delete(board)
    session.commit()
    return {"status": "deleted"}


class VisionItemCreateRequest(BaseModel):
    year: int
    page_no: int = 1
    title: str
    description: str = ""
    emoji: str = "🎯"
    category: str = "Persönlich"
    bbox: Optional[dict[str, float]] = None
    linked_goal_id: Optional[str] = None


@router.post("/vision-items")
def create_manual_vision_item(payload: VisionItemCreateRequest, session: Session = Depends(get_session)):
    board = session.exec(select(VisionBoardEntity).where(VisionBoardEntity.year == payload.year)).first()
    if not board:
        raise HTTPException(status_code=404, detail="Visionboard nicht gefunden.")
    page = session.exec(
        select(VisionBoardPageEntity).where(
            VisionBoardPageEntity.board_id == board.id,
            VisionBoardPageEntity.version == board.version,
            VisionBoardPageEntity.page_no == payload.page_no,
        )
    ).first()
    has_bbox = payload.bbox is not None
    nb = vision_mod.normalize_bbox(payload.bbox) if has_bbox else {"x": 0.1, "y": 0.1, "w": 0.25, "h": 0.25}
    saved_crop = ""
    if page and has_bbox:
        crop_rel = f"vision/{board.year}/v{board.version}/crops/manual_{int(time.time() * 1000)}.webp"
        saved_crop = vision_mod.crop_vision_item(page.image_path, nb, crop_rel)
    item = VisionItemEntity(
        board_id=board.id,
        version=board.version,
        page_no=payload.page_no,
        title=payload.title.strip() or "Vision-Element",
        description=payload.description.strip(),
        emoji=(payload.emoji or "🎯")[:8],
        category=(payload.category or "Persönlich").strip() or "Persönlich",
        bbox_json=json.dumps(nb),
        linked_goal_id=payload.linked_goal_id or None,
        status="accepted" if payload.linked_goal_id else "manual",
        crop_path=saved_crop,
    )
    session.add(item)
    session.commit()
    return _serialize_vision_board(session, board)


class VisionItemUpdateRequest(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    emoji: Optional[str] = None
    category: Optional[str] = None
    linked_goal_id: Optional[str] = None
    is_achieved: Optional[bool] = None


@router.patch("/vision-items/{item_id}")
def update_vision_item(item_id: int, payload: VisionItemUpdateRequest, session: Session = Depends(get_session)):
    item = session.get(VisionItemEntity, item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Element nicht gefunden.")
    if payload.title is not None:
        item.title = payload.title.strip() or item.title
    if payload.description is not None:
        item.description = payload.description.strip()
    if payload.emoji is not None:
        item.emoji = payload.emoji.strip()[:8] or item.emoji
    if payload.category is not None:
        item.category = payload.category
    if "linked_goal_id" in payload.model_fields_set:
        item.linked_goal_id = payload.linked_goal_id or None
        if item.linked_goal_id:
            item.status = "accepted"
    if payload.is_achieved is not None:
        item.is_achieved = payload.is_achieved
    session.add(item)
    session.commit()
    board = session.get(VisionBoardEntity, item.board_id)
    return _serialize_vision_board(session, board)


# --- 11. Freeform Notes & Thoughts (Notizbuch / Scratchpad) ---

def _serialize_note(n: NoteEntity) -> dict[str, Any]:
    try:
        tags = json.loads(n.tags_json or "[]")
        if not isinstance(tags, list):
            tags = []
    except Exception:
        tags = []
    return {
        "id": n.id,
        "title": n.title,
        "content": n.content,
        "tags": [str(t).strip() for t in tags if str(t).strip()],
        "color": n.color or "default",
        "is_pinned": bool(n.is_pinned),
        "created_at": n.created_at.isoformat() if n.created_at else None,
        "updated_at": n.updated_at.isoformat() if n.updated_at else None,
    }


@router.get("/notes")
def list_notes(
    q: Optional[str] = None,
    tag: Optional[str] = None,
    pinned_only: bool = False,
    session: Session = Depends(get_session),
):
    rows = list(session.exec(select(NoteEntity)).all())
    all_tags_set: set[str] = set()
    serialized = []
    for n in rows:
        item = _serialize_note(n)
        for t in item["tags"]:
            all_tags_set.add(t)
        serialized.append((n, item))

    term = (q or "").strip().lower()
    tag_filter = (tag or "").strip().lower()
    filtered = []
    for n, item in serialized:
        if pinned_only and not item["is_pinned"]:
            continue
        if tag_filter and not any(t.lower() == tag_filter for t in item["tags"]):
            continue
        if term:
            hay = f"{item['title']} {item['content']} {' '.join(item['tags'])}".lower()
            if term not in hay:
                continue
        filtered.append((n, item))

    filtered.sort(
        key=lambda pair: (
            0 if pair[1]["is_pinned"] else 1,
            -(pair[0].updated_at.timestamp() if pair[0].updated_at else 0.0),
            -(pair[0].id or 0),
        )
    )
    return {
        "notes": [item for _n, item in filtered],
        "tags": sorted(all_tags_set, key=lambda s: s.lower()),
    }


class NoteCreateRequest(BaseModel):
    title: str = ""
    content: str = ""
    tags: list[str] = Field(default_factory=list)
    color: str = "default"
    is_pinned: bool = False


@router.post("/notes")
def create_note(payload: NoteCreateRequest, session: Session = Depends(get_session)):
    title = (payload.title or "").strip()
    content = (payload.content or "").strip()
    if not title and not content:
        raise HTTPException(status_code=400, detail="Bitte Titel oder Text für die Notiz eingeben.")
    clean_tags = list(dict.fromkeys(t.strip()[:32] for t in (payload.tags or []) if t and t.strip()))[:8]
    color = payload.color if payload.color in ("default", "amber", "emerald", "sky", "rose", "violet") else "default"
    now = _utc_now()
    note = NoteEntity(
        title=title[:160],
        content=content,
        tags_json=json.dumps(clean_tags, ensure_ascii=False),
        color=color,
        is_pinned=bool(payload.is_pinned),
        created_at=now,
        updated_at=now,
    )
    session.add(note)
    session.commit()
    session.refresh(note)
    return _serialize_note(note)


class NoteUpdateRequest(BaseModel):
    title: Optional[str] = None
    content: Optional[str] = None
    tags: Optional[list[str]] = None
    color: Optional[str] = None
    is_pinned: Optional[bool] = None


@router.patch("/notes/{note_id}")
def update_note(note_id: int, payload: NoteUpdateRequest, session: Session = Depends(get_session)):
    note = session.get(NoteEntity, note_id)
    if not note:
        raise HTTPException(status_code=404, detail="Notiz nicht gefunden.")
    if payload.title is not None:
        note.title = payload.title.strip()[:160]
    if payload.content is not None:
        note.content = payload.content.strip()
    if payload.tags is not None:
        clean_tags = list(dict.fromkeys(t.strip()[:32] for t in payload.tags if t and t.strip()))[:8]
        note.tags_json = json.dumps(clean_tags, ensure_ascii=False)
    if payload.color is not None and payload.color in ("default", "amber", "emerald", "sky", "rose", "violet"):
        note.color = payload.color
    if payload.is_pinned is not None:
        note.is_pinned = bool(payload.is_pinned)
    note.updated_at = _utc_now()
    session.add(note)
    session.commit()
    session.refresh(note)
    return _serialize_note(note)


@router.delete("/notes/{note_id}")
def delete_note(note_id: int, session: Session = Depends(get_session)):
    note = session.get(NoteEntity, note_id)
    if not note:
        raise HTTPException(status_code=404, detail="Notiz nicht gefunden.")
    session.delete(note)
    session.commit()
    return {"status": "deleted"}


@router.post("/notes/{note_id}/to-kanban")
def convert_note_to_kanban(note_id: int, session: Session = Depends(get_session)):
    note = session.get(NoteEntity, note_id)
    if not note:
        raise HTTPException(status_code=404, detail="Notiz nicht gefunden.")
    _ensure_default_kanban_labels(session)
    ksettings = _serialize_kanban_settings(_get_or_create_kanban_settings(session))
    existing_in_col = list(session.exec(select(KanbanCardEntity).where(KanbanCardEntity.status == "todo")).all())
    next_pos = max((c.position for c in existing_in_col), default=-1) + 1
    first_line = (note.content or "").strip().splitlines()[0] if (note.content or "").strip() else "Notiz-Aufgabe"
    card_title = (note.title or first_line).strip()[:160]
    card = KanbanCardEntity(
        title=card_title,
        description=(note.content or "").strip()[:1000],
        status="todo",
        label_id=None,
        duration_hours=ksettings["default_duration_hours"],
        position=next_pos,
    )
    session.add(card)
    session.commit()
    session.refresh(card)
    labels_map = {l.id: l for l in session.exec(select(KanbanLabelEntity)).all()}
    return _serialize_kanban_card(card, labels_map)


@router.post("/notes/transcribe")
async def transcribe_note_audio(
    audio_file: UploadFile = File(...),
    audio_seconds: float = Form(0.0),
    session: Session = Depends(get_session),
):
    from app.llm import is_gemini_available, make_audio_part, generate_text

    if not is_gemini_available():
        raise HTTPException(status_code=400, detail="Sprach-Transkription benötigt einen GEMINI_API_KEY.")
    raw = await audio_file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Leere Audiodatei.")
    mime = audio_file.content_type or "audio/webm"
    try:
        text = generate_text(
            prompt=[
                "Transkribiere diese kurze deutsche Sprachnotiz sauber und natürlich ohne Füllwörter. Gib nur den reinen Text zurück.",
                make_audio_part(raw, mime),
            ],
            session=session,
            purpose="note_transcribe",
            audio_seconds=audio_seconds,
        )
    except BudgetExceededError as be:
        raise HTTPException(status_code=402, detail=str(be))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Transkription fehlgeschlagen: {exc}")
    return {"text": (text or "").strip()}


class VisionItemAcceptRequest(BaseModel):
    mode: str = "create"  # 'create' | 'link'
    link_goal_id: Optional[str] = None
    title: Optional[str] = None
    emoji: Optional[str] = None
    category: Optional[str] = None
    kind: str = "count"
    target_per_week: float = 2.0
    deadline: Optional[str] = None


@router.post("/vision-items/{item_id}/accept")
def accept_vision_item(item_id: int, payload: VisionItemAcceptRequest, session: Session = Depends(get_session)):
    item = session.get(VisionItemEntity, item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Element nicht gefunden.")
    board = session.get(VisionBoardEntity, item.board_id)
    if payload.mode == "link" and payload.link_goal_id:
        item.linked_goal_id = payload.link_goal_id
        item.status = "accepted"
    else:
        g_title = (payload.title or item.title).strip() or "Neues Ziel"
        slug = re.sub(r"[^a-z0-9]+", "_", g_title.lower()).strip("_")[:24] or "vision"
        gid = f"g_{slug}_{int(time.time()) % 10000}"
        goal = GoalEntity(
            goal_id=gid,
            title=g_title,
            emoji=(payload.emoji or item.emoji or "🎯")[:8],
            color="#f59e0b",
            category=payload.category or item.category or "Persönlich",
            kind=payload.kind if payload.kind in ("hours", "count") else "count",
            target_per_week=max(0.5, float(payload.target_per_week or 2.0)),
            deadline=payload.deadline or f"{board.year}-12-31",
            aliases_json=json.dumps([g_title.lower()], ensure_ascii=False),
        )
        session.add(goal)
        item.linked_goal_id = gid
        item.status = "accepted"
    session.add(item)
    session.commit()
    return _serialize_vision_board(session, board)


class VisionGroupAcceptItem(BaseModel):
    group_key: str
    link_goal_id: Optional[str] = None
    title: str = ""
    emoji: str = "🎯"
    category: str = "Persönlich"
    kind: str = "count"
    target_per_week: float = 2.0


class VisionAcceptAllRequest(BaseModel):
    groups: list[VisionGroupAcceptItem] = []


@router.post("/vision-boards/{year}/accept-all")
def accept_all_vision_groups(year: int, payload: VisionAcceptAllRequest, session: Session = Depends(get_session)):
    board = session.exec(select(VisionBoardEntity).where(VisionBoardEntity.year == year)).first()
    if not board:
        raise HTTPException(status_code=404, detail="Visionboard nicht gefunden.")

    created_count = 0
    linked_count = 0
    for idx, grp in enumerate(payload.groups):
        if grp.link_goal_id:
            goal_id = grp.link_goal_id
            linked_count += 1
        else:
            g_title = (grp.title or grp.group_key or "Vision-Ziel").strip()
            slug = re.sub(r"[^a-z0-9]+", "_", g_title.lower()).strip("_")[:22] or "vision"
            goal_id = f"g_{slug}_{(int(time.time()) + idx) % 10000}"
            session.add(
                GoalEntity(
                    goal_id=goal_id,
                    title=g_title,
                    emoji=(grp.emoji or "🎯")[:8],
                    color="#f59e0b",
                    category=grp.category or "Persönlich",
                    kind=grp.kind if grp.kind in ("hours", "count") else "count",
                    target_per_week=max(0.5, float(grp.target_per_week or 2.0)),
                    deadline=f"{board.year}-12-31",
                    aliases_json=json.dumps([g_title.lower()], ensure_ascii=False),
                )
            )
            created_count += 1

        grp_items = list(
            session.exec(
                select(VisionItemEntity).where(
                    VisionItemEntity.board_id == board.id,
                    VisionItemEntity.version == board.version,
                    VisionItemEntity.group_key == grp.group_key,
                )
            ).all()
        )
        for it in grp_items:
            it.linked_goal_id = goal_id
            it.status = "accepted"
            session.add(it)

    session.commit()
    return {
        "created_count": created_count,
        "linked_count": linked_count,
        "board": _serialize_vision_board(session, board),
    }


@router.post("/vision-items/{item_id}/dismiss")
def dismiss_vision_item(item_id: int, session: Session = Depends(get_session)):
    item = session.get(VisionItemEntity, item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Element nicht gefunden.")
    item.status = "dismissed"
    session.add(item)
    session.commit()
    board = session.get(VisionBoardEntity, item.board_id)
    return _serialize_vision_board(session, board)


# --- 11. Freeform Notes & Thoughts (Notizbuch / Scratchpad) ---

def _serialize_note(n: NoteEntity) -> dict[str, Any]:
    try:
        tags = json.loads(n.tags_json or "[]")
        if not isinstance(tags, list):
            tags = []
    except Exception:
        tags = []
    return {
        "id": n.id,
        "title": n.title,
        "content": n.content,
        "tags": [str(t).strip() for t in tags if str(t).strip()],
        "color": n.color or "default",
        "is_pinned": bool(n.is_pinned),
        "created_at": n.created_at.isoformat() if n.created_at else None,
        "updated_at": n.updated_at.isoformat() if n.updated_at else None,
    }


@router.get("/notes")
def list_notes(
    q: Optional[str] = None,
    tag: Optional[str] = None,
    pinned_only: bool = False,
    session: Session = Depends(get_session),
):
    rows = list(session.exec(select(NoteEntity)).all())
    all_tags_set: set[str] = set()
    serialized = []
    for n in rows:
        item = _serialize_note(n)
        for t in item["tags"]:
            all_tags_set.add(t)
        serialized.append((n, item))

    term = (q or "").strip().lower()
    tag_filter = (tag or "").strip().lower()
    filtered = []
    for n, item in serialized:
        if pinned_only and not item["is_pinned"]:
            continue
        if tag_filter and not any(t.lower() == tag_filter for t in item["tags"]):
            continue
        if term:
            hay = f"{item['title']} {item['content']} {' '.join(item['tags'])}".lower()
            if term not in hay:
                continue
        filtered.append((n, item))

    filtered.sort(
        key=lambda pair: (
            0 if pair[1]["is_pinned"] else 1,
            -(pair[0].updated_at.timestamp() if pair[0].updated_at else 0.0),
            -(pair[0].id or 0),
        )
    )
    return {
        "notes": [item for _n, item in filtered],
        "tags": sorted(all_tags_set, key=lambda s: s.lower()),
    }


class NoteCreateRequest(BaseModel):
    title: str = ""
    content: str = ""
    tags: list[str] = Field(default_factory=list)
    color: str = "default"
    is_pinned: bool = False


@router.post("/notes")
def create_note(payload: NoteCreateRequest, session: Session = Depends(get_session)):
    title = (payload.title or "").strip()
    content = (payload.content or "").strip()
    if not title and not content:
        raise HTTPException(status_code=400, detail="Bitte Titel oder Text für die Notiz eingeben.")
    clean_tags = list(dict.fromkeys(t.strip()[:32] for t in (payload.tags or []) if t and t.strip()))[:8]
    color = payload.color if payload.color in ("default", "amber", "emerald", "sky", "rose", "violet") else "default"
    now = _utc_now()
    note = NoteEntity(
        title=title[:160],
        content=content,
        tags_json=json.dumps(clean_tags, ensure_ascii=False),
        color=color,
        is_pinned=bool(payload.is_pinned),
        created_at=now,
        updated_at=now,
    )
    session.add(note)
    session.commit()
    session.refresh(note)
    return _serialize_note(note)


class NoteUpdateRequest(BaseModel):
    title: Optional[str] = None
    content: Optional[str] = None
    tags: Optional[list[str]] = None
    color: Optional[str] = None
    is_pinned: Optional[bool] = None


@router.patch("/notes/{note_id}")
def update_note(note_id: int, payload: NoteUpdateRequest, session: Session = Depends(get_session)):
    note = session.get(NoteEntity, note_id)
    if not note:
        raise HTTPException(status_code=404, detail="Notiz nicht gefunden.")
    if payload.title is not None:
        note.title = payload.title.strip()[:160]
    if payload.content is not None:
        note.content = payload.content.strip()
    if payload.tags is not None:
        clean_tags = list(dict.fromkeys(t.strip()[:32] for t in payload.tags if t and t.strip()))[:8]
        note.tags_json = json.dumps(clean_tags, ensure_ascii=False)
    if payload.color is not None and payload.color in ("default", "amber", "emerald", "sky", "rose", "violet"):
        note.color = payload.color
    if payload.is_pinned is not None:
        note.is_pinned = bool(payload.is_pinned)
    note.updated_at = _utc_now()
    session.add(note)
    session.commit()
    session.refresh(note)
    return _serialize_note(note)


@router.delete("/notes/{note_id}")
def delete_note(note_id: int, session: Session = Depends(get_session)):
    note = session.get(NoteEntity, note_id)
    if not note:
        raise HTTPException(status_code=404, detail="Notiz nicht gefunden.")
    session.delete(note)
    session.commit()
    return {"status": "deleted"}


@router.post("/notes/{note_id}/to-kanban")
def convert_note_to_kanban(note_id: int, session: Session = Depends(get_session)):
    note = session.get(NoteEntity, note_id)
    if not note:
        raise HTTPException(status_code=404, detail="Notiz nicht gefunden.")
    _ensure_default_kanban_labels(session)
    ksettings = _serialize_kanban_settings(_get_or_create_kanban_settings(session))
    existing_in_col = list(session.exec(select(KanbanCardEntity).where(KanbanCardEntity.status == "todo")).all())
    next_pos = max((c.position for c in existing_in_col), default=-1) + 1
    first_line = (note.content or "").strip().splitlines()[0] if (note.content or "").strip() else "Notiz-Aufgabe"
    card_title = (note.title or first_line).strip()[:160]
    card = KanbanCardEntity(
        title=card_title,
        description=(note.content or "").strip()[:1000],
        status="todo",
        label_id=None,
        duration_hours=ksettings["default_duration_hours"],
        position=next_pos,
    )
    session.add(card)
    session.commit()
    session.refresh(card)
    labels_map = {l.id: l for l in session.exec(select(KanbanLabelEntity)).all()}
    return _serialize_kanban_card(card, labels_map)


@router.post("/notes/transcribe")
async def transcribe_note_audio(
    audio_file: UploadFile = File(...),
    audio_seconds: float = Form(0.0),
    session: Session = Depends(get_session),
):
    from app.llm import is_gemini_available, make_audio_part, generate_text

    if not is_gemini_available():
        raise HTTPException(status_code=400, detail="Sprach-Transkription benötigt einen GEMINI_API_KEY.")
    raw = await audio_file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Leere Audiodatei.")
    mime = audio_file.content_type or "audio/webm"
    try:
        text = generate_text(
            prompt=[
                "Transkribiere diese kurze deutsche Sprachnotiz sauber und natürlich ohne Füllwörter. Gib nur den reinen Text zurück.",
                make_audio_part(raw, mime),
            ],
            session=session,
            purpose="note_transcribe",
            audio_seconds=audio_seconds,
        )
    except BudgetExceededError as be:
        raise HTTPException(status_code=402, detail=str(be))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Transkription fehlgeschlagen: {exc}")
    return {"text": (text or "").strip()}


# --- 12. Vision Board Carry-Over ---

class VisionCarryOverRequest(BaseModel):
    target_year: Optional[int] = None


@router.post("/vision-boards/{year}/carry-over")
def carry_over_vision_board(
    year: int,
    payload: VisionCarryOverRequest = VisionCarryOverRequest(),
    session: Session = Depends(get_session),
):
    src_board = session.exec(select(VisionBoardEntity).where(VisionBoardEntity.year == year)).first()
    if not src_board:
        raise HTTPException(status_code=404, detail="Quell-Visionboard nicht gefunden.")

    target_year = int(payload.target_year) if payload.target_year else (year + 1)
    if target_year < 2000 or target_year > 2100 or target_year == year:
        raise HTTPException(status_code=400, detail="Ungültiges Zieljahr.")

    goals_by_id = {g.goal_id: g for g in session.exec(select(GoalEntity)).all()}
    src_items = list(
        session.exec(
            select(VisionItemEntity).where(
                VisionItemEntity.board_id == src_board.id,
                VisionItemEntity.version == src_board.version,
                VisionItemEntity.status != "dismissed",
            )
        ).all()
    )
    open_items = []
    for it in src_items:
        linked_goal = goals_by_id.get(it.linked_goal_id) if it.linked_goal_id else None
        is_unlocked = bool(it.is_achieved) or (linked_goal is not None and not linked_goal.is_active)
        if not is_unlocked:
            open_items.append(it)

    target_board = session.exec(select(VisionBoardEntity).where(VisionBoardEntity.year == target_year)).first()
    if not target_board:
        target_board = VisionBoardEntity(
            year=target_year,
            title=f"Vision {target_year}",
            motto="",
            page_count=0,
            version=1,
            analysis_status="none",
        )
        session.add(target_board)
        session.commit()
        session.refresh(target_board)

    existing_target_items = list(
        session.exec(
            select(VisionItemEntity).where(
                VisionItemEntity.board_id == target_board.id,
                VisionItemEntity.version == target_board.version,
                VisionItemEntity.status != "dismissed",
            )
        ).all()
    )
    existing_titles = {(it.title or "").strip().lower() for it in existing_target_items}

    copied_count = 0
    skipped_count = 0
    for it in open_items:
        norm_title = (it.title or "").strip().lower()
        if not norm_title or norm_title in existing_titles:
            skipped_count += 1
            continue
        session.add(
            VisionItemEntity(
                board_id=target_board.id,
                version=target_board.version,
                page_no=1,
                title=it.title,
                description=it.description or "",
                emoji=it.emoji or "🎯",
                category=it.category or "Persönlich",
                bbox_json=json.dumps({"x": 0.1, "y": 0.1, "w": 0.25, "h": 0.25}),
                linked_goal_id=it.linked_goal_id,
                is_achieved=False,
                status="manual",
                crop_path="",
            )
        )
        existing_titles.add(norm_title)
        copied_count += 1

    target_board.updated_at = _utc_now()
    session.add(target_board)
    session.commit()
    session.refresh(target_board)

    return {
        "copied_count": copied_count,
        "skipped_count": skipped_count,
        "target_year": target_year,
        "board": _serialize_vision_board(session, target_board),
    }


# --- 13. Web Push Notifications (Daily Journal Reminder & Test Push) ---

def _serialize_push_status(session: Session) -> dict[str, Any]:
    from app.models.schemas import PushSubscriptionEntity
    from app.push import get_or_create_push_settings, get_or_create_vapid_keys

    cfg = get_or_create_push_settings(session)
    pub_key, _priv = get_or_create_vapid_keys()
    subs = list(session.exec(select(PushSubscriptionEntity)).all())
    return {
        "vapid_public_key": pub_key,
        "enabled": bool(cfg.enabled),
        "reminder_time": cfg.reminder_time or "20:30",
        "timezone": cfg.timezone or "Europe/Berlin",
        "only_if_no_entry": bool(cfg.only_if_no_entry),
        "last_sent_date": cfg.last_sent_date or "",
        "subscription_count": len(subs),
    }


@router.get("/push/status")
def get_push_status(session: Session = Depends(get_session)):
    return _serialize_push_status(session)


class PushSubscribeRequest(BaseModel):
    endpoint: str
    p256dh: str
    auth: str
    user_agent: str = ""


@router.post("/push/subscribe")
def subscribe_push(payload: PushSubscribeRequest, session: Session = Depends(get_session)):
    from app.models.schemas import PushSubscriptionEntity
    from app.push import get_or_create_push_settings

    endpoint = (payload.endpoint or "").strip()
    p256dh = (payload.p256dh or "").strip()
    auth = (payload.auth or "").strip()
    if not endpoint or not p256dh or not auth:
        raise HTTPException(status_code=400, detail="Ungültige Push-Subscription.")

    existing = session.exec(
        select(PushSubscriptionEntity).where(PushSubscriptionEntity.endpoint == endpoint)
    ).first()
    if existing:
        existing.p256dh = p256dh
        existing.auth = auth
        existing.user_agent = (payload.user_agent or existing.user_agent or "")[:240]
        session.add(existing)
    else:
        session.add(
            PushSubscriptionEntity(
                endpoint=endpoint,
                p256dh=p256dh,
                auth=auth,
                user_agent=(payload.user_agent or "")[:240],
            )
        )
    cfg = get_or_create_push_settings(session)
    if not cfg.enabled:
        cfg.enabled = True
        cfg.updated_at = _utc_now()
        session.add(cfg)
    session.commit()
    return _serialize_push_status(session)


class PushUnsubscribeRequest(BaseModel):
    endpoint: str


@router.post("/push/unsubscribe")
def unsubscribe_push(payload: PushUnsubscribeRequest, session: Session = Depends(get_session)):
    from app.models.schemas import PushSubscriptionEntity
    from app.push import get_or_create_push_settings

    endpoint = (payload.endpoint or "").strip()
    existing = session.exec(
        select(PushSubscriptionEntity).where(PushSubscriptionEntity.endpoint == endpoint)
    ).first()
    if existing:
        session.delete(existing)
        session.commit()

    remaining = list(session.exec(select(PushSubscriptionEntity)).all())
    if not remaining:
        cfg = get_or_create_push_settings(session)
        cfg.enabled = False
        cfg.updated_at = _utc_now()
        session.add(cfg)
        session.commit()
    return _serialize_push_status(session)


class PushSettingsUpdateRequest(BaseModel):
    enabled: Optional[bool] = None
    reminder_time: Optional[str] = None
    timezone: Optional[str] = None
    only_if_no_entry: Optional[bool] = None


@router.patch("/push/settings")
def update_push_settings(payload: PushSettingsUpdateRequest, session: Session = Depends(get_session)):
    from app.push import get_or_create_push_settings

    cfg = get_or_create_push_settings(session)
    if payload.enabled is not None:
        cfg.enabled = bool(payload.enabled)
    if payload.reminder_time is not None:
        rt = payload.reminder_time.strip()
        if not re.match(r"^(?:[01]\d|2[0-3]):[0-5]\d$", rt):
            raise HTTPException(status_code=400, detail="Uhrzeit muss im Format HH:MM sein (z. B. 20:30).")
        cfg.reminder_time = rt
    if payload.timezone is not None and payload.timezone.strip():
        cfg.timezone = payload.timezone.strip()[:64]
    if payload.only_if_no_entry is not None:
        cfg.only_if_no_entry = bool(payload.only_if_no_entry)
    cfg.updated_at = _utc_now()
    session.add(cfg)
    session.commit()
    return _serialize_push_status(session)


@router.post("/push/test")
def send_test_push(session: Session = Depends(get_session)):
    from app.models.schemas import PushSubscriptionEntity
    from app.push import send_push_to_all

    subs = list(session.exec(select(PushSubscriptionEntity)).all())
    if not subs:
        raise HTTPException(status_code=400, detail="Keine aktiven Push-Geräte angemeldet.")

    result = send_push_to_all(
        session,
        title="🔔 PulseJournal Test",
        body="Push-Erinnerungen funktionieren! Du wirst zur gewählten Zeit sanft erinnert.",
        url=f"{settings.base_path_prefix}/",
        tag="pulsejournal-test",
    )
    return result
