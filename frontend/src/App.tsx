import React, { useCallback, useEffect, useState } from "react";
import { Dumbbell, HeartPulse, Home, Mic, RefreshCw, Settings, Sparkles } from "lucide-react";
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
  const [theme, setTheme] = useState<"latte" | "espresso" | "night">(() => {
    try {
      const saved = window.localStorage.getItem("pulsejournal_theme");
      if (saved === "latte" || saved === "espresso" || saved === "night") return saved;
    } catch {}
    return window.matchMedia?.("(prefers-color-scheme: light)").matches ? "latte" : "espresso";
  });

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    try {
      window.localStorage.setItem("pulsejournal_theme", theme);
    } catch {}
  }, [theme]);

  const toggleDayNight = () => setTheme((t) => (t === "latte" ? "espresso" : "latte"));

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
    <div
      className="min-h-screen flex flex-col md:flex-row transition-colors duration-200"
      style={{ backgroundColor: "var(--pj-bg)", color: "var(--pj-text)" }}
    >
      {/* Desktop Sidebar */}
      <aside
        className="hidden md:flex md:w-64 md:flex-col md:fixed md:inset-y-0 border-r border-slate-800/80 px-4 py-6 transition-colors duration-200"
        style={{ backgroundColor: "var(--pj-surface-elevated)" }}
      >
        <div className="flex items-center gap-3 px-2 mb-4">
          <PulseGymLogo size={32} />
          <div>
            <div className="font-bold text-white leading-tight tracking-tight text-base">Sport</div>
            <div className="text-[11px] text-slate-400">Training &amp; Gesundheit</div>
          </div>
        </div>

        {/* 1-Click App Switcher */}
        <div className="grid grid-cols-2 gap-1 rounded-full bg-slate-900/90 border border-slate-800 p-1 mb-6">
          <span className="text-center py-1.5 px-2 rounded-full text-xs font-bold bg-emerald-500/20 text-emerald-300 whitespace-nowrap">
            Sport
          </span>
          <a
            href={journalUrl}
            className="text-center py-1.5 px-2 rounded-full text-xs font-medium text-slate-400 hover:text-white transition inline-flex items-center justify-center gap-1 whitespace-nowrap"
            title="Zu Journal wechseln"
          >
            <span>Journal</span>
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
        <header
          className="sticky top-0 z-20 backdrop-blur-xl border-b border-slate-800/70 px-3.5 sm:px-6 h-14 sm:h-15 flex items-center justify-between gap-2 transition-colors duration-200"
          style={{ backgroundColor: "var(--pj-header-bg)" }}
        >
          <div className="flex items-center gap-2.5 md:hidden">
            <PulseGymLogo size={28} />
            <span className="text-base font-extrabold text-white tracking-tight">Sport</span>
          </div>
          <div className="hidden md:block text-sm font-semibold text-slate-300">
            {navItems.find((n) => n.key === tab)?.label}
          </div>

          <div className="flex items-center gap-1.5 sm:gap-2">
            <a
              href={journalUrl}
              className="md:hidden inline-flex items-center gap-1 rounded-full bg-amber-400/15 border border-amber-400/35 px-3 py-1.5 min-h-[36px] text-xs font-bold text-amber-200 transition whitespace-nowrap"
              title="Zu Journal wechseln"
            >
              <span>Journal</span>
            </a>
            <button
              type="button"
              onClick={toggleDayNight}
              className="w-9 h-9 rounded-xl bg-slate-900/90 border border-slate-800 text-slate-200 hover:border-amber-400/50 flex items-center justify-center cursor-pointer transition"
              title={theme === "latte" ? "Zu Warm Espresso (Night) wechseln" : "Zu Warm Latte (Day) wechseln"}
              aria-label="Design-Modus umschalten"
            >
              <span className="text-sm leading-none">{theme === "latte" ? "☀️" : theme === "espresso" ? "☕" : "🌙"}</span>
            </button>
            {data?.readiness.score !== null && data?.readiness.score !== undefined && (
              <span className="hidden md:inline-flex rounded-full bg-emerald-500/15 border border-emerald-500/30 px-2.5 py-1 text-xs font-semibold text-emerald-300 tabular-nums whitespace-nowrap">
                Readiness {data.readiness.score}
              </span>
            )}
            <button
              onClick={() => loadData(days)}
              className="hidden md:inline-flex p-2 rounded-xl bg-slate-900 border border-slate-800 text-slate-300 hover:text-white cursor-pointer"
              title="Aktualisieren"
            >
              <RefreshCw className="w-4 h-4" />
            </button>
            <button
              onClick={() => setTab("settings")}
              className={`md:hidden p-2 rounded-xl border min-w-[36px] min-h-[36px] flex items-center justify-center cursor-pointer transition ${
                tab === "settings"
                  ? "bg-emerald-500/20 border-emerald-500/40 text-emerald-300"
                  : "bg-slate-900/90 border-slate-800 text-slate-300 hover:text-white"
              }`}
              title="Sync & Einstellungen"
              aria-label="Sync & Einstellungen"
            >
              <Settings className="w-4 h-4" />
            </button>
          </div>
        </header>

        <main className="flex-1 max-w-6xl w-full mx-auto px-3.5 sm:px-6 py-4 sm:py-6">
          {loading && !data ? (
            <div className="h-64 flex items-center justify-center text-sm text-slate-400">
              Lade Sport Dashboard...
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

      {/* Floating Glass Mobile Bottom Dock (matched to PulseJournal) */}
      <nav className="md:hidden fixed bottom-0 inset-x-0 z-30 safe-pb px-2.5 pt-1 pointer-events-none">
        <div
          className="pointer-events-auto grid grid-cols-5 items-center h-16 max-w-md mx-auto px-1.5 backdrop-blur-xl border border-slate-800/80 rounded-3xl shadow-[0_-8px_32px_rgba(0,0,0,0.35)]"
          style={{ backgroundColor: "var(--pj-surface-elevated)" }}
        >
          <button
            onClick={() => setTab("today")}
            className={`flex flex-col items-center justify-center gap-0.5 py-1.5 min-h-[44px] rounded-2xl text-[10px] font-semibold transition active:scale-95 cursor-pointer ${
              tab === "today" ? "text-emerald-300 bg-emerald-500/12" : "text-slate-400"
            }`}
          >
            <Home className="w-5 h-5" />
            <span>Heute</span>
          </button>

          <button
            onClick={() => setTab("training")}
            className={`flex flex-col items-center justify-center gap-0.5 py-1.5 min-h-[44px] rounded-2xl text-[10px] font-semibold transition active:scale-95 cursor-pointer ${
              tab === "training" ? "text-emerald-300 bg-emerald-500/12" : "text-slate-400"
            }`}
          >
            <Dumbbell className="w-5 h-5" />
            <span>Training</span>
          </button>

          <button
            onClick={handleQuickVoice}
            aria-label="Voice Check-in"
            className="flex items-center justify-center -mt-6 cursor-pointer"
          >
            <div className="w-14 h-14 rounded-full bg-gradient-to-br from-emerald-400 to-cyan-500 text-slate-950 flex items-center justify-center shadow-[0_0_24px_rgba(16,185,129,0.45)] ring-4 ring-[#090d16] active:scale-90 transition">
              <Mic className="w-6 h-6" />
            </div>
          </button>

          <button
            onClick={() => setTab("health")}
            className={`flex flex-col items-center justify-center gap-0.5 py-1.5 min-h-[44px] rounded-2xl text-[10px] font-semibold transition active:scale-95 cursor-pointer ${
              tab === "health" ? "text-emerald-300 bg-emerald-500/12" : "text-slate-400"
            }`}
          >
            <HeartPulse className="w-5 h-5" />
            <span>Health</span>
          </button>

          <button
            onClick={() => setTab("coach")}
            className={`flex flex-col items-center justify-center gap-0.5 py-1.5 min-h-[44px] rounded-2xl text-[10px] font-semibold transition active:scale-95 cursor-pointer ${
              tab === "coach" ? "text-emerald-300 bg-emerald-500/12" : "text-slate-400"
            }`}
          >
            <Sparkles className="w-5 h-5" />
            <span>Coach</span>
          </button>
        </div>
      </nav>
    </div>
  );
};

export default App;
