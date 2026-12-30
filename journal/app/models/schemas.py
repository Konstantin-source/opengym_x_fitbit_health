from datetime import datetime, timezone
from typing import Optional
from sqlmodel import SQLModel, Field as SField


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class EntryEntity(SQLModel, table=True):
    entry_date: str = SField(primary_key=True)  # YYYY-MM-DD
    raw_transcript: str = ""
    prose: str = ""
    title: str = ""
    mood: int = 7
    energy: int = 7
    sleep_hours: Optional[float] = None
    emotions_json: str = "[]"
    highlights_json: str = "[]"
    lowlights_json: str = "[]"
    followup_qas_json: str = "[]"  # [{"question": "...", "answer": "..."}]
    pending_questions_json: str = "[]"  # ["..."]
    draft_payload_json: str = "{}"  # Full CaptureResult draft before confirm
    audio_clips_json: str = "[]"  # [{"id": "...", "path": "audio/...", "duration_s": 42, "mime": "audio/mp4"}]
    status: str = "confirmed"  # 'draft' | 'confirmed'
    review_pending: bool = False  # True when background AI processing finished & Wins/Goals/Follow-ups await optional review
    created_at: datetime = SField(default_factory=utc_now)
    updated_at: datetime = SField(default_factory=utc_now)


class AudioJobEntity(SQLModel, table=True):
    id: Optional[int] = SField(default=None, primary_key=True)
    entry_date: str = SField(index=True)  # YYYY-MM-DD
    clip_id: str = SField(index=True)
    audio_path: str
    audio_mime: str = "audio/webm"
    audio_seconds: float = 0.0
    mode: str = "auto"  # 'auto' | 'new' | 'addendum'
    status: str = SField(default="queued", index=True)  # 'queued' | 'processing' | 'done' | 'error'
    error_message: str = ""
    created_at: datetime = SField(default_factory=utc_now)
    updated_at: datetime = SField(default_factory=utc_now)
    finished_at: Optional[datetime] = None


class GoalEntity(SQLModel, table=True):
    goal_id: str = SField(primary_key=True)
    title: str
    emoji: str = "🎯"
    color: str = "#38bdf8"
    category: str = "Persönlich"
    kind: str = "hours"  # 'hours' | 'count'
    target_per_week: float = 3.0
    aliases_json: str = "[]"
    deadline: Optional[str] = None  # YYYY-MM-DD
    is_active: bool = True
    created_at: datetime = SField(default_factory=utc_now)


class GoalLogEntity(SQLModel, table=True):
    id: Optional[int] = SField(default=None, primary_key=True)
    entry_date: str = SField(index=True)
    goal_id: str = SField(index=True)
    hours: Optional[float] = None
    count: Optional[int] = None
    note: str = ""
    created_at: datetime = SField(default_factory=utc_now)


class PersonEntity(SQLModel, table=True):
    id: Optional[int] = SField(default=None, primary_key=True)
    name: str = SField(index=True)
    aliases_json: str = "[]"
    circle: str = "Freunde"  # Partner·in | Familie | Enge Freunde | Freunde | Kolleg·innen
    color: str = "#10b981"
    notes: str = ""
    reconnect_every_days: Optional[int] = None
    created_at: datetime = SField(default_factory=utc_now)


class InteractionEntity(SQLModel, table=True):
    id: Optional[int] = SField(default=None, primary_key=True)
    entry_date: str = SField(index=True)
    person_id: int = SField(index=True)
    kind: str = "persönlich"  # persönlich | Call | Nachricht | Gruppe
    summary: str = ""
    vibe: int = 1  # -1 | 0 | 1
    created_at: datetime = SField(default_factory=utc_now)


class PersonRelationEntity(SQLModel, table=True):
    id: Optional[int] = SField(default=None, primary_key=True)
    person_a_id: int = SField(index=True)  # always min(id_a, id_b)
    person_b_id: int = SField(index=True)  # always max(id_a, id_b)
    entry_date: Optional[str] = SField(default=None, index=True)  # YYYY-MM-DD or None if manual
    context: str = ""
    source: str = "ai"  # "ai" | "manual"
    created_at: datetime = SField(default_factory=utc_now)


class WinEntity(SQLModel, table=True):
    id: Optional[int] = SField(default=None, primary_key=True)
    win_date: str = SField(index=True)  # YYYY-MM-DD
    title: str
    description: str = ""
    category: str = "Persönlich"  # Sport | Karriere | Uni | Sozial | Persönlich | Projekt | Gesundheit
    size: str = "medium"  # small | medium | big
    emoji: str = "🏆"
    color: str = "amber"  # amber | sky | emerald | rose | violet | slate
    goal_id: Optional[str] = None
    person_ids_json: str = "[]"
    source: str = "ai"  # ai | manual | milestone
    quote: str = ""
    cover_photo_id: Optional[int] = None
    pinned: bool = True
    is_favorite: bool = False
    board_x: Optional[float] = None
    board_y: Optional[float] = None
    created_at: datetime = SField(default_factory=utc_now)


class WinPhotoEntity(SQLModel, table=True):
    id: Optional[int] = SField(default=None, primary_key=True)
    win_id: int = SField(index=True)
    file_path: str
    thumb_path: str
    width: int = 0
    height: int = 0
    caption: str = ""
    sort_order: int = 0
    created_at: datetime = SField(default_factory=utc_now)


class AiReportEntity(SQLModel, table=True):
    id: Optional[int] = SField(default=None, primary_key=True)
    kind: str = SField(index=True)  # 'week' | 'month'
    period_key: str = SField(index=True)  # '2026-W48' | '2026-11'
    content_json: str = "{}"
    data_hash: str = ""
    created_at: datetime = SField(default_factory=utc_now)


class AiUsageEntity(SQLModel, table=True):
    id: Optional[int] = SField(default=None, primary_key=True)
    timestamp: datetime = SField(default_factory=utc_now, index=True)
    month_key: str = SField(index=True)  # YYYY-MM
    purpose: str  # capture | followup | week_review | month_review
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    audio_seconds: float = 0.0
    cost_eur: float = 0.0


class KanbanLabelEntity(SQLModel, table=True):
    id: Optional[int] = SField(default=None, primary_key=True)
    name: str = SField(index=True)
    color: str = "#38bdf8"
    sort_order: int = 0
    created_at: datetime = SField(default_factory=utc_now)


class KanbanCardEntity(SQLModel, table=True):
    id: Optional[int] = SField(default=None, primary_key=True)
    title: str
    description: str = ""
    status: str = SField(default="todo", index=True)  # 'todo' | 'in_progress' | 'done'
    label_id: Optional[int] = SField(default=None, index=True)
    duration_hours: float = 1.0
    position: int = 0
    done_date: Optional[str] = SField(default=None, index=True)  # YYYY-MM-DD
    cloned_from_id: Optional[int] = None
    created_at: datetime = SField(default_factory=utc_now)
    updated_at: datetime = SField(default_factory=utc_now)


class KanbanSettingsEntity(SQLModel, table=True):
    id: int = SField(default=1, primary_key=True)
    default_duration_hours: float = 1.0
    duration_options_json: str = "[0.5, 1.0, 2.5]"
    labels_initialized: bool = False
    updated_at: datetime = SField(default_factory=utc_now)


class VaultConfigEntity(SQLModel, table=True):
    id: int = SField(default=1, primary_key=True)
    pin_hash: str = ""
    pin_salt: str = ""
    sensitive_terms_json: str = "[]"
    webauthn_credentials_json: str = "[]"
    analyzed_dates_json: str = "[]"
    updated_at: datetime = SField(default_factory=utc_now)


class ProblemThemeEntity(SQLModel, table=True):
    id: Optional[int] = SField(default=None, primary_key=True)
    title: str = SField(index=True)
    category: str = "Sonstiges"
    emoji: str = "🫧"
    color: str = "#8b5cf6"
    summary: str = ""
    intensity: float = 5.0
    status: str = SField(default="active", index=True)
    sub_factors_json: str = "[]"
    suggestions_json: str = "[]"
    user_notes: str = ""
    first_seen_date: str = ""
    last_seen_date: str = ""
    mention_count: int = 1
    created_at: datetime = SField(default_factory=utc_now)
    updated_at: datetime = SField(default_factory=utc_now)


class ProblemMentionEntity(SQLModel, table=True):
    id: Optional[int] = SField(default=None, primary_key=True)
    theme_id: int = SField(index=True)
    entry_date: str = SField(index=True)
    quote: str = ""
    own_part: str = ""
    intensity: int = 5
    sentiment: str = "heavy"
    source: str = "journal"
    created_at: datetime = SField(default_factory=utc_now)


class VisionBoardEntity(SQLModel, table=True):
    id: Optional[int] = SField(default=None, primary_key=True)
    year: int = SField(index=True, unique=True)
    title: str
    motto: str = ""
    reflection: str = ""
    pdf_path: str = ""
    page_count: int = 0
    rotation: int = 0  # 0 | 90
    version: int = 1
    ai_summary: str = ""
    themes_json: str = "[]"
    groups_json: str = "[]"
    analysis_status: str = "none"  # 'none' | 'running' | 'done' | 'error'
    analysis_error: str = ""
    created_at: datetime = SField(default_factory=utc_now)
    updated_at: datetime = SField(default_factory=utc_now)


class VisionBoardPageEntity(SQLModel, table=True):
    id: Optional[int] = SField(default=None, primary_key=True)
    board_id: int = SField(index=True)
    version: int = 1
    page_no: int = 1
    image_path: str
    thumb_path: str
    width: int = 0
    height: int = 0


class VisionItemEntity(SQLModel, table=True):
    id: Optional[int] = SField(default=None, primary_key=True)
    board_id: int = SField(index=True)
    version: int = 1
    page_no: int = 1
    title: str
    description: str = ""
    emoji: str = "🎯"
    category: str = "Persönlich"
    bbox_json: str = "{}"  # {"x": float, "y": float, "w": float, "h": float}
    suggestion_json: str = "{}"
    group_key: str = ""
    linked_goal_id: Optional[str] = SField(default=None, index=True)
    is_achieved: bool = False
    status: str = SField(default="pending", index=True)  # 'pending' | 'accepted' | 'dismissed' | 'manual' | 'superseded'
    crop_path: str = ""
    created_at: datetime = SField(default_factory=utc_now)


class NoteEntity(SQLModel, table=True):
    id: Optional[int] = SField(default=None, primary_key=True)
    title: str = ""
    content: str = ""
    tags_json: str = "[]"
    color: str = "default"  # 'default' | 'amber' | 'emerald' | 'sky' | 'rose' | 'violet'
    is_pinned: bool = False
    created_at: datetime = SField(default_factory=utc_now)
    updated_at: datetime = SField(default_factory=utc_now)


class PushSubscriptionEntity(SQLModel, table=True):
    id: Optional[int] = SField(default=None, primary_key=True)
    endpoint: str = SField(index=True, unique=True)
    p256dh: str
    auth: str
    user_agent: str = ""
    created_at: datetime = SField(default_factory=utc_now)


class PushSettingsEntity(SQLModel, table=True):
    id: int = SField(default=1, primary_key=True)
    enabled: bool = False
    reminder_time: str = "20:30"
    timezone: str = "Europe/Berlin"
    only_if_no_entry: bool = True
    last_sent_date: str = ""
    updated_at: datetime = SField(default_factory=utc_now)
