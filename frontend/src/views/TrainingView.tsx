import React, { useEffect, useRef, useState } from "react";
import { Award, BarChart3, Check, ChevronDown, ChevronUp, Dumbbell, Flame, Gauge } from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api } from "../api";
import { MetricInfo } from "../components/MetricInfo";
import type { DashboardOverview } from "../types";

interface Props {
  data: DashboardOverview;
  onRefresh?: () => Promise<void>;
}

export const TrainingView: React.FC<Props> = ({ data, onRefresh }) => {
  const { acwr, rir_summary, muscle_volume, muscle_recovery, e1rm_trends, recent_workouts } = data;
  const [selectedEx, setSelectedEx] = useState<string>(e1rm_trends[0]?.exercise_name || "");
  const [exMenuOpen, setExMenuOpen] = useState<boolean>(false);
  const [expandedWorkout, setExpandedWorkout] = useState<string | null>(null);
  const [loadingWorkoutId, setLoadingWorkoutId] = useState<string | null>(null);
  const [savingRirKey, setSavingRirKey] = useState<string | null>(null);
  const [workoutSets, setWorkoutSets] = useState<Record<string, any[]>>({});
  const exMenuRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!selectedEx && e1rm_trends.length > 0) {
      setSelectedEx(e1rm_trends[0].exercise_name);
    }
  }, [e1rm_trends, selectedEx]);

  useEffect(() => {
    if (!exMenuOpen) return;
    const onPointerDown = (e: MouseEvent) => {
      if (exMenuRef.current && !exMenuRef.current.contains(e.target as Node)) {
        setExMenuOpen(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setExMenuOpen(false);
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [exMenuOpen]);

  const activeTrend = e1rm_trends.find((t) => t.exercise_name === selectedEx) || e1rm_trends[0];

  const toggleWorkout = async (id: string) => {
    if (expandedWorkout === id) {
      setExpandedWorkout(null);
      return;
    }
    setExpandedWorkout(id);
    if (!workoutSets[id]) {
      setLoadingWorkoutId(id);
      try {
        const res = await api.getWorkoutDetail(id);
        setWorkoutSets((prev) => ({ ...prev, [id]: res.sets || [] }));
      } catch {
        setWorkoutSets((prev) => ({ ...prev, [id]: [] }));
      } finally {
        setLoadingWorkoutId((cur) => (cur === id ? null : cur));
      }
    }
  };

  const handleWorkoutRir = async (workoutId: string, rir: number | null) => {
    setSavingRirKey(`w:${workoutId}`);
    try {
      await api.updateWorkoutRir(workoutId, rir);
      const res = await api.getWorkoutDetail(workoutId);
      setWorkoutSets((prev) => ({ ...prev, [workoutId]: res.sets || [] }));
      if (onRefresh) await onRefresh();
    } finally {
      setSavingRirKey(null);
    }
  };

  const handleSetRir = async (workoutId: string, setId: number, rir: number | null) => {
    setSavingRirKey(`s:${setId}`);
    try {
      const updated = await api.updateSetRir(workoutId, setId, rir);
      setWorkoutSets((prev) => ({
        ...prev,
        [workoutId]: (prev[workoutId] || []).map((s) =>
          s.id === setId ? { ...s, rpe: updated.rpe, estimated_1rm: updated.estimated_1rm } : s
        ),
      }));
      if (onRefresh) await onRefresh();
    } finally {
      setSavingRirKey(null);
    }
  };

  return (
    <div className="space-y-4">
      {/* Top scientific load cards */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <div className="glass-card rounded-2xl p-4">
          <div className="text-xs text-slate-400 flex items-center justify-between">
            <span>ACWR (7d / 28d)</span>
            <MetricInfo metric="acwr" />
          </div>
          <div className="text-2xl font-bold text-white mt-1 tabular-nums">{acwr.acwr || "—"}</div>
          <div className="text-xs text-emerald-300 mt-1">{acwr.label}</div>
        </div>
        <div className="glass-card rounded-2xl p-4">
          <div className="text-xs text-slate-400">Akut-Last (7d)</div>
          <div className="text-2xl font-bold text-white mt-1 tabular-nums">{acwr.acute_load}</div>
          <div className="text-xs text-slate-400 mt-1">Chronisch Ø: {acwr.chronic_weekly_load}</div>
        </div>
        <div className="glass-card rounded-2xl p-4">
          <div className="text-xs text-slate-400 flex items-center justify-between">
            <span>Trainings-Monotonie</span>
            <MetricInfo metric="monotony" />
          </div>
          <div className="text-2xl font-bold text-white mt-1 tabular-nums">{acwr.monotony}</div>
          <div className={`text-xs mt-1 ${acwr.monotony_warning ? "text-amber-300" : "text-slate-400"}`}>
            {acwr.monotony_warning ? "Zu eintönig (>2,0)" : "Gute Variation"}
          </div>
        </div>
        <div className="glass-card rounded-2xl p-4">
          <div className="text-xs text-slate-400 flex items-center justify-between">
            <span>Weekly Strain</span>
            <MetricInfo metric="strain" />
          </div>
          <div className="text-2xl font-bold text-white mt-1 tabular-nums">{acwr.strain}</div>
          <div
            className={`text-xs mt-1 ${
              acwr.strain > 5500
                ? "text-rose-300"
                : acwr.strain >= 3500
                ? "text-amber-300"
                : acwr.strain >= 1500
                ? "text-emerald-300"
                : "text-slate-400"
            }`}
          >
            {acwr.strain > 5500
              ? "Sehr hoch (>5.500 · Deload prüfen)"
              : acwr.strain >= 3500
              ? "Hoch (3.500–5.500 · Erholung beachten)"
              : acwr.strain >= 1500
              ? "Optimal (1.500–3.500)"
              : "Niedrig (<1.500 · Locker)"}
          </div>
        </div>
      </div>

      {/* RIR (Reps in Reserve) Intensity Card */}
      {rir_summary && (
        <div className="glass-card rounded-2xl p-5">
          <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
            <div>
              <h3 className="text-base font-semibold text-white flex items-center gap-2">
                <Flame className="w-4 h-4 text-amber-400" />
                RIR &amp; Trainingsintensität (7 Tage)
                <MetricInfo metric="rir" />
              </h3>
              <p className="text-xs text-slate-400">{rir_summary.advice}</p>
            </div>
            <span
              className={`text-xs px-2.5 py-1 rounded-full border font-medium ${
                rir_summary.zone === "optimal"
                  ? "bg-emerald-500/15 text-emerald-300 border-emerald-500/30"
                  : rir_summary.zone === "very_hard"
                  ? "bg-rose-500/15 text-rose-300 border-rose-500/30"
                  : rir_summary.zone === "moderate"
                  ? "bg-cyan-500/15 text-cyan-300 border-cyan-500/30"
                  : "bg-slate-800 text-slate-300 border-slate-700"
              }`}
            >
              {rir_summary.label}
            </span>
          </div>

          <div className="grid grid-cols-3 gap-2.5 mb-3">
            <div className="rounded-xl bg-slate-900/75 border border-slate-800/80 p-3">
              <div className="text-[11px] text-slate-400">Ø RIR (7T / 28T)</div>
              <div className="text-lg sm:text-xl font-bold text-white tabular-nums mt-0.5">
                {rir_summary.avg_rir_7d !== null ? `${rir_summary.avg_rir_7d}` : "—"}
                <span className="text-xs font-normal text-slate-400 ml-1">
                  {rir_summary.avg_rir_28d !== null ? `/ ${rir_summary.avg_rir_28d}` : ""}
                </span>
              </div>
            </div>
            <div className="rounded-xl bg-slate-900/75 border border-slate-800/80 p-3">
              <div className="text-[11px] text-slate-400">Stimulierende Sätze (≤ 3 RIR)</div>
              <div className="text-lg sm:text-xl font-bold text-emerald-300 tabular-nums mt-0.5">
                {rir_summary.stimulating_sets_7d}
                <span className="text-xs font-normal text-slate-400 ml-1">/ {rir_summary.total_working_sets_7d}</span>
              </div>
            </div>
            <div className="rounded-xl bg-slate-900/75 border border-slate-800/80 p-3">
              <div className="text-[11px] text-slate-400">Muskelversagen (0 RIR)</div>
              <div className="text-lg sm:text-xl font-bold text-rose-300 tabular-nums mt-0.5">
                {rir_summary.failure_sets_7d}
                <span className="text-xs font-normal text-slate-400 ml-1">Sätze</span>
              </div>
            </div>
          </div>

          {rir_summary.logged_sets_7d > 0 && (
            <div className="space-y-1.5">
              <div className="h-2.5 w-full rounded-full overflow-hidden bg-slate-800 flex">
                {[
                  { count: rir_summary.distribution.rir_0, color: "bg-rose-500", title: "0 RIR" },
                  { count: rir_summary.distribution.rir_1_2, color: "bg-emerald-500", title: "1–2 RIR" },
                  { count: rir_summary.distribution.rir_3, color: "bg-cyan-500", title: "3 RIR" },
                  { count: rir_summary.distribution.rir_4_plus, color: "bg-slate-500", title: "4+ RIR" },
                ].map((seg) => (
                  <div
                    key={seg.title}
                    style={{ width: `${(seg.count / rir_summary.logged_sets_7d) * 100}%` }}
                    className={`${seg.color} h-full`}
                    title={`${seg.title}: ${seg.count} Sätze`}
                  />
                ))}
              </div>
              <div className="flex flex-wrap gap-3 text-[11px] text-slate-400">
                <span className="inline-flex items-center gap-1"><span className="w-2 h-2 rounded-full bg-rose-500" /> 0 RIR: {rir_summary.distribution.rir_0}</span>
                <span className="inline-flex items-center gap-1"><span className="w-2 h-2 rounded-full bg-emerald-500" /> 1–2 RIR: {rir_summary.distribution.rir_1_2}</span>
                <span className="inline-flex items-center gap-1"><span className="w-2 h-2 rounded-full bg-cyan-500" /> 3 RIR: {rir_summary.distribution.rir_3}</span>
                <span className="inline-flex items-center gap-1"><span className="w-2 h-2 rounded-full bg-slate-500" /> 4+ RIR: {rir_summary.distribution.rir_4_plus}</span>
              </div>
            </div>
          )}
        </div>
      )}

      {/* Muscle Recovery Heatmap + MEV/MAV/MRV Volume */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="glass-card rounded-2xl p-5">
          <div className="flex items-center justify-between mb-3">
            <div>
              <h3 className="text-base font-semibold text-white flex items-center gap-2">
                <Gauge className="w-4 h-4 text-emerald-400" />
                Muskel-Regenerations-Heatmap
                <MetricInfo metric="muscle_recovery" />
              </h3>
              <p className="text-xs text-slate-400">Zeitabstand × Satzvolumen × Fitbit-Readiness</p>
            </div>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-2 gap-2.5">
            {muscle_recovery.map((m) => {
              const barColor =
                m.state === "ready"
                  ? "bg-emerald-500"
                  : m.state === "recovering"
                  ? "bg-amber-400"
                  : "bg-rose-500";
              return (
                <div key={m.muscle} className="rounded-xl bg-slate-900/75 border border-slate-800/80 p-3">
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-medium text-slate-100">{m.label}</span>
                    <span className="tabular-nums font-semibold text-white">{m.recovery_pct}%</span>
                  </div>
                  <div className="h-1.5 w-full bg-slate-800 rounded-full overflow-hidden mt-2">
                    <div className={`h-full rounded-full ${barColor}`} style={{ width: `${m.recovery_pct}%` }} />
                  </div>
                  <div className="text-[10px] text-slate-400 mt-1.5 flex justify-between">
                    <span>{m.days_since_trained !== null ? `vor ${m.days_since_trained}d` : "Frisch"}</span>
                    {m.reported_sore && <span className="text-rose-300">Muskelkater</span>}
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        <div className="glass-card rounded-2xl p-5">
          <div className="mb-3">
            <h3 className="text-base font-semibold text-white flex items-center gap-2">
              <BarChart3 className="w-4 h-4 text-cyan-400" />
              Wochenvolumen vs. MEV / MAV / MRV
              <MetricInfo metric="mev_mrv" />
            </h3>
            <p className="text-xs text-slate-400">Effektive Arbeitssätze der letzten 7 Tage</p>
          </div>
          <div className="space-y-2.5">
            {muscle_volume.map((mv) => {
              const pct = Math.min(100, Math.round((mv.sets_7d / mv.mrv) * 100));
              const badgeColor =
                mv.status === "optimal"
                  ? "text-emerald-300"
                  : mv.status === "high"
                  ? "text-cyan-300"
                  : mv.status === "over_mrv"
                  ? "text-rose-300"
                  : "text-amber-300";
              const barColor =
                mv.status === "optimal"
                  ? "bg-emerald-500"
                  : mv.status === "high"
                  ? "bg-cyan-400"
                  : mv.status === "over_mrv"
                  ? "bg-rose-500"
                  : "bg-amber-400";
              return (
                <div key={mv.muscle}>
                  <div className="flex items-center justify-between text-xs mb-1">
                    <span className="text-slate-200 font-medium">{mv.label}</span>
                    <span className={`tabular-nums ${badgeColor}`}>
                      {mv.sets_7d} Sätze <span className="text-slate-500">(MEV {mv.mev} / MRV {mv.mrv})</span>
                    </span>
                  </div>
                  <div className="h-2 w-full bg-slate-800/90 rounded-full overflow-hidden">
                    <div className={`h-full rounded-full ${barColor}`} style={{ width: `${pct}%` }} />
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </div>

      {/* e1RM & Weekly Load Charts */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="glass-card rounded-2xl p-5 min-w-0">
          <div className="flex flex-col gap-2.5 mb-4 min-w-0">
            <div className="min-w-0">
              <h3 className="text-base font-semibold text-white flex items-center gap-2">
                <Award className="w-4 h-4 text-amber-400 shrink-0" />
                <span>e1RM Progression (Epley)</span>
                <MetricInfo metric="e1rm" />
              </h3>
              {activeTrend && (
                <p className="text-xs text-slate-400 mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5">
                  <span>
                    Aktuell: <span className="text-white font-semibold">{activeTrend.latest_e1rm} kg</span> · Best: {activeTrend.best_e1rm} kg ({activeTrend.delta_pct >= 0 ? "+" : ""}{activeTrend.delta_pct}%)
                  </span>
                  {activeTrend.relative_e1rm !== null && activeTrend.relative_e1rm !== undefined && (
                    <span
                      className="rounded-md bg-cyan-500/15 border border-cyan-500/30 px-1.5 py-0.5 text-[11px] font-medium text-cyan-200 tabular-nums"
                      title="Relatives e1RM ÷ Körpergewicht"
                    >
                      {activeTrend.relative_e1rm.toFixed(2)}× BW
                    </span>
                  )}
                </p>
              )}
            </div>
            {e1rm_trends.length > 0 && activeTrend && (
              <div ref={exMenuRef} className="relative w-full min-w-0">
                <button
                  type="button"
                  onClick={() => setExMenuOpen((o) => !o)}
                  aria-expanded={exMenuOpen}
                  className="w-full flex items-center justify-between gap-2 rounded-xl bg-slate-900/95 hover:bg-slate-800/90 border border-slate-700/80 px-3 py-2 text-xs text-slate-100 transition cursor-pointer"
                >
                  <span className="truncate text-left">
                    {activeTrend.exercise_name}
                  </span>
                  <span className="inline-flex items-center gap-1.5 shrink-0">
                    {activeTrend.is_pr && (
                      <span className="rounded-md bg-emerald-500/15 border border-emerald-500/30 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-300">
                        ★ PR
                      </span>
                    )}
                    <ChevronDown className={`w-3.5 h-3.5 text-slate-400 transition-transform ${exMenuOpen ? "rotate-180" : ""}`} />
                  </span>
                </button>

                {exMenuOpen && (
                  <div className="absolute left-0 right-0 mt-1.5 z-30 max-h-64 overflow-y-auto rounded-xl bg-[#0c1322] border border-slate-700/90 shadow-2xl p-1 space-y-0.5">
                    {e1rm_trends.map((t) => {
                      const isSelected = t.exercise_name === activeTrend.exercise_name;
                      return (
                        <button
                          key={t.exercise_name}
                          type="button"
                          onClick={() => {
                            setSelectedEx(t.exercise_name);
                            setExMenuOpen(false);
                          }}
                          className={`w-full flex items-start justify-between gap-2 rounded-lg px-2.5 py-2 text-xs text-left transition cursor-pointer ${
                            isSelected
                              ? "bg-emerald-500/15 text-emerald-200"
                              : "text-slate-200 hover:bg-slate-800/80"
                          }`}
                        >
                          <span className="whitespace-normal break-words leading-snug">{t.exercise_name}</span>
                          <span className="inline-flex items-center gap-1.5 shrink-0 mt-0.5">
                            {t.is_pr && (
                              <span className="rounded bg-emerald-500/15 border border-emerald-500/30 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-300">
                                ★ PR
                              </span>
                            )}
                            {isSelected && <Check className="w-3.5 h-3.5 text-emerald-400" />}
                          </span>
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>
            )}
          </div>
          <div className="h-56 w-full">
            {activeTrend ? (
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={activeTrend.history}>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.12)" />
                  <XAxis dataKey="date" tick={{ fill: "#94a3b8", fontSize: 11 }} tickFormatter={(v) => String(v).slice(5)} />
                  <YAxis tick={{ fill: "#94a3b8", fontSize: 11 }} domain={["auto", "auto"]} />
                  <Tooltip
                    contentStyle={{ backgroundColor: "#0f172a", borderColor: "#334155", borderRadius: 12, fontSize: 12 }}
                  />
                  <Line type="monotone" dataKey="e1rm" name="e1RM (kg)" stroke="#10b981" strokeWidth={2.5} dot={{ r: 3 }} />
                </LineChart>
              </ResponsiveContainer>
            ) : (
              <div className="h-full flex items-center justify-center text-xs text-slate-500">
                Mindestens 2 Einheiten pro Übung für e1RM-Trend nötig.
              </div>
            )}
          </div>
        </div>

        <div className="glass-card rounded-2xl p-5">
          <h3 className="text-base font-semibold text-white mb-1">Wöchentliche Trainingslast (6 Wochen)</h3>
          <p className="text-xs text-slate-400 mb-4">Session-Load Verlauf für ACWR-Kontrolle</p>
          <div className="h-56 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={acwr.weekly_series}>
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.12)" />
                <XAxis dataKey="week" tick={{ fill: "#94a3b8", fontSize: 11 }} />
                <YAxis tick={{ fill: "#94a3b8", fontSize: 11 }} />
                <Tooltip
                  contentStyle={{ backgroundColor: "#0f172a", borderColor: "#334155", borderRadius: 12, fontSize: 12 }}
                />
                <Bar dataKey="load" name="Load" fill="#06b6d4" radius={[6, 6, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      {/* Workout History */}
      <div className="glass-card rounded-2xl p-5">
        <h3 className="text-base font-semibold text-white flex items-center gap-2 mb-3">
          <Dumbbell className="w-4 h-4 text-emerald-400" />
          OpenGym Einheiten
        </h3>
        <div className="space-y-2">
          {recent_workouts.length === 0 && (
            <p className="text-xs text-slate-400">Keine Workouts vorhanden.</p>
          )}
          {recent_workouts.map((w) => {
            const isOpen = expandedWorkout === w.id;
            const sets = workoutSets[w.id] || [];
            return (
              <div key={w.id} className="rounded-xl bg-slate-900/75 border border-slate-800/80 overflow-hidden">
                <button
                  onClick={() => toggleWorkout(w.id)}
                  className="w-full px-4 py-3 flex items-center justify-between text-left hover:bg-slate-800/40 transition cursor-pointer"
                >
                  <div>
                    <div className="text-sm font-medium text-white">{w.title}</div>
                    <div className="text-xs text-slate-400 mt-0.5">
                      {w.date} · {Math.round(w.duration_min)} Min · {w.total_sets} Sätze · {Math.round(w.total_volume_kg).toLocaleString("de-DE")} kg
                    </div>
                  </div>
                  <div className="flex items-center gap-2 text-xs text-cyan-300">
                    {w.rpe_avg !== null && w.rpe_avg !== undefined && w.rpe_avg >= 5 && w.rpe_avg <= 10 && (
                      <span className="px-2 py-0.5 rounded-full bg-amber-500/15 border border-amber-500/30 text-amber-300 font-medium tabular-nums">
                        Ø RIR {(10 - w.rpe_avg).toFixed(1)}
                      </span>
                    )}
                    <span className="hidden sm:inline">Load {Math.round(w.session_load)}</span>
                    {isOpen ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
                  </div>
                </button>
                {isOpen && (
                  <div className="px-4 pb-3 pt-2 border-t border-slate-800/80 text-xs space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2 pb-1 border-b border-slate-800/60">
                      <span className="text-[11px] text-slate-400">Workout-RIR schnell setzen:</span>
                      <div className="flex items-center gap-1">
                        {[0, 1, 2, 3, 4].map((val) => {
                          const curWorkoutRir =
                            w.rpe_avg !== null && w.rpe_avg !== undefined ? Math.round((10 - w.rpe_avg) * 10) / 10 : null;
                          const active = curWorkoutRir !== null && Math.abs(curWorkoutRir - val) < 0.25;
                          return (
                            <button
                              key={val}
                              type="button"
                              disabled={savingRirKey === `w:${w.id}`}
                              onClick={() => handleWorkoutRir(w.id, active ? null : val)}
                              className={`px-2 py-1 rounded-lg text-[11px] font-semibold border transition cursor-pointer ${
                                active
                                  ? "bg-amber-500/25 border-amber-400/50 text-amber-200"
                                  : "bg-slate-950 border-slate-800 text-slate-400 hover:text-white"
                              }`}
                            >
                              {val} RIR
                            </button>
                          );
                        })}
                      </div>
                    </div>
                    {loadingWorkoutId === w.id ? (
                      <div className="text-slate-500">Lade Sätze...</div>
                    ) : sets.length === 0 ? (
                      <div className="text-slate-500">Keine Arbeitssätze in dieser Einheit gespeichert.</div>
                    ) : (
                      sets.map((s) => {
                        const setRir =
                          s.rpe !== null && s.rpe !== undefined && s.rpe >= 5 && s.rpe <= 10
                            ? Math.round((10 - s.rpe) * 10) / 10
                            : null;
                        return (
                          <div key={s.id} className="flex flex-wrap items-center justify-between gap-2 text-slate-300 py-0.5">
                            <span className="min-w-0">
                              {s.exercise_name}{" "}
                              {s.is_warmup ? <span className="text-slate-500">(Warmup)</span> : null}
                            </span>
                            <div className="flex items-center gap-2 shrink-0">
                              {!s.is_warmup && (
                                <div className="flex items-center gap-0.5">
                                  {[0, 1, 2, 3, 4].map((rVal) => {
                                    const active = setRir !== null && Math.abs(setRir - rVal) < 0.25;
                                    return (
                                      <button
                                        key={rVal}
                                        type="button"
                                        disabled={savingRirKey === `s:${s.id}`}
                                        onClick={() => handleSetRir(w.id, s.id, active ? null : rVal)}
                                        title={`${rVal} RIR`}
                                        className={`w-6 h-6 rounded-md text-[10px] font-mono border transition cursor-pointer ${
                                          active
                                            ? "bg-amber-500/25 border-amber-400/50 text-amber-200 font-bold"
                                            : "bg-slate-950 border-slate-800/80 text-slate-500 hover:text-slate-200"
                                        }`}
                                      >
                                        {rVal}
                                      </button>
                                    );
                                  })}
                                </div>
                              )}
                              <span className="tabular-nums font-medium">
                                {s.weight_kg} kg × {s.reps} {s.estimated_1rm > 0 ? `(e1RM ${s.estimated_1rm})` : ""}
                              </span>
                            </div>
                          </div>
                        );
                      })
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
};
