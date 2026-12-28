# SevaSetu AI — LangGraph Flow Diagram

This document shows the **actual** LangGraph `StateGraph` implemented in
`backend/app/agent/graph.py`. Node names and transitions match the real
implementation; no imaginary nodes or transitions are documented.

## Mermaid flowchart

```mermaid
flowchart TD
    START([START]) --> LOAD[load_customer_and_visit]
    LOAD --> CALL[calling_agent]

    CALL -->|"is_faq"| RAG[rag_node]
    CALL -->|"no_answer / invalid_key / opt_out / opt_out_suppressed"| DECIDE[decision_agent]
    CALL -->|"cancel / correction_cancel"| DECIDE
    CALL -->|"confirm"| DECIDE
    CALL -->|"reschedule / correction_reschedule / detail_input"| DETAIL[detail_collection_agent]

    DETAIL -->|"is_faq"| RAG
    DETAIL --> VALIDATE[validate_extracted_details]

    VALIDATE -->|"valid"| DECIDE
    VALIDATE -->|"missing_fields"| PERSIST[persist_and_end]
    VALIDATE -->|"urgent / ambiguous_time / human_required"| HUMAN[human_handoff_node]

    RAG -->|"rag_supported"| PERSIST
    RAG -->|"not supported"| HUMAN

    HUMAN --> DECIDE
    DECIDE --> PERSIST
    PERSIST --> END([END])
```

## Node-by-node correspondence to the implementation

| Flow node | Implementation (`backend/app/agent/graph.py`) | Responsibility |
|---|---|---|
| `START` | `graph.add_edge(START, "load_customer_and_visit")` | Workflow entry point. |
| `load_customer_and_visit` | `load_customer_and_visit` | Loads visit/customer, sets language, adds agent greeting to transcript on first turn. |
| `calling_agent` | `calling_agent_node` (`calling_agent.py`) | Handles keypad (`1`/`2`/`3`/`7`), no-answer, opt-out, corrections, FAQ detection, free-text detail input. |
| `rag_node` | `rag_node` (`detail_agent.py`) | Source-aware knowledge-base retrieval; unsupported answers hand off to human. |
| `validate_extracted_details` | `validate_extracted_details` | Deterministic validation of structured extraction (urgency, ambiguity, missing fields). |
| `human_handoff_node` | `human_handoff_node` (`detail_agent.py`) | Escalates to human coordinator; saves escalation to MongoDB when available. |
| `decision_agent` | `decision_agent_node` (`decision_agent.py`) | Deterministic scheduling: confirm/reschedule/cancel, slot booking, waiting-list promotion, double-booking protection. |
| `persist_and_end` | `persist_and_end` | Commits SQL operational state + call response; writes transcript/extraction/decision/escalation to MongoDB when available. |
| `END` | `graph.add_edge("persist_and_end", END)` | Workflow termination. |

## Conditional routing (real transition map)

- `route_after_calling` → `rag_node` | `persist_and_end` | `decision_agent` | `detail_collection_agent`
- `route_after_detail_collection` → `rag_node` | `validate_extracted_details`
- `route_after_validation` → `human_handoff_node` | `decision_agent` | `persist_and_end`
- `route_after_rag` → `human_handoff_node` | `persist_and_end`

## Persistence

`persist_and_end` writes to PostgreSQL (visit, call response, final schedule) inside a
transaction, and writes documentary records (call transcript, extracted JSON, agent
decision, escalation) to MongoDB when configured/reachable. MongoDB failures are logged
and do not fail the workflow.

## Related diagrams

- `docs/architecture.mmd` — system architecture (browser, FastAPI, LangGraph, PostgreSQL, MongoDB, Gemini, RAG, LangSmith).
- `docs/integration_design.md` — integration design with voice pipeline, database split, deployment/CORS, and truthful service status.
