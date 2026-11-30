import React from "react";
import { Activity, ArrowRight, Flame, HeartPulse, Mic, Moon, ShieldAlert, Sparkles, TrendingUp, Zap } from "lucide-react";
import { DailyHistoryCard } from "../components/DailyHistoryCard";
import { MetricInfo } from "../components/MetricInfo";
import { ReadinessRing } from "../components/ReadinessRing";
import type { DashboardOverview, TabKey } from "../types";

interface Props {
  data: DashboardOverview;
  onNavigate: (tab: TabKey) => void;
  onQuickVoice: () => void;
  onSeedDemo: () => void;
  seeding: boolean;
}

const ACWR_BADGE: Record<string, string> = {
  sweet_spot: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
  undertraining: "bg-sky-500/15 text-sky-300 border-sky-500/30",
  caution: "bg-amber-500/15 text-amber-300 border-amber-500/30",
  danger: "bg-rose-500/15 text-rose-300 border-rose-500/30",
  no_data: "bg-slate-700/40 text-slate-300 border-slate-600/40",
};

export const TodayView: React.FC<Props> = ({ data, onNavigate, onQuickVoice, onSeedDemo, seeding }) => {
  const { readiness, sleep_debt, illness_warning, acwr, latest_health, recent_workouts, latest_checkin, muscle_recovery } = data;
  const hasAnyData = readiness.score !== null || recent_workouts.length > 0;
  const latestWorkout = recent_workouts[0] || null;
  const readyMuscles = muscle_recovery.filter((m) => m.recovery_pct >= 85).slice(0, 4);

  const sleepHours = latest_health?.sleep_minutes ? (latest_health.sleep_minutes / 60).toFixed(1) : "—";
  const debtColor =
    sleep_debt?.zone === "high"
      ? "text-rose-300"
      : sleep_debt?.zone === "moderate"
      ? "text-amber-300"
      : "text-emerald-300";

  return (
    <div className="space-y-4">
      {!hasAnyData && (
        <div className="glass-card rounded-2xl p-5 border-emerald-500/30">
          <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
            <div>
              <h2 className="text-lg font-semibold text-white">Willkommen bei PulseGym</h2>
              <p className="text-sm text-slate-300 mt-1">
                Noch keine OpenGym- oder Fitbit-Daten vorhanden. Synchronisiere deinen Stack in den Einstellungen oder lade 45 Tage realistische Demo-Daten zum Testen.
              </p>
            </div>
            <button
              onClick={onSeedDemo}
              disabled={seeding}
              className="shrink-0 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-semibold px-4 py-2.5 text-sm transition cursor-pointer disabled:opacity-60"
            >
              {seeding ? "Lade Demo-Daten..." : "45-Tage Demo laden"}
            </button>
          </div>
        </div>
      )}

      {illness_warning?.active && (
        <div
          className={`glass-card rounded-2xl p-4 border ${
            illness_warning.level === "alert"
              ? "border-rose-500/40 bg-rose-500/10"
              : "border-amber-500/40 bg-amber-500/10"
          }`}
        >
          <div className="flex items-start justify-between gap-3">
            <div className="flex items-start gap-2.5">
              <ShieldAlert
                className={`w-5 h-5 shrink-0 mt-0.5 ${
                  illness_warning.level === "alert" ? "text-rose-400" : "text-amber-400"
                }`}
              />
              <div className="space-y-1.5">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-semibold text-white">{illness_warning.title}</span>
                  <MetricInfo metric="illness_warning" />
                </div>
                <p className="text-xs text-slate-200 leading-relaxed">{illness_warning.advice}</p>
                {illness_warning.signals?.length > 0 && (
                  <div className="flex flex-wrap gap-1.5 pt-0.5">
                    {illness_warning.signals.map((s) => (
                      <span
                        key={s}
                        className="rounded-lg bg-slate-950/60 border border-slate-700/70 px-2 py-0.5 text-[11px] text-slate-200"
                      >
                        {s}
                      </span>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Hero: Readiness + ACWR + Coach */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <div className="glass-card rounded-2xl p-5 lg:col-span-5 flex flex-col items-center justify-between relative">
          <div className="absolute top-4 right-4">
            <MetricInfo metric="readiness" />
          </div>
          <ReadinessRing readiness={readiness} />
          <p className="text-xs sm:text-sm text-slate-300 text-center mt-3 leading-relaxed">
            {readiness.recommendation}
          </p>

          <div className="w-full grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-2 gap-2 mt-4">
            {Object.entries(readiness.factors).map(([key, factor]) => {
              const labelMap: Record<string, string> = {
                hrv: "HRV (3d)",
                rhr: "Ruhepuls",
                sleep: "Schlaf",
                subjective: "Check-in",
              };
              return (
                <div key={key} className="rounded-xl bg-slate-900/70 border border-slate-800/80 px-3 py-2">
                  <div className="text-[11px] text-slate-400">{labelMap[key] || key}</div>
                  <div className="flex items-baseline justify-between mt-0.5">
                    <span className="text-sm font-semibold text-white tabular-nums">
                      {factor.value !== null ? `${factor.value} ${factor.unit}` : "—"}
                    </span>
                    <span className="text-[11px] text-emerald-400 font-medium">{factor.score}p</span>
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        <div className="lg:col-span-7 flex flex-col gap-4">
          {/* Quick Voice Check-in CTA */}
          <div className="glass-card rounded-2xl p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-cyan-500/20">
            <div className="space-y-1">
              <div className="inline-flex items-center gap-1.5 text-xs font-medium text-cyan-300">
                <Sparkles className="w-3.5 h-3.5" />
                KI-Coach & Voice-Check-in
              </div>
              <h3 className="text-base font-semibold text-white">
                {latest_checkin?.is_active_48h
                  ? "Letztes Check-in aktiv (<48h)"
                  : "Wie fühlst du dich heute?"}
              </h3>
              <p className="text-xs sm:text-sm text-slate-300 line-clamp-2">
                {latest_checkin?.is_active_48h && latest_checkin.daily_recommendation
                  ? latest_checkin.daily_recommendation
                  : latest_checkin
                  ? "Letztes Check-in ist älter als 48 h (nicht mehr im Score aktiv) – sprich kurz ein für ein Update."
                  : "Sprich kurz ein (z. B. Schlaf, Muskelkater, verfügbare Tage) – der Coach passt Training & Split direkt an."}
              </p>
            </div>
            <button
              onClick={onQuickVoice}
              className="shrink-0 inline-flex items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-emerald-500 to-cyan-500 hover:from-emerald-400 hover:to-cyan-400 text-slate-950 font-semibold px-4 py-3 text-sm shadow-lg shadow-emerald-500/20 transition cursor-pointer"
            >
              <Mic className="w-4 h-4" />
              Sprach-Check-in
            </button>
          </div>

          {/* ACWR & Vitals row */}
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            <div className="glass-card rounded-2xl p-3.5">
              <div className="flex items-center justify-between text-slate-400 text-xs">
                <span className="inline-flex items-center gap-1">
                  ACWR <MetricInfo metric="acwr" />
                </span>
                <Activity className="w-3.5 h-3.5 text-emerald-400" />
              </div>
              <div className="text-2xl font-bold text-white mt-1 tabular-nums">{acwr.acwr || "—"}</div>
              <span className={`mt-1.5 inline-block text-[10px] px-2 py-0.5 rounded-full border ${ACWR_BADGE[acwr.zone]}`}>
                {acwr.zone === "sweet_spot" ? "Sweet Spot" : acwr.label.split("(")[0].trim()}
              </span>
            </div>

            <div className="glass-card rounded-2xl p-3.5">
              <div className="flex items-center justify-between text-slate-400 text-xs">
                <span className="inline-flex items-center gap-1">
                  Schlaf <MetricInfo metric="sleep_debt" />
                </span>
                <Moon className="w-3.5 h-3.5 text-indigo-400" />
              </div>
              <div className="text-2xl font-bold text-white mt-1 tabular-nums">{sleepHours} h</div>
              <div className="text-[11px] text-slate-400 mt-1 flex flex-wrap items-center gap-x-1.5">
                {sleep_debt?.debt_hours !== null && sleep_debt?.debt_hours !== undefined ? (
                  <span className={debtColor}>
                    {sleep_debt.debt_hours < 0.2 ? "Konto: 0 h" : `Defizit: −${sleep_debt.debt_hours.toFixed(1)} h`}
                  </span>
                ) : latest_health?.sleep_deep_min ? (
                  <span>Tief: {Math.round(latest_health.sleep_deep_min)}m</span>
                ) : (
                  <span>Fitbit / HC</span>
                )}
              </div>
            </div>

            <div className="glass-card rounded-2xl p-3.5">
              <div className="flex items-center justify-between text-slate-400 text-xs">
                <span>HRV / RHR</span>
                <HeartPulse className="w-3.5 h-3.5 text-rose-400" />
              </div>
              <div className="text-2xl font-bold text-white mt-1 tabular-nums">
                {latest_health?.hrv_rmssd ? `${Math.round(latest_health.hrv_rmssd)} ms` : "—"}
              </div>
              <div className="text-[11px] text-slate-400 mt-1">
                RHR: {latest_health?.resting_hr ? `${Math.round(latest_health.resting_hr)} bpm` : "—"}
              </div>
            </div>

            <div className="glass-card rounded-2xl p-3.5">
              <div className="flex items-center justify-between text-slate-400 text-xs">
                <span>Schritte</span>
                <Flame className="w-3.5 h-3.5 text-amber-400" />
              </div>
              <div className="text-2xl font-bold text-white mt-1 tabular-nums">
                {latest_health?.steps ? latest_health.steps.toLocaleString("de-DE") : "—"}
              </div>
              <div className="text-[11px] text-slate-400 mt-1">
                {latest_health?.weight_kg ? `${latest_health.weight_kg} kg` : "Fitbit Air"}
              </div>
            </div>
          </div>

          {/* Latest Workout & Ready Muscles */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div className="glass-card rounded-2xl p-4 flex flex-col justify-between">
              <div>
                <div className="flex items-center justify-between text-xs text-slate-400">
                  <span>Letztes OpenGym Workout</span>
                  <TrendingUp className="w-3.5 h-3.5 text-cyan-400" />
                </div>
                {latestWorkout ? (
                  <>
                    <div className="text-base font-semibold text-white mt-1">{latestWorkout.title}</div>
                    <div className="text-xs text-slate-400 mt-0.5">
                      {latestWorkout.date} · {Math.round(latestWorkout.duration_min)} Min · {latestWorkout.total_sets} Sätze
                    </div>
                    <div className="mt-2 text-sm text-emerald-300 font-medium tabular-nums">
                      Volumen: {Math.round(latestWorkout.total_volume_kg).toLocaleString("de-DE")} kg
                    </div>
                  </>
                ) : (
                  <p className="text-xs text-slate-400 mt-2">Noch kein Workout synchronisiert.</p>
                )}
              </div>
              <button
                onClick={() => onNavigate("training")}
                className="mt-3 inline-flex items-center gap-1 text-xs font-medium text-cyan-300 hover:text-cyan-200 cursor-pointer"
              >
                Trainings-Analyse öffnen <ArrowRight className="w-3.5 h-3.5" />
              </button>
            </div>

            <div className="glass-card rounded-2xl p-4 flex flex-col justify-between">
              <div>
                <div className="flex items-center justify-between text-xs text-slate-400">
                  <span>Erholte Muskelgruppen</span>
                  <Zap className="w-3.5 h-3.5 text-emerald-400" />
                </div>
                <div className="flex flex-wrap gap-1.5 mt-2.5">
                  {readyMuscles.length > 0 ? (
                    readyMuscles.map((m) => (
                      <span
                        key={m.muscle}
                        className="rounded-lg bg-emerald-500/15 border border-emerald-500/30 px-2.5 py-1 text-xs text-emerald-200"
                      >
                        {m.label} · {m.recovery_pct}%
                      </span>
                    ))
                  ) : (
                    <span className="text-xs text-slate-400">Aktuell hohe Belastung – Regeneration läuft.</span>
                  )}
                </div>
              </div>
              <button
                onClick={() => onNavigate("coach")}
                className="mt-3 inline-flex items-center gap-1 text-xs font-medium text-emerald-300 hover:text-emerald-200 cursor-pointer"
              >
                Wochenplan empfehlen lassen <ArrowRight className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>
        </div>
      </div>

      {hasAnyData && (
        <DailyHistoryCard
          refreshKey={`${latest_health?.date ?? ""}|${latest_checkin?.id ?? ""}|${recent_workouts[0]?.id ?? ""}`}
        />
      )}
    </div>
  );
};
