// SevaSetu AI — representative MongoDB document and query.
// Run in mongosh against the database configured by MONGODB_DB (default: sevasetu_ai).

// --- Representative stored document (call_transcripts) ---
// {
//   "_id": ObjectId("..."),
//   "call_id": "CALL-8f2a1c93ab",
//   "visit_id": 1,
//   "customer_id": 1,
//   "language": "en",
//   "messages": [
//     { "role": "agent", "content": "Hello! We are calling to confirm your appliance repair visit scheduled for tomorrow. Press 1 to confirm, 2 to cancel, or 3 to reschedule." },
//     { "role": "customer", "content": "There is a burning smell from the washing machine." },
//     { "role": "agent", "content": "This report indicates a possible safety hazard. I am escalating it to a human supervisor immediately..." }
//   ],
//   "created_at": ISODate("2026-12-28T10:00:00Z"),
//   "updated_at": ISODate("2026-12-28T10:00:03Z")
// }

// --- Representative stored document (escalations) ---
// {
//   "_id": ObjectId("..."),
//   "case_id": "ESC-1-1766925600",
//   "call_id": "CALL-8f2a1c93ab",
//   "visit_id": 1,
//   "customer_id": 1,
//   "reason_category": "urgent_safety",
//   "reason": "Urgent safety or unclear request (urgent_safety); escalated immediately to human review without auto-scheduling.",
//   "details": { "extracted": { "appliance": "washing_machine", "problem": "burning_smell", "is_urgent": true } },
//   "status": "open",
//   "created_at": ISODate("2026-12-28T10:00:03Z")
// }

// Query retrieving all cases sent to a human coordinator (open or resolved).
db.escalations
  .find(
    { status: { $in: ["open", "resolved"] } },
    {
      _id: 0,
      case_id: 1,
      call_id: 1,
      visit_id: 1,
      customer_id: 1,
      reason_category: 1,
      reason: 1,
      status: 1,
      created_at: 1,
      resolved_at: 1,
    }
  )
  .sort({ created_at: -1 });

// Open human handoffs by reason category.
db.escalations.aggregate([
  { $match: { status: "open" } },
  { $group: { _id: "$reason_category", cases: { $sum: 1 }, visit_ids: { $push: "$visit_id" } } },
  { $sort: { cases: -1 } },
]);

// Extracted structured JSON with validation state for a given call.
db.extracted_details.find(
  { call_id: "CALL-8f2a1c93ab" },
  { _id: 0, extraction: 1, valid: 1, missing_fields: 1, raw_text: 1 }
);
