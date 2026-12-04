import React, { useEffect, useState } from "react";
import { Bug, Check, Copy, Database, Link2, RefreshCw, Scale, Smartphone, Trash2, Upload } from "lucide-react";
import { api } from "../api";
import type { DashboardOverview, UserProfile } from "../types";

interface Props {
  data: DashboardOverview;
  onRefresh: () => Promise<void>;
}

export const SettingsView: React.FC<Props> = ({ data, onRefresh }) => {
  const [profile, setProfile] = useState<UserProfile>(data.profile);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  const [syncInfo, setSyncInfo] = useState<any>(null);
  const [diagData, setDiagData] = useState<any>(null);
  const [diagBusy, setDiagBusy] = useState(false);
  const [diagCopied, setDiagCopied] = useState(false);
  const [weightDate, setWeightDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [weightKg, setWeightKg] = useState("");
  const [bodyFatPct, setBodyFatPct] = useState("");

  useEffect(() => {
    setProfile(data.profile);
    api.getSyncStatus().then(setSyncInfo).catch(() => {});
  }, [data.profile]);

  const webhookUrl = `${window.location.origin}/api/sync/health-connect`;

  const copyWebhook = async () => {
    await navigator.clipboard.writeText(webhookUrl);
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  };

  const runAction = async (fn: () => Promise<any>, successText: string) => {
    setBusy(true);
    setStatusMsg(null);
    try {
      const res = await fn();
      await onRefresh();
      const s = await api.getSyncStatus();
      setSyncInfo(s);
      setStatusMsg(res?.message ? `${successText}: ${res.message}` : successText);
    } catch (err: any) {
      setStatusMsg(`Fehler: ${err.message}`);
    } finally {
      setBusy(false);
    }
  };

  const handleOpenGymUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    await runAction(() => api.uploadOpenGymJson(file), "OpenGym JSON importiert");
    e.target.value = "";
  };

  const handleHealthUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    await runAction(() => api.uploadHealthJson(file), "Gesundheits-JSON importiert");
    e.target.value = "";
  };

  const handleWeightUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    await runAction(() => api.uploadWeightFile(file), "Gewichts-Historie importiert");
    e.target.value = "";
  };

  const handleManualWeight = async (e: React.FormEvent) => {
    e.preventDefault();
    const kg = Number(weightKg.replace(",", "."));
    if (!kg || kg < 25) return;
    const bfRaw = bodyFatPct.trim() ? Number(bodyFatPct.replace(",", ".")) : null;
    await runAction(
      () => api.addWeightEntry({ date: weightDate, weight_kg: kg, body_fat_pct: bfRaw }),
      "Messung gespeichert"
    );
    setWeightKg("");
    setBodyFatPct("");
  };

  const handleGoogleConnect = async () => {
    try {
      const { url } = await api.getGoogleAuthUrl();
      window.location.href = url;
    } catch (err: any) {
      setStatusMsg(`Google OAuth: ${err.message}`);
    }
  };

  const handleSaveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    await runAction(() => api.updateProfile(profile), "Profil gespeichert");
  };

  return (
    <div className="space-y-4">
      {statusMsg && (
        <div className="rounded-xl bg-emerald-500/15 border border-emerald-500/30 px-4 py-3 text-xs text-emerald-200">
          {statusMsg}
        </div>
      )}

      {/* OpenGym + Android Health Connect */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="glass-card rounded-2xl p-5 space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-base font-semibold text-white flex items-center gap-2">
              <Database className="w-4 h-4 text-emerald-400" />
              OpenGym Container Sync
            </h3>
            <span className="text-xs text-slate-400">{syncInfo?.counts?.workouts ?? data.recent_workouts.length} Workouts</span>
          </div>
          <p className="text-xs text-slate-300">
            Gemountetes Verzeichnis (Read-Only): <code className="text-emerald-300">{data.integrations.opengym_dir}</code>
          </p>
          <div className="flex flex-wrap gap-2">
            <button
              onClick={() => runAction(() => api.syncOpenGym(), "OpenGym Sync abgeschlossen")}
              disabled={busy}
              className="rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-semibold px-3.5 py-2 text-xs inline-flex items-center gap-1.5 cursor-pointer disabled:opacity-60"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${busy ? "animate-spin" : ""}`} />
              Jetzt synchronisieren
            </button>
            <label className="rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 px-3.5 py-2 text-xs inline-flex items-center gap-1.5 cursor-pointer">
              <Upload className="w-3.5 h-3.5" />
              JSON Backup importieren
              <input type="file" accept=".json" onChange={handleOpenGymUpload} className="hidden" />
            </label>
          </div>
        </div>

        <div className="glass-card rounded-2xl p-5 space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-base font-semibold text-white flex items-center gap-2">
              <Smartphone className="w-4 h-4 text-cyan-400" />
              Android Health Connect (Fitbit Air)
            </h3>
            <span className="text-xs text-slate-400">{syncInfo?.counts?.health_days ?? data.health_series.length} Tage</span>
          </div>
          <p className="text-xs text-slate-300">
            In Fitbit App → <strong>Health Connect</strong> aktivieren und in der Android-App{" "}
            <code className="text-cyan-300">health-connect-webhook</code> folgende URL + Header eintragen:
          </p>
          <div className="flex items-center gap-2 rounded-xl bg-slate-900 border border-slate-800 px-3 py-2">
            <code className="text-[11px] text-cyan-300 truncate flex-1">{webhookUrl}</code>
            <button onClick={copyWebhook} className="text-slate-400 hover:text-white cursor-pointer" title="URL kopieren">
              {copied ? <Check className="w-4 h-4 text-emerald-400" /> : <Copy className="w-4 h-4" />}
            </button>
          </div>
          <div className="text-[11px] text-slate-400">
            Header: <code>Authorization: Bearer &lt;WEBHOOK_SECRET&gt;</code>
          </div>
          <div className="flex flex-wrap gap-2 pt-1">
            <label className="rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 px-3.5 py-2 text-xs inline-flex items-center gap-1.5 cursor-pointer">
              <Upload className="w-3.5 h-3.5" />
              Health / Takeout JSON importieren
              <input type="file" accept=".json" onChange={handleHealthUpload} className="hidden" />
            </label>
          </div>
        </div>
      </div>

      {/* Google Health API OAuth + User Profile */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="glass-card rounded-2xl p-5 space-y-3">
          <h3 className="text-base font-semibold text-white flex items-center gap-2">
            <Link2 className="w-4 h-4 text-indigo-400" />
            Google Health API (OAuth 2.0) & Demo-Daten
          </h3>
          <p className="text-xs text-slate-300">
            Optional zusätzlich zum Android-Webhook. Status:{" "}
            <strong className="text-white">
              {data.integrations.google_connected
                ? data.integrations.google_needs_reauth
                  ? "Re-Auth nötig (7-Tage Testing Limit)"
                  : "Verbunden"
                : data.integrations.google_configured
                ? "Bereit zum Verbinden"
                : "Nicht konfiguriert (Client-ID fehlt)"}
            </strong>
          </p>
          <div className="flex flex-wrap gap-2">
            <button
              onClick={handleGoogleConnect}
              disabled={!data.integrations.google_configured}
              className="rounded-xl bg-indigo-500 hover:bg-indigo-400 text-white font-semibold px-3.5 py-2 text-xs cursor-pointer disabled:opacity-40"
            >
              Google Account verbinden
            </button>
            <button
              onClick={() => runAction(() => api.syncGoogleHealth(), "Google Health synchronisiert")}
              disabled={!data.integrations.google_connected || busy}
              className="rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 px-3.5 py-2 text-xs cursor-pointer disabled:opacity-40"
            >
              Google API abrufen
            </button>
          </div>

          <hr className="border-slate-800 my-2" />
          <div className="flex flex-wrap gap-2">
            <button
              onClick={() => runAction(() => api.seedDemo(), "45-Tage Demo-Daten geladen")}
              disabled={busy}
              className="rounded-xl bg-emerald-500/15 hover:bg-emerald-500/25 border border-emerald-500/30 text-emerald-300 px-3.5 py-2 text-xs cursor-pointer"
            >
              Demo-Daten laden (45 Tage)
            </button>
            <button
              onClick={() => runAction(() => api.clearDemo(), "Alle Daten zurückgesetzt")}
              disabled={busy}
              className="rounded-xl bg-rose-500/15 hover:bg-rose-500/25 border border-rose-500/30 text-rose-300 px-3.5 py-2 text-xs inline-flex items-center gap-1 cursor-pointer"
            >
              <Trash2 className="w-3.5 h-3.5" />
              Datenbank leeren
            </button>
          </div>

          <hr className="border-slate-800 my-2" />
          <div className="space-y-2.5">
            <h4 className="text-xs font-semibold text-white flex items-center gap-1.5">
              <Scale className="w-3.5 h-3.5 text-cyan-400" />
              Insmart Waage &amp; Gewichts-Historie
            </h4>
            <p className="text-[11px] text-slate-400 leading-relaxed">
              Insmart schreibt nur <b>neue</b> Messungen in Health Connect. Alte Werte kannst du hier per CSV/JSON hochladen oder manuell nachtragen.
            </p>
            <div className="flex flex-wrap gap-2">
              <label className="rounded-xl bg-cyan-500/15 hover:bg-cyan-500/25 border border-cyan-500/30 text-cyan-200 px-3 py-2 text-xs inline-flex items-center gap-1.5 cursor-pointer">
                <Upload className="w-3.5 h-3.5" />
                CSV / JSON Historie importieren
                <input type="file" accept=".csv,.json,text/csv,application/json" onChange={handleWeightUpload} className="hidden" />
              </label>
            </div>
            <form onSubmit={handleManualWeight} className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs pt-1">
              <input
                type="date"
                value={weightDate}
                onChange={(e) => setWeightDate(e.target.value)}
                className="rounded-xl bg-slate-900 border border-slate-700 px-2.5 py-1.5 text-white"
              />
              <input
                type="text"
                inputMode="decimal"
                placeholder="Gewicht (kg)"
                value={weightKg}
                onChange={(e) => setWeightKg(e.target.value)}
                className="rounded-xl bg-slate-900 border border-slate-700 px-2.5 py-1.5 text-white"
              />
              <input
                type="text"
                inputMode="decimal"
                placeholder="KFA % (opt.)"
                value={bodyFatPct}
                onChange={(e) => setBodyFatPct(e.target.value)}
                className="rounded-xl bg-slate-900 border border-slate-700 px-2.5 py-1.5 text-white"
              />
              <button
                type="submit"
                disabled={busy || !weightKg.trim()}
                className="rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-semibold px-3 py-1.5 cursor-pointer disabled:opacity-40"
              >
                Speichern
              </button>
            </form>
          </div>
        </div>

        <form onSubmit={handleSaveProfile} className="glass-card rounded-2xl p-5 space-y-3">
          <h3 className="text-base font-semibold text-white">Trainingsprofil (für KI-Coach)</h3>
          <div className="grid grid-cols-2 gap-3 text-xs">
            <label className="space-y-1">
              <span className="text-slate-400">Ziel</span>
              <select
                value={profile.goal}
                onChange={(e) => setProfile({ ...profile, goal: e.target.value })}
                className="w-full rounded-xl bg-slate-900 border border-slate-700 px-3 py-2 text-white"
              >
                <option value="hypertrophy">Muskelaufbau (Hypertrophie)</option>
                <option value="strength">Maximalkraft</option>
                <option value="recomp">Body Recomposition</option>
                <option value="endurance">Athletik & Ausdauer</option>
              </select>
            </label>
            <label className="space-y-1">
              <span className="text-slate-400">Trainingstage / Woche</span>
              <input
                type="number"
                min={1}
                max={7}
                value={profile.preferred_days_per_week}
                onChange={(e) => setProfile({ ...profile, preferred_days_per_week: Number(e.target.value) })}
                className="w-full rounded-xl bg-slate-900 border border-slate-700 px-3 py-2 text-white"
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-400">Schlafziel (Stunden)</span>
              <input
                type="number"
                step={0.5}
                min={5}
                max={11}
                value={profile.sleep_target_hours}
                onChange={(e) => setProfile({ ...profile, sleep_target_hours: Number(e.target.value) })}
                className="w-full rounded-xl bg-slate-900 border border-slate-700 px-3 py-2 text-white"
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-400">Dauer / Einheit (Min)</span>
              <input
                type="number"
                min={15}
                max={180}
                value={profile.session_duration_min}
                onChange={(e) => setProfile({ ...profile, session_duration_min: Number(e.target.value) })}
                className="w-full rounded-xl bg-slate-900 border border-slate-700 px-3 py-2 text-white"
              />
            </label>
          </div>
          <label className="block space-y-1 text-xs">
            <span className="text-slate-400">Verletzungen / Hinweise</span>
            <input
              type="text"
              value={profile.injuries_notes}
              onChange={(e) => setProfile({ ...profile, injuries_notes: e.target.value })}
              placeholder="z.B. linkes Knie schonen, keine Dips..."
              className="w-full rounded-xl bg-slate-900 border border-slate-700 px-3 py-2 text-white"
            />
          </label>
          <button
            type="submit"
            disabled={busy}
            className="rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-semibold px-4 py-2 text-xs cursor-pointer"
          >
            Profil speichern
          </button>
        </form>
      </div>

      {/* Sync logs */}
      <div className="glass-card rounded-2xl p-5">
        <h3 className="text-sm font-semibold text-white mb-2">Letzte Sync-Ereignisse</h3>
        <div className="space-y-1.5 text-xs">
          {(syncInfo?.logs || data.sync_logs).length === 0 ? (
            <p className="text-slate-500">Noch keine Sync-Logs.</p>
          ) : (
            (syncInfo?.logs || data.sync_logs).map((l: any, i: number) => (
              <div key={i} className="flex flex-wrap justify-between gap-2 rounded-lg bg-slate-900/70 px-3 py-2">
                <span className="text-slate-200">
                  <strong className="text-cyan-300">{l.source}</strong> · {l.status} ({l.records_synced})
                </span>
                <span className="text-slate-400">{l.message}</span>
              </div>
            ))
          )}
        </div>
      </div>

      {/* Live Diagnostics Panel */}
      <div className="glass-card rounded-2xl p-5 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-sm font-semibold text-white flex items-center gap-2">
              <Bug className="w-4 h-4 text-amber-400" />
              Diagnose (OpenGym Schema & Google Health API)
            </h3>
            <p className="text-xs text-slate-400">
              Prüft live die OpenGym-JSON-Struktur und alle Google Health Endpunkte (HTTP-Status & Feldnamen).
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={async () => {
                setDiagBusy(true);
                try {
                  const res = await api.getDiagnostics(true);
                  setDiagData(res);
                  await onRefresh();
                } catch (err: any) {
                  setStatusMsg(`Diagnose Fehler: ${err.message}`);
                } finally {
                  setDiagBusy(false);
                }
              }}
              disabled={diagBusy}
              className="rounded-xl bg-amber-500/20 hover:bg-amber-500/30 border border-amber-500/40 text-amber-200 px-3.5 py-2 text-xs font-medium cursor-pointer disabled:opacity-60"
            >
              {diagBusy ? "Prüfe..." : "Diagnose prüfen"}
            </button>
            {diagData && (
              <button
                onClick={async () => {
                  await navigator.clipboard.writeText(JSON.stringify(diagData, null, 2));
                  setDiagCopied(true);
                  setTimeout(() => setDiagCopied(false), 1800);
                }}
                className="rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 px-3 py-2 text-xs inline-flex items-center gap-1 cursor-pointer"
              >
                {diagCopied ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
                JSON kopieren
              </button>
            )}
          </div>
        </div>
        {diagData && (
          <pre className="rounded-xl bg-slate-950/90 border border-slate-800 p-3 text-[11px] text-slate-300 overflow-x-auto max-h-72">
            {JSON.stringify(diagData, null, 2)}
          </pre>
        )}
      </div>
    </div>
  );
};
