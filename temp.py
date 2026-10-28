from chat_bot.intent_catalog import infer_intent_from_message, resolve_intent_decision

message = "I want to cancel an appointment"

intent, confidence = infer_intent_from_message(message)
decision = resolve_intent_decision(message, model_intent=intent, model_confidence=confidence)

print("message:", message)
print("intent:", intent)
print("confidence:", confidence)
print("decision:", decision)