// SevaSetu AI — Demo MongoDB queries
//
// Illustrative MOCK documents matching the actual MongoRepository document
// structure (backend/app/repositories/mongo_repository.py) and the Detail
// Agent structured schema (backend/app/schemas/schemas.py: RepairExtraction).
//
// Collections: call_transcripts, extracted_details, agent_decisions, escalations.
//
// IMPORTANT: The documents below are illustrative examples only. They are NOT
// real database records and MongoDB persistence has NOT been live-verified
// (MongoDB Atlas was previously unreachable due to a server-side TLS rejection).
// Graceful error handling is preserved: when MONGODB_URI is unset or unreachable,
// documentary reads/writes are skipped and reported honestly.

// ---------------------------------------------------------------------------
// 1. Illustrative call document (call_transcripts) — full conversation transcript
// ---------------------------------------------------------------------------
// {
//   "_id": ObjectId("..."),
//   "call_id": "CALL-demo-1001",
//   "visit_id": 1,
//   "customer_id": 1,
//   "language": "hi",
//   "messages": [
//     { "role": "agent", "content": "नमस्ते! हम कल निर्धारित आपके उपकरण की मरम्मत के विज़िट की पुष्टि के लिए कॉल कर रहे हैं। पुष्टि के लिए 1, रद्द करने के लिए 2, या समय बदलने के लिए 3 दबाएँ।", "ts": "2026-12-28T10:00:00Z" },
//     { "role": "customer", "content": "1", "ts": "2026-12-28T10:00:05Z" },
//     { "role": "agent", "content": "धन्यवाद। कृपया उपकरण का प्रकार और खराबी, पता व नज़दीकी लैंडमार्क, और कल के लिए सटीक दो घंटे का समय बताएँ।", "ts": "2026-12-28T10:00:10Z" },
//     { "role": "customer", "content": "मेरी washing machine पानी leak कर रही है। पता: 12 Rosewood Lane, लैंडमार्क SBI बैंक के पास। मैं दोपहर 2 से 4 बजे उपलब्ध हूँ।", "ts": "2026-12-28T10:00:22Z" },
//     { "role": "agent", "content": "जानकारी दर्ज कर ली गई है। अब मैं तकनीशियन की उपलब्धता जाँचकर स्लॉट की पुष्टि करूँगा।", "ts": "2026-12-28T10:00:25Z" }
//   ],
//   "created_at": ISODate("2026-12-28T10:00:00Z"),
//   "updated_at": ISODate("2026-12-28T10:00:25Z")
// }

// ---------------------------------------------------------------------------
// 2. Extracted structured JSON (extracted_details) — RepairExtraction schema
// ---------------------------------------------------------------------------
// {
//   "_id": ObjectId("..."),
//   "call_id": "CALL-demo-1001",
//   "visit_id": 1,
//   "customer_id": 1,
//   "language": "hi",
//   "extraction": {
//     "appliance": "washing_machine",
//     "problem": "water_leakage",
//     "address": "12 Rosewood Lane",
//     "landmark": "SBI bank",
//     "preferred_time_slot": "14:00-16:00",
//     "language": "hi",
//     "is_urgent": false,
//     "requires_human": false
//   },
//   "raw_text": "मेरी washing machine पानी leak कर रही है। पता: 12 Rosewood Lane, लैंडमार्क SBI बैंक के पास। मैं दोपहर 2 से 4 बजे उपलब्ध हूँ।",
//   "valid": true,
//   "missing_fields": [],
//   "created_at": ISODate("2026-12-28T10:00:23Z")
// }

// ---------------------------------------------------------------------------
// 3. Agent decisions, reasons and final outcome (agent_decisions)
// ---------------------------------------------------------------------------
// {
//   "_id": ObjectId("..."),
//   "call_id": "CALL-demo-1001",
//   "visit_id": 1,
//   "customer_id": 1,
//   "agent": "decision_and_scheduling_agent",
//   "decision": "confirm",
//   "reason": "Confirm request: washing_machine / water_leakage; requested 14:00-16:00; assigned by deterministic compatibility rules.",
//   "details": {
//     "technician": "Amit Sharma",
//     "slot_code": "14:00-16:00",
//     "final_status": "confirmed"
//   },
//   "created_at": ISODate("2026-12-28T10:00:24Z")
// }

// ---------------------------------------------------------------------------
// 4. Human-escalated case (escalations) — burning smell / urgent safety
// ---------------------------------------------------------------------------
// {
//   "_id": ObjectId("..."),
//   "case_id": "ESC-1-1766925600",
//   "call_id": "CALL-demo-1006",
//   "visit_id": 6,
//   "customer_id": 6,
//   "reason_category": "urgent_safety",
//   "reason": "Urgent safety or unclear request (urgent_safety); escalated immediately to human review without auto-scheduling.",
//   "details": { "extracted": { "appliance": "refrigerator", "problem": "burning_smell", "is_urgent": true } },
//   "status": "open",
//   "created_at": ISODate("2026-12-28T10:05:00Z")
// }

// ---------------------------------------------------------------------------
// 5. Queries using the exact stored field names
// ---------------------------------------------------------------------------

// Retrieve all human-escalated cases (open or resolved), newest first.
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
      resolved_at: 1
    }
  )
  .sort({ created_at: -1 });

// Open human handoffs grouped by reason category.
db.escalations.aggregate([
  { $match: { status: "open" } },
  { $group: { _id: "$reason_category", cases: { $sum: 1 }, visit_ids: { $push: "$visit_id" } } },
  { $sort: { cases: -1 } }
]);

// Full transcript for a given call (preserved across multiple turns).
db.call_transcripts.find({ call_id: "CALL-demo-1001" }, { _id: 0 });

// Structured extraction for a given call.
db.extracted_details.find({ call_id: "CALL-demo-1001" }, { _id: 0, extraction: 1, valid: 1, missing_fields: 1, raw_text: 1 });

// Agent decisions for a given visit.
db.agent_decisions.find({ visit_id: 1 }, { _id: 0, agent: 1, decision: 1, reason: 1, details: 1, created_at: 1 })
  .sort({ created_at: -1 });
