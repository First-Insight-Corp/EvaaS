INTENT_CATALOG = [
    {
        "intent": "Add_Patient",
        "keywords": ["add patient", "new patient", "create patient", "register patient", "patient enrollment"],
    },
    {
        "intent": "Book_Appointment",
        "keywords": ["book appointment", "schedule appointment", "make appointment", "appointment booking"],
    },
    {
        "intent": "Cancel_Appointment",
        "keywords": ["cancel appointment", "delete appointment", "remove appointment"],
    },
    {
        "intent": "Reschedule_Appointment",
        "keywords": ["reschedule appointment", "move appointment", "change appointment time"],
    },
    {
        "intent": "Change_Email",
        "keywords": ["change email", "update email", "edit email", "modify email"],
    },
    {
        "intent": "Update_Insurance",
        "keywords": ["update insurance", "insurance details", "change insurance", "add insurance"],
    },
    {
        "intent": "Check_Appointment_Status",
        "keywords": ["appointment status", "check appointment", "verify appointment"],
    },
    {
        "intent": "Hand_Off_To_Human",
        "keywords": ["human", "staff", "agent", "representative", "talk to someone"],
    },
    {
        "intent": "Emergency",
        "keywords": ["emergency", "urgent", "severe pain", "vision loss"],
    },
    {
        "intent": "General_QA",
        "keywords": ["question", "help", "information"],
    },
]

KNOWN_INTENT_THRESHOLD = 0.75


def _normalize_text(value):
    return (value or "").strip().lower()


def infer_intent_confidence(user_message, intent):
    normalized_message = _normalize_text(user_message)
    normalized_intent = _normalize_text(intent)

    if not normalized_intent:
        return 0.0

    catalog_entry = next(
        (item for item in INTENT_CATALOG if _normalize_text(item["intent"]) == normalized_intent),
        None,
    )

    if not catalog_entry:
        return 0.25

    keywords = catalog_entry.get("keywords", [])
    matched_keywords = [keyword for keyword in keywords if keyword in normalized_message]

    if normalized_intent.replace("_", " ") in normalized_message:
        return 0.98

    if matched_keywords:
        if len(matched_keywords) >= 2:
            return 0.93
        return 0.86

    intent_words = normalized_intent.replace("_", " ").split()
    if any(word in normalized_message for word in intent_words if len(word) > 2):
        return 0.68

    return 0.42


def infer_intent_from_message(user_message):
    normalized_message = _normalize_text(user_message)

    if not normalized_message:
        return "none", 0.0

    best_intent = "none"
    best_score = 0.0

    for item in INTENT_CATALOG:
        intent_name = item["intent"]
        keywords = item.get("keywords", [])

        score = 0.0
        if _normalize_text(intent_name).replace("_", " ") in normalized_message:
            score = 0.98
        else:
            matched_keywords = [keyword for keyword in keywords if keyword in normalized_message]
            if matched_keywords:
                score = 0.9 if len(matched_keywords) > 1 else 0.82
            else:
                intent_words = _normalize_text(intent_name).replace("_", " ").split()
                if any(word in normalized_message for word in intent_words if len(word) > 2):
                    score = 0.65

        if score > best_score:
            best_intent = intent_name
            best_score = score

    if best_score < 0.5:
        return "none", best_score

    return best_intent, best_score


def resolve_intent_decision(user_message, model_intent=None, model_confidence=None, threshold=KNOWN_INTENT_THRESHOLD):
    normalized_intent = _normalize_text(model_intent)

    if not normalized_intent or normalized_intent == "none":
        return {
            "intent": "none",
            "confidence": 0.0,
            "state": "none",
            "candidate_intent": None,
        }

    confidence = model_confidence
    if confidence is None:
        confidence = infer_intent_confidence(user_message, model_intent)

    known_intents = {
        _normalize_text(item["intent"])
        for item in INTENT_CATALOG
    }

    if normalized_intent in known_intents and confidence >= threshold:
        return {
            "intent": model_intent,
            "confidence": confidence,
            "state": "known_intent",
            "candidate_intent": None,
        }

    return {
        "intent": "new_intent_candidate",
        "confidence": confidence,
        "state": "candidate_intent",
        "candidate_intent": model_intent,
    }