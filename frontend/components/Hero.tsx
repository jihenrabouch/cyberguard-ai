"use client";
import React from "react";

const QUESTIONS = [
  "Comment stocker les mots de passe ?",
  "Comment éviter l'injection SQL ?",
  "Comment protéger un cookie de session ?",
  "Comment gérer les secrets et clés d'API ?",
];

export const Logo: React.FC<{ className?: string }> = ({ className }) => (
  <svg viewBox="0 0 48 48" className={className} aria-hidden="true">
    <path d="M24 3 43 14v20L24 45 5 34V14Z" fill="#0b1f4d" stroke="#22d3ee" strokeWidth="2.5" />
    <path d="M31 17a10 10 0 1 0 0 14" fill="none" stroke="#fff" strokeWidth="4" strokeLinecap="round" />
    <circle cx="28" cy="24" r="4" fill="#22d3ee" />
  </svg>
);

export const Hero: React.FC<{ onAsk: (q: string) => void }> = ({ onAsk }) => (
  <div className="grid items-center gap-10 py-6 md:grid-cols-2">
    <div className="fade-up">
      <h2 className="text-5xl font-black uppercase leading-none tracking-tight text-white">
        Cyber<span className="text-cyan-400">Guard</span>
      </h2>
      <p className="mt-3 text-sm font-bold uppercase tracking-widest text-sky-400">Sécurisez vos applications web</p>
      <p className="mt-3 text-sm text-slate-300">Des réponses sourcées à partir des guides OWASP.</p>
      <div className="mt-6 flex flex-col gap-2">
        {QUESTIONS.map((q) => (
          <button key={q} onClick={() => onAsk(q)} className="rounded-full border border-cyan-400/30 bg-white/5 px-4 py-2 text-left text-xs text-slate-100 transition hover:translate-x-1 hover:border-cyan-300 hover:bg-cyan-400/10">
            {q}
          </button>
        ))}
      </div>
      <p className="mt-6 inline-block rounded-full bg-blue-600 px-5 py-2 text-xs font-semibold text-white">www.cyberguard-ai.example</p>
    </div>

    <svg viewBox="0 0 300 300" className="mx-auto w-full max-w-xs" aria-hidden="true">
      <circle className="spin" cx="150" cy="150" r="140" fill="none" stroke="#38bdf8" strokeOpacity=".5" strokeWidth="2" strokeDasharray="4 10" />
      <circle className="spin reverse" cx="150" cy="150" r="118" fill="none" stroke="#22d3ee" strokeWidth="3" strokeDasharray="90 40 20 40" />
      <g className="float">
        <path d="M150 55 225 85v60c0 50-32 85-75 102-43-17-75-52-75-102V85Z" fill="#0b2a6f" stroke="#67e8f9" strokeWidth="4" />
        <circle cx="150" cy="135" r="22" fill="#fff" />
        <path d="M141 150h18l8 45h-34Z" fill="#fff" />
        <line className="scan" x1="88" x2="212" y1="100" y2="100" stroke="#22d3ee" strokeWidth="3" />
      </g>
    </svg>
  </div>
);
