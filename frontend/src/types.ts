export type TabKey = "today" | "training" | "health" | "coach" | "settings";

export interface ReadinessFactor {
  value: number | null;
  baseline?: number | null;
  z?: number;
  score: number;
  unit: string;
  mood?: number;
  energy?: number;
  soreness?: number;
  stress?: number;
}

export interface ReadinessData {
  score: number | null;
  zone: "push" | "normal" | "reduce" | "recover" | "no_data";
  label: string;
  recommendation: string;
  factors: Record<string, ReadinessFactor>;
  latest_date: string | null;
}

export interface AcwrData {
  acwr: number;
  zone: "undertraining" | "sweet_spot" | "caution" | "danger" | "no_data";
  label: string;
  acute_load: number;
  chronic_weekly_load: number;
  monotony: number;
  strain: number;
  monotony_warning: boolean;
  weekly_series: { week: string; load: number }[];
}

export interface MuscleVolumeItem {
  muscle: string;
  label: string;
  sets_7d: number;
  mev: number;
  mav: number;
  mrv: number;
  status: "below_mev" | "optimal" | "high" | "over_mrv";
}

export interface MuscleRecoveryItem {
  muscle: string;
  label: string;
  recovery_pct: number;
  state: "ready" | "recovering" | "fatigued";
  days_since_trained: number | null;
  reported_sore: boolean;
}

export interface E1rmTrend {
  exercise_name: string;
  latest_e1rm: number;
  best_e1rm: number;
  relative_e1rm?: number | null;
  best_relative_e1rm?: number | null;
  delta_pct: number;
  is_pr: boolean;
  status: "improving" | "plateau" | "declining";
  sessions: number;
  history: { date: string; e1rm: number }[];
}

export interface CorrelationInsight {
  id: string;
  title: string;
  correlation_r: number | null;
  strength: string;
  description: string;
}

export interface HealthDay {
  date: string;
  source: string;
  sleep_minutes: number | null;
  sleep_deep_min: number | null;
  sleep_rem_min: number | null;
  sleep_light_min: number | null;
  sleep_score: number | null;
  hrv_rmssd: number | null;
  resting_hr: number | null;
  steps: number | null;
  active_minutes: number | null;
  calories_active: number | null;
  spo2_pct: number | null;
  respiratory_rate: number | null;
  weight_kg: number | null;
  body_fat_pct?: number | null;
}

export interface WorkoutSummary {
  id: string;
  source: string;
  started_at: string;
  date: string;
  duration_min: number;
  title: string;
  notes: string | null;
  total_volume_kg: number;
  total_sets: number;
  session_load: number;
  rpe_avg: number | null;
}

export interface CheckinItem {
  id: number;
  created_at: string;
  date: string;
  transcript: string;
  mood: number | null;
  energy: number | null;
  soreness: number | null;
  stress: number | null;
  sore_muscles: string[];
  pain_flags: string[];
  available_days_week: number | null;
  tags: string[];
  summary: string | null;
  daily_recommendation: string | null;
  model_used: string | null;
  is_active_48h?: boolean;
}

export interface CoachPlan {
  id?: number;
  created_at: string;
  week_start: string;
  recommended_split: string;
  rationale: string;
  volume_adjustments: Record<string, string>;
  days: { day: string; session: string; focus: string; intensity: string }[];
  model_used?: string;
}

export interface UserProfile {
  goal: string;
  experience_level: string;
  preferred_days_per_week: number;
  session_duration_min: number;
  injuries_notes: string;
  sleep_target_hours: number;
}

export interface SyncLogItem {
  source: string;
  status: string;
  records_synced: number;
  message: string | null;
  synced_at: string;
}

export interface SleepDebtPoint {
  date: string;
  shortDate: string;
  sleep_hours: number;
  target_hours: number;
  debt_hours: number;
}

export interface SleepDebtData {
  debt_hours: number | null;
  zone: "optimal" | "moderate" | "high" | "no_data";
  label: string;
  target_hours: number;
  avg_sleep_14d_hours: number | null;
  estimated_personal_need_hours: number | null;
  training_bonus_nights: number;
  weekend_advice: string;
  hrv_calibration_hint: string | null;
  series_14d: SleepDebtPoint[];
}

export interface IllnessWarningData {
  active: boolean;
  level: "clear" | "watch" | "alert" | "no_data";
  title: string;
  advice: string;
  signals: string[];
  checked_date: string | null;
  baseline_days: number;
}

export interface RirSummary {
  avg_rir_7d: number | null;
  avg_rir_28d: number | null;
  stimulating_sets_7d: number;
  failure_sets_7d: number;
  logged_sets_7d: number;
  total_working_sets_7d: number;
  zone: "very_hard" | "optimal" | "moderate" | "light" | "no_data";
  label: string;
  advice: string;
  distribution: {
    rir_0: number;
    rir_1_2: number;
    rir_3: number;
    rir_4_plus: number;
  };
}

export interface BodyCompositionPoint {
  date: string;
  shortDate: string;
  weight_kg: number | null;
  trend_weight_kg: number | null;
  body_fat_pct: number | null;
  lbm_kg: number | null;
}

export interface BodyCompositionData {
  latest_weight_kg: number | null;
  latest_body_fat_pct: number | null;
  latest_lbm_kg: number | null;
  lbm_delta_kg: number | null;
  weekly_rate_kg: number | null;
  phase: "fast_bulk" | "lean_bulk" | "maintenance" | "cut" | "fast_cut" | "no_data";
  phase_label: string;
  advice: string;
  latest_date: string | null;
  series: BodyCompositionPoint[];
}

export interface DashboardOverview {
  readiness: ReadinessData;
  sleep_debt: SleepDebtData;
  illness_warning: IllnessWarningData;
  acwr: AcwrData;
  rir_summary?: RirSummary;
  body_composition?: BodyCompositionData;
  muscle_volume: MuscleVolumeItem[];
  muscle_recovery: MuscleRecoveryItem[];
  e1rm_trends: E1rmTrend[];
  correlations: CorrelationInsight[];
  latest_health: HealthDay | null;
  health_series: HealthDay[];
  recent_workouts: WorkoutSummary[];
  latest_checkin: CheckinItem | null;
  latest_plan: CoachPlan | null;
  profile: UserProfile;
  sync_logs: SyncLogItem[];
  integrations: {
    openai_configured: boolean;
    opengym_dir: string;
    google_configured: boolean;
    google_connected: boolean;
    google_needs_reauth: boolean;
    journal_url?: string;
  };
}

export interface DailyHistoryDay {
  date: string;
  short_date: string;
  weekday: string;
  readiness: number | null;
  zone: ReadinessData["zone"];
  label: string;
  factors: Record<string, ReadinessFactor>;
  hrv: number | null;
  rhr: number | null;
  sleep_hours: number | null;
  steps: number | null;
  sleep_debt_hours: number | null;
  sleep_debt_zone: SleepDebtData["zone"];
  acwr: number;
  acwr_zone: AcwrData["zone"];
  workout: { title: string; load: number; sets: number } | null;
  checkin_active: boolean;
  delta: number | null;
  drivers: string[];
}

export interface HistoryEvent {
  type: "readiness" | "sleep_debt" | "acwr";
  date: string;
  short_date: string;
  weekday: string;
  title: string;
  detail: string;
  direction: "up" | "down" | "neutral";
}

export interface DailyHistorySummary {
  avg_7d: number | null;
  avg_prev_7d: number | null;
  trend_delta: number | null;
  trend_label: "steigend" | "fallend" | "stabil";
  best_day: { date: string; short_date: string; weekday: string; readiness: number } | null;
  worst_day: { date: string; short_date: string; weekday: string; readiness: number } | null;
}

export interface DailyHistoryResponse {
  days: DailyHistoryDay[];
  events: HistoryEvent[];
  summary: DailyHistorySummary | null;
}
