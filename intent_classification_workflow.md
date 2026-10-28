# Intent Classification and Confidence Workflow

This document explains, in simple language, how intent and intent confidence work in this project, and how `IncorrectIntentCount` is updated.

## 1. Goal

The chatbot should:

- understand what the user wants (intent)
- estimate how sure it is (intent confidence)
- save these values with each chat message
- track when the bot likely misunderstood the user (`IncorrectIntentCount`)

## 2. Main Files

- `chat_bot/intent_catalog.py`
- `chat_bot/Helper/llm_interface.py`
- `chat_bot/views.py`
- `chat_bot/models.py`

## 3. Where Intents Are Defined

In `chat_bot/intent_catalog.py`, `INTENT_CATALOG` contains allowed/known intents with keywords, for example:

- `Add_Patient`
- `Book_Appointment`
- `Cancel_Appointment`
- `Reschedule_Appointment`
- `Hand_Off_To_Human`

This file also contains helper methods used for fallback classification and confidence scoring.

## 4. How Intent Is Classified (Runtime Flow)

### Step A: User message arrives

In `chat_bot/views.py` (`chatbot_view`):

- user message is saved in chat history
- previous intent is loaded from Redis using key `intent_{session_id}`

### Step B: System tries to get model intent

There are 2 paths:

1. EVAA path (`isEvaa=True`)
- Parses structured JSON response
- Reads:
  - `UserIntent[0]` as model intent
  - `intent_confidence`

2. Non-EVAA path (`isEvaa=False`)
- Builds an intent-classifier prompt
- Calls `llm.get_intent(...)`

### Step C: `llm.get_intent(...)` behavior

In `chat_bot/Helper/llm_interface.py`:

- first tries OpenAI client
- if unavailable, tries Azure client
- if both are unavailable/fail, falls back to local catalog logic:
  - `infer_intent_from_message(...)`

This fallback guarantees we still get an intent result even if model clients fail.

## 5. How Confidence Is Calculated

### Model path

If LLM returns structured JSON, confidence comes from model output field:

- `intent_confidence` (0 to 1)

### Fallback path

If fallback is used (`intent_catalog.py`):

- strong direct match can be very high (up to `0.98`)
- keyword matches are high (`~0.82` to `0.90`)
- partial word matches are medium (`~0.65`)
- no good match returns `none` with low score

Also, helper `infer_intent_confidence(...)` can estimate confidence for a given intent/message pair.

## 6. Decision States (Known/Candidate/None)

After model/fallback result, `resolve_intent_decision(...)` decides final state:

- `known_intent`: intent is in catalog and confidence is above threshold (`KNOWN_INTENT_THRESHOLD = 0.75`)
- `candidate_intent`: possible new or not confident enough known intent
- `none`: no usable intent

Returned fields are:

- `intent`
- `confidence`
- `state`
- `candidate_intent`

## 7. Redis Storage Per Session

After decision, values are saved in Redis (in `chatbot_view`):

- `intent_{session_id}`
- `intent_confidence_{session_id}`
- `intent_state_{session_id}`
- `candidate_intent_{session_id}`

These keys are used later when sending chatbot messages to external API.

## 8. How `IncorrectIntentCount` Works

### Database field

In `chat_bot/models.py` (`UserProfile`):

- `incorrect_intent_count` (default `0`)

### Increment logic

In `chat_bot/views.py`:

- `looks_like_intent_correction(user_input)` checks if user text looks like correction, for example:
  - `no`
  - `that's wrong`
  - `wrong intent`
  - `you misunderstood`
- if correction-like message is detected and there was a previous intent, then:
  - `increment_incorrect_intent_count(session_id)` is called
  - DB count is incremented by 1

So, this counter increases when user likely says the bot misunderstood intent.

## 9. How Data Is Sent to `CB_SaveChat`

In `chat_bot/views.py` (`chat_sent` and `chat_recieved`), payload includes:

- `IncorrectIntentCount`
- `Intent`
- `IntentConfidence`
- `IntentState`
- `CandidateIntent`

This means each saved bot message can carry intent quality details along with normal chat content.

## 10. Simple End-to-End Example

User says: `I want to cancel my appointment`

- classifier predicts `Cancel_Appointment`
- confidence might be `0.95`
- decision becomes `known_intent`
- Redis is updated with intent values
- chatbot response is sent to `CB_SaveChat` with:
  - `Intent = Cancel_Appointment`
  - `IntentConfidence = 0.95`
  - `IntentState = known_intent`
  - `IncorrectIntentCount = current DB value`

If user later says `No, that's wrong`:

- correction detector triggers
- `incorrect_intent_count` increments in DB
- next payload includes updated `IncorrectIntentCount`

## 11. Important Notes

- Intent classification is resilient now: it works even when embeddings/model setup fails.
- Confidence is always available (model value or fallback estimate).
- `IncorrectIntentCount` is a behavior signal, not a model score.
- Candidate intents can be reviewed later to expand the intent catalog safely.
