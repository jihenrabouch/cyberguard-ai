/**
 * Analytics and Observability Widget for Real-Time RAG Serving KPIs.
 * Displays TTFT, Total Latency, Token Generation Velocity, and Semantic Confidence.
 */

import React from "react";
import { Activity, Clock, Gauge, Database } from "lucide-react";

interface AnalyticsDashboardProps {
  ttftMs: number;
  totalLatencyMs: number;
  tokenCount: number;
  averageConfidence: number; // between 0.0 and 1.0
}

export const AnalyticsDashboard: React.FC<AnalyticsDashboardProps> = ({
  ttftMs,
  totalLatencyMs,
  tokenCount,
  averageConfidence,
}) => {
  const tokenSpeed =
    totalLatencyMs > 0 && tokenCount > 0
      ? Math.round((tokenCount / (totalLatencyMs / 1000)) * 10) / 10
      : 0;

  const getConfidenceLevel = (score: number) => {
    if (score >= 0.85) return { label: "Élevée (Cross-Encoder certain)", color: "text-emerald-600 bg-emerald-50 border-emerald-200" };
    if (score >= 0.70) return { label: "Moyenne (Contexte partiel)", color: "text-amber-600 bg-amber-50 border-amber-200" };
    return { label: "Faible (Risque d'extrapolation)", color: "text-rose-600 bg-rose-50 border-rose-200" };
  };

  const confidenceInfo = getConfidenceLevel(averageConfidence);

  return (
    <div className="grid grid-cols-1 md:grid-cols-4 gap-4 p-4 bg-white border border-slate-200 rounded-2xl shadow-xs">
      {/* TTFT Card */}
      <div className="flex items-center gap-3 p-3 rounded-xl bg-slate-50 border border-slate-100">
        <div className="p-2.5 rounded-lg bg-blue-100 text-blue-700">
          <Clock className="h-5 w-5" />
        </div>
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">TTFT Réel</p>
          <p className="text-lg font-bold text-slate-900 font-mono">{ttftMs} <span className="text-xs font-normal text-slate-400">ms</span></p>
        </div>
      </div>

      {/* Total Latency Card */}
      <div className="flex items-center gap-3 p-3 rounded-xl bg-slate-50 border border-slate-100">
        <div className="p-2.5 rounded-lg bg-indigo-100 text-indigo-700">
          <Activity className="h-5 w-5" />
        </div>
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">Latence Totale</p>
          <p className="text-lg font-bold text-slate-900 font-mono">{totalLatencyMs} <span className="text-xs font-normal text-slate-400">ms</span></p>
        </div>
      </div>

      {/* Generation Speed Card */}
      <div className="flex items-center gap-3 p-3 rounded-xl bg-slate-50 border border-slate-100">
        <div className="p-2.5 rounded-lg bg-emerald-100 text-emerald-700">
          <Gauge className="h-5 w-5" />
        </div>
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">Débit Tokens</p>
          <p className="text-lg font-bold text-slate-900 font-mono">{tokenSpeed} <span className="text-xs font-normal text-slate-400">tok/s</span></p>
        </div>
      </div>

      {/* Confidence Score Card */}
      <div className="flex items-center gap-3 p-3 rounded-xl bg-slate-50 border border-slate-100">
        <div className="p-2.5 rounded-lg bg-amber-100 text-amber-700">
          <Database className="h-5 w-5" />
        </div>
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">Confiance RAG</p>
          <div className="flex items-center gap-1.5 mt-0.5">
            <span className="text-base font-bold text-slate-900 font-mono">{Math.round(averageConfidence * 100)}%</span>
            <span className={`text-[10px] font-semibold px-2 py-0.5 rounded-full border ${confidenceInfo.color}`}>
              {confidenceInfo.label.split(" ")[0]}
            </span>
          </div>
        </div>
      </div>
    </div>
  );
};

