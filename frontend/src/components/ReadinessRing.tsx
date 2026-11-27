import React from "react";
import type { ReadinessData } from "../types";

interface Props {
  readiness: ReadinessData;
  size?: number;
}

const ZONE_COLOR: Record<ReadinessData["zone"], { stroke: string; badge: string; glow: string }> = {
  push: { stroke: "#10b981", badge: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30", glow: "drop-shadow-[0_0_16px_rgba(16,185,129,0.45)]" },
  normal: { stroke: "#06b6d4", badge: "bg-cyan-500/15 text-cyan-300 border-cyan-500/30", glow: "drop-shadow-[0_0_14px_rgba(6,182,212,0.35)]" },
  reduce: { stroke: "#f59e0b", badge: "bg-amber-500/15 text-amber-300 border-amber-500/30", glow: "drop-shadow-[0_0_14px_rgba(245,158,11,0.35)]" },
  recover: { stroke: "#f43f5e", badge: "bg-rose-500/15 text-rose-300 border-rose-500/30", glow: "drop-shadow-[0_0_14px_rgba(244,63,94,0.4)]" },
  no_data: { stroke: "#475569", badge: "bg-slate-700/40 text-slate-300 border-slate-600/50", glow: "" },
};

export const ReadinessRing: React.FC<Props> = ({ readiness, size = 152 }) => {
  const score = readiness.score ?? 0;
  const strokeWidth = 12;
  const r = (size - strokeWidth) / 2;
  const circ = 2 * Math.PI * r;
  const dashOffset = circ - (Math.min(100, Math.max(0, score)) / 100) * circ;
  const theme = ZONE_COLOR[readiness.zone] || ZONE_COLOR.no_data;

  return (
    <div className="flex flex-col items-center justify-center">
      <div className={`relative flex items-center justify-center ${theme.glow}`} style={{ width: size, height: size }}>
        <svg width={size} height={size} className="-rotate-90">
          <circle
            cx={size / 2}
            cy={size / 2}
            r={r}
            stroke="rgba(148,163,184,0.14)"
            strokeWidth={strokeWidth}
            fill="transparent"
          />
          <circle
            cx={size / 2}
            cy={size / 2}
            r={r}
            stroke={theme.stroke}
            strokeWidth={strokeWidth}
            strokeLinecap="round"
            strokeDasharray={circ}
            strokeDashoffset={readiness.score !== null ? dashOffset : circ}
            fill="transparent"
            className="transition-all duration-700 ease-out"
          />
        </svg>
        <div className="absolute inset-0 flex flex-col items-center justify-center text-center">
          <span className="text-[11px] uppercase tracking-wider text-slate-400 font-medium">Readiness</span>
          <span className="text-4xl font-bold tracking-tight text-white tabular-nums">
            {readiness.score !== null ? readiness.score : "—"}
          </span>
          <span className="text-[11px] text-slate-400">/ 100</span>
        </div>
      </div>
      <span className={`mt-2.5 inline-flex items-center rounded-full border px-3 py-0.5 text-xs font-medium ${theme.badge}`}>
        {readiness.label}
      </span>
    </div>
  );
};
