import React, { useState } from "react";
import { HelpCircle, X } from "lucide-react";

export type MetricDocKey =
  | "readiness"
  | "sleep_debt"
  | "illness_warning"
  | "acwr"
  | "monotony"
  | "strain"
  | "mev_mrv"
  | "muscle_recovery"
  | "e1rm"
  | "rir"
  | "body_comp";

const METRIC_DOCS: Record<
  MetricDocKey,
  { title: string; formula: string; summary: string; zones: string[] }
> = {
  readiness: {
    title: "Readiness Score (0–100)",
    formula: "Gewichteter Z-Score gegen deine eigene 28-Tage-Baseline (35 % HRV + 25 % Ruhepuls + 25 % Schlaf + 15 % Check-in)",
    summary:
      "Zeigt dir morgens, wie gut dein zentrales Nervensystem und Körper erholt sind – immer relativ zu DEINEM Normalwert statt starrer Tabellen.",
    zones: [
      "80–100: Top-Verfassung (PR-Tag, schwere Grundübungen)",
      "62–79: Gut belastbar (planmäßig mit Progression trainieren)",
      "45–61: Leicht ermüdet (−20 % Volumen oder 1–2 Reps im Tank)",
      "< 45: Regeneration priorisieren (Mobility / Rest Day)",
    ],
  },
  sleep_debt: {
    title: "14-Tage-Schlafdefizit (EWMA)",
    formula: "Schuld_neu = Schuld_alt × 0,85 + (Bedarf [+24 Min an harten Trainingstagen] − Schlaf)",
    summary:
      "Statt stumpf 30 Tage zu addieren, nutzt PulseGym eine exponentiell gewichtete 14-Tage-Schlafschuld (Halbwertszeit ~4–5 Tage). Anrechenbares Nachholen ist auf max. 1,5 h/Nacht gedeckelt, um ungesunden Social Jetlag zu vermeiden. Zusätzlich schätzt das System deinen echten Bedarf aus deinen Top-HRV-Nächten.",
    zones: [
      "0 – 2,0 h: Ausgeglichen (normalen Schlafrhythmus beibehalten)",
      "2,0 – 5,0 h: Leichtes Defizit (+45–60 Min am Wochenende oder 20-Min-Powernap)",
      "> 5,0 h: Hohes Defizit (eher früher ins Bett gehen statt extrem spät aufstehen)",
    ],
  },
  illness_warning: {
    title: "Infekt- & Überlastungs-Frühcheck",
    formula: "Vergleich der letzten 1–2 Tage gegen deine persönliche 28-Tage-Baseline",
    summary:
      "Studien zeigen, dass 24–48 h vor einem Infekt oder starker Überlastung oft mehrere autonome Marker gleichzeitig ausschlagen (kein medizinischer Test, sondern ein Frühwarnsignal für Erholung):",
    zones: [
      "Ruhepuls ≥ +3,0 bpm über deinem 28-Tage-Schnitt",
      "HRV ≥ −15 % unter deinem 28-Tage-Schnitt",
      "Atemfrequenz ≥ +1,2 Atemzüge/Min über Schnitt",
      "SpO₂ ≤ 94,5 % oder ≥ −1,5 % Abfall",
    ],
  },
  acwr: {
    title: "ACWR — Acute:Chronic Workload Ratio",
    formula: "Trainingslast der letzten 7 Tage ÷ Durchschnitt der letzten 28 Tage",
    summary:
      "Vergleicht deine kurzfristige Ermüdung (Akut-Last) mit deiner langfristigen Fitness-Basis (Chronische Last). In der Sportwissenschaft der Standard-Indikator für Überlastung.",
    zones: [
      "< 0,8: Unterbelastung / Detraining",
      "0,8 – 1,3: Optimaler Sweet Spot (sicherer Fortschritt)",
      "1,3 – 1,5: Erhöhte Last (Erholung im Blick behalten)",
      "> 1,5: Überlastungsrisiko (Deload empfohlen)",
    ],
  },
  monotony: {
    title: "Trainings-Monotonie (Foster)",
    formula: "Ø Tageslast (7 Tage) ÷ Standardabweichung der Tageslast (7 Tage)",
    summary:
      "Misst, ob du jeden Tag gleich hart trainierst oder sinnvoll zwischen harten Trainingstagen und lockeren/freien Tagen wechselst.",
    zones: [
      "≤ 2,0: Gesunde Variation zwischen Belastung & Pause",
      "> 2,0: Zu eintönige Dauerbelastung (erhöht Erschöpfungs-Risiko)",
    ],
  },
  strain: {
    title: "Weekly Strain (Foster-Index)",
    formula: "Akut-Last (7 Tage) × Trainings-Monotonie",
    summary:
      "Stammt aus der Sportwissenschaft (Carl Foster) und kombiniert dein Wochenvolumen mit der Abwechslung aus Trainingstagen und Ruhetagen. Bei Krafttraining mit 3–5 Einheiten/Woche und echten Ruhetagen bleibt die Monotonie niedrig (~0,4–1,2) und der Strain gesund:",
    zones: [
      "< 1.500: Niedrig / Regeneration oder wenige Einheiten",
      "1.500 – 3.500: Moderater, optimaler Trainingsbereich",
      "3.500 – 5.500: Hohe Belastung (Schlaf & HRV besonders beachten)",
      "> 5.500: Sehr hoch – in Kombination mit niedrigem Readiness Score Deload einplanen",
    ],
  },
  mev_mrv: {
    title: "Wochenvolumen vs. MEV / MAV / MRV",
    formula: "Effektive Arbeitssätze pro Muskelgruppe in den letzten 7 Tagen (ohne Warm-up)",
    summary:
      "Basiert auf den Hypertrophie-Volumen-Landmarks (Mike Israetel / Renaissance Periodization):",
    zones: [
      "< MEV (Minimum Effective Volume): Zu wenig Reiz für Wachstum",
      "MEV – MAV (Maximum Adaptive Volume): Optimaler Wachstumsbereich",
      "MAV – MRV (Maximum Recoverable Volume): Hohes Volumen, Erholung prüfen",
      "> MRV: Mehr Sätze als regenerierbar → Volumen senken",
    ],
  },
  muscle_recovery: {
    title: "Muskel-Regenerations-Heatmap (0–100 %)",
    formula: "Stunden seit letztem Training × Fitbit-Readiness-Faktor ÷ benötigte Erholungszeit (36 h + 3,5 h × Sätze)",
    summary:
      "Schätzt für jede Muskelgruppe, ob sie wieder voll leistungsfähig ist. Wenn du im Voice-Check-in Muskelkater meldest, wird der Wert automatisch gedrosselt.",
    zones: [
      "85–100 % (Grün): Voll erholt und bereit",
      "60–84 % (Gelb): Erholung läuft",
      "< 60 % (Rot): Noch stark ermüdet",
    ],
  },
  e1rm: {
    title: "e1RM — Geschätztes 1-Rep-Max (Epley)",
    formula: "Gewicht × (1 + (Wiederholungen + RIR) ÷ 30)",
    summary:
      "Macht verschiedene Wiederholungsbereiche (z. B. 80 kg × 8 vs. 85 kg × 6) direkt vergleichbar und berücksichtigt bei getaggtem RIR auch deine Reserve im Satz.",
    zones: ["Vergleicht deine letzte Einheit mit dem Durchschnitt der vorherigen 3 Einheiten."],
  },
  rir: {
    title: "RIR — Reps in Reserve (Wiederholungen im Tank)",
    formula: "RIR = 10 − RPE (automatisch aus OpenGym Effort oder direkt pro Satz/Workout taggbar)",
    summary:
      "Misst, wie nah du am Muskelversagen trainierst. Für Hypertrophie liefern Sätze mit 0–3 RIR den größten Wachstumsreiz bei kontrollierbarer ZNS-Ermüdung.",
    zones: [
      "0 RIR: Muskelversagen (maximaler Reiz, hohe Ermüdung)",
      "1–2 RIR: Hypertrophie-Sweet-Spot (optimal für Progression)",
      "3 RIR: Sauberer Reiz bei geringer Ermüdung",
      "4+ RIR: Locker / Technik / Aufwärm-nah",
    ],
  },
  body_comp: {
    title: "Wochen-Rate, Fettfreie Masse & Relative Kraft",
    formula: "LBM = Gewicht × (1 − KFA ÷ 100) · Wochen-Rate = geglätteter Trend (kg/Woche) · Rel. Kraft = e1RM ÷ Körpergewicht",
    summary:
      "Filtert tägliche Wasserschwankungen heraus und zeigt, ob sich dein Körpergewicht im richtigen Tempo verändert und ob deine fettfreie Masse (LBM) mitwächst.",
    zones: [
      "+0,12 bis +0,45 kg/Woche: Lean Bulk (sauberer Aufbau)",
      "±0,12 kg/Woche: Erhalt / Body Recomposition",
      "−0,12 bis −0,60 kg/Woche: Moderater Cut mit Muskelschutz",
    ],
  },
};

interface Props {
  metric: MetricDocKey;
}

export const MetricInfo: React.FC<Props> = ({ metric }) => {
  const [open, setOpen] = useState(false);
  const doc = METRIC_DOCS[metric];

  return (
    <>
      <button
        type="button"
        onClick={(e) => {
          e.stopPropagation();
          setOpen(true);
        }}
        title={`${doc.title} erklären`}
        className="inline-flex items-center justify-center w-5 h-5 rounded-full text-slate-400 hover:text-emerald-300 hover:bg-slate-800/80 transition cursor-pointer"
      >
        <HelpCircle className="w-3.5 h-3.5" />
      </button>

      {open && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm p-4"
          onClick={() => setOpen(false)}
        >
          <div
            className="glass-card rounded-2xl max-w-md w-full p-5 space-y-3 border-emerald-500/30"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-start justify-between gap-2">
              <h4 className="text-base font-semibold text-white">{doc.title}</h4>
              <button
                onClick={() => setOpen(false)}
                className="p-1 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="rounded-xl bg-slate-900/90 border border-slate-800 px-3 py-2 text-xs text-cyan-300 font-mono">
              {doc.formula}
            </div>

            <p className="text-xs sm:text-sm text-slate-200 leading-relaxed">{doc.summary}</p>

            <ul className="space-y-1.5 text-xs text-slate-300">
              {doc.zones.map((z) => (
                <li key={z} className="flex items-start gap-2">
                  <span className="text-emerald-400 mt-0.5">•</span>
                  <span>{z}</span>
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}
    </>
  );
};
