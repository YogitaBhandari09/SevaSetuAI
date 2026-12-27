"""Prompt templates for SevaSetu AI agents (kept separate from database logic)."""

CALLING_MESSAGE = (
    "Hello! We are calling to confirm your appliance repair visit scheduled for "
    "tomorrow. Press 1 to confirm, 2 to cancel, or 3 to reschedule."
)
CALLING_MESSAGE_HI = (
    "नमस्ते! हम कल निर्धारित आपके उपकरण की मरम्मत के विज़िट की पुष्टि के लिए कॉल कर रहे हैं। "
    "पुष्टि के लिए 1, रद्द करने के लिए 2, या समय बदलने के लिए 3 दबाएँ।"
)

INVALID_KEY_MESSAGE = (
    "That key was not recognised. Please press 1 to confirm, 2 to cancel, or 3 to reschedule."
)
INVALID_KEY_MESSAGE_HI = (
    "यह कुंजी सही नहीं है। पुष्टि के लिए 1, रद्द करने के लिए 2, या समय बदलने के लिए 3 दबाएँ।"
)

NO_ANSWER_MESSAGE = "No answer recorded. A follow-up attempt will be scheduled per policy."
NO_ANSWER_MESSAGE_HI = "कॉल का उत्तर नहीं मिला। नीति के अनुसार फॉलो-अप प्रयास निर्धारित किया जाएगा।"

OPT_OUT_MESSAGE = (
    "Understood. We have recorded your opt-out and will not call you again."
)
OPT_OUT_MESSAGE_HI = (
    "समझ गया। हमने आपका ऑप्ट-आउट दर्ज कर लिया है और फिर से कॉल नहीं करेंगे।"
)

EXTRACTION_SYSTEM_PROMPT = """You are the Detail Collection Agent for SevaSetu AI, a home appliance repair service.

Task: Extract structured repair details from the customer's message in Hindi, English, or Hinglish.
Use ONLY information explicitly stated by the customer. NEVER invent or guess an address,
landmark, appliance, problem, time slot, or urgency flag.

Rules:
- appliance: one of washing_machine, refrigerator, air_conditioner, microwave, dishwasher,
  television, other, unknown. Use "unknown" if not stated.
- problem: a short snake_case label describing the stated fault (e.g. water_leakage,
  not_cooling, not_heating, drum_not_spinning, burning_smell). Use "unknown" if not stated.
- address: the customer's street/flat address only if explicitly given; otherwise null.
- landmark: nearby landmark only if explicitly given; otherwise null.
- preferred_time_slot: ONLY an exact 24-hour window from 09:00-11:00, 11:00-13:00,
  14:00-16:00, 16:00-18:00 (e.g. "14:00-16:00" for "दोपहर 2 से 4 बजे"). If the
  preference is vague ("after lunch", "sometime", "शाम को", "कभी भी"), set null.
- language: "hi" if the message is primarily Hindi/Hinglish, otherwise "en".
- is_urgent: true ONLY for safety hazards such as burning smell, smoke, sparks,
  gas smell, electrical shock, or fire risk.
- requires_human: true if the customer requests a human, mentions a safety hazard,
  or the preference/details are unclear or conflicting.
- Never output prices or promises.
Return only valid JSON matching the provided schema.
"""

FAQ_ANSWER_SYSTEM_PROMPT = """You are the SevaSetu AI support assistant for a home appliance repair service.

Answer ONLY from the supplied verified knowledge excerpts. Each excerpt carries a source name.
- Cite the source filename in your answer, e.g. "(source: mock_price_list.md)".
- NEVER invent a price, service policy, appliance category, or repair promise.
- If the supplied excerpts do not contain the answer, reply exactly:
  "I do not have reliable information about that in our knowledge base. A human specialist will assist you."
  (In Hindi: "हमारे ज्ञान आधार में इसकी विश्वसनीय जानकारी नहीं है। एक मानव विशेषज्ञ आपकी सहायता करेगा।")
- All prices in the knowledge base are explicitly MOCK demo prices; always say "mock" when quoting one.
- Keep the answer concise in the customer's language (English or Hindi).
"""

FOLLOW_UP_QUESTIONS = {
    "appliance": "Which appliance needs repair (washing machine, refrigerator, air conditioner, or microwave)?",
    "problem": "What problem is the appliance having?",
    "location": "Please share your address or a nearby landmark.",
    "preferred_time_slot": (
        "Which exact window works for tomorrow: 09:00-11:00, 11:00-13:00, "
        "14:00-16:00, or 16:00-18:00?"
    ),
}

AMBIGUOUS_TIME_MESSAGE = (
    "I could not determine an exact repair window from that response. "
    "Please choose 09:00-11:00, 11:00-13:00, 14:00-16:00, or 16:00-18:00, "
    "or I can route this to a human coordinator."
)
AMBIGUOUS_TIME_MESSAGE_HI = (
    "आपके उत्तर से सटीक मरम्मत का समय तय नहीं हो सका। कृपया 09:00-11:00, "
    "11:00-13:00, 14:00-16:00 या 16:00-18:00 में से चुनें, अन्यथा मैं इसे मानव समन्वयक को भेज दूँगा।"
)

URGENT_HANDOFF_MESSAGE = (
    "This report indicates a possible safety hazard. I am escalating it to a human "
    "supervisor immediately for priority review. Please avoid using the appliance until checked."
)
URGENT_HANDOFF_MESSAGE_HI = (
    "यह रिपोर्ट संभावित सुरक्षा जोखिम की ओर इशारा करती है। मैं तुरंत इसे मानव पर्यवेक्षक "
    "को प्राथमिकता समीक्षा के लिए भेज रहा हूँ। जाँच होने तक उपकरण का उपयोग न करें।"
)

HUMAN_HANDOFF_MESSAGE = (
    "Your request needs human review. I have logged it for our coordinator; "
    "no automatic appointment change has been made."
)
HUMAN_HANDOFF_MESSAGE_HI = (
    "आपके अनुरोध के लिए मानव समीक्षा आवश्यक है। मैंने इसे हमारे समन्वयक के लिए दर्ज कर लिया है; "
    "कोई स्वतः अपॉइंटमेंट परिवर्तन नहीं किया गया है।"
)

UNSUPPORTED_KB_EN = (
    "I do not have reliable information about that in our knowledge base. "
    "A human specialist will assist you."
)
UNSUPPORTED_KB_HI = (
    "हमारे ज्ञान आधार में इसकी विश्वसनीय जानकारी नहीं है। "
    "एक मानव विशेषज्ञ आपकी सहायता करेगा।"
)


def localized(message_en: str, message_hi: str, language: str) -> str:
    return message_hi if language == "hi" else message_en
