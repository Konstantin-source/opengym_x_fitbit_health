import React from "react";
import { Activity, BedDouble, HeartPulse, Lightbulb, Moon, Scale, ShieldAlert, ShieldCheck } from "lucide-react";
import {
  Area,
  AreaChart,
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
import { MetricInfo } from "../components/MetricInfo";
import type { DashboardOverview } from "../types";

interface Props {
  data: DashboardOverview;
  days: number;
  onDaysChange: (days: number) => void;
}

export const HealthView: React.FC<Props> = ({ data, days, onDaysChange }) => {
  const series = data.health_series.map((d) => ({
    ...d,
    shortDate: d.date.slice(5),
    sleep_hours: d.sleep_minutes ? Number((d.sleep_minutes / 60).toFixed(2)) : null,
  }));

  const bodyComp = data.body_composition;
  const bodyPoints =
    bodyComp?.series && bodyComp.series.length > 0
      ? bodyComp.series
      : series
          .filter((d) => d.weight_kg !== null || (d.body_fat_pct !== null && d.body_fat_pct !== undefined))
          .map((d) => ({
            date: d.date,
            shortDate: d.shortDate,
            weight_kg: d.weight_kg,
            trend_weight_kg: d.weight_kg,
            body_fat_pct: d.body_fat_pct ?? null,
            lbm_kg: null,
          }));
  const weightPoints = bodyPoints.filter((d): d is typeof d & { weight_kg: number } => d.weight_kg !== null);
  const bodyFatPoints = bodyPoints.filter(
    (d): d is typeof d & { body_fat_pct: number } => d.body_fat_pct !== null && d.body_fat_pct !== undefined
  );
  const latestWeight = bodyComp?.latest_weight_kg ?? (weightPoints.length ? weightPoints[weightPoints.length - 1].weight_kg : null);
  const latestBodyFat = bodyComp?.latest_body_fat_pct ?? (bodyFatPoints.length ? bodyFatPoints[bodyFatPoints.length - 1].body_fat_pct : null);
  const hasBodyFat = bodyFatPoints.length > 0;
  const phaseBadge =
    bodyComp?.phase === "lean_bulk" || bodyComp?.phase === "maintenance"
      ? "bg-emerald-500/15 text-emerald-300 border-emerald-500/30"
      : bodyComp?.phase === "cut"
      ? "bg-cyan-500/15 text-cyan-300 border-cyan-500/30"
      : bodyComp?.phase === "fast_bulk" || bodyComp?.phase === "fast_cut"
      ? "bg-amber-500/15 text-amber-300 border-amber-500/30"
      : "bg-slate-800 text-slate-300 border-slate-700";

  const sleepDebt = data.sleep_debt;
  const illness = data.illness_warning;
  const debtBadge =
    sleepDebt?.zone === "high"
      ? "bg-rose-500/15 text-rose-300 border-rose-500/30"
      : sleepDebt?.zone === "moderate"
      ? "bg-amber-500/15 text-amber-300 border-amber-500/30"
      : sleepDebt?.zone === "optimal"
      ? "bg-emerald-500/15 text-emerald-300 border-emerald-500/30"
      : "bg-slate-700/40 text-slate-300 border-slate-600/40";

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-lg font-semibold text-white">Fitbit & Google Health</h2>
          <p className="text-xs text-slate-400">HRV, Ruhepuls, Schlafarchitektur & persönliche Korrelationen</p>
        </div>
        <div className="inline-flex rounded-xl bg-slate-900 border border-slate-800 p-1">
          {[7, 28, 60].map((d) => (
            <button
              key={d}
              onClick={() => onDaysChange(d)}
              className={`px-3 py-1 rounded-lg text-xs font-medium transition cursor-pointer ${
                days === d ? "bg-emerald-500 text-slate-950" : "text-slate-400 hover:text-white"
              }`}
            >
              {d}T
            </button>
          ))}
        </div>
      </div>

      {/* Illness & Stress Early Check */}
      {illness && (
        <div
          className={`glass-card rounded-2xl p-4 border ${
            illness.level === "alert"
              ? "border-rose-500/40 bg-rose-500/10"
              : illness.level === "watch"
              ? "border-amber-500/40 bg-amber-500/10"
              : "border-slate-800/80"
          }`}
        >
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
            <div className="flex items-start gap-2.5">
              {illness.active ? (
                <ShieldAlert
                  className={`w-4 h-4 shrink-0 mt-0.5 ${
                    illness.level === "alert" ? "text-rose-400" : "text-amber-400"
                  }`}
                />
              ) : (
                <ShieldCheck className="w-4 h-4 shrink-0 mt-0.5 text-emerald-400" />
              )}
              <div>
                <div className="text-xs sm:text-sm font-semibold text-white flex items-center gap-1.5">
                  <span>{illness.title}</span>
                  <MetricInfo metric="illness_warning" />
                </div>
                <p className="text-xs text-slate-300 mt-0.5">{illness.advice}</p>
              </div>
            </div>
            {illness.signals?.length > 0 && (
              <div className="flex flex-wrap gap-1.5">
                {illness.signals.map((s) => (
                  <span
                    key={s}
                    className="rounded-lg bg-slate-950/70 border border-slate-700/80 px-2 py-0.5 text-[11px] text-slate-200"
                  >
                    {s}
                  </span>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* Sleep Debt & Weekend Catch-up Advisor */}
      <div className="glass-card rounded-2xl p-5">
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-center">
          <div className="lg:col-span-6 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-base font-semibold text-white flex items-center gap-2">
                <BedDouble className="w-4 h-4 text-indigo-400" />
                14-Tage-Schlafdefizit
                <MetricInfo metric="sleep_debt" />
              </h3>
              <span className={`text-xs px-2.5 py-0.5 rounded-full border font-medium ${debtBadge}`}>
                {sleepDebt?.label || "—"}
              </span>
            </div>

            <div className="flex items-baseline gap-3">
              <span className="text-3xl font-bold text-white tabular-nums">
                {sleepDebt?.debt_hours !== null && sleepDebt?.debt_hours !== undefined
                  ? sleepDebt.debt_hours < 0.2
                    ? "0,0 h"
                    : `−${sleepDebt.debt_hours.toFixed(1)} h`
                  : "—"}
              </span>
              <span className="text-xs text-slate-400">
                Ø 14T: {sleepDebt?.avg_sleep_14d_hours ? `${sleepDebt.avg_sleep_14d_hours.toFixed(1)} h` : "—"} · Ziel:{" "}
                {sleepDebt?.target_hours?.toFixed(1)} h
                {sleepDebt?.estimated_personal_need_hours
                  ? ` · HRV-Bedarf ≈ ${sleepDebt.estimated_personal_need_hours.toFixed(1)} h`
                  : ""}
              </span>
            </div>

            <div className="rounded-xl bg-slate-900/80 border border-slate-800/80 px-3.5 py-2.5 text-xs text-slate-200 leading-relaxed">
              {sleepDebt?.weekend_advice}
              {sleepDebt?.training_bonus_nights > 0 && (
                <div className="text-[11px] text-cyan-300 mt-1">
                  Inkl. +{sleepDebt.training_bonus_nights}× (+24 Min) Regenerations-Schlafbedarf nach harten OpenGym-Einheiten.
                </div>
              )}
              {sleepDebt?.hrv_calibration_hint && (
                <div className="text-[11px] text-emerald-300 mt-1">{sleepDebt.hrv_calibration_hint}</div>
              )}
            </div>
          </div>

          <div className="lg:col-span-6 h-40 w-full">
            {sleepDebt?.series_14d?.length > 0 ? (
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={sleepDebt.series_14d}>
                  <defs>
                    <linearGradient id="debtGrad" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#818cf8" stopOpacity={0.4} />
                      <stop offset="95%" stopColor="#818cf8" stopOpacity={0.02} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.12)" />
                  <XAxis dataKey="shortDate" tick={{ fill: "#94a3b8", fontSize: 11 }} />
                  <YAxis tick={{ fill: "#94a3b8", fontSize: 11 }} unit="h" />
                  <Tooltip contentStyle={{ backgroundColor: "#0f172a", borderColor: "#334155", borderRadius: 12, fontSize: 12 }} />
                  <Area
                    type="monotone"
                    dataKey="debt_hours"
                    name="Schlafdefizit (h)"
                    stroke="#818cf8"
                    strokeWidth={2.2}
                    fill="url(#debtGrad)"
                  />
                </AreaChart>
              </ResponsiveContainer>
            ) : (
              <div className="h-full flex items-center justify-center text-xs text-slate-500">
                Keine 14-Tage-Schlafdaten vorhanden.
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Charts */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="glass-card rounded-2xl p-5">
          <h3 className="text-base font-semibold text-white flex items-center gap-2 mb-1">
            <HeartPulse className="w-4 h-4 text-rose-400" />
            HRV (ms) & Ruhepuls (bpm)
          </h3>
          <p className="text-xs text-slate-400 mb-4">Vegetative Erholung im Zeitverlauf</p>
          <div className="h-60 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={series}>
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.12)" />
                <XAxis dataKey="shortDate" tick={{ fill: "#94a3b8", fontSize: 11 }} />
                <YAxis yAxisId="left" tick={{ fill: "#10b981", fontSize: 11 }} />
                <YAxis yAxisId="right" orientation="right" tick={{ fill: "#f43f5e", fontSize: 11 }} />
                <Tooltip contentStyle={{ backgroundColor: "#0f172a", borderColor: "#334155", borderRadius: 12, fontSize: 12 }} />
                <Line yAxisId="left" type="monotone" dataKey="hrv_rmssd" name="HRV (ms)" stroke="#10b981" strokeWidth={2.2} dot={false} />
                <Line yAxisId="right" type="monotone" dataKey="resting_hr" name="Ruhepuls (bpm)" stroke="#f43f5e" strokeWidth={2} dot={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="glass-card rounded-2xl p-5">
          <h3 className="text-base font-semibold text-white flex items-center gap-2 mb-1">
            <Moon className="w-4 h-4 text-indigo-400" />
            Schlafphasen & Dauer
          </h3>
          <p className="text-xs text-slate-400 mb-4">Tiefschlaf, REM & Leichtschlaf in Minuten</p>
          <div className="h-60 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={series}>
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.12)" />
                <XAxis dataKey="shortDate" tick={{ fill: "#94a3b8", fontSize: 11 }} />
                <YAxis tick={{ fill: "#94a3b8", fontSize: 11 }} />
                <Tooltip contentStyle={{ backgroundColor: "#0f172a", borderColor: "#334155", borderRadius: 12, fontSize: 12 }} />
                <Bar dataKey="sleep_deep_min" stackId="a" name="Tief (min)" fill="#6366f1" />
                <Bar dataKey="sleep_rem_min" stackId="a" name="REM (min)" fill="#06b6d4" />
                <Bar dataKey="sleep_light_min" stackId="a" name="Leicht (min)" fill="#334155" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      {/* Body Weight & Body Fat (Insmart Scale / Fitbit / OpenGym) */}
      <div className="glass-card rounded-2xl p-5">
        <div className="flex flex-wrap items-center justify-between gap-3 mb-3">
          <div>
            <h3 className="text-base font-semibold text-white flex items-center gap-2">
              <Scale className="w-4 h-4 text-cyan-400" />
              Körpergewicht, Trend &amp; Fettfreie Masse
              <MetricInfo metric="body_comp" />
            </h3>
            <p className="text-xs text-slate-400">
              {bodyComp?.advice || "Insmart Waage · Fitbit · OpenGym"}
            </p>
          </div>
          {bodyComp && (
            <span className={`text-xs px-2.5 py-1 rounded-full border font-medium ${phaseBadge}`}>
              {bodyComp.phase_label}
            </span>
          )}
        </div>

        <div className="grid grid-cols-3 gap-2.5 mb-4">
          <div className="rounded-xl bg-slate-900/75 border border-slate-800/80 p-3">
            <div className="text-[11px] text-slate-400">Aktuell</div>
            <div className="text-base sm:text-lg font-bold text-cyan-200 tabular-nums mt-0.5">
              {latestWeight !== null ? `${latestWeight.toFixed(1).replace(".", ",")} kg` : "—"}
            </div>
            <div className="text-[11px] text-purple-300 tabular-nums">
              {latestBodyFat !== null ? `${latestBodyFat.toFixed(1).replace(".", ",")} % KFA` : "KFA —"}
            </div>
          </div>
          <div className="rounded-xl bg-slate-900/75 border border-slate-800/80 p-3">
            <div className="text-[11px] text-slate-400">Wochen-Rate</div>
            <div className="text-base sm:text-lg font-bold text-white tabular-nums mt-0.5">
              {bodyComp?.weekly_rate_kg !== null && bodyComp?.weekly_rate_kg !== undefined
                ? `${bodyComp.weekly_rate_kg > 0 ? "+" : ""}${bodyComp.weekly_rate_kg.toFixed(2).replace(".", ",")} kg`
                : "—"}
            </div>
            <div className="text-[11px] text-slate-400">pro Woche</div>
          </div>
          <div className="rounded-xl bg-slate-900/75 border border-slate-800/80 p-3">
            <div className="text-[11px] text-slate-400">Fettfreie Masse</div>
            <div className="text-base sm:text-lg font-bold text-emerald-300 tabular-nums mt-0.5">
              {bodyComp?.latest_lbm_kg !== null && bodyComp?.latest_lbm_kg !== undefined
                ? `${bodyComp.latest_lbm_kg.toFixed(1).replace(".", ",")} kg`
                : "—"}
            </div>
            <div className="text-[11px] text-slate-400 tabular-nums">
              {bodyComp?.lbm_delta_kg !== null && bodyComp?.lbm_delta_kg !== undefined
                ? `${bodyComp.lbm_delta_kg > 0 ? "+" : ""}${bodyComp.lbm_delta_kg.toFixed(1).replace(".", ",")} kg Trend`
                : "LBM"}
            </div>
          </div>
        </div>

        {bodyPoints.length > 0 ? (
          <div className="h-52 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={bodyPoints}>
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.12)" />
                <XAxis dataKey="shortDate" tick={{ fill: "#94a3b8", fontSize: 11 }} />
                <YAxis
                  yAxisId="left"
                  domain={["dataMin - 1", "dataMax + 1"]}
                  tick={{ fill: "#22d3ee", fontSize: 11 }}
                  unit=" kg"
                />
                {hasBodyFat && (
                  <YAxis
                    yAxisId="right"
                    orientation="right"
                    domain={["dataMin - 1", "dataMax + 1"]}
                    tick={{ fill: "#a855f7", fontSize: 11 }}
                    unit="%"
                  />
                )}
                <Tooltip contentStyle={{ backgroundColor: "#0f172a", borderColor: "#334155", borderRadius: 12, fontSize: 12 }} />
                <Line
                  yAxisId="left"
                  type="monotone"
                  dataKey="weight_kg"
                  name="Gewicht (kg)"
                  stroke="#22d3ee"
                  strokeWidth={2}
                  dot={{ r: 3, fill: "#22d3ee" }}
                  connectNulls
                />
                <Line
                  yAxisId="left"
                  type="monotone"
                  dataKey="trend_weight_kg"
                  name="Trend-Gewicht (kg)"
                  stroke="#10b981"
                  strokeWidth={2.2}
                  dot={false}
                  connectNulls
                />
                {hasBodyFat && (
                  <Line
                    yAxisId="right"
                    type="monotone"
                    dataKey="body_fat_pct"
                    name="Körperfett (%)"
                    stroke="#a855f7"
                    strokeWidth={2}
                    strokeDasharray="4 3"
                    dot={{ r: 2.5, fill: "#a855f7" }}
                    connectNulls
                  />
                )}
              </LineChart>
            </ResponsiveContainer>
          </div>
        ) : (
          <div className="h-28 flex items-center justify-center text-xs text-slate-500 text-center px-4">
            Noch keine Waage-Daten vorhanden — Insmart Waage über Fitbit / Health Connect verbinden oder CSV unter Sync hochladen.
          </div>
        )}
      </div>

      {/* Steps & Correlations */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="glass-card rounded-2xl p-5">
          <h3 className="text-base font-semibold text-white flex items-center gap-2 mb-3">
            <Activity className="w-4 h-4 text-amber-400" />
            Tägliche Schritte
          </h3>
          <div className="h-48 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={series}>
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.12)" />
                <XAxis dataKey="shortDate" tick={{ fill: "#94a3b8", fontSize: 11 }} />
                <YAxis tick={{ fill: "#94a3b8", fontSize: 11 }} />
                <Tooltip contentStyle={{ backgroundColor: "#0f172a", borderColor: "#334155", borderRadius: 12, fontSize: 12 }} />
                <Bar dataKey="steps" name="Schritte" fill="#f59e0b" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="glass-card rounded-2xl p-5">
          <h3 className="text-base font-semibold text-white flex items-center gap-2 mb-3">
            <Lightbulb className="w-4 h-4 text-emerald-400" />
            Persönliche Korrelationen (OpenGym × Fitbit)
          </h3>
          <div className="space-y-2.5">
            {data.correlations.map((c) => (
              <div key={c.id} className="rounded-xl bg-slate-900/75 border border-slate-800/80 p-3.5">
                <div className="flex items-center justify-between">
                  <span className="text-sm font-medium text-white">{c.title}</span>
                  {c.correlation_r !== null && (
                    <span className="text-[11px] px-2 py-0.5 rounded-full bg-cyan-500/15 text-cyan-300 border border-cyan-500/30">
                      r = {c.correlation_r}
                    </span>
                  )}
                </div>
                <p className="text-xs text-slate-300 mt-1 leading-relaxed">{c.description}</p>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
};
