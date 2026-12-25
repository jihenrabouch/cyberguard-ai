"use client";
/**
 * Main Interactive Chat Window with Streaming SSE, Blinking Cursor,
 * Citation Badges, and Abort Controls.
 */

import React, { useState, useRef, useEffect } from "react";
import { Send, Square, Loader2, Info } from "lucide-react";
import { useChatStream, normalizeScore } from "./useChatStream";
import { Hero, Logo } from "./Hero";
import { SourceDrawer } from "./SourceDrawer";
import { AnalyticsDashboard } from "./AnalyticsDashboard";

export const ChatWindow: React.FC = () => {
  const [inputPrompt, setInputPrompt] = useState("");
  const {
    messages,
    streamState,
    selectedCitation,
    setSelectedCitation,
    sendMessage,
    stopGeneration,
  } = useChatStream(`${process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000"}/api/v1/chat/stream`);
  const last = [...messages].reverse().find((m) => m.role === "assistant");
  const scores = last?.citations?.map((x) => normalizeScore(x.score)) ?? [];
  const confidence = scores.length ? scores.reduce((a, b) => a + b, 0) / scores.length : 0;

  const messagesEndRef = useRef<HTMLDivElement>(null);

  // Auto-scroll on new tokens
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, streamState]);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (inputPrompt.trim().length < 3 || isStreaming) {
      return;
    }
    const promptToSend = inputPrompt;
    setInputPrompt("");
    sendMessage(promptToSend);
  };

  const isStreaming = streamState.status === "streaming" || streamState.status === "searching" || streamState.status === "reranking";

  return (
    <div className="cyber-bg flex h-screen flex-col text-slate-900 font-sans">
      {/* Navigation Bar */}
      <header className="flex h-16 items-center justify-between border-b border-cyan-400/20 bg-slate-950/70 px-8">
        <div className="flex items-center gap-3">
          <Logo className="h-10 w-10" />
          <div>
            <h1 className="text-base font-bold text-white">CyberGuard AI</h1>
            <p className="text-xs text-slate-500 font-medium">Assistant RAG · Sécurité des applications web</p>
          </div>
        </div>

        {/* Global Latency Indicator */}
        <div className="flex items-center gap-2 rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-xs font-semibold text-slate-600">
          <span className="h-2 w-2 rounded-full bg-emerald-500 animate-pulse" />
          SSE Streaming Active
        </div>
      </header>

      {/* Messages Viewport */}
      <main className="flex-1 overflow-y-auto px-4 py-8">
        <div className="mx-auto max-w-4xl space-y-6">
          {messages.length === 0 && <Hero onAsk={(q) => sendMessage(q)} />}

          {messages.map((message) => (
            <div
              key={message.id}
              className={`flex flex-col ${
                message.role === "user" ? "items-end" : "items-start"
              }`}
            >
              <div
                className={`max-w-[85%] rounded-2xl p-5 shadow-sm ${
                  message.role === "user"
                    ? "bg-blue-600 text-white"
                    : "bg-white text-slate-800 border border-slate-200"
                }`}
              >
                <div className="text-sm leading-relaxed whitespace-pre-wrap">
                  {message.content.split(/(\[\d+\])/g).map((part, i) => {
                    const ref = /^\[(\d+)\]$/.exec(part);
                    const cit = ref ? message.citations?.[Number(ref[1]) - 1] : undefined;
                    return cit ? (
                      <button key={i} onClick={() => setSelectedCitation(cit)} className="mx-0.5 rounded bg-blue-100 px-1.5 text-xs font-bold text-blue-700">{part}</button>
                    ) : (
                      part
                    );
                  })}
                  {/* Blinking cursor during streaming */}
                  {message.role === "assistant" &&
                    isStreaming &&
                    message.content.length > 0 &&
                    message.id === messages[messages.length - 1]?.id && (
                      <span className="inline-block h-4 w-1.5 ml-1 bg-blue-600 animate-pulse align-middle" />
                    )}
                </div>

                {/* Citations Badges */}
                {message.citations && message.citations.length > 0 && (
                  <div className="mt-4 pt-3 border-t border-slate-100 flex flex-wrap items-center gap-2">
                    <span className="text-xs font-semibold text-slate-400">Sources Citées :</span>
                    {message.citations.map((c, idx) => (
                      <button
                        key={c.chunk_id}
                        onClick={() => setSelectedCitation(c)}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-blue-200 bg-blue-50 px-2.5 py-1 text-xs font-medium text-blue-700 hover:bg-blue-100 transition shadow-2xs"
                      >
                        <span className="font-bold">[{idx + 1}]</span>
                        <span className="truncate max-w-[130px]">{c.document_id}</span>
                        <span className="text-[10px] opacity-75 font-mono">{Math.round(normalizeScore(c.score) * 100)}%</span>
                      </button>
                    ))}
                  </div>
                )}

                {/* Telemetry Footer */}
                {message.role === "assistant" && (message.ttft_ms || message.latency_ms) && (
                  <div className="mt-3 flex items-center gap-4 text-[11px] text-slate-400 font-mono">
                    {message.ttft_ms && <span>TTFT: <strong className="text-slate-600">{message.ttft_ms} ms</strong></span>}
                    {message.latency_ms && <span>Total: <strong className="text-slate-600">{message.latency_ms} ms</strong></span>}
                  </div>
                )}
              </div>
            </div>
          ))}

          {/* Status notification banner during retrieval/rerank */}
          {isStreaming && streamState.status !== "streaming" && (
            <div className="flex items-center gap-2 text-xs text-blue-600 bg-blue-50 border border-blue-200 rounded-lg px-4 py-2 w-fit">
              <Loader2 className="h-4 w-4 animate-spin" />
              <span>{streamState.statusMessage}</span>
            </div>
          )}

          {streamState.status === "error" || streamState.statusMessage.includes("interrompue") ? (
            <p role="alert" className="text-xs font-semibold text-rose-600">{streamState.statusMessage}</p>
          ) : null}

          <div ref={messagesEndRef} />
        </div>
      </main>

      {last?.latency_ms && (
        <div className="mx-auto w-full max-w-4xl px-4 pb-2">
          <AnalyticsDashboard ttftMs={last.ttft_ms ?? 0} totalLatencyMs={last.latency_ms} tokenCount={last.tokenCount ?? 0} averageConfidence={confidence} />
        </div>
      )}

      {/* Input Bar */}
      <footer className="border-t border-cyan-400/20 bg-slate-950/70 p-4">
        <form onSubmit={handleSubmit} className="mx-auto flex max-w-4xl items-center gap-3">
          <input
            type="text"
            maxLength={500}
            value={inputPrompt}
            onChange={(e) => setInputPrompt(e.target.value)}
            disabled={isStreaming}
            placeholder="Posez votre question sur la documentation..."
            className="flex-1 rounded-xl border border-slate-300 bg-white text-slate-900 px-4 py-3 text-sm focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-100 disabled:bg-slate-100"
          />

          {isStreaming ? (
            <button
              type="button"
              onClick={stopGeneration}
              className="inline-flex items-center gap-2 rounded-xl bg-rose-600 px-5 py-3 text-sm font-semibold text-white shadow-sm hover:bg-rose-700 transition"
            >
              <Square className="h-4 w-4 fill-white" />
              Stop
            </button>
          ) : (
            <button
              type="submit"
              disabled={!inputPrompt.trim()}
              className="inline-flex items-center gap-2 rounded-xl bg-blue-600 px-5 py-3 text-sm font-semibold text-white shadow-sm hover:bg-blue-700 disabled:opacity-50 transition"
            >
              <Send className="h-4 w-4" />
              Envoyer
            </button>
          )}
        </form>
      </footer>

      {/* Side-over Inspection Drawer */}
      <SourceDrawer
        citation={selectedCitation}
        onClose={() => setSelectedCitation(null)}
      />
    </div>
  );
};

