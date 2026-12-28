# SevaSetu — Demo Script

All customer names, phone numbers, addresses, technicians, and repair prices in this demo are
**MOCK data**. The product is in visible **Demo Mode** and never places real phone calls or sends
messages.

## Prerequisites

1. Start the FastAPI backend:
   ```powershell
   uvicorn backend.app.main:app --reload
   ```
2. Start the React dashboard in a second terminal:
   ```powershell
   npm --prefix frontend run dev
   ```
3. Open `http://localhost:5173` (or the deployed Vercel URL after a real deployment).
4. Use a secure context (`https://` or localhost) and allow microphone permission when prompted
   for the voice portion.

## Walkthrough scenarios

1. **Product overview:** show the SevaSetu header (**Demo Mode** label), truthful service status
   pills (PostgreSQL vs SQLite fallback, MongoDB configured/reachable, Gemini configured vs last
   request state, LangSmith tracing, RAG mode), metrics, and the three technicians
   (`Amit Sharma`, `Priya Nair`, `Rohan Verma`) with 10 initial visits and 4 waiting-list
   customers.
2. **Customer selection:** in **Call workspace**, choose a pending customer visit (or auto-select
   the next pending one), review the customer card (appliance, appointment, technician, language),
   choose English or Hindi, and start the simulated call.
3. **Wrong keypad entry (`7`):** select visit `SS-1001`, submit `7` -> Calling Agent rejects the
   invalid key and prompts again without modifying the schedule.
4. **Hindi detail collection by text or voice:** start a call in Hindi, press `1` to confirm and
   then type or record (via **Record voice message** -> **Stop & transcribe**) details such as
   “मेरी washing machine पानी leak कर रही है। SBI bank के पास, दोपहर 2 से 4 बजे।” Observe the voice
   stages (Ready → Recording → Uploading → Transcribing → Processing → Completed), the
   **Recognized voice input** card, the agent reply, and structured extraction/validation.
5. **Ambiguous time preference:** start a reschedule and enter a vague time (e.g., “sometime
   evening” / “लगभग शाम को”) -> the agent refuses to invent an exact slot and asks for
   clarification.
6. **Urgent safety escalation:** report a burning smell -> routed immediately to human review,
   never auto-scheduled; the call-flow checklist marks the human-review step. Resolve it from
   **Human escalations** to show human action.
7. **Unsupported price question:** ask “How much will the repair cost?” -> RAG returns below
   threshold and the agent refuses instead of fabricating a figure; unsupported FAQ handoff is
   recorded.
8. **Reschedule + waiting-list promotion:** move a visit to an open slot -> the previous slot is
   freed and an eligible waiting-list customer is promoted; check **Tomorrow's schedule** and
   **Waiting list**.
9. **Opt-out (“do not call again”):** opt-out flag blocks future automated calls for that
   customer.
10. **Reset demo data:** trigger **Reset demo data** to restore the clean mock dataset.

## Voice failure checks (optional)

- Deny microphone permission -> see a clear permission error; text input still works.
- Record a very short clip -> rejected before upload with a clear message.
- If Gemini transcription fails/times out -> the UI shows a real stage error, never fake
  transcript text; if only the subsequent agent turn fails, the real recognized text stays in the
  message box for manual retry.

## Recording a demo video

No demo video is committed or claimed in this repository. Record one only from a real local or
deployed walkthrough, and show actual results rather than edited or simulated output.
