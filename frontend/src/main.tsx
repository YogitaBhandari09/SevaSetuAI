import React, { useCallback, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { microphoneErrorMessage } from "./audioErrors.js";
import { createAudioUploadForm, recordingToWavBlob } from "./audioPipeline.js";
import "./styles.css";

const API_URL = (import.meta.env.VITE_API_URL || "http://127.0.0.1:8000").replace(/\/$/, "");

type Language = "en" | "hi";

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
  active: boolean;
  assigned_count: number;
  max_visits_per_day: number;
  slots: { slot_code: string; status: string }[];
  visits: Visit[];
};

type Dashboard = {
  date: string;
  metrics: Record<string, number>;
  schedule: { date: string; slots: string[]; technicians: TechnicianGroup[] };
  visits: Visit[];
  waiting_list: Record<string, unknown>[];
  escalations: Visit[];
  call_history: Record<string, unknown>[];
  services: Record<string, unknown>;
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

async function api<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, options);
  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    try {
      const body = await response.json();
      if (body?.detail) detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch { /* keep default */ }
    throw new Error(detail);
  }
  return response.json() as Promise<T>;
}

function formatStatus(status: string): string {
  return status.replaceAll("_", " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

function App() {
  const [dashboard, setDashboard] = useState<Dashboard | null>(null);
  const [dashboardError, setDashboardError] = useState("");
  const [tab, setTab] = useState<"simulator" | "schedule" | "waiting" | "history" | "escalations">("simulator");
  const [language, setLanguage] = useState<Language>("en");
  const [selectedVisitId, setSelectedVisitId] = useState<number | "">("");
  const [session, setSession] = useState<Session | null>(null);
  const [turns, setTurns] = useState<TurnResponse[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [recording, setRecording] = useState(false);
  const [error, setError] = useState("");
  const [question, setQuestion] = useState("How much will the repair cost?");
  const [ragResult, setRagResult] = useState<{ supported: boolean; answer: string; sources: string[] } | null>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const transcriptEndRef = useRef<HTMLDivElement | null>(null);

  const refreshDashboard = useCallback(async () => {
    try {
      const data = await api<Dashboard>("/api/dashboard");
      setDashboard(data);
      setDashboardError("");
    } catch (err) {
      setDashboardError(err instanceof Error ? err.message : "Could not load dashboard.");
    }
  }, []);

  useEffect(() => {
    void refreshDashboard();
    const timer = window.setInterval(() => void refreshDashboard(), 15000);
    return () => window.clearInterval(timer);
  }, [refreshDashboard]);

  useEffect(() => {
    transcriptEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [turns]);

  async function startCall() {
    setBusy(true);
    setError("");
    try {
      const started = await api<Session>("/api/simulation/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          visit_id: selectedVisitId === "" ? null : Number(selectedVisitId),
          language,
        }),
      });
      setSession(started);
      setTurns([]);
      await refreshDashboard();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start the call.");
    } finally {
      setBusy(false);
    }
  }

  async function sendTurn(inputType: "key" | "text" | "no_answer", value: string) {
    if (!session || busy) return;
    setBusy(true);
    setError("");
    setText("");
    try {
      const result = await api<TurnResponse>("/api/simulation/turn", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: session.session_id, input_type: inputType, value, language }),
      });
      setTurns((prev) => [...prev, result]);
      await refreshDashboard();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not send the turn.");
    } finally {
      setBusy(false);
    }
  }

  async function sendAudioTurn(blob: Blob) {
    if (!session || busy) return;
    setBusy(true);
    setError("");
    try {
      const form = createAudioUploadForm(session.session_id, language, blob, "audio/wav");
      const result = await api<TurnResponse>("/api/simulation/audio", { method: "POST", body: form });
      setTurns((prev) => [...prev, result]);
      await refreshDashboard();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not transcribe the recording.");
    } finally {
      setBusy(false);
    }
  }

  async function toggleRecording() {
    if (recording) {
      recorderRef.current?.stop();
      setRecording(false);
      return;
    }
    if (!session || busy) return;
    try {
      const media = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = media;
      const mimeType = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4"]
        .find((candidate) => MediaRecorder.isTypeSupported(candidate));
      const recorder = new MediaRecorder(media, mimeType ? { mimeType } : undefined);
      chunksRef.current = [];
      recorder.ondataavailable = (event) => { if (event.data.size) chunksRef.current.push(event.data); };
      recorder.onstop = async () => {
        media.getTracks().forEach((track) => track.stop());
        streamRef.current = null;
        const rawType = recorder.mimeType || "audio/webm";
        try {
          const wav = await recordingToWavBlob(new Blob(chunksRef.current, { type: rawType }));
          await sendAudioTurn(wav);
        } catch (err) {
          setError(err instanceof Error ? err.message : "Recording could not be processed.");
        }
      };
      recorder.onerror = () => {
        media.getTracks().forEach((track) => track.stop());
        streamRef.current = null;
        setRecording(false);
        setError("Microphone recording failed. Continue by text.");
      };
      recorder.start();
      recorderRef.current = recorder;
      setRecording(true);
    } catch (err) {
      setError(`${microphoneErrorMessage(err)} Continue with text simulation.`);
    }
  }

  async function askRag(event: React.FormEvent) {
    event.preventDefault();
    if (!question.trim()) return;
    try {
      const result = await api<{ supported: boolean; answer: string; sources: string[] }>("/api/rag/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question, language }),
      });
      setRagResult(result);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not query the knowledge base.");
    }
  }

  async function resetDemo() {
    if (!window.confirm("Reset all mock demo data to the initial 10 visits / 3 technicians / 4 waiting-list customers?")) return;
    try {
      await api("/api/admin/reset", { method: "POST" });
      setSession(null);
      setTurns([]);
      setRagResult(null);
      await refreshDashboard();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Reset failed.");
    }
  }

  async function resolveEscalation(visitId: number) {
    try {
      await api(`/api/escalations/${visitId}/resolve`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ resolution_note: "Reviewed by human coordinator (demo)." }),
      });
      await refreshDashboard();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not resolve escalation.");
    }
  }

  const metrics = dashboard?.metrics ?? {};
  const services = dashboard?.services ?? {};
  const transcript = session
    ? turns.length
      ? turns[turns.length - 1].transcript
      : [{ role: "agent", content: session.greeting }]
    : [];

  return (
    <div className="app-shell">
      <header className="topbar">
        <div>
          <span className="eyebrow">AI / ML INTERNSHIP ASSIGNMENT · MOCK DEMO DATA</span>
          <h1>SevaSetu <em>AI</em></h1>
          <p className="subtitle">Multilingual appliance repair calling &amp; technician scheduling</p>
        </div>
        <div className="topbar-actions">
          <span className={`pill ${services.postgresql_configured ? "ok" : "warn"}`}>
            {services.postgresql_configured ? "PostgreSQL" : "SQLite dev fallback"}
          </span>
          <span className={`pill ${services.mongodb_configured ? "ok" : "warn"}`}>
            MongoDB {services.mongodb_configured ? "configured" : "not configured"}
          </span>
          <span className={`pill ${services.gemini_configured ? "ok" : "warn"}`}>
            {services.gemini_configured ? "Gemini live" : "Offline rule-based"}
          </span>
          <span className="pill">LangSmith: SevaSetuAI</span>
          <button type="button" className="btn subtle" onClick={() => void resetDemo()}>Reset demo data</button>
        </div>
      </header>

      {dashboardError && <p className="banner error">{dashboardError}</p>}
      {error && <p className="banner error">{error}</p>}

      <section className="metrics" aria-label="Tomorrow dashboard metrics">
        {[
          ["Tomorrow visits", metrics.confirmed ?? 0],
          ["Still scheduled", metrics.scheduled ?? 0],
          ["Cancelled", metrics.cancelled ?? 0],
          ["No answer", metrics.no_answer ?? 0],
          ["Human escalations", metrics.human_escalations ?? 0],
          ["Waiting list", metrics.waiting_list ?? 0],
        ].map(([label, value]) => (
          <div className="metric-card" key={String(label)}>
            <strong>{value}</strong>
            <span>{label}</span>
          </div>
        ))}
      </section>

      <nav className="tabs" aria-label="Dashboard sections">
        {([
          ["simulator", "Call Simulator"],
          ["schedule", "Tomorrow's Schedule"],
          ["waiting", "Waiting List"],
          ["history", "Call History"],
          ["escalations", "Human Escalations"],
        ] as const).map(([key, label]) => (
          <button
            key={key}
            type="button"
            className={`tab ${tab === key ? "active" : ""}`}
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
            <h2>Calling Simulation</h2>
            <p className="hint">
              Text-based call simulation with keypad and natural Hindi/English speech input.
              Press <b>1</b> confirm · <b>2</b> cancel · <b>3</b> reschedule.
            </p>
            <div className="controls">
              <select
                aria-label="Select visit"
                value={selectedVisitId}
                onChange={(e) => setSelectedVisitId(e.target.value === "" ? "" : Number(e.target.value))}
              >
                <option value="">Automatically choose next pending visit</option>
                {(dashboard?.visits ?? []).map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.reference} · {v.customer_name} · {v.status} · {v.slot_code ?? "no slot"}
                  </option>
                ))}
              </select>
              <select aria-label="Call language" value={language} onChange={(e) => setLanguage(e.target.value as Language)}>
                <option value="en">English</option>
                <option value="hi">हिन्दी (Hindi)</option>
              </select>
              <button type="button" className="btn primary" onClick={() => void startCall()} disabled={busy}>
                {session ? "Start a new call" : "Start call"}
              </button>
            </div>

            {session ? (
              <>
                <div className="session-bar">
                  <div>
                    <strong>{session.visit_reference}</strong> · {session.customer_name}
                    <span className="muted"> · {session.call_id} · LLM: {session.llm_mode}</span>
                  </div>
                  <span className={`badge ${turns.length ? formatStatus(turns[turns.length - 1].final_status).toLowerCase().replaceAll(" ", "-") : "scheduled"}`}>
                    {turns.length ? formatStatus(turns[turns.length - 1].final_status) : formatStatus(session.visit_status)}
                  </span>
                </div>

                <div className="transcript" aria-live="polite">
                  {transcript.map((entry, index) => (
                    <div className={`bubble ${entry.role}`} key={index}>
                      <span className="who">{entry.role === "agent" ? "SevaSetu Agent" : "Customer"}</span>
                      <p>{entry.content}</p>
                    </div>
                  ))}
                  <div ref={transcriptEndRef} />
                </div>

                <div className="keypad" role="group" aria-label="IVR keypad">
                  <button type="button" className="btn key" disabled={busy} onClick={() => void sendTurn("key", "1")}>1 · Confirm</button>
                  <button type="button" className="btn key" disabled={busy} onClick={() => void sendTurn("key", "2")}>2 · Cancel</button>
                  <button type="button" className="btn key" disabled={busy} onClick={() => void sendTurn("key", "3")}>3 · Reschedule</button>
                  <button type="button" className="btn subtle" disabled={busy} onClick={() => void sendTurn("key", "7")}>7 · Wrong key</button>
                  <button type="button" className="btn subtle" disabled={busy} onClick={() => void sendTurn("no_answer", "no answer")}>No answer</button>
                </div>

                <form
                  className="composer"
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (text.trim()) void sendTurn("text", text);
                  }}
                >
                  <input
                    value={text}
                    onChange={(e) => setText(e.target.value)}
                    disabled={busy}
                    placeholder="Type free-text Hindi/English details, corrections, or questions..."
                  />
                  <button type="button" className={`btn subtle ${recording ? "recording" : ""}`} disabled={busy} onClick={() => void toggleRecording()}>
                    {recording ? "Stop mic" : "Mic"}
                  </button>
                  <button type="submit" className="btn primary" disabled={busy || !text.trim()}>Send</button>
                </form>

                {turns.length > 0 && (
                  <div className="turn-inspector">
                    <h3>Last turn — agent &amp; decision trace</h3>
                    {(() => {
                      const t = turns[turns.length - 1];
                      return (
                        <dl>
                          <dt>Agent / outcome</dt><dd>{t.agent} · {t.outcome}</dd>
                          <dt>One-line decision reason</dt><dd>{t.decision_reason || "No schedule change."}</dd>
                          <dt>Validation</dt><dd>{t.validation_status || "n/a"}{t.missing_fields.length ? ` (missing: ${t.missing_fields.join(", ")})` : ""}</dd>
                          <dt>Human handoff</dt><dd>{t.requires_human ? `Yes — ${t.escalation_reason || "review required"}` : "No"}</dd>
                          <dt>MongoDB documentary record</dt><dd>{t.mongo_persisted ? "Saved" : "Not configured (SQL record still saved)"}</dd>
                          {t.rag_sources.length > 0 && <dt>RAG sources</dt>}
                          {t.rag_sources.length > 0 && <dd>{t.rag_sources.join(", ")}</dd>}
                          {t.extracted && <dt>Extracted JSON</dt>}
                          {t.extracted && <dd><pre>{JSON.stringify(t.extracted, null, 2)}</pre></dd>}
                        </dl>
                      );
                    })()}
                  </div>
                )}
              </>
            ) : (
              <p className="empty">Start a call to see the LangGraph workflow in action.</p>
            )}
          </div>

          <div className="stack">
            <div className="panel">
              <h2>RAG Knowledge Base</h2>
              <p className="hint">Answers strictly from the local chroma/lexical index with source citations. Never invents a price.</p>
              <form className="composer" onSubmit={(e) => void askRag(e)}>
                <input value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="Ask about policies, services or MOCK prices..." />
                <button type="submit" className="btn primary">Ask</button>
              </form>
              {ragResult && (
                <div className={`rag-result ${ragResult.supported ? "supported" : "unsupported"}`}>
                  <p>{ragResult.answer}</p>
                  <small>Sources: {ragResult.sources.length ? ragResult.sources.join(", ") : "none — escalated to human"}</small>
                </div>
              )}
            </div>
            <div className="panel">
              <h2>Quick test cases</h2>
              <ul className="quick-list">
                <li><b>Wrong key:</b> start call → press 7</li>
                <li><b>No answer:</b> start call → No answer</li>
                <li><b>Correction:</b> press 1 → type “Actually, I will not be home.”</li>
                <li><b>Ambiguous time:</b> press 3 → type “Come sometime after lunch, maybe.”</li>
                <li><b>Full slot:</b> press 3 → share details and request 14:00-16:00</li>
                <li><b>Urgent:</b> press 1 → mention “burning smell”</li>
                <li><b>Unsupported FAQ:</b> ask “How much will the repair cost?” (no KB answer)</li>
                <li><b>Opt-out:</b> type “Do not call me again.”</li>
              </ul>
            </div>
          </div>
        </section>
      )}

      {tab === "schedule" && (
        <section className="panel">
          <h2>Tomorrow’s schedule grouped by technician — {dashboard?.date}</h2>
          <div className="schedule-grid">
            {(dashboard?.schedule.technicians ?? []).map((tech) => (
              <div className="tech-card" key={tech.technician_id}>
                <div className="tech-head">
                  <div><strong>{tech.name}</strong><p>{tech.skills.join(" · ")}</p></div>
                  <span className="pill">{tech.assigned_count}/{tech.max_visits_per_day}</span>
                </div>
                {(dashboard?.schedule.slots ?? []).map((slot) => {
                  const slotStatus = tech.slots.find((s) => s.slot_code === slot)?.status ?? "unknown";
                  const visit = tech.visits.find((v) => v.slot_code === slot);
                  return (
                    <div className={`slot-row ${slotStatus}`} key={slot}>
                      <div><strong>{slot}</strong> <small>({slotStatus})</small></div>
                      {visit ? (
                        <div className="slot-visit">
                          <span>{visit.reference} · {visit.customer_name}</span>
                          <small>{visit.appliance_type} / {visit.problem} · {formatStatus(visit.status)}</small>
                        </div>
                      ) : <span className="muted">—</span>}
                    </div>
                  );
                })}
              </div>
            ))}
          </div>
        </section>
      )}

      {tab === "waiting" && (
        <section className="panel">
          <h2>Waiting list</h2>
          <table>
            <thead><tr><th>Priority</th><th>Customer</th><th>Appliance</th><th>Problem</th><th>Preferred</th><th>Status</th></tr></thead>
            <tbody>
              {(dashboard?.waiting_list ?? []).map((w, i) => (
                <tr key={i}>
                  <td>{String(w.priority)}</td>
                  <td>{String(w.customer_name)}</td>
                  <td>{String(w.appliance_type)}</td>
                  <td>{String(w.problem)}</td>
                  <td>{String(w.preferred_time_slot ?? "any")}</td>
                  <td>{formatStatus(String(w.status))}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}

      {tab === "history" && (
        <section className="panel">
          <h2>Persisted call responses (PostgreSQL)</h2>
          <table>
            <thead><tr><th>Call ID</th><th>Visit</th><th>Input</th><th>Outcome</th><th>Agent message</th></tr></thead>
            <tbody>
              {(dashboard?.call_history ?? []).map((r, i) => (
                <tr key={i}>
                  <td>{String(r.call_id)}</td>
                  <td>{String(r.visit_id)}</td>
                  <td>{String(r.user_input) || "—"}</td>
                  <td>{formatStatus(String(r.outcome))}</td>
                  <td>{String(r.agent_message) || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}

      {tab === "escalations" && (
        <section className="panel">
          <h2>Human escalations</h2>
          <p className="hint">Cases flagged for a human coordinator. Escalation documents are stored in MongoDB when configured.</p>
          {(dashboard?.escalations ?? []).length === 0 ? (
            <p className="empty">No open escalations.</p>
          ) : (
            <table>
              <thead><tr><th>Visit</th><th>Customer</th><th>Status</th><th>Reason</th><th>Action</th></tr></thead>
              <tbody>
                {(dashboard?.escalations ?? []).map((e) => (
                  <tr key={e.id}>
                    <td>{e.reference}</td>
                    <td>{e.customer_name}</td>
                    <td>{formatStatus(e.status)}</td>
                    <td>{e.decision_reason}</td>
                    <td><button type="button" className="btn subtle" onClick={() => void resolveEscalation(e.id)}>Resolve</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      )}

      <footer className="footer">
        SevaSetu AI · All customers, technicians, slots and prices are MOCK demo values · LangGraph + LangChain + Gemini + ChromaDB + PostgreSQL + MongoDB + FastAPI
      </footer>
    </div>
  );
}

createRoot(document.getElementById("root")!).render(
  <React.StrictMode><App /></React.StrictMode>,
);
