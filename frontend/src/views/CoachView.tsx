import React, { useEffect, useRef, useState } from "react";
import { AlertTriangle, Calendar, Loader2, Mic, Send, Sparkles, Square } from "lucide-react";
import { api } from "../api";
import type { CheckinItem, CoachPlan, DashboardOverview } from "../types";

interface Props {
  data: DashboardOverview;
  onRefresh: () => Promise<void>;
  autoStartMic?: boolean;
  onAutoStartConsumed?: () => void;
}

export const CoachView: React.FC<Props> = ({ data, onRefresh, autoStartMic, onAutoStartConsumed }) => {
  const [recording, setRecording] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const [busyVoice, setBusyVoice] = useState(false);
  const [textInput, setTextInput] = useState("");
  const [busyText, setBusyText] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [daysAvail, setDaysAvail] = useState<number>(data.profile?.preferred_days_per_week || 4);
  const [focusInput, setFocusInput] = useState("");
  const [busyPlan, setBusyPlan] = useState(false);
  const [checkins, setCheckins] = useState<CheckinItem[]>([]);
  const [activePlan, setActivePlan] = useState<CoachPlan | null>(data.latest_plan);

  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<BlobPart[]>([]);
  const timerRef = useRef<number | null>(null);

  useEffect(() => {
    setActivePlan(data.latest_plan);
  }, [data.latest_plan]);

  const loadCheckins = async () => {
    try {
      const list = await api.getCheckins();
      setCheckins(list);
    } catch {
      // ignore
    }
  };

  useEffect(() => {
    loadCheckins();
  }, []);

  useEffect(() => {
    if (autoStartMic) {
      onAutoStartConsumed?.();
      startRecording();
    }
  }, [autoStartMic]);

  useEffect(() => {
    return () => {
      if (timerRef.current) window.clearInterval(timerRef.current);
    };
  }, []);

  const startRecording = async () => {
    setErrorMsg(null);
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
      setErrorMsg(
        "Mikrofon benötigt HTTPS (Secure Context). Aktiviere auf dem Server `tailscale serve --bg --https=8686 http://127.0.0.1:8686` oder nutze unten das Text-Check-in."
      );
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mimeType = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
        ? "audio/webm;codecs=opus"
        : MediaRecorder.isTypeSupported("audio/mp4")
        ? "audio/mp4"
        : "";

      const recorder = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream);
      chunksRef.current = [];

      recorder.ondataavailable = (ev) => {
        if (ev.data.size > 0) chunksRef.current.push(ev.data);
      };

      recorder.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        if (timerRef.current) window.clearInterval(timerRef.current);
        setRecording(false);
        setSeconds(0);

        const blob = new Blob(chunksRef.current, { type: recorder.mimeType || "audio/webm" });
        if (blob.size < 200) return;
        setBusyVoice(true);
        try {
          await api.sendVoiceCheckin(blob);
          await Promise.all([loadCheckins(), onRefresh()]);
        } catch (err: any) {
          setErrorMsg(err.message || "Fehler bei der Sprach-Transkription.");
        } finally {
          setBusyVoice(false);
        }
      };

      mediaRecorderRef.current = recorder;
      recorder.start();
      setRecording(true);
      setSeconds(0);
      timerRef.current = window.setInterval(() => setSeconds((s) => s + 1), 1000);
    } catch (err: any) {
      setErrorMsg(err?.message || "Mikrofon-Zugriff wurde abgelehnt.");
    }
  };

  const stopRecording = () => {
    if (mediaRecorderRef.current && mediaRecorderRef.current.state !== "inactive") {
      mediaRecorderRef.current.stop();
    }
  };

  const submitTextCheckin = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!textInput.trim()) return;
    setErrorMsg(null);
    setBusyText(true);
    try {
      await api.sendTextCheckin(textInput.trim());
      setTextInput("");
      await Promise.all([loadCheckins(), onRefresh()]);
    } catch (err: any) {
      setErrorMsg(err.message || "Check-in fehlgeschlagen.");
    } finally {
      setBusyText(false);
    }
  };

  const handleGeneratePlan = async () => {
    setErrorMsg(null);
    setBusyPlan(true);
    try {
      const plan = await api.generateWeeklyPlan(daysAvail, focusInput.trim());
      setActivePlan(plan);
      await onRefresh();
    } catch (err: any) {
      setErrorMsg(err.message || "Wochenplan konnte nicht erstellt werden.");
    } finally {
      setBusyPlan(false);
    }
  };

  return (
    <div className="space-y-4">
      {/* Voice & Text Check-in Card */}
      <div className="glass-card rounded-2xl p-5">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div>
            <h2 className="text-lg font-semibold text-white flex items-center gap-2">
              <Mic className="w-5 h-5 text-emerald-400" />
              Voice Check-in & OpenAI Transkription
            </h2>
            <p className="text-xs text-slate-400 mt-0.5">
              {data.integrations.openai_configured
                ? "OpenAI Speech-to-Text + KI-Analyse aktiv"
                : "Kein OPENAI_API_KEY gesetzt – Text-Check-in nutzt lokalen Regel-Coach"}
            </p>
          </div>

          <button
            onClick={recording ? stopRecording : startRecording}
            disabled={busyVoice}
            className={`inline-flex items-center justify-center gap-2 rounded-2xl px-5 py-3.5 text-sm font-semibold transition cursor-pointer shadow-lg ${
              recording
                ? "bg-rose-500 hover:bg-rose-400 text-white shadow-rose-500/30 animate-pulse"
                : "bg-gradient-to-r from-emerald-500 to-cyan-500 hover:from-emerald-400 hover:to-cyan-400 text-slate-950 shadow-emerald-500/20"
            } disabled:opacity-60`}
          >
            {busyVoice ? (
              <>
                <Loader2 className="w-4 h-4 animate-spin" />
                Transkribiere...
              </>
            ) : recording ? (
              <>
                <Square className="w-4 h-4 fill-current" />
                Stoppen ({seconds}s)
              </>
            ) : (
              <>
                <Mic className="w-4 h-4" />
                Aufnahme starten
              </>
            )}
          </button>
        </div>

        {errorMsg && (
          <div className="mt-3 rounded-xl bg-amber-500/10 border border-amber-500/30 px-3.5 py-2.5 text-xs text-amber-200 flex items-start gap-2">
            <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5 text-amber-400" />
            <span>{errorMsg}</span>
          </div>
        )}

        <form onSubmit={submitTextCheckin} className="mt-4 flex gap-2">
          <input
            type="text"
            value={textInput}
            onChange={(e) => setTextInput(e.target.value)}
            placeholder="Oder kurz tippen: z.B. 'Schlecht geschlafen, linke Schulter zwickt, 4x Zeit diese Woche'"
            className="flex-1 rounded-xl bg-slate-900/90 border border-slate-700/80 px-3.5 py-2.5 text-sm text-white placeholder:text-slate-500 outline-none focus:border-emerald-500/60"
          />
          <button
            type="submit"
            disabled={busyText || !textInput.trim()}
            className="rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 px-4 py-2.5 text-sm font-medium text-white flex items-center gap-1.5 transition cursor-pointer disabled:opacity-50"
          >
            {busyText ? <Loader2 className="w-4 h-4 animate-spin" /> : <Send className="w-4 h-4" />}
            <span className="hidden sm:inline">Analysieren</span>
          </button>
        </form>
      </div>

      {/* Weekly Plan Generator */}
      <div className="glass-card rounded-2xl p-5">
        <div className="flex flex-col md:flex-row md:items-end justify-between gap-4 mb-4">
          <div>
            <h3 className="text-base font-semibold text-white flex items-center gap-2">
              <Sparkles className="w-4 h-4 text-cyan-400" />
              Adaptiver Wochen- & Trainingsplan-Coach
            </h3>
            <p className="text-xs text-slate-400 mt-0.5">
              Verbindet OpenGym-Volumen (MEV/MAV/MRV), ACWR, Fitbit-Readiness & deine letzten Check-ins.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <select
              value={daysAvail}
              onChange={(e) => setDaysAvail(Number(e.target.value))}
              className="rounded-xl bg-slate-900 border border-slate-700 px-3 py-2 text-xs text-white outline-none"
            >
              {[2, 3, 4, 5, 6].map((d) => (
                <option key={d} value={d}>
                  {d} Trainingstage/Woche
                </option>
              ))}
            </select>
            <input
              type="text"
              value={focusInput}
              onChange={(e) => setFocusInput(e.target.value)}
              placeholder="Fokus (z.B. Rücken/Schultern)"
              className="rounded-xl bg-slate-900 border border-slate-700 px-3 py-2 text-xs text-white placeholder:text-slate-500 outline-none w-44"
            />
            <button
              onClick={handleGeneratePlan}
              disabled={busyPlan}
              className="rounded-xl bg-cyan-500 hover:bg-cyan-400 text-slate-950 font-semibold px-4 py-2 text-xs transition cursor-pointer disabled:opacity-60 inline-flex items-center gap-1.5"
            >
              {busyPlan ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Calendar className="w-3.5 h-3.5" />}
              Plan generieren
            </button>
          </div>
        </div>

        {activePlan ? (
          <div className="space-y-3">
            <div className="rounded-xl bg-slate-900/80 border border-cyan-500/25 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-base font-semibold text-cyan-300">{activePlan.recommended_split}</span>
                <span className="text-[11px] text-slate-400">
                  Woche ab {activePlan.week_start} · {activePlan.model_used}
                </span>
              </div>
              <p className="text-xs sm:text-sm text-slate-200 mt-2 leading-relaxed">{activePlan.rationale}</p>
              {activePlan.volume_adjustments && Object.keys(activePlan.volume_adjustments).length > 0 && (
                <div className="flex flex-wrap gap-2 mt-3">
                  {Object.entries(activePlan.volume_adjustments).map(([k, v]) => (
                    <span key={k} className="text-[11px] rounded-lg bg-slate-800 border border-slate-700 px-2.5 py-1 text-slate-200">
                      <strong className="text-emerald-300">{k}:</strong> {String(v)}
                    </span>
                  ))}
                </div>
              )}
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2.5">
              {activePlan.days.map((d, idx) => (
                <div key={idx} className="rounded-xl bg-slate-900/75 border border-slate-800 p-3.5">
                  <div className="text-[11px] uppercase tracking-wider text-emerald-400 font-semibold">{d.day}</div>
                  <div className="text-sm font-semibold text-white mt-0.5">{d.session}</div>
                  <div className="text-xs text-slate-300 mt-1">{d.focus}</div>
                  <div className="text-[11px] text-slate-400 mt-2">{d.intensity}</div>
                </div>
              ))}
            </div>
          </div>
        ) : (
          <div className="text-xs text-slate-400">
            Klicke auf „Plan generieren“, um den optimalen Split für diese Woche auf Basis deiner aktuellen Metriken zu berechnen.
          </div>
        )}
      </div>

      {/* Voice Journal History */}
      <div className="glass-card rounded-2xl p-5">
        <h3 className="text-base font-semibold text-white mb-3">Voice & Check-in Verlauf</h3>
        <div className="space-y-3">
          {checkins.length === 0 && (
            <p className="text-xs text-slate-400">Noch keine Check-ins vorhanden.</p>
          )}
          {checkins.map((c) => (
            <div key={c.id} className="rounded-xl bg-slate-900/75 border border-slate-800/80 p-4 space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <span className="text-slate-400">{c.date} · {c.model_used}</span>
                <div className="flex flex-wrap gap-1.5">
                  {(c.tags || []).map((t) => (
                    <span key={t} className="rounded-full bg-emerald-500/15 text-emerald-300 border border-emerald-500/30 px-2 py-0.5 text-[11px]">
                      {t}
                    </span>
                  ))}
                  {(c.pain_flags || []).map((p) => (
                    <span key={p} className="rounded-full bg-rose-500/15 text-rose-300 border border-rose-500/30 px-2 py-0.5 text-[11px]">
                      ⚠ {p}
                    </span>
                  ))}
                </div>
              </div>
              <p className="text-sm text-slate-100 italic">„{c.transcript}“</p>
              {c.daily_recommendation && (
                <div className="rounded-lg bg-slate-950/70 border border-slate-800 px-3 py-2 text-xs text-cyan-200">
                  <strong>Coach:</strong> {c.daily_recommendation}
                </div>
              )}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
