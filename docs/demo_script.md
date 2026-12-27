# SevaSetu AI — Demo Script

All customer names, phone numbers, addresses, and repair prices in this demo are **MOCK data**.

## Prerequisites

1. Start the FastAPI backend:
   ```powershell
   uvicorn backend.app.main:app --reload
   ```
2. Start the React dashboard in a second terminal:
   ```powershell
   npm --prefix frontend run dev
   ```
3. Open `http://localhost:5173`.

## Walkthrough scenarios

1. **Dashboard overview**: show the 3 technicians (`Amit Sharma`, `Priya Nair`, `Rohan Verma`), 10 initial scheduled visits, and 4 waiting-list customers.
2. **Wrong keypad entry (`7`)**: select visit `SS-1001`, submit `7` -> Calling Agent rejects invalid key and prompts again without modifying the schedule.
3. **Hindi detail extraction**: start a simulation in Hindi (`hi`) and enter appliance problem, slot, and address -> verify structured extraction and deterministic validation.
4. **Ambiguous time preference**: enter a vague time (e.g., "later today" / "sometime evening") -> agent refuses to invent an exact slot time and asks for clarification.
5. **Urgent safety escalation**: report a burning smell -> routed immediately to human review, never auto-scheduled.
6. **Unsupported price question**: ask about a price not listed in `knowledge_base/` -> RAG returns below-threshold score and agent refuses instead of fabricating a figure.
7. **Reschedule + waiting-list promotion**: move a visit to an open slot -> previous slot is freed and eligible waiting-list customer is promoted.
8. **Opt-out ("do not call again")**: opt-out flag blocks future automated calls for that customer.
9. **Reset demo data**: trigger admin reset to restore the clean mock dataset.
