import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { microphoneErrorMessage, responseError } from "./audioErrors.js";
import {
  MAX_RECORDING_DURATION_MS,
  MIN_RECORDING_DURATION_MS,
  createAudioUploadForm,
  getRecordingSupport,
  prepareRecordingForUpload,
  selectRecordingMimeType,
} from "./audioPipeline.js";
import { PRODUCTION_API_URL, resolveApiBase } from "./apiConfig.js";
import "./styles.css";

// Production builds use VITE_API_URL when set, then the documented Render URL.
// Only local development may fall back to the local backend.
const API_URL = import.meta.env.PROD
  ? String(import.meta.env.VITE_API_URL || "").trim().replace(/\/+$/, "") || PRODUCTION_API_URL
  : resolveApiBase(import.meta.env.VITE_API_URL, { production: false });
const JSON_TIMEOUT_MS = 60_000;
const DASHBOARD_TIMEOUT_MS = 15_000;
const VOICE_TIMEOUT_MS = 95_000;

type Language = "en" | "hi";
type TabKey = "simulator" | "schedule" | "waiting" | "history" | "escalations";
type VoiceStage =
  | "ready"
  | "requesting"
  | "recording"
  | "uploading"
  | "transcribing"
  | "processing"
  | "completed"
  | "error";

type Visit = {
  id: number;
  reference: string;
  customer_name: string;
  phone: string;
  language: Language;
  technician_name: string | null;
  slot_date: string;
  slot_code: string | null;
  status: string;
  appliance_type: string | null;
  problem: string | null;
  address: string | null;
  landmark: string | null;
  is_urgent: boolean;
  requires_human: boolean;
  decision_reason: string;
  opt_out: boolean;
  call_attempts: number;
};

type TechnicianGroup = {
  technician_id: number;
  name: string;
  skills: string[];
  phone?: string;
  active: boolean;
  assigned_count: number;
  max_visits_per_day: number;
  slots: { slot_code: string; status: string }[];
  visits: Visit[];
};

type GeminiLastRequest = {
  state: "no_calls_yet" | "ok" | "failed";
  last_success_at: string | null;
  last_success_kind: string | null;
  last_failure_at: string | null;
  last_failure_kind: string | null;
  last_failure_category: string | null;
};

type Services = {
  postgresql_configured?: boolean;
  sql_fallback_active?: boolean;
  mongodb_configured?: boolean;
  mongodb_reachable?: boolean;
  gemini_configured?: boolean;
  gemini_model?: string;
  gemini_audio_model?: string;
  gemini_last_request?: GeminiLastRequest;
  langsmith_tracing?: boolean;
  rag_semantic?: boolean;
};

type Dashboard = {
  date: string;
  metrics: Record<string, number>;
  schedule: { date: string; slots: string[]; technicians: TechnicianGroup[] };
  visits: Visit[];
  waiting_list: Record<string, unknown>[];
  escalations: Visit[];
  call_history: Record<string, unknown>[];
  services: Services;
};

type Health = {
  database?: {
    postgresql_configured?: boolean;
    sql_fallback_active?: boolean;
    tables_ready?: boolean;
  };
  mongodb?: { configured?: boolean; reachable?: boolean };
  gemini?: {
    configured?: boolean;
    model?: string;
    audio_model?: string;
    last_request?: GeminiLastRequest;
  };
  langsmith?: { tracing?: boolean; project?: string };
  rag?: { semantic?: boolean; mode?: string };
};

type Session = {
  session_id: string;
  call_id: string;
  visit_id: number;
  visit_reference: string;
  customer_name: string;
  language: Language;
  greeting: string;
  visit_status: string;
  llm_mode: string;
  mongo_configured: boolean;
};

type TurnResponse = {
  outcome: string;
  agent: string;
  message: string;
  extracted: Record<string, unknown> | null;
  validation_status: string | null;
  missing_fields: string[];
  is_urgent: boolean;
  requires_human: boolean;
  escalation_reason: string;
  rag_supported: boolean | null;
  rag_sources: string[];
  decision: Record<string, unknown> | null;
  decision_reason: string;
  final_status: string;
  mongo_persisted: boolean;
  error: string | null;
  transcript: { role: string; content: string }[];
  visit: Visit | null;
  transcribed_text?: string;
};

type RecognizedVoice = {
  text: string;
  language: Language;
  mimeType: string;
  converted: boolean;
};

const VOICE_STEPS: { key: Exclude<VoiceStage, "requesting" | "error">; label: string }[] = [
  { key: "ready", label: "Ready" },
  { key: "recording", label: "Recording" },
  { key: "uploading", label: "Uploading" },
  { key: "transcribing", label: "Transcribing" },
  { key: "processing", label: "Processing" },
  { key: "completed", label: "Completed" },
];

const VOICE_STAGE_LABEL: Record<VoiceStage, string> = {
  ready: "Ready",
  requesting: "Requesting microphone permission",
  recording: "Recording",
  uploading: "Uploading recording",
  transcribing: "Transcribing speech",
  processing: "Processing with the agent",
  completed: "Completed",
  error: "Error",
};

function formatStatus(status: string): string {
  return String(status || "")
    .replaceAll("_", " ")
    .replace(/\b\w/g, (char) => char.toUpperCase());
}

function badgeClass(status: string): string {
  const key = String(status || "").toLowerCase().replaceAll("_", "-");
  const known = new Set([
    "cancelled",
    "opted-out",
    "human-review",
    "no-answer",
    "invalid-response",
    "confirmed",
    "rescheduled",
    "scheduled",
    "pending",
  ]);
  return known.has(key) ? key : "scheduled";
}

function formatTime(iso?: string | null): string {
  if (!iso) return "";
  const parsed = new Date(iso);
  return Number.isNaN(parsed.getTime()) ? iso : parsed.toLocaleString();
}

function formatDuration(ms: number): string {
  const seconds = Math.max(0, Math.round(ms / 1000));
  return `${String(Math.floor(seconds / 60)).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")}`;
}

function languageLabel(language: string): string {
  return language === "hi" ? "Hindi (हिन्दी)" : "English";
}

function errorMessage(err: unknown, fallback: string): string {
  return err instanceof Error && err.message ? err.message : fallback;
}

async function apiFetch<T>(
  path: string,
  options?: RequestInit,
  timeoutMs = JSON_TIMEOUT_MS,
): Promise<T> {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch(`${API_URL}${path}`, {
      ...options,
      signal: controller.signal,
    });
    if (!response.ok) {
      const message = await responseError(response, `Request failed (${response.status}).`);
      throw new Error(message);
    }
    return (await response.json()) as T;
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw new Error(
        path.includes("/simulation/")
          ? "The request timed out while waiting for the SevaSetu service. Please try a shorter recording or continue by text."
          : "The request timed out. Please check the API service and retry.",
      );
    }
    if (err instanceof TypeError) {
      throw new Error(
        "Could not reach the SevaSetu API. Check your network connection and try again.",
      );
    }
    throw err;
  } finally {
    window.clearTimeout(timer);
  }
}

function App() {
  const [dashboard, setDashboard] = useState<Dashboard | null>(null);
  const [health, setHealth] = useState<Health | null>(null);
  const [dashboardError, setDashboardError] = useState("");
  const [tab, setTab] = useState<TabKey>("simulator");
  const [language, setLanguage] = useState<Language>("en");
  const [selectedVisitId, setSelectedVisitId] = useState<number | "">("");
  const [session, setSession] = useState<Session | null>(null);
  const [turns, setTurns] = useState<TurnResponse[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [voiceStage, setVoiceStage] = useState<VoiceStage>("ready");
  const [elapsedMs, setElapsedMs] = useState(0);
  const [recognized, setRecognized] = useState<RecognizedVoice | null>(null);
  const [question, setQuestion] = useState("How much will the repair cost?");
  const [ragBusy, setRagBusy] = useState(false);
  const [ragResult, setRagResult] = useState<{
    supported: boolean;
    answer: string;
    sources: string[];
  } | null>(null);
  const [resetting, setResetting] = useState(false);
  const [resolvingId, setResolvingId] = useState<number | null>(null);

  const busyRef = useRef(false);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const timerRef = useRef<number | null>(null);
  const startedAtRef = useRef(0);
  const recordingFinishedRef = useRef(false);
  const transcriptEndRef = useRef<HTMLDivElement | null>(null);
  const recordingSupport = useMemo(() => getRecordingSupport(), []);

  const setStage = useCallback((stage: VoiceStage) => {
    setVoiceStage(stage);
  }, []);

  const refreshDashboard = useCallback(async () => {
    const [dashboardResult, healthResult] = await Promise.allSettled([
      apiFetch<Dashboard>("/api/dashboard", undefined, DASHBOARD_TIMEOUT_MS),
      apiFetch<Health>("/api/health", undefined, DASHBOARD_TIMEOUT_MS),
    ]);
    if (dashboardResult.status === "fulfilled") {
      setDashboard(dashboardResult.value);
      setDashboardError("");
    } else {
      setDashboardError(
        errorMessage(dashboardResult.reason, "Could not load the dashboard."),
      );
    }
    if (healthResult.status === "fulfilled") setHealth(healthResult.value);
  }, []);

  useEffect(() => {
    void refreshDashboard();
    const timer = window.setInterval(() => void refreshDashboard(), 20_000);
    return () => window.clearInterval(timer);
  }, [refreshDashboard]);

  useEffect(() => {
    transcriptEndRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [turns, recognized]);

  useEffect(
    () => () => {
      recordingFinishedRef.current = true;
      if (timerRef.current !== null) window.clearInterval(timerRef.current);
      if (recorderRef.current && recorderRef.current.state !== "inactive") {
        try {
          recorderRef.current.stop();
        } catch {
          /* ignore teardown errors */
        }
      }
      streamRef.current?.getTracks().forEach((track) => track.stop());
    },
    [],
  );

  function clearRecordingTimer() {
    if (timerRef.current !== null) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
  }

  function releaseStream() {
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
  }

  function releaseRecorder() {
    releaseStream();
    clearRecordingTimer();
    recorderRef.current = null;
  }

  function releaseBusy() {
    busyRef.current = false;
    setBusy(false);
  }

  async function startCall() {
    if (busyRef.current) return;
    busyRef.current = true;
    setBusy(true);
    setError("");
    try {
      const started = await apiFetch<Session>("/api/simulation/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          visit_id: selectedVisitId === "" ? null : Number(selectedVisitId),
          language,
        }),
      });
      setSession(started);
      setTurns([]);
      setRecognized(null);
      setText("");
      setElapsedMs(0);
      setStage("ready");
      await refreshDashboard();
    } catch (err) {
      setError(errorMessage(err, "Could not start the simulated call."));
    } finally {
      releaseBusy();
    }
  }

  async function sendTurn(inputType: "key" | "text" | "no_answer", value: string) {
    if (!session || busyRef.current) return;
    const trimmed = value.trim();
    if (inputType === "text" && !trimmed) return;
    busyRef.current = true;
    setBusy(true);
    setError("");
    if (inputType === "text") setText("");
    try {
      const result = await apiFetch<TurnResponse>("/api/simulation/turn", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          session_id: session.session_id,
          input_type: inputType,
          value: inputType === "text" ? trimmed : value,
          language: session.language,
        }),
      });
      setTurns((prev) => [...prev, result]);
      await refreshDashboard();
    } catch (err) {
      if (inputType === "text") setText(value);
      setError(errorMessage(err, "Could not send the response to the agent."));
    } finally {
      releaseBusy();
    }
  }

  async function handleRecordingReady(blob: Blob, rawType: string, durationMs: number) {
    const activeSession = session;
    if (!activeSession) {
      setStage("error");
      setError("The simulated call ended before the recording finished. Start a call and try again.");
      releaseBusy();
      return;
    }
    if (durationMs < MIN_RECORDING_DURATION_MS) {
      setStage("error");
      setError("The recording was too short. Please speak for at least a second and try again.");
      releaseBusy();
      return;
    }
    try {
      if (!blob.size) throw new Error("No audio was captured. Please try recording again.");
      setStage("uploading");
      const prepared = await prepareRecordingForUpload(
        blob.type ? blob : new Blob([blob], { type: rawType }),
      );
      setStage("transcribing");
      const form = createAudioUploadForm(
        activeSession.session_id,
        activeSession.language,
        prepared.blob,
        prepared.mimeType,
      );
      const transcription = await apiFetch<{ transcribed_text: string; language: string }>(
        "/api/simulation/transcribe",
        { method: "POST", body: form },
        VOICE_TIMEOUT_MS,
      );
      const transcript = String(transcription.transcribed_text || "").trim();
      if (!transcript) {
        throw new Error(
          "No speech was recognized in the recording. Please retry closer to the microphone or continue by text.",
        );
      }
      setRecognized({
        text: transcript,
        language: activeSession.language,
        mimeType: prepared.mimeType,
        converted: prepared.converted,
      });
      setStage("processing");
      try {
        const result = await apiFetch<TurnResponse>(
          "/api/simulation/turn",
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              session_id: activeSession.session_id,
              input_type: "text",
              value: transcript,
              language: activeSession.language,
            }),
          },
          JSON_TIMEOUT_MS,
        );
        setTurns((prev) => [...prev, result]);
        setStage("completed");
        await refreshDashboard();
      } catch (turnErr) {
        setText(transcript);
        setStage("error");
        setError(
          `${errorMessage(turnErr, "The agent could not process the recognized speech.")} ` +
            "The recognized text was kept in the message box so you can retry or edit it.",
        );
      }
    } catch (err) {
      setStage("error");
      setError(errorMessage(err, "Voice input failed. Please retry or continue by text."));
    } finally {
      releaseBusy();
    }
  }

  async function toggleRecording() {
    if (!session) return;
    const current = recorderRef.current;
    if (voiceStage === "recording") {
      if (current && current.state === "recording") current.stop();
      return;
    }
    if (busyRef.current) return;
    const support = getRecordingSupport();
    if (!support.supported) {
      setStage("error");
      setError(support.message);
      return;
    }
    busyRef.current = true;
    setBusy(true);
    setError("");
    setElapsedMs(0);
    setStage("requesting");
    try {
      const media = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = media;
      const mimeType = selectRecordingMimeType(
        typeof MediaRecorder.isTypeSupported === "function"
          ? MediaRecorder.isTypeSupported.bind(MediaRecorder)
          : undefined,
      );
      const recorder = mimeType
        ? new MediaRecorder(media, { mimeType })
        : new MediaRecorder(media);
      recorderRef.current = recorder;
      chunksRef.current = [];
      recordingFinishedRef.current = false;
      recorder.ondataavailable = (event) => {
        if (event.data?.size) chunksRef.current.push(event.data);
      };
      recorder.onerror = () => {
        if (recordingFinishedRef.current) return;
        recordingFinishedRef.current = true;
        releaseRecorder();
        setStage("error");
        setError("Microphone recording failed. Please retry or continue with text input.");
        releaseBusy();
      };
      recorder.onstop = () => {
        if (recordingFinishedRef.current) return;
        recordingFinishedRef.current = true;
        const durationMs = Date.now() - startedAtRef.current;
        const rawType = recorder.mimeType || mimeType || "audio/webm";
        const chunks = chunksRef.current;
        chunksRef.current = [];
        releaseRecorder();
        const blob = new Blob(chunks, { type: rawType });
        void handleRecordingReady(blob, rawType, durationMs);
      };
      recorder.start();
      startedAtRef.current = Date.now();
      timerRef.current = window.setInterval(() => {
        const elapsed = Date.now() - startedAtRef.current;
        setElapsedMs(elapsed);
        const active = recorderRef.current;
        if (elapsed >= MAX_RECORDING_DURATION_MS && active && active.state === "recording") {
          active.stop();
        }
      }, 200);
      setStage("recording");
    } catch (err) {
      releaseRecorder();
      setStage("error");
      setError(`${microphoneErrorMessage(err)} You can continue with text input.`);
      releaseBusy();
    }
  }

  async function askRag(event: React.FormEvent) {
    event.preventDefault();
    if (!question.trim() || ragBusy) return;
    setRagBusy(true);
    setError("");
    try {
      const result = await apiFetch<{ supported: boolean; answer: string; sources: string[] }>(
        "/api/rag/ask",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ question, language }),
        },
      );
      setRagResult(result);
    } catch (err) {
      setError(errorMessage(err, "Could not query the knowledge base."));
    } finally {
      setRagBusy(false);
    }
  }

  async function resetDemo() {
    if (resetting || busyRef.current) return;
    if (
      !window.confirm(
        "Reset the demo data to the initial scenario (10 visits, 3 technicians, 4 waiting-list customers)? This only affects demo data.",
      )
    ) {
      return;
    }
    setResetting(true);
    setError("");
    try {
      await apiFetch("/api/admin/reset", { method: "POST" });
      setSession(null);
      setTurns([]);
      setRecognized(null);
      setRagResult(null);
      setText("");
      setSelectedVisitId("");
      setElapsedMs(0);
      setStage("ready");
      await refreshDashboard();
    } catch (err) {
      setError(errorMessage(err, "Demo reset failed."));
    } finally {
      setResetting(false);
    }
  }

  async function resolveEscalation(visitId: number) {
    if (resolvingId !== null) return;
    setResolvingId(visitId);
    setError("");
    try {
      await apiFetch(`/api/escalations/${visitId}/resolve`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ resolution_note: "Reviewed by human coordinator (demo)." }),
      });
      await refreshDashboard();
    } catch (err) {
      setError(errorMessage(err, "Could not resolve the escalation."));
    } finally {
      setResolvingId(null);
    }
  }

  const metrics = dashboard?.metrics ?? {};
  const services = dashboard?.services ?? {};
  const lastTurn = turns.length ? turns[turns.length - 1] : null;
  const activeVisit = session
    ? (dashboard?.visits ?? []).find((visit) => visit.id === session.visit_id) ?? lastTurn?.visit ?? null
    : (dashboard?.visits ?? []).find((visit) => visit.id === selectedVisitId) ?? null;
  const transcript = session
    ? turns.length
      ? lastTurn?.transcript ?? []
      : [{ role: "agent", content: session.greeting }]
    : [];

  const dbConfigured = health?.database?.postgresql_configured ?? services.postgresql_configured;
  const sqlFallback = health?.database?.sql_fallback_active ?? services.sql_fallback_active;
  const mongoConfigured = health?.mongodb?.configured ?? services.mongodb_configured;
  const mongoReachable = health?.mongodb?.reachable ?? services.mongodb_reachable;
  const geminiConfigured = health?.gemini?.configured ?? services.gemini_configured;
  const geminiLast = health?.gemini?.last_request ?? services.gemini_last_request;
  const langsmithOn = health?.langsmith?.tracing ?? services.langsmith_tracing;
  const ragSemantic = health?.rag?.semantic ?? services.rag_semantic;

  const serviceStatuses: { label: string; tone: "ok" | "warn" | "neutral"; title: string }[] = [
    dbConfigured === undefined && sqlFallback === undefined
      ? {
          label: "SQL status unknown",
          tone: "neutral",
          title: "Operational database status has not been reported by the API yet.",
        }
      : dbConfigured && !sqlFallback
        ? { label: "PostgreSQL", tone: "ok", title: "Operational data is stored in PostgreSQL." }
        : {
            label: sqlFallback || !dbConfigured ? "SQLite fallback active" : "PostgreSQL configured",
            tone: "warn",
            title: dbConfigured
              ? "PostgreSQL is configured but the SQLite local fallback is currently active."
              : "PostgreSQL is not configured; using the local SQLite fallback database.",
          },
    mongoReachable
      ? {
          label: "MongoDB connected",
          tone: "ok",
          title: "Documentary call records and escalation documents can be read and written.",
        }
      : mongoConfigured
        ? {
            label: "MongoDB unreachable",
            tone: "warn",
            title: "MongoDB is configured but the current connection check failed. SQL operational data is still saved.",
          }
        : {
            label: mongoConfigured === false ? "MongoDB not configured" : "MongoDB status unknown",
            tone: "neutral",
            title: "MongoDB documentary storage is not configured; SQL operational data is still used.",
          },
    !geminiConfigured
      ? {
          label: geminiConfigured === false ? "Gemini not configured" : "Gemini status unknown",
          tone: "neutral",
          title: "No Gemini API key is configured; extraction uses the offline rule-based fallback.",
        }
      : geminiLast?.state === "failed"
        ? {
            label: "Gemini request failed",
            tone: "warn",
            title: `${formatStatus(geminiLast.last_failure_kind || "gemini")} failed (${geminiLast.last_failure_category || "unknown"}) at ${formatTime(geminiLast.last_failure_at)}.`,
          }
        : geminiLast?.state === "ok"
          ? {
              label: "Gemini request OK",
              tone: "ok",
              title: `${formatStatus(geminiLast.last_success_kind || "gemini")} succeeded at ${formatTime(geminiLast.last_success_at)}.`,
            }
          : {
              label: "Gemini configured",
              tone: "neutral",
              title:
                "GEMINI_API_KEY is configured, but no live Gemini request has been made in this server process yet.",
            },
    langsmithOn
      ? {
          label: "LangSmith tracing on",
          tone: "ok",
          title: "LangSmith tracing environment variables are enabled for this API process.",
        }
      : {
          label: "LangSmith tracing off",
          tone: "neutral",
          title: "LangSmith tracing is not enabled for this API process; no trace is being recorded.",
        },
    ragSemantic
      ? {
          label: "RAG semantic search",
          tone: "ok",
          title: "Knowledge-base retrieval is using semantic embeddings.",
        }
      : {
          label: "RAG keyword fallback",
          tone: "neutral",
          title: "Semantic retrieval is off; knowledge-base retrieval is using the keyword fallback.",
        },
  ];

  const voiceIndex =
    voiceStage === "requesting" ? 0 : VOICE_STEPS.findIndex((step) => step.key === voiceStage);

  const voiceStatusText = (() => {
    if (!session && voiceStage === "ready") {
      return "Start a simulated call to enable microphone input.";
    }
    switch (voiceStage) {
      case "ready":
        return "Ready. Select Record voice message and speak in English or Hindi.";
      case "requesting":
        return "Waiting for browser microphone permission. Allow access in the browser prompt.";
      case "recording":
        return `Recording ${formatDuration(elapsedMs)} / ${formatDuration(MAX_RECORDING_DURATION_MS)}. Speak clearly, then stop to transcribe.`;
      case "uploading":
        return "Uploading the recording to the transcription endpoint (raw audio is not stored).";
      case "transcribing":
        return "Gemini is transcribing your speech. Slow requests retry automatically; please wait.";
      case "processing":
        return "Recognized text is being processed by the existing LangGraph scheduling workflow.";
      case "completed":
        return "Completed. The recognized text was sent to the agent; the outcome is shown in the conversation.";
      case "error":
        return "Voice input failed. Review the message, then retry or continue by typing.";
    }
  })();

  const selectedVisit = activeVisit;
  const pendingVisits = [...(dashboard?.visits ?? [])].sort((a, b) => {
    const aPending = a.status === "scheduled" ? 0 : 1;
    const bPending = b.status === "scheduled" ? 0 : 1;
    return aPending - bPending || a.id - b.id;
  });
  const escalations = dashboard?.escalations ?? [];
  const waitingList = dashboard?.waiting_list ?? [];
  const callHistory = dashboard?.call_history ?? [];
  const technicians = dashboard?.schedule.technicians ?? [];

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <div className="brand-mark" aria-hidden="true">S</div>
          <div>
            <div className="brand-line">
              <h1>SevaSetu</h1>
              <span className="demo-badge">Demo Mode</span>
            </div>
            <p className="brand-tagline">Home Appliance Service Coordination</p>
            <p className="brand-subtitle">
              AI-assisted customer calling and technician scheduling · simulated calls with mock
              customer and technician data, no real calls are placed.
            </p>
          </div>
        </div>
        <div className="topbar-actions">
          <button
            type="button"
            className="btn ghost-light"
            onClick={() => void resetDemo()}
            disabled={resetting || busy}
          >
            {resetting ? "Resetting..." : "Reset demo data"}
          </button>
        </div>
      </header>

      <section className="service-strip" aria-label="Live service status">
        <span className="service-strip-title">Service status</span>
        <div className="service-pills">
          {serviceStatuses.map((status) => (
            <span
              key={status.label}
              className={`service-pill ${status.tone}`}
              title={status.title}
            >
              <span className="status-dot" aria-hidden="true" />
              {status.label}
            </span>
          ))}
        </div>
      </section>

      {dashboardError && (
        <div className="banner error" role="alert">
          <span>{dashboardError}</span>
          <button type="button" className="banner-action" onClick={() => void refreshDashboard()}>
            Retry
          </button>
        </div>
      )}
      {error && (
        <div className="banner error" role="alert">
          <span>{error}</span>
          <button
            type="button"
            className="banner-close"
            aria-label="Dismiss error"
            onClick={() => {
              setError("");
              if (voiceStage === "error") setStage("ready");
            }}
          >
            ×
          </button>
        </div>
      )}

      <section className="metrics" aria-label="Demo call dashboard metrics">
        {[
          ["Confirmed visits", metrics.confirmed ?? 0],
          ["Awaiting confirmation", metrics.scheduled ?? 0],
          ["Cancelled", metrics.cancelled ?? 0],
          ["No answer", metrics.no_answer ?? 0],
          ["Needs human review", metrics.human_escalations ?? 0],
          ["Waiting list", metrics.waiting_list ?? 0],
        ].map(([label, value]) => (
          <div className="metric-card" key={String(label)}>
            <strong>{value}</strong>
            <span>{label}</span>
          </div>
        ))}
      </section>

      <nav className="tabs" aria-label="Dashboard sections">
        {(
          [
            ["simulator", "Call workspace"],
            ["schedule", "Tomorrow's schedule"],
            ["waiting", "Waiting list"],
            ["history", "Call history"],
            ["escalations", "Human escalations"],
          ] as const
        ).map(([key, label]) => (
          <button
            key={key}
            type="button"
            className={`tab ${tab === key ? "active" : ""}`}
            aria-current={tab === key ? "page" : undefined}
            onClick={() => setTab(key)}
          >
            {label}
            {key === "escalations" && (metrics.human_escalations ?? 0) > 0 && (
              <span className="count">{metrics.human_escalations}</span>
            )}
          </button>
        ))}
      </nav>

      {tab === "simulator" && (
        <section className="grid two-col">
          <div className="panel">
            <div className="panel-heading">
              <div>
                <h2>Simulated customer call</h2>
                <p className="hint">
                  Choose a pending customer, start a simulated call, then confirm, cancel or
                  reschedule by keypad, text, or microphone. No real phone call is placed.
                </p>
              </div>
            </div>

            <div className="controls">
              <label className="field grow">
                <span>Customer</span>
                <select
                  aria-label="Select customer visit"
                  value={selectedVisitId}
                  onChange={(event) =>
                    setSelectedVisitId(
                      event.target.value === "" ? "" : Number(event.target.value),
                    )
                  }
                  disabled={busy}
                >
                  <option value="">Auto-select next pending customer</option>
                  {pendingVisits.map((visit) => (
                    <option key={visit.id} value={visit.id}>
                      {visit.reference} · {visit.customer_name} ·{" "}
                      {visit.status === "scheduled" ? "Pending" : formatStatus(visit.status)} ·{" "}
                      {visit.slot_code ?? "no slot"}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                <span>Call language</span>
                <select
                  aria-label="Call language"
                  value={language}
                  onChange={(event) => setLanguage(event.target.value as Language)}
                  disabled={busy}
                >
                  <option value="en">English</option>
                  <option value="hi">हिन्दी (Hindi)</option>
                </select>
              </label>
              <button
                type="button"
                className="btn primary"
                onClick={() => void startCall()}
                disabled={busy}
              >
                {session ? "Start a new call" : "Start simulated call"}
              </button>
            </div>

            <div className="customer-card">
              {selectedVisit ? (
                <>
                  <div className="customer-card-head">
                    <div>
                      <span className="eyebrow-small">Customer visit</span>
                      <strong>
                        {selectedVisit.customer_name}{" "}
                        <span className="muted">· {selectedVisit.reference}</span>
                      </strong>
                    </div>
                    <span className={`badge ${badgeClass(selectedVisit.status)}`}>
                      {formatStatus(selectedVisit.status)}
                    </span>
                  </div>
                  <dl className="detail-grid">
                    <div>
                      <dt>Appliance / problem</dt>
                      <dd>
                        {formatStatus(selectedVisit.appliance_type || "unknown")} ·{" "}
                        {selectedVisit.problem || "not collected yet"}
                      </dd>
                    </div>
                    <div>
                      <dt>Appointment</dt>
                      <dd>
                        {selectedVisit.slot_date} · {selectedVisit.slot_code ?? "no slot"}
                      </dd>
                    </div>
                    <div>
                      <dt>Technician</dt>
                      <dd>{selectedVisit.technician_name || "Not assigned yet"}</dd>
                    </div>
                    <div>
                      <dt>Phone / language</dt>
                      <dd>
                        {selectedVisit.phone} · {languageLabel(selectedVisit.language)}
                      </dd>
                    </div>
                    <div className="span-two">
                      <dt>Address / landmark</dt>
                      <dd>
                        {[selectedVisit.address, selectedVisit.landmark]
                          .filter(Boolean)
                          .join(" · ") || "Not collected yet"}
                      </dd>
                    </div>
                    {selectedVisit.decision_reason && (
                      <div className="span-two">
                        <dt>Last recorded reason</dt>
                        <dd>{selectedVisit.decision_reason}</dd>
                      </div>
                    )}
                  </dl>
                </>
              ) : (
                <p className="empty compact">
                  {dashboard
                    ? "No specific visit selected. Start a simulated call to auto-select the next pending customer."
                    : "Loading customer visits..."}
                </p>
              )}
            </div>

            {session ? (
              <>
                <div className="session-bar">
                  <div className="session-meta">
                    <strong>{session.visit_reference}</strong> · {session.customer_name}
                    <span className="muted">
                      {" "}
                      · Call {session.call_id} · {languageLabel(session.language)} · LLM:{" "}
                      {session.llm_mode === "gemini" ? "Gemini" : "Offline rule-based"}
                    </span>
                  </div>
                  <span className={`badge ${badgeClass(lastTurn?.final_status || session.visit_status)}`}>
                    {formatStatus(lastTurn?.final_status || session.visit_status)}
                  </span>
                </div>

                {recognized && (
                  <div className="recognized-card" aria-live="polite">
                    <div className="recognized-head">
                      <span className="eyebrow-small">Recognized voice input</span>
                      <span className="lang-chip">{languageLabel(recognized.language)}</span>
                    </div>
                    <p lang={recognized.language === "hi" ? "hi" : "en"}>{recognized.text}</p>
                    <small>
                      Sent to the SevaSetu agent as text through the same LangGraph workflow.{" "}
                      {recognized.converted
                        ? "Browser recording converted to WAV before transcription."
                        : `Uploaded as ${recognized.mimeType}.`}
                    </small>
                  </div>
                )}

                <div className="transcript" aria-live="polite" aria-label="Call transcript">
                  {transcript.length === 0 ? (
                    <p className="empty compact">No transcript entries yet.</p>
                  ) : (
                    transcript.map((entry, index) => (
                      <div className={`bubble ${entry.role}`} key={`${index}-${entry.role}`}>
                        <span className="who">
                          {entry.role === "agent"
                            ? "SevaSetu agent"
                            : entry.role === "customer"
                              ? "Customer"
                              : formatStatus(entry.role)}
                        </span>
                        <p lang={session.language === "hi" ? "hi" : "en"}>{entry.content}</p>
                      </div>
                    ))
                  )}
                  <div ref={transcriptEndRef} />
                </div>

                <div className="voice-panel">
                  <div className="voice-head">
                    <h3>Voice input</h3>
                    <span
                      className={`voice-state ${voiceStage === "error" ? "error" : voiceStage === "completed" ? "done" : voiceStage === "ready" ? "idle" : "active"}`}
                      aria-live="polite"
                    >
                      {VOICE_STAGE_LABEL[voiceStage]}
                    </span>
                  </div>
                  <ol className="stage-track" aria-label="Voice processing stages">
                    {VOICE_STEPS.map((step, index) => {
                      const failed = voiceStage === "error";
                      const active =
                        !failed &&
                        (voiceStage === "requesting"
                          ? step.key === "ready"
                          : step.key === voiceStage);
                      const done =
                        !failed && voiceStage !== "requesting" && index < voiceIndex;
                      return (
                        <li
                          key={step.key}
                          className={`stage-step ${active ? "active" : ""} ${done ? "done" : ""} ${failed ? "failed" : ""}`}
                        >
                          <span className="stage-dot" aria-hidden="true" />
                          {step.label}
                        </li>
                      );
                    })}
                  </ol>
                  <div className="voice-actions">
                    <button
                      type="button"
                      className={`btn mic-btn ${voiceStage === "recording" ? "recording" : ""}`}
                      disabled={!session || (busy && voiceStage !== "recording")}
                      onClick={() => void toggleRecording()}
                    >
                      <span className="mic-dot" aria-hidden="true" />
                      {voiceStage === "recording"
                        ? `Stop & transcribe (${formatDuration(elapsedMs)})`
                        : voiceStage === "requesting"
                          ? "Waiting for permission..."
                          : "Record voice message"}
                    </button>
                    <span className="voice-support">
                      {recordingSupport.supported
                        ? `Up to ${Math.round(MAX_RECORDING_DURATION_MS / 1000)}s · audio is used only for transcription`
                        : recordingSupport.message}
                    </span>
                  </div>
                  <p className="voice-status" aria-live="polite">{voiceStatusText}</p>
                </div>

                <div className="keypad" role="group" aria-label="IVR keypad">
                  <button
                    type="button"
                    className="btn key"
                    disabled={busy}
                    onClick={() => void sendTurn("key", "1")}
                  >
                    1 · Confirm
                  </button>
                  <button
                    type="button"
                    className="btn key"
                    disabled={busy}
                    onClick={() => void sendTurn("key", "2")}
                  >
                    2 · Cancel
                  </button>
                  <button
                    type="button"
                    className="btn key"
                    disabled={busy}
                    onClick={() => void sendTurn("key", "3")}
                  >
                    3 · Reschedule
                  </button>
                  <button
                    type="button"
                    className="btn subtle"
                    disabled={busy}
                    onClick={() => void sendTurn("key", "7")}
                  >
                    7 · Wrong key
                  </button>
                  <button
                    type="button"
                    className="btn subtle"
                    disabled={busy}
                    onClick={() => void sendTurn("no_answer", "no answer")}
                  >
                    No answer
                  </button>
                </div>

                <form
                  className="composer"
                  onSubmit={(event) => {
                    event.preventDefault();
                    if (text.trim()) void sendTurn("text", text);
                  }}
                >
                  <input
                    value={text}
                    onChange={(event) => setText(event.target.value)}
                    disabled={busy}
                    aria-label="Message to the simulated customer line"
                    placeholder="Type in Hindi or English: details, corrections, or questions..."
                  />
                  <button type="submit" className="btn primary" disabled={busy || !text.trim()}>
                    {busy ? "Working..." : "Send"}
                  </button>
                </form>

                {lastTurn && (
                  <div className="turn-inspector">
                    <h3>Last turn: agent and decision trace</h3>
                    <dl>
                      <dt>Agent / outcome</dt>
                      <dd>
                        {lastTurn.agent} · {lastTurn.outcome}
                      </dd>
                      <dt>Decision reason</dt>
                      <dd>{lastTurn.decision_reason || "No schedule change recorded."}</dd>
                      <dt>Validation</dt>
                      <dd>
                        {lastTurn.validation_status || "not applicable"}
                        {lastTurn.missing_fields.length
                          ? ` (missing: ${lastTurn.missing_fields.join(", ")})`
                          : ""}
                      </dd>
                      <dt>Urgency / human handoff</dt>
                      <dd>
                        {lastTurn.requires_human
                          ? `Escalated to human review: ${lastTurn.escalation_reason || "review required"}`
                          : lastTurn.is_urgent
                            ? "Urgent flag recorded; no human handoff required for this turn."
                            : "No escalation required."}
                      </dd>
                      <dt>Persistence</dt>
                      <dd>
                        SQL call record saved. MongoDB documentary record:{" "}
                        {lastTurn.mongo_persisted
                          ? "saved."
                          : "not saved (MongoDB unavailable or not configured)."}
                      </dd>
                      {lastTurn.rag_supported !== null && (
                        <>
                          <dt>Knowledge-base answer</dt>
                          <dd>
                            {lastTurn.rag_supported ? "Supported by knowledge base" : "Unsupported — handed off to human"}
                            {lastTurn.rag_sources.length
                              ? ` (sources: ${lastTurn.rag_sources.join(", ")})`
                              : ""}
                          </dd>
                        </>
                      )}
                    </dl>
                    {lastTurn.extracted && (
                      <details className="json-details">
                        <summary>Extracted details</summary>
                        <pre>{JSON.stringify(lastTurn.extracted, null, 2)}</pre>
                      </details>
                    )}
                  </div>
                )}
              </>
            ) : (
              <div className="empty-state">
                <strong>No active simulated call</strong>
                <p>
                  Select a pending customer or let SevaSetu auto-select one, choose English or
                  Hindi, then start the simulated call. The agent will collect details and show
                  the scheduling decision here.
                </p>
              </div>
            )}
          </div>

          <div className="stack">
            <div className="panel">
              <h2>Call flow</h2>
              <p className="hint">
                Every step below reflects the current simulator session. Decisions are made by the
                backend scheduling rules, not by this interface.
              </p>
              <ol className="journey-list">
                <li className={session ? "done" : "active"}>
                  <span className="journey-dot" aria-hidden="true" />
                  <div>
                    <strong>Choose a pending customer</strong>
                    <small>
                      {session
                        ? `${session.customer_name} (${session.visit_reference}) selected.`
                        : "Pick a customer visit or auto-select the next pending one."}
                    </small>
                  </div>
                </li>
                <li className={session ? "done" : "pending"}>
                  <span className="journey-dot" aria-hidden="true" />
                  <div>
                    <strong>Start simulated call</strong>
                    <small>
                      {session
                        ? `Call ${session.call_id} active in ${languageLabel(session.language)}.`
                        : "No real phone call is placed; this is a demo session."}
                    </small>
                  </div>
                </li>
                <li className={lastTurn ? "done" : session ? "active" : "pending"}>
                  <span className="journey-dot" aria-hidden="true" />
                  <div>
                    <strong>Confirm, cancel, or reschedule</strong>
                    <small>
                      Use the keypad, type a message, or record voice in English or Hindi.
                    </small>
                  </div>
                </li>
                <li className={lastTurn ? "done" : "pending"}>
                  <span className="journey-dot" aria-hidden="true" />
                  <div>
                    <strong>Collect details, extract, and validate</strong>
                    <small>
                      Appliance problem, landmark address, and preferred time are extracted and
                      validated before any schedule change.
                    </small>
                  </div>
                </li>
                <li className={lastTurn ? (lastTurn.requires_human ? "warn" : "done") : "pending"}>
                  <span className="journey-dot" aria-hidden="true" />
                  <div>
                    <strong>Deterministic decision or human review</strong>
                    <small>
                      {lastTurn
                        ? lastTurn.requires_human
                          ? `Human review requested: ${lastTurn.escalation_reason || "further review required"}.`
                          : `Decision: ${formatStatus(lastTurn.final_status)}.`
                        : "Urgent or unclear cases are escalated to a human coordinator."}
                    </small>
                  </div>
                </li>
                <li className={lastTurn ? "done" : "pending"}>
                  <span className="journey-dot" aria-hidden="true" />
                  <div>
                    <strong>Save transcript, outcome, and reason</strong>
                    <small>
                      {lastTurn
                        ? `Saved to SQL${lastTurn.mongo_persisted ? " and MongoDB" : ""}; the dashboard refreshes from stored data.`
                        : "The outcome and reason are persisted and the dashboard updates after each turn."}
                    </small>
                  </div>
                </li>
              </ol>
            </div>

            <div className="panel">
              <h2>Knowledge base</h2>
              <p className="hint">
                Answers come only from local service documents with source citations. Unsupported
                questions are handed off to a human; no price is invented.
                {ragSemantic === true
                  ? " Semantic retrieval is active."
                  : ragSemantic === false
                    ? " Keyword fallback retrieval is active."
                    : ""}
              </p>
              <form className="composer" onSubmit={(event) => void askRag(event)}>
                <input
                  value={question}
                  onChange={(event) => setQuestion(event.target.value)}
                  aria-label="Knowledge base question"
                  placeholder="Ask about policies, services, or mock prices..."
                />
                <button type="submit" className="btn primary" disabled={ragBusy || !question.trim()}>
                  {ragBusy ? "Asking..." : "Ask"}
                </button>
              </form>
              {ragResult && (
                <div className={`rag-result ${ragResult.supported ? "supported" : "unsupported"}`}>
                  <p>{ragResult.answer}</p>
                  <small>
                    {ragResult.supported
                      ? `Sources: ${ragResult.sources.length ? ragResult.sources.join(", ") : "none"}`
                      : "No supporting source found — handed off to a human coordinator."}
                  </small>
                </div>
              )}
            </div>

            <div className="panel">
              <h2>Quick demo scenarios</h2>
              <ul className="quick-list">
                <li><b>Wrong key:</b> start call, then press 7.</li>
                <li><b>No answer:</b> start call, then select No answer.</li>
                <li><b>Correction:</b> press 1, then type “Actually, I will not be home.”</li>
                <li><b>Ambiguous time:</b> press 3, then type “Come sometime after lunch, maybe.”</li>
                <li><b>Full slot:</b> press 3, share details, and request 14:00-16:00.</li>
                <li><b>Urgent:</b> press 1, then mention “burning smell”.</li>
                <li><b>Unsupported FAQ:</b> ask “How much will the repair cost?”</li>
                <li><b>Opt-out:</b> type “Do not call me again.”</li>
              </ul>
            </div>
          </div>
        </section>
      )}

      {tab === "schedule" && (
        <section className="panel">
          <h2>Tomorrow's schedule by technician {dashboard?.date ? `— ${dashboard.date}` : ""}</h2>
          <p className="hint">
            Slot bookings for the demo date. Confirmed visits hold unique technician, date, and slot
            combinations; waiting-list customers can be promoted when a slot frees up.
          </p>
          {technicians.length === 0 ? (
            <p className="empty">No technician schedule loaded yet.</p>
          ) : (
            <div className="schedule-grid">
              {technicians.map((tech) => (
                <div className="tech-card" key={tech.technician_id}>
                  <div className="tech-head">
                    <div>
                      <strong>{tech.name}</strong>
                      <p>
                        {tech.skills.join(" · ") || "General appliance service"}
                        {tech.active ? "" : " · inactive"}
                      </p>
                    </div>
                    <span className="capacity-pill">
                      {tech.assigned_count}/{tech.max_visits_per_day} visits
                    </span>
                  </div>
                  {(dashboard?.schedule.slots ?? []).map((slot) => {
                    const slotInfo = tech.slots.find((item) => item.slot_code === slot);
                    const slotStatus = slotInfo?.status ?? "unknown";
                    const visit = tech.visits.find((item) => item.slot_code === slot);
                    return (
                      <div className={`slot-row ${slotStatus}`} key={slot}>
                        <div>
                          <strong>{slot}</strong>{" "}
                          <small>({formatStatus(slotStatus)})</small>
                        </div>
                        {visit ? (
                          <div className="slot-visit">
                            <span>
                              {visit.reference} · {visit.customer_name}
                            </span>
                            <small>
                              {formatStatus(visit.appliance_type || "unknown")} /{" "}
                              {visit.problem || "no problem recorded"} ·{" "}
                              {formatStatus(visit.status)}
                            </small>
                          </div>
                        ) : (
                          <span className="muted">Open</span>
                        )}
                      </div>
                    );
                  })}
                </div>
              ))}
            </div>
          )}
        </section>
      )}

      {tab === "waiting" && (
        <section className="panel">
          <h2>Waiting list</h2>
          <p className="hint">
            Customers waiting for a slot. When a visit is cancelled or rescheduled, the promotions
            performed by the backend appear here with their current status.
          </p>
          {waitingList.length === 0 ? (
            <p className="empty">No customers on the waiting list.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Priority</th>
                    <th>Customer</th>
                    <th>Appliance</th>
                    <th>Problem</th>
                    <th>Preferred time</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {waitingList.map((item, index) => (
                    <tr key={String(item.id ?? index)}>
                      <td>{String(item.priority)}</td>
                      <td>{String(item.customer_name)}</td>
                      <td>{formatStatus(String(item.appliance_type))}</td>
                      <td>{String(item.problem)}</td>
                      <td>{String(item.preferred_time_slot ?? "any")}</td>
                      <td>{formatStatus(String(item.status))}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      {tab === "history" && (
        <section className="panel">
          <h2>Persisted call responses</h2>
          <p className="hint">
            Operational call responses stored in the SQL database. Each entry shows the customer
            input, agent outcome, and agent message recorded for that turn.
          </p>
          {callHistory.length === 0 ? (
            <p className="empty">No call responses recorded yet. Start a simulated call to create one.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Call ID</th>
                    <th>Visit</th>
                    <th>Customer input</th>
                    <th>Outcome</th>
                    <th>Agent message</th>
                  </tr>
                </thead>
                <tbody>
                  {callHistory.map((row, index) => (
                    <tr key={String(row.id ?? index)}>
                      <td>{String(row.call_id)}</td>
                      <td>{String(row.visit_id)}</td>
                      <td>{String(row.user_input ?? "") || "—"}</td>
                      <td>{formatStatus(String(row.outcome ?? ""))}</td>
                      <td>{String(row.agent_message ?? "") || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      {tab === "escalations" && (
        <section className="panel">
          <h2>Human escalations</h2>
          <p className="hint">
            Visits flagged for a human coordinator, such as urgent safety issues or unclear
            requests. Resolving an escalation records a human review decision in the demo data.
          </p>
          {mongoConfigured && mongoReachable === false && (
            <div className="notice warn">
              MongoDB is configured but currently unreachable. Escalations shown below come from
              the SQL operational database; MongoDB documentary escalation records could not be
              read or synced.
            </div>
          )}
          {escalations.length === 0 ? (
            <p className="empty">No open human escalations.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Visit</th>
                    <th>Customer</th>
                    <th>Status</th>
                    <th>Reason</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {escalations.map((escalation) => (
                    <tr key={escalation.id}>
                      <td>{escalation.reference}</td>
                      <td>{escalation.customer_name}</td>
                      <td>{formatStatus(escalation.status)}</td>
                      <td>{escalation.decision_reason || escalation.problem || "Review required"}</td>
                      <td>
                        <button
                          type="button"
                          className="btn subtle small"
                          onClick={() => void resolveEscalation(escalation.id)}
                          disabled={resolvingId !== null}
                        >
                          {resolvingId === escalation.id ? "Resolving..." : "Resolve"}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      <footer className="footer">
        SevaSetu · Demo Mode · All customers, technicians, slots, and prices are mock demo values ·
        Simulated calls only; no real phone calls or messages are sent.
      </footer>
    </div>
  );
}

createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
