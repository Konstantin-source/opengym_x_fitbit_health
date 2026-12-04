import React, { useCallback, useEffect, useState } from "react";
import { ArrowLeftRight, Dumbbell, HeartPulse, Home, Mic, RefreshCw, Settings, Sparkles } from "lucide-react";
import { api } from "./api";
import { PulseGymLogo } from "./components/PulseGymLogo";
import type { DashboardOverview, TabKey } from "./types";
import { CoachView } from "./views/CoachView";
import { HealthView } from "./views/HealthView";
import { SettingsView } from "./views/SettingsView";
import { TodayView } from "./views/TodayView";
import { TrainingView } from "./views/TrainingView";

export const App: React.FC = () => {
  const [tab, setTab] = useState<TabKey>("today");
  const [days, setDays] = useState<number>(60);
  const [data, setData] = useState<DashboardOverview | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [seeding, setSeeding] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [autoStartMic, setAutoStartMic] = useState<boolean>(false);

  const loadData = useCallback(async (rangeDays = days) => {
    try {
      const ov = await api.getOverview(rangeDays);
      setData(ov);
      setError(null);
    } catch (err: any) {
      setError(err.message || "Backend nicht erreichbar");
    } finally {
      setLoading(false);
    }
  }, [days]);

  useEffect(() => {
    loadData(days);
  }, [days, loadData]);

  const handleQuickVoice = () => {
    setAutoStartMic(true);
    setTab("coach");
  };

  const handleSeedDemo = async () => {
    setSeeding(true);
    try {
      await api.seedDemo();
      await loadData(days);
    } finally {
      setSeeding(false);
    }
  };

  const navItems: { key: TabKey; label: string; icon: React.ReactNode }[] = [
    { key: "today", label: "Heute", icon: <Home className="w-5 h-5" /> },
    { key: "training", label: "Training", icon: <Dumbbell className="w-5 h-5" /> },
    { key: "health", label: "Health", icon: <HeartPulse className="w-5 h-5" /> },
    { key: "coach", label: "KI-Coach", icon: <Sparkles className="w-5 h-5" /> },
    { key: "settings", label: "Sync", icon: <Settings className="w-5 h-5" /> },
  ];

  const journalUrl = data?.integrations?.journal_url || "/journal/";

  return (
    <div className="min-h-screen bg-[#090d16] text-slate-100 flex flex-col md:flex-row">
      {/* Desktop Sidebar */}
      <aside className="hidden md:flex md:w-64 md:flex-col md:fixed md:inset-y-0 border-r border-slate-800/80 bg-[#0c1220] px-4 py-6">
        <div className="flex items-center gap-3 px-2 mb-4">
          <PulseGymLogo size={38} />
          <div>
            <div className="font-bold text-white leading-tight tracking-tight">PulseGym</div>
            <div className="text-[11px] text-slate-400">OpenGym × Fitbit × AI</div>
          </div>
        </div>

        {/* 1-Click App Switcher */}
        <div className="grid grid-cols-2 gap-1 rounded-xl bg-slate-900/90 border border-slate-800 p-1 mb-6">
          <span className="text-center py-1.5 px-1 rounded-lg text-[11px] font-semibold bg-emerald-500/20 text-emerald-300 border border-emerald-500/30 whitespace-nowrap">
            PulseGym
          </span>
          <a
            href={journalUrl}
            className="text-center py-1.5 px-1 rounded-lg text-[11px] font-medium text-slate-400 hover:text-white hover:bg-slate-800/80 transition inline-flex items-center justify-center gap-1 whitespace-nowrap"
            title="Zu PulseJournal wechseln"
          >
            <span>PulseJournal</span>
            <ArrowLeftRight className="w-3 h-3 shrink-0" />
          </a>
        </div>

        <nav className="space-y-1.5 flex-1">
          {navItems.map((item) => (
            <button
              key={item.key}
              onClick={() => setTab(item.key)}
              className={`w-full flex items-center gap-3 px-3.5 py-2.5 rounded-xl text-sm font-medium transition cursor-pointer ${
                tab === item.key
                  ? "bg-emerald-500/15 text-emerald-300 border border-emerald-500/30"
                  : "text-slate-400 hover:text-white hover:bg-slate-800/50"
              }`}
            >
              {item.icon}
              {item.label}
            </button>
          ))}
        </nav>

        <button
          onClick={handleQuickVoice}
          className="mt-4 w-full flex items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-emerald-500 to-cyan-500 hover:from-emerald-400 hover:to-cyan-400 text-slate-950 font-semibold py-3 text-sm shadow-lg shadow-emerald-500/20 transition cursor-pointer"
        >
          <Mic className="w-4 h-4" />
          Voice Check-in
        </button>
      </aside>

      {/* Main Content */}
      <div className="flex-1 md:pl-64 flex flex-col min-h-screen pb-24 md:pb-8">
        {/* Top Mobile/Desktop Bar */}
        <header className="sticky top-0 z-20 backdrop-blur-md bg-[#090d16]/85 border-b border-slate-800/70 px-4 py-3 flex items-center justify-between">
          <div className="flex items-center gap-2.5 md:hidden">
            <PulseGymLogo size={32} />
            <span className="font-bold text-white tracking-tight">PulseGym</span>
          </div>
          <div className="hidden md:block text-sm font-medium text-slate-300">
            {navItems.find((n) => n.key === tab)?.label}
          </div>

          <div className="flex items-center gap-2">
            <a
              href={journalUrl}
              className="md:hidden inline-flex items-center gap-1 rounded-full bg-cyan-500/10 border border-cyan-500/30 px-2.5 py-1 min-h-[34px] text-xs font-semibold text-cyan-300 hover:text-white transition"
              title="Zu PulseJournal wechseln"
            >
              <ArrowLeftRight className="w-3.5 h-3.5" />
              <span>Journal</span>
            </a>
            {data?.readiness.score !== null && data?.readiness.score !== undefined && (
              <span className="rounded-full bg-emerald-500/15 border border-emerald-500/30 px-2.5 py-1 text-xs font-semibold text-emerald-300 tabular-nums">
                Readiness {data.readiness.score}
              </span>
            )}
            <button
              onClick={() => loadData(days)}
              className="p-2 rounded-xl bg-slate-900 border border-slate-800 text-slate-300 hover:text-white cursor-pointer"
              title="Aktualisieren"
            >
              <RefreshCw className="w-4 h-4" />
            </button>
            <button
              onClick={() => setTab("settings")}
              className="p-2 rounded-xl bg-slate-900 border border-slate-800 text-slate-300 hover:text-white md:hidden cursor-pointer"
              title="Einstellungen"
            >
              <Settings className="w-4 h-4" />
            </button>
          </div>
        </header>

        <main className="flex-1 max-w-6xl w-full mx-auto px-3.5 sm:px-6 py-4 sm:py-6">
          {loading && !data ? (
            <div className="h-64 flex items-center justify-center text-sm text-slate-400">
              Lade PulseGym Dashboard...
            </div>
          ) : error && !data ? (
            <div className="glass-card rounded-2xl p-6 text-center space-y-3">
              <div className="text-rose-300 font-medium">{error}</div>
              <button
                onClick={() => loadData(days)}
                className="rounded-xl bg-slate-800 px-4 py-2 text-xs text-white cursor-pointer"
              >
                Erneut versuchen
              </button>
            </div>
          ) : data ? (
            <>
              {tab === "today" && (
                <TodayView
                  data={data}
                  onNavigate={setTab}
                  onQuickVoice={handleQuickVoice}
                  onSeedDemo={handleSeedDemo}
                  seeding={seeding}
                />
              )}
              {tab === "training" && <TrainingView data={data} onRefresh={() => loadData(days)} />}
              {tab === "health" && <HealthView data={data} days={days} onDaysChange={setDays} />}
              {tab === "coach" && (
                <CoachView
                  data={data}
                  onRefresh={() => loadData(days)}
                  autoStartMic={autoStartMic}
                  onAutoStartConsumed={() => setAutoStartMic(false)}
                />
              )}
              {tab === "settings" && <SettingsView data={data} onRefresh={() => loadData(days)} />}
            </>
          ) : null}
        </main>
      </div>

      {/* Mobile Bottom Navigation with Central Voice FAB */}
      <nav className="md:hidden fixed bottom-0 inset-x-0 z-30 bg-[#0c1220]/95 backdrop-blur-lg border-t border-slate-800/80 safe-pb px-2 pt-1.5">
        <div className="grid grid-cols-5 items-end max-w-md mx-auto">
          <button
            onClick={() => setTab("today")}
            className={`flex flex-col items-center py-1.5 text-[11px] cursor-pointer ${
              tab === "today" ? "text-emerald-400 font-semibold" : "text-slate-400"
            }`}
          >
            <Home className="w-5 h-5 mb-0.5" />
            Heute
          </button>

          <button
            onClick={() => setTab("training")}
            className={`flex flex-col items-center py-1.5 text-[11px] cursor-pointer ${
              tab === "training" ? "text-emerald-400 font-semibold" : "text-slate-400"
            }`}
          >
            <Dumbbell className="w-5 h-5 mb-0.5" />
            Training
          </button>

          <div className="flex flex-col items-center -mt-6">
            <button
              onClick={handleQuickVoice}
              aria-label="Voice Check-in"
              className="w-14 h-14 rounded-full bg-gradient-to-br from-emerald-400 to-cyan-500 text-slate-950 flex items-center justify-center shadow-lg shadow-emerald-500/35 ring-4 ring-[#090d16] active:scale-95 transition cursor-pointer"
            >
              <Mic className="w-6 h-6" />
            </button>
            <span className="text-[10px] text-emerald-300 font-medium mt-1">Voice</span>
          </div>

          <button
            onClick={() => setTab("health")}
            className={`flex flex-col items-center py-1.5 text-[11px] cursor-pointer ${
              tab === "health" ? "text-emerald-400 font-semibold" : "text-slate-400"
            }`}
          >
            <HeartPulse className="w-5 h-5 mb-0.5" />
            Health
          </button>

          <button
            onClick={() => setTab("coach")}
            className={`flex flex-col items-center py-1.5 text-[11px] cursor-pointer ${
              tab === "coach" ? "text-emerald-400 font-semibold" : "text-slate-400"
            }`}
          >
            <Sparkles className="w-5 h-5 mb-0.5" />
            Coach
          </button>
        </div>
      </nav>
    </div>
  );
};

export default App;
