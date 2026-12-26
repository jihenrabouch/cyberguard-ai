/**
 * Slide-over Drawer for Deep Source Inspection and Transparency.
 * Displays chunk content, metadata (page, section), and Cross-Encoder score gauge.
 */

import React from "react";
import { X, ExternalLink, FileText, CheckCircle2 } from "lucide-react";
import { ChunkCitation, normalizeScore } from "./useChatStream";

interface SourceDrawerProps {
  citation: ChunkCitation | null;
  onClose: () => void;
}

export const SourceDrawer: React.FC<SourceDrawerProps> = ({ citation, onClose }) => {
  if (!citation) return null;

  const scorePercent = Math.round(normalizeScore(citation) * 100);
  const getBadgeColor = (score: number) => {
    if (score >= 0.85) return "bg-emerald-100 text-emerald-800 border-emerald-300";
    if (score >= 0.70) return "bg-amber-100 text-amber-800 border-amber-300";
    return "bg-rose-100 text-rose-800 border-rose-300";
  };

  return (
    <div className="fixed inset-0 z-50 overflow-hidden bg-slate-900/40 backdrop-blur-sm transition-opacity">
      <div className="fixed inset-y-0 right-0 flex max-w-full pl-10">
        <div className="w-screen max-w-md transform bg-white shadow-2xl transition ease-in-out duration-300">
          {/* Header */}
          <div className="flex items-center justify-between border-b border-slate-200 px-6 py-4 bg-slate-50">
            <div className="flex items-center gap-2">
              <FileText className="h-5 w-5 text-blue-600" />
              <h2 className="text-base font-semibold text-slate-900">Preuve Documentaire</h2>
            </div>
            <button
              onClick={onClose}
              className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-200 hover:text-slate-600 transition"
              aria-label="Fermer"
            >
              <X className="h-5 w-5" />
            </button>
          </div>

          {/* Body */}
          <div className="h-[calc(100vh-65px)] overflow-y-auto p-6 space-y-6">
            {/* Score & Document info */}
            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm space-y-3">
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium uppercase tracking-wider text-slate-500">
                  {citation.score_type === "cross_encoder" ? "Score Cross-Encoder" : "Score RRF normalisé"}
                </span>
                <span
                  className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-semibold ${getBadgeColor(
                    normalizeScore(citation)
                  )}`}
                >
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  {scorePercent}%
                </span>
              </div>

              <div>
                <p className="text-xs text-slate-500 font-medium">Document Source :</p>
                <p className="text-sm font-semibold text-slate-800 break-all">{citation.document_id}</p>
              </div>

              <div className="grid grid-cols-2 gap-2 pt-2 border-t border-slate-100 text-xs text-slate-600">
                <div>
                  <span className="text-slate-400">Chunk ID : </span>
                  <span className="font-mono text-slate-700">{citation.chunk_id}</span>
                </div>
                {citation.section && (
                  <div><span className="text-slate-400">Section : </span>{citation.section}</div>
                )}
              </div>
            </div>

            {/* Chunk Snippet */}
            <div className="space-y-2">
              <h3 className="text-xs font-medium uppercase tracking-wider text-slate-500">
                Extrait Textuel Indexé (Vecteur Dense / Sparse)
              </h3>
              <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 font-mono text-xs leading-relaxed text-slate-800 whitespace-pre-wrap select-text">
                {citation.content_snippet}
              </div>
            </div>

            {/* Action */}
            <div className="pt-4">
              {citation.url && (
                <a href={citation.url} target="_blank" rel="noreferrer" className="w-full inline-flex items-center justify-center gap-2 rounded-lg bg-blue-600 px-4 py-2.5 text-sm font-medium text-white">
                  <ExternalLink className="h-4 w-4" />
                  Consulter le Document Source
                </a>
              )}
              <button onClick={() => navigator.clipboard.writeText(`${citation.document_id} — ${citation.section ?? ""} ${citation.url ?? ""}`)} className="mt-2 w-full rounded-lg border border-slate-300 px-4 py-2 text-sm">
                Copier la référence
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};

