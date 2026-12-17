import React, { useEffect, useRef, useState } from "react";
import {
  ArrowDownRight,
  ArrowRight,
  ArrowUpRight,
  Dumbbell,
  History,
  Minus,
  TrendingDown,
  TrendingUp,
} from "lucide-react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api } from "../api";
import type { DailyHistoryDay, DailyHistoryResponse, ReadinessData } from "../types";

interface Props {
  refreshKey: string;
}

const ZONE_HEX: Record<ReadinessData["zone"], string> = {
  push: "#10b981",
  normal: "#06b6d4",
  reduce: "#f59e0b",
  recover: "#f43f5e",
  no_data: "#475569",
};

const ZONE_CHIP: Record<ReadinessData["zone"], string> = {
  push: "bg-emerald-500/20 text-emerald-200 border-emerald-500/40",
  normal: "bg-cyan-500/20 text-cyan-200 border-cyan-500/40",
  reduce: "bg-amber-500/20 text-amber-200 border-amber-500/40",
  recover: "bg-rose-500/20 text-rose-200 border-rose-500/40",
  no_data: "bg-slate-800/70 text-slate-400 border-slate-700/60",
};

const fmtDe = (val: number, decimals = 1) => val.toFixed(decimals).replace(".", ",");

const CustomTooltip: React.FC<{ active?: boolean; payload?: any[] }> = ({ active, payload }) => {
  if (!active || !payload?.length) return null;
  const day = payload[0]?.payload as DailyHistoryDay | undefined;
  if (!day) return null;
  const deltaStr =
    day.delta === null
      ? ""
      : day.delta > 0
      ? ` (+${day.delta})`
      : day.delta < 0
      ? ` (${day.delta})`
      : " (±0)";

  return (
    <div
      className="rounded-xl border border-slate-700 px-3 py-2 text-xs shadow-xl space-y-0.5"
      style={{ backgroundColor: "var(--pj-surface-elevated)" }}
    >
      <div className="font-semibold text-white">
        {day.weekday}, {day.short_date}
      </div>
      <div className="text-emerald-300 font-medium">
        Readiness: {day.readiness ?? "—"}
        <span className="text-slate-400">{deltaStr}</span>
      </div>
      <div className="text-slate-300">
        Schlaf: {day.sleep_hours !== null ? `${fmtDe(day.sleep_hours)} h` : "—"} · HRV:{" "}
        {day.hrv !== null ? `${Math.round(day.hrv)} ms` : "—"}
      </div>
      {day.workout && (
        <div className="text-amber-300 truncate max-w-[220px]">🏋️ {day.workout.title}</div>
      )}
    </div>
  );
};

export const DailyHistoryCard: React.FC<Props> = ({ refreshKey }) => {
  const [range, setRange] = useState<14 | 30>(14);
  const [data, setData] = useState<DailyHistoryResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [selectedDate, setSelectedDate] = useState<string | null>(null);
  const [showAllEvents, setShowAllEvents] = useState<boolean>(false);
  const stripRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    api
      .getDailyHistory(range)
      .then((res) => {
        if (cancelled) return;
        setData(res);
        setShowAllEvents(false);
        if (res.days.length > 0) {
          setSelectedDate((prev) =>
            prev && res.days.some((d) => d.date === prev)
              ? prev
              : res.days[res.days.length - 1].date
          );
        } else {
          setSelectedDate(null);
        }
      })
      .catch(() => {
        if (!cancelled) setData(null);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [range, refreshKey]);

  useEffect(() => {
    if (stripRef.current) {
      stripRef.current.scrollLeft = stripRef.current.scrollWidth;
    }
  }, [data]);

  const days = data?.days ?? [];
  const events = data?.events ?? [];
  const summary = data?.summary ?? null;
  const selectedDay =
    days.find((d) => d.date === selectedDate) || days[days.length - 1] || null;
  const visibleEvents = showAllEvents ? events : events.slice(0, 5);

  return (
    <div className="glass-card rounded-2xl p-5 space-y-4">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <h3 className="text-base font-semibold text-white flex items-center gap-2">
            <History className="w-4 h-4 text-cyan-400 shrink-0" />
            <span>Verlauf & Veränderungen</span>
          </h3>
          <p className="text-xs text-slate-400">
            Tägliche Readiness-Entwicklung, Treiber & Score-Wechsel
          </p>
        </div>
        <div className="inline-flex rounded-xl bg-slate-900 border border-slate-800 p-1 shrink-0">
          {([14, 30] as const).map((d) => (
            <button
              key={d}
              type="button"
              onClick={() => setRange(d)}
              className={`px-3 py-1 rounded-lg text-xs font-medium transition cursor-pointer ${
                range === d ? "bg-emerald-500 text-slate-950" : "text-slate-400 hover:text-white"
              }`}
            >
              {d}T
            </button>
          ))}
        </div>
      </div>

      {loading && !data ? (
        <div className="h-44 flex items-center justify-center text-xs text-slate-400">
          Lade Tagesverlauf...
        </div>
      ) : days.length < 2 ? (
        <div className="rounded-xl bg-slate-900/70 border border-slate-800/80 p-4 text-xs text-slate-400">
          Noch zu wenige Tage für einen Verlauf – nach ein paar Tagen Sync erscheint hier deine Entwicklung.
        </div>
      ) : (
        <>
          {/* Summary tiles */}
          {summary && (
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
              <div className="rounded-xl bg-slate-900/70 border border-slate-800/80 px-3.5 py-2.5 min-w-0">
                <div className="text-[11px] text-slate-400">Ø Readiness (7T)</div>
                <div className="flex items-center justify-between gap-2 mt-0.5">
                  <span className="text-lg font-bold text-white tabular-nums">
                    {summary.avg_7d ?? "—"}
                  </span>
                  <span
                    className={`inline-flex items-center gap-1 text-xs font-medium ${
                      summary.trend_label === "steigend"
                        ? "text-emerald-300"
                        : summary.trend_label === "fallend"
                        ? "text-rose-300"
                        : "text-slate-400"
                    }`}
                  >
                    {summary.trend_label === "steigend" ? (
                      <TrendingUp className="w-3.5 h-3.5" />
                    ) : summary.trend_label === "fallend" ? (
                      <TrendingDown className="w-3.5 h-3.5" />
                    ) : (
                      <Minus className="w-3.5 h-3.5" />
                    )}
                    {summary.trend_delta !== null
                      ? `${summary.trend_delta > 0 ? "+" : ""}${summary.trend_delta} vs. Vorwoche`
                      : summary.trend_label}
                  </span>
                </div>
              </div>

              <div className="rounded-xl bg-slate-900/70 border border-slate-800/80 px-3.5 py-2.5 min-w-0">
                <div className="text-[11px] text-slate-400">Bester Tag ({range}T)</div>
                <div className="flex items-baseline justify-between gap-2 mt-0.5">
                  <span className="text-lg font-bold text-emerald-300 tabular-nums">
                    {summary.best_day ? summary.best_day.readiness : "—"}
                  </span>
                  <span className="text-xs text-slate-300 truncate">
                    {summary.best_day
                      ? `${summary.best_day.weekday}, ${summary.best_day.short_date}`
                      : "—"}
                  </span>
                </div>
              </div>

              <div className="rounded-xl bg-slate-900/70 border border-slate-800/80 px-3.5 py-2.5 min-w-0">
                <div className="text-[11px] text-slate-400">Schwächster Tag ({range}T)</div>
                <div className="flex items-baseline justify-between gap-2 mt-0.5">
                  <span className="text-lg font-bold text-amber-300 tabular-nums">
                    {summary.worst_day ? summary.worst_day.readiness : "—"}
                  </span>
                  <span className="text-xs text-slate-300 truncate">
                    {summary.worst_day
                      ? `${summary.worst_day.weekday}, ${summary.worst_day.short_date}`
                      : "—"}
                  </span>
                </div>
              </div>
            </div>
          )}

          {/* Trend LineChart */}
          <div className="h-44 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart
                data={days}
                margin={{ top: 8, right: 8, left: -18, bottom: 0 }}
                onClick={(state: any) => {
                  const lbl = state?.activeLabel;
                  if (!lbl) return;
                  const match = days.find((d) => d.short_date === lbl);
                  if (match) setSelectedDate(match.date);
                }}
              >
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.12)" />
                <XAxis dataKey="short_date" tick={{ fill: "#94a3b8", fontSize: 11 }} />
                <YAxis domain={[0, 100]} tick={{ fill: "#94a3b8", fontSize: 11 }} />
                <Tooltip content={<CustomTooltip />} />
                <Line
                  type="monotone"
                  dataKey="readiness"
                  stroke="#10b981"
                  strokeWidth={2.2}
                  connectNulls
                  activeDot={false}
                  dot={(dotProps: any) => {
                    const { cx, cy, payload } = dotProps;
                    if (cx == null || cy == null || payload?.readiness == null) {
                      return <g key={payload?.date || Math.random()} />;
                    }
                    const isSel = selectedDay?.date === payload.date;
                    const fill = ZONE_HEX[payload.zone as ReadinessData["zone"]] || "#475569";
                    return (
                      <g
                        key={payload.date}
                        className="cursor-pointer"
                        onClick={() => setSelectedDate(payload.date)}
                      >
                        {payload.workout && (
                          <circle
                            cx={cx}
                            cy={cy}
                            r={isSel ? 8.5 : 6.5}
                            fill="none"
                            stroke="#f59e0b"
                            strokeWidth={1.5}
                            strokeOpacity={0.85}
                          />
                        )}
                        <circle
                          cx={cx}
                          cy={cy}
                          r={isSel ? 6 : 4}
                          fill={fill}
                          stroke={isSel ? "#ffffff" : "#090d16"}
                          strokeWidth={isSel ? 2 : 1.5}
                        />
                      </g>
                    );
                  }}
                />
              </LineChart>
            </ResponsiveContainer>
          </div>

          {/* Scrollable Day Strip */}
          <div
            ref={stripRef}
            className="flex gap-1.5 overflow-x-auto pb-1 scroll-smooth"
          >
            {days.map((d) => {
              const isSel = selectedDay?.date === d.date;
              const chipStyle = ZONE_CHIP[d.zone] || ZONE_CHIP.no_data;
              return (
                <button
                  key={d.date}
                  type="button"
                  onClick={() => setSelectedDate(d.date)}
                  title={`${d.weekday}, ${d.short_date}`}
                  className={`w-10 shrink-0 rounded-lg border px-1 py-1.5 flex flex-col items-center transition cursor-pointer ${chipStyle} ${
                    isSel ? "ring-2 ring-white/80" : "opacity-85 hover:opacity-100"
                  }`}
                >
                  <span className="text-[10px] leading-none opacity-80">{d.weekday}</span>
                  <span className="text-xs font-bold tabular-nums mt-1 leading-none">
                    {d.readiness ?? "—"}
                  </span>
                  <span
                    className={`mt-1 w-1.5 h-1.5 rounded-full ${
                      d.workout ? "bg-amber-400" : "bg-transparent"
                    }`}
                  />
                </button>
              );
            })}
          </div>

          {/* Selected Day Detail */}
          {selectedDay && (
            <div className="rounded-xl bg-slate-900/80 border border-slate-800/90 p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2 min-w-0">
                  <span className="text-sm font-semibold text-white">
                    {selectedDay.weekday}, {selectedDay.short_date}
                  </span>
                  <span className="text-xl font-bold text-white tabular-nums">
                    {selectedDay.readiness ?? "—"}
                  </span>
                  {selectedDay.delta !== null && (
                    <span
                      className={`rounded-full px-2 py-0.5 text-[11px] font-semibold tabular-nums ${
                        selectedDay.delta > 0
                          ? "bg-emerald-500/15 text-emerald-300 border border-emerald-500/30"
                          : selectedDay.delta < 0
                          ? "bg-rose-500/15 text-rose-300 border border-rose-500/30"
                          : "bg-slate-800 text-slate-300 border border-slate-700"
                      }`}
                    >
                      {selectedDay.delta > 0
                        ? `+${selectedDay.delta}`
                        : selectedDay.delta < 0
                        ? `−${Math.abs(selectedDay.delta)}`
                        : "±0"}
                    </span>
                  )}
                </div>
                <span
                  className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${
                    ZONE_CHIP[selectedDay.zone] || ZONE_CHIP.no_data
                  }`}
                >
                  {selectedDay.label}
                </span>
              </div>

              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                {[
                  {
                    label: "HRV",
                    val: selectedDay.hrv !== null ? `${Math.round(selectedDay.hrv)} ms` : "—",
                    pts: selectedDay.factors?.hrv?.score,
                  },
                  {
                    label: "Ruhepuls",
                    val: selectedDay.rhr !== null ? `${Math.round(selectedDay.rhr)} bpm` : "—",
                    pts: selectedDay.factors?.rhr?.score,
                  },
                  {
                    label: "Schlaf",
                    val:
                      selectedDay.sleep_hours !== null
                        ? `${fmtDe(selectedDay.sleep_hours)} h`
                        : "—",
                    pts: selectedDay.factors?.sleep?.score,
                  },
                  {
                    label: "Check-in",
                    val: selectedDay.factors?.subjective?.value != null
                      ? `${Math.round(selectedDay.factors.subjective.value)} pts`
                      : "—",
                    pts: selectedDay.factors?.subjective?.score,
                  },
                ].map((chip) => (
                  <div
                    key={chip.label}
                    className="rounded-lg bg-slate-950/70 border border-slate-800/80 px-2.5 py-1.5 min-w-0"
                  >
                    <div className="text-[10px] text-slate-400">{chip.label}</div>
                    <div className="flex items-baseline justify-between gap-1 mt-0.5">
                      <span className="text-xs font-semibold text-white tabular-nums truncate">
                        {chip.val}
                      </span>
                      {chip.pts !== undefined && (
                        <span className="text-[10px] text-emerald-400 tabular-nums">
                          {chip.pts}p
                        </span>
                      )}
                    </div>
                  </div>
                ))}
              </div>

              <div className="text-xs text-slate-300 flex flex-wrap gap-x-2 gap-y-1">
                <span>
                  Schlafdefizit{" "}
                  <strong className="text-white">
                    {selectedDay.sleep_debt_hours !== null
                      ? selectedDay.sleep_debt_hours < 0.1
                        ? "0,0 h"
                        : `−${fmtDe(selectedDay.sleep_debt_hours)} h`
                      : "—"}
                  </strong>
                </span>
                <span className="text-slate-600">·</span>
                <span>
                  ACWR <strong className="text-white">{fmtDe(selectedDay.acwr, 2)}</strong>
                </span>
                <span className="text-slate-600">·</span>
                <span>
                  <strong className="text-white">
                    {selectedDay.steps !== null
                      ? selectedDay.steps.toLocaleString("de-DE")
                      : "—"}
                  </strong>{" "}
                  Schritte
                </span>
              </div>

              <div className="flex items-center gap-2 text-xs text-slate-300">
                <Dumbbell className="w-3.5 h-3.5 text-amber-400 shrink-0" />
                {selectedDay.workout ? (
                  <span className="truncate">
                    <strong className="text-white">{selectedDay.workout.title}</strong> ·{" "}
                    {selectedDay.workout.sets} Sätze · Load {selectedDay.workout.load}
                  </span>
                ) : (
                  <span className="text-slate-400">Ruhetag</span>
                )}
              </div>

              {selectedDay.drivers.length > 0 && (
                <div className="text-xs text-cyan-200 bg-cyan-500/10 border border-cyan-500/20 rounded-lg px-3 py-1.5">
                  <strong>Warum:</strong> {selectedDay.drivers.join(", ")}
                </div>
              )}
            </div>
          )}

          {/* Change Timeline */}
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                Was hat sich verändert?
              </h4>
              {events.length > 5 && (
                <button
                  type="button"
                  onClick={() => setShowAllEvents((s) => !s)}
                  className="text-xs text-cyan-300 hover:text-cyan-200 cursor-pointer"
                >
                  {showAllEvents ? "Weniger anzeigen" : `Alle anzeigen (${events.length})`}
                </button>
              )}
            </div>

            {events.length === 0 ? (
              <p className="text-xs text-slate-400">
                Keine größeren Score- oder Zonenwechsel in diesem Zeitraum.
              </p>
            ) : (
              <div className="space-y-1.5">
                {visibleEvents.map((ev, idx) => {
                  const iconBox =
                    ev.direction === "up"
                      ? "bg-emerald-500/15 text-emerald-300 border-emerald-500/30"
                      : ev.direction === "down"
                      ? "bg-rose-500/15 text-rose-300 border-rose-500/30"
                      : "bg-slate-800 text-slate-300 border-slate-700";
                  return (
                    <button
                      key={`${ev.date}-${ev.type}-${idx}`}
                      type="button"
                      onClick={() => setSelectedDate(ev.date)}
                      className="w-full text-left rounded-xl bg-slate-900/65 hover:bg-slate-800/70 border border-slate-800/80 px-3 py-2.5 flex items-start gap-3 transition cursor-pointer"
                    >
                      <span
                        className={`w-6 h-6 rounded-full border flex items-center justify-center shrink-0 mt-0.5 ${iconBox}`}
                      >
                        {ev.direction === "up" ? (
                          <ArrowUpRight className="w-3.5 h-3.5" />
                        ) : ev.direction === "down" ? (
                          <ArrowDownRight className="w-3.5 h-3.5" />
                        ) : (
                          <ArrowRight className="w-3.5 h-3.5" />
                        )}
                      </span>
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-baseline gap-x-2">
                          <span className="text-[11px] text-slate-400 shrink-0">
                            {ev.weekday} {ev.short_date}
                          </span>
                          <span className="text-xs font-semibold text-white">{ev.title}</span>
                        </div>
                        <div className="text-xs text-slate-400 mt-0.5">{ev.detail}</div>
                      </div>
                    </button>
                  );
                })}
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
};
