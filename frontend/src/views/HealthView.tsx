import React from "react";
import { Activity, HeartPulse, Lightbulb, Moon } from "lucide-react";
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

      {/* Steps & Body Weight */}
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
