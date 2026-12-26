"use client";
/**
 * Custom React Hook for resilient Server-Sent Events (SSE) consumption.
 * Supports POST requests, cancellation (AbortController), citations buffering,
 * and live TTFT / latency measurement.
 */

import { useState, useRef, useCallback } from "react";
import { fetchEventSource } from "@microsoft/fetch-event-source";

export interface ChunkCitation {
  chunk_id: string;
  document_id: string;
  score: number;
  score_type?: "cross_encoder" | "rrf";
  content_snippet: string;
  title?: string;
  section?: string;
  url?: string;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations?: ChunkCitation[];
  ttft_ms?: number;
  latency_ms?: number;
  tokenCount?: number;
}

// Le score du Cross-Encoder est déjà entre 0 et 1 ; un score RRF (max 2/61) est ramené sur 0..1.
export const normalizeScore = (c: ChunkCitation): number =>
  Math.min(c.score_type === "cross_encoder" ? c.score : c.score / (2 / 61), 1);

export interface StreamState {
  status: "idle" | "searching" | "reranking" | "streaming" | "done" | "error";
  statusMessage: string;
}

export function useChatStream(apiEndpoint: string = "/api/v1/chat/stream") {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [streamState, setStreamState] = useState<StreamState>({
    status: "idle",
    statusMessage: "",
  });
  const [selectedCitation, setSelectedCitation] = useState<ChunkCitation | null>(null);

  const abortControllerRef = useRef<AbortController | null>(null);

  const stopGeneration = useCallback(() => {
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
      setStreamState({ status: "idle", statusMessage: "Génération interrompue par l'utilisateur." });
    }
  }, []);

  const sendMessage = useCallback(
    async (prompt: string, sessionId: string = "default-session") => {
      if (!prompt.trim()) return;

      const userMsgId = `user-${Date.now()}`;
      const assistantMsgId = `asst-${Date.now()}`;

      const userMessage: ChatMessage = {
        id: userMsgId,
        role: "user",
        content: prompt,
      };

      const initialAssistantMessage: ChatMessage = {
        id: assistantMsgId,
        role: "assistant",
        content: "",
        citations: [],
      };

      setMessages((prev) => [...prev, userMessage, initialAssistantMessage]);
      setStreamState({ status: "searching", statusMessage: "Connexion au serveur..." });

      const abortController = new AbortController();
      abortControllerRef.current = abortController;

      let buffer = "";
      let tokenCount = 0;
      let frame = 0;
      const patch = (p: Partial<ChatMessage>) =>
        setMessages((prev) => prev.map((m) => (m.id === assistantMsgId ? { ...m, ...p } : m)));
      // Un seul rendu par frame, pas un par token.
      const flush = () => {
        frame = 0;
        patch({ content: buffer, tokenCount });
      };

      const startTime = performance.now();
      let firstTokenReceived = false;

      try {
        await fetchEventSource(apiEndpoint, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Accept: "text/event-stream",
          },
          body: JSON.stringify({
            prompt,
            session_id: sessionId,
            top_k: 5,
          }),
          signal: abortController.signal,
          openWhenHidden: true, // sinon le POST est relancé au changement d'onglet

          onopen: async (response) => {
            if (response.ok && response.headers.get("content-type")?.includes("text/event-stream")) {
              return; // Connection established
            }
            throw new Error(`Erreur HTTP: ${response.status} ${response.statusText}`);
          },

          onmessage: (event) => {
            if (!event.data) return;

            try {
              const data = JSON.parse(event.data);

              if (data.type === "status") {
                setStreamState({
                  status: data.step === "reranking" ? "reranking" : "searching",
                  statusMessage: data.message,
                });
              } else if (data.type === "sources") {
                setMessages((prev) =>
                  prev.map((msg) =>
                    msg.id === assistantMsgId
                      ? { ...msg, citations: data.citations }
                      : msg
                  )
                );
              } else if (data.type === "token") {
                if (!firstTokenReceived) {
                  firstTokenReceived = true;
                  const ttft = Math.round(performance.now() - startTime);
                  setMessages((prev) =>
                    prev.map((msg) =>
                      msg.id === assistantMsgId ? { ...msg, ttft_ms: ttft } : msg
                    )
                  );
                }

                buffer += data.content;
                tokenCount += 1;
                if (!frame) frame = requestAnimationFrame(flush);
                setStreamState({ status: "streaming", statusMessage: "Génération en cours..." });
              } else if (data.type === "error") {
                setStreamState({ status: "error", statusMessage: data.message });
              } else if (data.type === "done") {
                flush();
                const totalLatency = Math.round(performance.now() - startTime);
                setMessages((prev) =>
                  prev.map((msg) =>
                    msg.id === assistantMsgId
                      ? { ...msg, latency_ms: data.total_latency_ms || totalLatency }
                      : msg
                  )
                );
                setStreamState({ status: "done", statusMessage: "Génération terminée." });
              }
            } catch (err) {
              console.error("Erreur de parsing JSON SSE:", err);
            }
          },

          onerror: (err) => {
            console.error("Erreur réseau SSE:", err);
            setStreamState({
              status: "error",
              statusMessage: "Perte de connexion avec le serveur RAG.",
            });
            throw err; // Stop retry on fatal error
          },
        });
      } catch (err) {
        setStreamState({ status: "error", statusMessage: err instanceof Error ? err.message : "Erreur inconnue." });
      } finally {
        if (frame) cancelAnimationFrame(frame);
        flush();
        abortControllerRef.current = null;
      }
    },
    [apiEndpoint]
  );

  return {
    messages,
    streamState,
    selectedCitation,
    setSelectedCitation,
    sendMessage,
    stopGeneration,
  };
}

