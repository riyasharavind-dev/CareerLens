import json
import os
import re
import uuid
from datetime import datetime, timezone
from io import BytesIO

import pandas as pd
import requests
from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request
from firebase_admin import auth, firestore
from google import genai
from google.genai import types

load_dotenv()

from chatbot_config import SYSTEM_PROMPT
from firebase_config import db


# ============================================================
# CONFIGURATION
# ============================================================

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.6-flash")

FIREBASE_WEB_API_KEY = os.environ.get("FIREBASE_WEB_API_KEY")

PORT = int(os.environ.get("PORT", "5000"))

MAX_FILE_MB = int(os.environ.get("MAX_FILE_MB", "10"))
MAX_ROWS = int(os.environ.get("MAX_ROWS", "10000"))

# Smart dataset-context limits (see get_dataset_context):
# MAX_CONTEXT_ROWS is the total row budget across all attached documents.
# SAMPLE_ROW_LIMIT is the per-document cap when a dataset is large enough
# that we fall back to sampling + summary statistics instead of a full dump.
# MAX_CELL_CHARS truncates any single cell value so one huge text field
# can't blow up the prompt.
MAX_CONTEXT_ROWS = int(os.environ.get("MAX_CONTEXT_ROWS", "200"))
SAMPLE_ROW_LIMIT = int(os.environ.get("SAMPLE_ROW_LIMIT", "50"))
MAX_CELL_CHARS = int(os.environ.get("MAX_CELL_CHARS", "300"))

# Adaptive survey question-count bounds (see normalize_survey).
MIN_SURVEY_QUESTIONS = 2
MAX_SURVEY_QUESTIONS = 20

MAX_HISTORY_MESSAGES = int(os.environ.get("MAX_HISTORY_MESSAGES", "24"))
MAX_MEMORY_SESSIONS = int(os.environ.get("MAX_MEMORY_SESSIONS", "4"))
MAX_MEMORY_MESSAGES_PER_SESSION = int(
    os.environ.get("MAX_MEMORY_MESSAGES_PER_SESSION", "6")
)

ALLOWED_EXTENSIONS = {".csv", ".xls", ".xlsx", ".json"}

if not GEMINI_API_KEY:
    raise RuntimeError("GEMINI_API_KEY is not set.")

if not FIREBASE_WEB_API_KEY:
    raise RuntimeError("FIREBASE_WEB_API_KEY is not set.")

client = genai.Client(api_key=GEMINI_API_KEY)

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = MAX_FILE_MB * 1024 * 1024


# ============================================================
# CONSTANTS
# ============================================================

WELCOME_MESSAGE = (
    "Hi! I\u2019m CareerLens AI Assistant. \U0001F44B\n\n"
    "I\u2019m your career-focused AI assistant. "
    "I can help you explore career paths, understand "
    "skills and technologies, plan your learning journey, "
    "prepare for interviews, and make better career decisions.\n\n"
    "If I need more information to give you a useful "
    "recommendation, I\u2019ll ask a few focused questions "
    "instead of making assumptions.\n\n"
    "What would you like to work on today?"
)

SURVEY_INSTRUCTION = """
You are the reasoning layer of CareerLens.

CareerLens is a career-focused AI assistant.

Your job is NOT simply to answer every question immediately.

First understand the user's intent.

Then determine whether you have enough information to provide
a useful and personalized answer.

============================================================
WHEN TO USE A SURVEY
============================================================

Use a survey ONLY when the user's request depends on personal
context that is currently missing.

Examples:

"I want a career guidance"
"I don't know what career to choose"
"Which career is best for me?"
"Help me find the right career"
"What should I do after college?"

These may require clarification.

Do NOT use a survey for simple factual questions:

"What is Python?"
"What is machine learning?"
"Explain REST API"
"What is Git?"

These should receive direct answers.

============================================================
ADAPTIVE QUESTION COUNT
============================================================

The number of questions must depend on how much information
is missing. Possible counts: 2, 3, 4, 5, 6, 7, 8, 10, 12, 15, 20.

Do NOT automatically create 20 questions. Use the smallest
useful survey.

============================================================
QUESTION QUALITY
============================================================

Questions must be easy to answer. Prefer multiple choice,
multiple selection, short text, or scale. Avoid long paragraphs.
Only ask what is relevant to career direction.

============================================================
OTHER OPTION
============================================================

For choice questions, when useful, include an "Other" option.
The frontend will provide a text field for Other.

============================================================
SKIPPING
============================================================

Users are allowed to skip the survey. Never treat skipped
questions as facts.

============================================================
SURVEY OUTPUT
============================================================

Return ONLY valid JSON. Do not use markdown.

Schema:

{
  "need_survey": true,
  "confidence": 0.0,
  "reason": "short explanation",
  "answer": "",
  "survey": {
    "title": "A few quick questions",
    "description": "These will help me personalize the guidance.",
    "questions": [
      {
        "id": "q1",
        "text": "What best describes your current situation?",
        "type": "single",
        "required": false,
        "options": [
          "Student",
          "Recent graduate",
          "Working professional",
          "Career switcher",
          "Other"
        ]
      }
    ]
  }
}

If a survey is NOT required:

{
  "need_survey": false,
  "confidence": 0.95,
  "reason": "",
  "answer": "direct answer here",
  "survey": null
}

============================================================
IMPORTANT
============================================================

Never invent personal information about the user. Never assume
their education, skills, interests, salary, location or goals.
If the request is personalized and important information is
missing, prefer a short adaptive survey. The survey should feel
conversational, not like a formal government questionnaire.
"""


# ============================================================
# TIME HELPERS
# ============================================================

def now_iso():
    return datetime.now(timezone.utc).isoformat()


# ============================================================
# AUTHENTICATION
# ============================================================

def get_current_user():
    header = request.headers.get("Authorization", "")

    if not header.startswith("Bearer "):
        return None

    token = header.split(" ", 1)[1].strip()

    if not token:
        return None

    try:
        return auth.verify_id_token(token)
    except Exception as exc:
        print(f"[auth] invalid token: {exc}")
        return None


def require_user():
    user = get_current_user()

    if not user:
        return None, (
            jsonify({"error": "Authentication required."}),
            401,
        )

    return user, None


# ============================================================
# FIREBASE AUTH REST
# ============================================================

def firebase_auth_request(endpoint, payload):
    url = (
        "https://identitytoolkit.googleapis.com/v1/"
        f"accounts:{endpoint}?key={FIREBASE_WEB_API_KEY}"
    )

    try:
        response = requests.post(url, json=payload, timeout=15)

        try:
            data = response.json()
        except ValueError:
            return None, "Authentication service returned an invalid response."

    except requests.RequestException:
        return None, "Authentication service is unavailable."

    if response.status_code >= 400:
        message = data.get("error", {}).get("message", "Authentication failed.")

        friendly_messages = {
            "EMAIL_EXISTS": "An account with this email already exists.",
            "EMAIL_NOT_FOUND": "No account exists for this email.",
            "INVALID_PASSWORD": "Incorrect password.",
            "INVALID_LOGIN_CREDENTIALS": "Incorrect email or password.",
            "USER_DISABLED": "This account is disabled.",
            "WEAK_PASSWORD": "Password must contain at least 6 characters.",
        }

        friendly = friendly_messages.get(message, message.replace("_", " ").title())
        return None, friendly

    return data, None


# ============================================================
# BASIC ROUTES
# ============================================================

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/health")
def health():
    return jsonify({"status": "ok", "service": "CareerLens AI Assistant"})


# ============================================================
# FIRESTORE REFERENCES
# ============================================================

def user_ref(uid):
    return db.collection("users").document(uid)


def sessions_ref(uid):
    return user_ref(uid).collection("sessions")


def session_ref(uid, session_id):
    return sessions_ref(uid).document(session_id)


def messages_ref(uid, session_id):
    return session_ref(uid, session_id).collection("messages")


# ============================================================
# SIGNUP
# ============================================================

@app.route("/api/auth/signup", methods=["POST"])
def signup():
    payload = request.get_json(silent=True) or {}

    email = str(payload.get("email", "")).strip().lower()
    password = str(payload.get("password", ""))

    if not email or not password:
        return jsonify({"error": "Email and password are required."}), 400

    if len(password) < 6:
        return jsonify({"error": "Password must contain at least 6 characters."}), 400

    data, error = firebase_auth_request(
        "signUp",
        {"email": email, "password": password, "returnSecureToken": True},
    )

    if error:
        return jsonify({"error": error}), 400

    uid = data["localId"]

    try:
        user_ref(uid).set(
            {"email": email, "created_at": now_iso(), "last_login_at": now_iso()},
            merge=True,
        )
    except Exception as exc:
        print(f"[signup] Firestore error: {exc}")
        return jsonify(
            {"error": "Account created, but profile storage is unavailable."}
        ), 503

    return jsonify(
        {
            "idToken": data["idToken"],
            "refreshToken": data.get("refreshToken"),
            "uid": uid,
            "email": email,
        }
    )


# ============================================================
# LOGIN
# ============================================================

@app.route("/api/auth/login", methods=["POST"])
def login():
    payload = request.get_json(silent=True) or {}

    email = str(payload.get("email", "")).strip().lower()
    password = str(payload.get("password", ""))

    if not email or not password:
        return jsonify({"error": "Email and password are required."}), 400

    data, error = firebase_auth_request(
        "signInWithPassword",
        {"email": email, "password": password, "returnSecureToken": True},
    )

    if error:
        return jsonify({"error": error}), 401

    uid = data["localId"]

    try:
        user_ref(uid).set(
            {"email": email, "last_login_at": now_iso()},
            merge=True,
        )
    except Exception as exc:
        print(f"[login] Firestore error: {exc}")
        return jsonify(
            {"error": "Login succeeded, but profile storage is unavailable."}
        ), 503

    return jsonify(
        {
            "idToken": data["idToken"],
            "refreshToken": data.get("refreshToken"),
            "uid": uid,
            "email": email,
        }
    )


# ============================================================
# SESSION VALIDATION / TITLE
# ============================================================

def valid_session_id(session_id):
    if not session_id:
        return False

    if len(session_id) > 200:
        return False

    allowed = (
        "abcdefghijklmnopqrstuvwxyz"
        "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        "0123456789-_"
    )

    return all(char in allowed for char in session_id)


def make_session_title(message):
    cleaned = " ".join(str(message).strip().split())

    if not cleaned:
        return "New conversation"

    if len(cleaned) <= 42:
        return cleaned

    return cleaned[:42].rstrip() + "\u2026"


# ============================================================
# CREATE SESSION
# ============================================================

def create_session(uid, title="New conversation", include_greeting=True):
    session_id = uuid.uuid4().hex
    created_at = now_iso()

    session_data = {
        "title": title,
        "created_at": created_at,
        "updated_at": created_at,
        "message_count": 0,
        "owner_uid": uid,
        "attached_document_ids": [],
        "survey_state": None,
    }

    ref = session_ref(uid, session_id)
    ref.set(session_data)

    print("[FIRESTORE] SESSION CREATED:", session_id)

    if include_greeting:
        save_message(
            uid=uid,
            session_id=session_id,
            role="assistant",
            content=WELCOME_MESSAGE,
            message_type="greeting",
        )

        ref.update({"message_count": 1, "updated_at": created_at})

    return session_id


# ============================================================
# SAVE MESSAGE
# ============================================================

def save_message(uid, session_id, role, content, message_type="message", metadata=None):
    if not uid:
        raise ValueError("Missing user UID.")

    if not session_id:
        raise ValueError("Missing session ID.")

    if role not in {"user", "assistant"}:
        raise ValueError(f"Invalid message role: {role}")

    message_id = uuid.uuid4().hex
    created_at = now_iso()

    data = {
        "role": role,
        "content": str(content),
        "created_at": created_at,
        "type": message_type,
    }

    if metadata:
        data["metadata"] = metadata

    messages_ref(uid, session_id).document(message_id).set(data)

    print("[FIRESTORE] MESSAGE SAVED:", role, session_id, message_id)

    return message_id


# ============================================================
# LOAD CURRENT CHAT CONTEXT
# ============================================================

def get_current_session_context(uid, session_id):
    try:
        docs = messages_ref(uid, session_id).stream()
        messages = []

        for doc in docs:
            data = doc.to_dict() or {}
            role = data.get("role")
            content = data.get("content", "")

            if role not in {"user", "assistant"}:
                continue

            if not content:
                continue

            messages.append(
                {"role": role, "content": content, "created_at": data.get("created_at")}
            )

        messages.sort(key=lambda item: item.get("created_at") or "")

        if len(messages) > MAX_HISTORY_MESSAGES:
            messages = messages[-MAX_HISTORY_MESSAGES:]

        return [{"role": item["role"], "content": item["content"]} for item in messages]

    except Exception as exc:
        print("[FIRESTORE] CONTEXT ERROR:", repr(exc))
        return []


# ============================================================
# CROSS-CHAT MEMORY
# ============================================================

def get_cross_chat_memory(uid, current_session_id):
    memory = []

    try:
        session_docs = sessions_ref(uid).stream()
        candidates = []

        for session_doc in session_docs:
            if session_doc.id == current_session_id:
                continue

            data = session_doc.to_dict() or {}

            candidates.append(
                {
                    "id": session_doc.id,
                    "title": data.get("title", "Previous conversation"),
                    "sort_key": data.get("updated_at") or data.get("created_at") or "",
                }
            )

        candidates.sort(key=lambda item: item["sort_key"], reverse=True)
        candidates = candidates[:MAX_MEMORY_SESSIONS]

        for candidate in candidates:
            message_docs = messages_ref(uid, candidate["id"]).stream()
            session_messages = []

            for message_doc in message_docs:
                data = message_doc.to_dict() or {}
                role = data.get("role")
                content = data.get("content", "")

                if role in {"user", "assistant"} and content:
                    session_messages.append(
                        {
                            "role": role,
                            "content": content,
                            "created_at": data.get("created_at"),
                        }
                    )

            session_messages.sort(key=lambda item: item.get("created_at") or "")

            if len(session_messages) > MAX_MEMORY_MESSAGES_PER_SESSION:
                session_messages = session_messages[-MAX_MEMORY_MESSAGES_PER_SESSION:]

            if session_messages:
                memory.append(
                    {
                        "title": candidate["title"],
                        "messages": [
                            {"role": item["role"], "content": item["content"]}
                            for item in session_messages
                        ],
                    }
                )

    except Exception as exc:
        print("[FIRESTORE] MEMORY ERROR:", repr(exc))

    return memory


# ============================================================
# BUILD CONVERSATION CONTEXT
# ============================================================

def build_conversation_context(current_messages, previous_memory):
    parts = []

    if previous_memory:
        parts.append("LONG-TERM USER CONTEXT FROM PREVIOUS CAREERLENS CHATS:\n")

        for conversation in previous_memory:
            parts.append(f"\nPrevious chat: {conversation['title']}\n")

            for message in conversation["messages"]:
                parts.append(f"{message['role'].upper()}: {message['content']}\n")

    if current_messages:
        parts.append("\nCURRENT CONVERSATION:\n")

        for message in current_messages:
            parts.append(f"{message['role'].upper()}: {message['content']}\n")

    return "\n".join(parts)


# ============================================================
# PARSE GEMINI JSON
# ============================================================

def parse_json_response(text):
    if not text:
        raise ValueError("Gemini returned an empty response.")

    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)

    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")

        if start >= 0 and end > start:
            candidate = cleaned[start:end + 1]
            return json.loads(candidate)

        raise


# ============================================================
# NORMALIZE SURVEY
# ============================================================

def normalize_survey(survey):
    if not isinstance(survey, dict):
        return None

    questions = survey.get("questions", [])

    if not isinstance(questions, list):
        return None

    questions = questions[:MAX_SURVEY_QUESTIONS]
    normalized = []

    for index, question in enumerate(questions, start=1):
        if not isinstance(question, dict):
            continue

        text = str(question.get("text", "")).strip()

        if not text:
            continue

        question_type = str(question.get("type", "single")).lower()
        allowed_types = {"single", "multi", "text", "scale"}

        if question_type not in allowed_types:
            question_type = "single"

        options = question.get("options", [])

        if not isinstance(options, list):
            options = []

        options = [str(option).strip() for option in options if str(option).strip()][:10]

        normalized.append(
            {
                "id": str(question.get("id", f"q{index}")),
                "text": text,
                "type": question_type,
                "required": bool(question.get("required", False)),
                "options": options,
            }
        )

    # Enforce the intended adaptive range. A "survey" of 0-1 questions isn't
    # a real clarification step, so we reject it here rather than let it
    # through and have the frontend render a single lonely question.
    if len(normalized) < MIN_SURVEY_QUESTIONS:
        return None

    return {
        "title": str(survey.get("title", "A few quick questions")),
        "description": str(
            survey.get(
                "description",
                "These will help me understand your situation better.",
            )
        ),
        "questions": normalized,
    }


# ============================================================
# SURVEY ANALYSIS
# ============================================================

def analyze_query(message, conversation_context, dataset_context):
    prompt = f"""
{SURVEY_INSTRUCTION}

============================================================
CURRENT USER CONTEXT
============================================================

{conversation_context}

============================================================
AUTHORIZED DATA
============================================================

{dataset_context or "No uploaded dataset is attached."}

============================================================
CURRENT USER MESSAGE
============================================================

{message}

Now decide whether CareerLens should:

1. answer directly
OR
2. ask an adaptive survey.

Return valid JSON only.
"""

    response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            temperature=0.2,
            max_output_tokens=6000,
            # Ask Gemini's structured-output mode for JSON directly instead
            # of just hoping it follows the "return only JSON" instruction.
            # parse_json_response() is kept as a defensive fallback in case
            # the SDK/model still wraps the output in markdown fences.
            response_mime_type="application/json",
        ),
    )

    raw = response.text if response and response.text else ""

    try:
        result = parse_json_response(raw)
    except Exception as exc:
        print("[SURVEY] JSON PARSE ERROR:", repr(exc))
        return {
            "need_survey": False,
            "confidence": 0.5,
            "reason": "",
            "answer": "",
            "survey": None,
        }

    need_survey = bool(result.get("need_survey", False))
    survey = normalize_survey(result.get("survey"))

    if need_survey and survey and survey["questions"]:
        return {
            "need_survey": True,
            "confidence": float(result.get("confidence", 0.5)),
            "reason": str(result.get("reason", "")),
            "answer": "",
            "survey": survey,
        }

    return {
        "need_survey": False,
        "confidence": float(result.get("confidence", 0.8)),
        "reason": str(result.get("reason", "")),
        "answer": str(result.get("answer", "")),
        "survey": None,
    }


# ============================================================
# GENERATE FINAL CAREER RESPONSE
# ============================================================

def generate_final_response(message, conversation_context, dataset_context):
    prompt = f"""
You are CareerLens AI Assistant.

Your job is to provide a useful career-focused answer.

Use:

1. Current conversation
2. Relevant previous CareerLens conversations
3. Authorized career dataset
4. Current user request

Do not invent personal information.

If the user has provided survey answers, treat them
as additional context.

If enough information is available, give the answer now.

Do not ask another survey unless absolutely necessary.

Be practical, personalized and clear.

============================================================
CONTEXT
============================================================

{conversation_context}

============================================================
AUTHORIZED DATASET
============================================================

{dataset_context or "No dataset attached."}

============================================================
CURRENT REQUEST
============================================================

{message}

Answer the user now.
"""

    response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            temperature=0.7,
            max_output_tokens=4096,
        ),
    )

    reply = (response.text if response and response.text else "").strip()

    if not reply:
        raise RuntimeError("Gemini returned an empty response.")

    return reply


# ============================================================
# SESSION LIST
# ============================================================

@app.route("/api/sessions", methods=["GET"])
def list_sessions():
    user, error = require_user()

    if error:
        return error

    uid = user["uid"]

    try:
        session_docs = sessions_ref(uid).stream()
        sessions = []

        for doc in session_docs:
            data = doc.to_dict() or {}

            sessions.append(
                {
                    "id": doc.id,
                    "title": data.get("title", "Conversation"),
                    "created_at": data.get("created_at"),
                    "updated_at": data.get("updated_at"),
                    "message_count": data.get("message_count", 0),
                    "attached_document_ids": data.get("attached_document_ids", []),
                }
            )

        sessions.sort(
            key=lambda item: item.get("updated_at") or item.get("created_at") or "",
            reverse=True,
        )

        return jsonify({"sessions": sessions[:100]})

    except Exception as exc:
        print("[FIRESTORE] SESSION LIST ERROR:", repr(exc))
        return jsonify({"error": "Could not load chat history."}), 503


# ============================================================
# CREATE NEW SESSION
# ============================================================

@app.route("/api/sessions", methods=["POST"])
def new_session():
    user, error = require_user()

    if error:
        return error

    uid = user["uid"]

    try:
        session_id = create_session(uid=uid, title="New conversation", include_greeting=True)

        return jsonify(
            {
                "session_id": session_id,
                "title": "New conversation",
                "messages": [
                    {"role": "assistant", "content": WELCOME_MESSAGE, "type": "greeting"}
                ],
            }
        ), 201

    except Exception as exc:
        print("[FIRESTORE] CREATE SESSION ERROR:", repr(exc))
        return jsonify({"error": "Could not create a new conversation."}), 503


# ============================================================
# GET SESSION
# ============================================================

@app.route("/api/sessions/<session_id>", methods=["GET"])
def get_session(session_id):
    user, error = require_user()

    if error:
        return error

    if not valid_session_id(session_id):
        return jsonify({"error": "Invalid session ID."}), 400

    uid = user["uid"]

    try:
        ref = session_ref(uid, session_id)
        snapshot = ref.get()

        if not snapshot.exists:
            return jsonify({"error": "Conversation not found."}), 404

        session_data = snapshot.to_dict() or {}
        docs = ref.collection("messages").stream()

        messages = []

        for doc in docs:
            data = doc.to_dict() or {}
            role = data.get("role")
            content = data.get("content", "")

            if role not in {"user", "assistant"}:
                continue

            if not content:
                continue

            messages.append(
                {
                    "id": doc.id,
                    "role": role,
                    "content": content,
                    "created_at": data.get("created_at"),
                    "type": data.get("type", "message"),
                    "metadata": data.get("metadata"),
                }
            )

        messages.sort(key=lambda item: item.get("created_at") or "")

        if len(messages) > MAX_HISTORY_MESSAGES:
            messages = messages[-MAX_HISTORY_MESSAGES:]

        return jsonify(
            {
                "session": {
                    "id": session_id,
                    "title": session_data.get("title", "Conversation"),
                    "created_at": session_data.get("created_at"),
                    "updated_at": session_data.get("updated_at"),
                    "message_count": session_data.get("message_count", len(messages)),
                    "attached_document_ids": session_data.get(
                        "attached_document_ids", []
                    ),
                    "survey_state": session_data.get("survey_state"),
                },
                "messages": messages,
            }
        )

    except Exception as exc:
        print("[FIRESTORE] LOAD CONVERSATION ERROR:", repr(exc))
        return jsonify({"error": "Could not load conversation."}), 503


# ============================================================
# FILE PARSER
# ============================================================

def parse_uploaded_file(file_storage):
    filename = os.path.basename(file_storage.filename or "")
    ext = os.path.splitext(filename)[1].lower()

    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError("Only CSV, XLS, XLSX and JSON files are allowed.")

    raw = file_storage.read()

    if not raw:
        raise ValueError("The uploaded file is empty.")

    if ext == ".csv":
        try:
            df = pd.read_csv(BytesIO(raw))
        except Exception as exc:
            raise ValueError(f"Could not read CSV file: {exc}")

    elif ext in {".xls", ".xlsx"}:
        try:
            df = pd.read_excel(BytesIO(raw))
        except Exception as exc:
            raise ValueError(f"Could not read Excel file: {exc}")

    else:
        try:
            data = json.loads(raw.decode("utf-8"))
        except UnicodeDecodeError:
            raise ValueError("JSON file must use UTF-8 encoding.")
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON file: {exc}")

        if isinstance(data, list):
            df = pd.json_normalize(data)
        elif isinstance(data, dict):
            df = pd.json_normalize(data)
        else:
            raise ValueError("JSON must contain an object or array of objects.")

    if df.empty:
        raise ValueError("The file contains no data rows.")

    if len(df) > MAX_ROWS:
        raise ValueError(f"File contains {len(df):,} rows. The limit is {MAX_ROWS:,} rows.")

    if len(df.columns) == 0:
        raise ValueError("The file has no columns.")

    df.columns = [str(column).strip() for column in df.columns]

    if any(not column for column in df.columns):
        raise ValueError("Column names cannot be empty.")

    if len(set(df.columns)) != len(df.columns):
        raise ValueError("Column names must be unique.")

    records = []

    for record in df.to_dict(orient="records"):
        cleaned = {}

        for key, value in record.items():
            if isinstance(value, (dict, list)):
                cleaned[key] = json.loads(
                    json.dumps(value, ensure_ascii=False, default=str)
                )
                continue

            try:
                missing = bool(pd.isna(value))
            except (TypeError, ValueError):
                missing = False

            if missing:
                cleaned[key] = None
            elif hasattr(value, "item"):
                cleaned[key] = value.item()
            elif hasattr(value, "isoformat") and not isinstance(value, str):
                cleaned[key] = value.isoformat()
            else:
                cleaned[key] = value

        records.append(cleaned)

    return filename, ext, df, records


# ============================================================
# WRITE DATASET ROWS
# ============================================================

def write_rows(document_ref, records):
    rows_ref = document_ref.collection("rows")

    for start in range(0, len(records), 450):
        batch = db.batch()
        chunk = records[start:start + 450]

        for index, row in enumerate(chunk, start=start):
            batch.set(rows_ref.document(f"{index:08d}"), row)

        batch.commit()


# ============================================================
# LIST FILES
# ============================================================

@app.route("/api/files", methods=["GET"])
def list_files():
    user, error = require_user()

    if error:
        return error

    uid = user["uid"]

    try:
        docs = user_ref(uid).collection("documents").stream()
        result = []

        for doc in docs:
            data = doc.to_dict() or {}

            result.append(
                {
                    "id": doc.id,
                    "filename": data.get("filename", doc.id),
                    "rows": data.get("rows", 0),
                    "columns": data.get("columns", 0),
                    "uploaded_at": data.get("uploaded_at"),
                }
            )

        result.sort(key=lambda item: item.get("uploaded_at") or "", reverse=True)

        return jsonify({"files": result})

    except Exception as exc:
        print("[FILES] LIST ERROR:", repr(exc))
        return jsonify({"error": "Could not load your datasets."}), 503


# ============================================================
# UPLOAD FILE
# ============================================================

@app.route("/api/files/upload", methods=["POST"])
def upload_file():
    user, error = require_user()

    if error:
        return error

    if "file" not in request.files:
        return jsonify({"error": "No file was attached."}), 400

    try:
        filename, ext, df, records = parse_uploaded_file(request.files["file"])

        uid = user["uid"]
        document_id = uuid.uuid4().hex

        doc_ref = user_ref(uid).collection("documents").document(document_id)

        metadata = {
            "filename": filename,
            "extension": ext,
            "rows": len(records),
            "columns": len(df.columns),
            "column_names": list(df.columns),
            "uploaded_at": now_iso(),
            "owner_uid": uid,
        }

        doc_ref.set(metadata)
        write_rows(doc_ref, records)

        session_id = str(request.form.get("session_id", "")).strip()

        if valid_session_id(session_id):
            session = session_ref(uid, session_id).get()

            if session.exists:
                session_ref(uid, session_id).set(
                    {
                        "attached_document_ids": firestore.ArrayUnion([document_id]),
                        "updated_at": now_iso(),
                    },
                    merge=True,
                )

        return jsonify(
            {
                "message": "File processed and stored.",
                "document": {"id": document_id, **metadata},
            }
        )

    except Exception as exc:
        print("[UPLOAD] ERROR:", repr(exc))
        return jsonify({"error": str(exc)}), 400


# ============================================================
# DELETE FILE
# ============================================================

@app.route("/api/files/<document_id>", methods=["DELETE"])
def delete_file(document_id):
    user, error = require_user()

    if error:
        return error

    if not document_id:
        return jsonify({"error": "Invalid dataset ID."}), 400

    uid = user["uid"]
    doc_ref = user_ref(uid).collection("documents").document(document_id)

    try:
        snapshot = doc_ref.get()

        if not snapshot.exists:
            return jsonify({"error": "Dataset not found."}), 404

        row_docs = doc_ref.collection("rows").stream()
        batch = db.batch()
        count = 0

        for row_doc in row_docs:
            batch.delete(row_doc.reference)
            count += 1

            if count >= 450:
                batch.commit()
                batch = db.batch()
                count = 0

        if count:
            batch.commit()

        doc_ref.delete()

        return jsonify({"message": "Dataset deleted."})

    except Exception as exc:
        print("[FILES] DELETE ERROR:", repr(exc))
        return jsonify({"error": "Could not delete dataset."}), 503


# ============================================================
# DATASET CONTEXT
# ============================================================

def truncate_cell(value):
    """Cap a single cell's string form so one huge field can't blow up
    the prompt. Non-string values are left as-is (numbers, bools, None)."""

    if isinstance(value, str) and len(value) > MAX_CELL_CHARS:
        return value[:MAX_CELL_CHARS] + "\u2026(truncated)"

    return value


def truncate_row(row):
    return {key: truncate_cell(value) for key, value in row.items()}


def summarize_columns(rows, columns):
    """Cheap column-level summary (used only when a dataset is too large
    to sample meaningfully) so Gemini still gets a sense of the shape of
    the data without every row being dumped into the prompt."""

    if not rows:
        return {}

    try:
        df = pd.DataFrame(rows)
    except Exception:
        return {}

    summary = {}

    for column in columns:
        if column not in df.columns:
            continue

        series = df[column].dropna()

        if series.empty:
            summary[column] = {"non_null_count": 0}
            continue

        if pd.api.types.is_numeric_dtype(series):
            summary[column] = {
                "type": "numeric",
                "min": truncate_cell(series.min()),
                "max": truncate_cell(series.max()),
                "mean": round(float(series.mean()), 2),
                "non_null_count": int(series.count()),
            }
        else:
            top_values = series.astype(str).value_counts().head(5)
            summary[column] = {
                "type": "categorical",
                "top_values": {
                    truncate_cell(str(value)): int(count)
                    for value, count in top_values.items()
                },
                "non_null_count": int(series.count()),
            }

    return summary


def get_dataset_context(uid, document_ids):
    """Build the dataset portion of the model prompt.

    Small datasets are included in full (bounded by MAX_CONTEXT_ROWS across
    all attached documents). Large datasets fall back to a bounded sample
    plus lightweight column statistics instead of dumping every row, since
    that would otherwise scale the prompt size with the dataset size.
    """

    if not isinstance(document_ids, list) or not document_ids:
        return ""

    context_parts = []
    total_rows_used = 0

    for document_id in document_ids:
        if not isinstance(document_id, str) or not document_id:
            continue

        doc_ref = user_ref(uid).collection("documents").document(document_id)
        snapshot = doc_ref.get()

        if not snapshot.exists:
            continue

        metadata = snapshot.to_dict() or {}
        filename = metadata.get("filename", document_id)
        columns = metadata.get("column_names", [])
        total_dataset_rows = int(metadata.get("rows", 0))

        remaining_budget = MAX_CONTEXT_ROWS - total_rows_used

        if remaining_budget <= 0:
            context_parts.append(
                f"\n(Skipped dataset '{filename}': context row budget already used.)\n"
            )
            continue

        sample_size = min(remaining_budget, SAMPLE_ROW_LIMIT)
        row_docs = doc_ref.collection("rows").limit(sample_size).stream()
        rows = [truncate_row(row_doc.to_dict() or {}) for row_doc in row_docs]

        if not rows:
            continue

        total_rows_used += len(rows)
        is_sampled = total_dataset_rows > len(rows)

        if is_sampled:
            column_summary = summarize_columns(rows, columns)

            context_parts.append(
                "\nAUTHORIZED DATASET (SAMPLED)\n"
                f"Filename: {filename}\n"
                f"Columns: {columns}\n"
                f"Total rows in dataset: {total_dataset_rows}\n"
                f"Sample rows shown below: {len(rows)}\n"
                "COLUMN SUMMARY (computed from the sample, not the full "
                "dataset):\n"
                f"{json.dumps(column_summary, ensure_ascii=False, default=str)}\n"
                "SAMPLE DATA:\n"
                f"{json.dumps(rows, ensure_ascii=False, default=str)}\n"
                "NOTE: This is a sample, not the complete dataset. Do not "
                "state exact totals, sums, or counts as if they were "
                "computed over the full dataset \u2014 describe them as "
                "estimates based on a sample, or ask the user to narrow "
                "the request if precise row-level analysis is required.\n"
            )
        else:
            context_parts.append(
                "\nAUTHORIZED DATASET\n"
                f"Filename: {filename}\n"
                f"Columns: {columns}\n"
                f"Rows supplied: {len(rows)}\n"
                "DATA:\n"
                f"{json.dumps(rows, ensure_ascii=False, default=str)}\n"
            )

    return "\n".join(context_parts)


# ============================================================
# CHAT
# ============================================================

@app.route("/api/chat", methods=["POST"])
def chat():
    user, error = require_user()

    if error:
        return error

    uid = user["uid"]
    payload = request.get_json(silent=True) or {}

    message = str(payload.get("message", "")).strip()
    session_id = str(payload.get("session_id", "")).strip()
    document_ids = payload.get("document_ids", [])

    if not isinstance(document_ids, list):
        document_ids = []

    if not message:
        return jsonify({"error": "Message cannot be empty."}), 400

    if len(message) > 12000:
        return jsonify({"error": "Message is too long."}), 400

    # --------------------------------------------------------
    # SESSION
    # --------------------------------------------------------

    if not valid_session_id(session_id):
        session_id = create_session(
            uid=uid,
            title=make_session_title(message),
            include_greeting=True,
        )

    current_session_ref = session_ref(uid, session_id)
    session_snapshot = current_session_ref.get()

    if not session_snapshot.exists:
        return jsonify({"error": "Conversation no longer exists."}), 404

    session_data = session_snapshot.to_dict() or {}

    # --------------------------------------------------------
    # AUTHORIZE DOCUMENTS
    # --------------------------------------------------------

    authorized_document_ids = []

    for document_id in document_ids:
        if not isinstance(document_id, str):
            continue

        document_ref = user_ref(uid).collection("documents").document(document_id.strip())

        if document_ref.get().exists:
            authorized_document_ids.append(document_id.strip())

    current_session_ref.set(
        {"attached_document_ids": authorized_document_ids, "updated_at": now_iso()},
        merge=True,
    )

    # --------------------------------------------------------
    # CURRENT + CROSS CHAT CONTEXT
    # --------------------------------------------------------

    current_messages = get_current_session_context(uid, session_id)
    previous_memory = get_cross_chat_memory(uid, session_id)
    conversation_context = build_conversation_context(current_messages, previous_memory)
    dataset_context = get_dataset_context(uid, authorized_document_ids)

    # --------------------------------------------------------
    # SAVE USER MESSAGE
    # --------------------------------------------------------

    try:
        user_message_id = save_message(
            uid=uid,
            session_id=session_id,
            role="user",
            content=message,
            message_type="message",
        )
    except Exception as exc:
        print("[FIRESTORE] USER MESSAGE SAVE FAILED:", repr(exc))
        return jsonify(
            {"error": "Your message could not be saved. Please try again."}
        ), 503

    # --------------------------------------------------------
    # DETERMINE WHETHER SURVEY IS NEEDED
    # --------------------------------------------------------

    try:
        analysis = analyze_query(
            message=message,
            conversation_context=conversation_context,
            dataset_context=dataset_context,
        )
    except Exception as exc:
        print("[SURVEY] ANALYSIS ERROR:", repr(exc))
        analysis = {
            "need_survey": False,
            "confidence": 0.5,
            "reason": "",
            "answer": "",
            "survey": None,
        }

    # --------------------------------------------------------
    # SURVEY REQUIRED
    # --------------------------------------------------------

    if analysis.get("need_survey") and analysis.get("survey"):
        survey = analysis["survey"]

        current_session_ref.set(
            {
                "survey_state": {
                    "status": "active",
                    "created_at": now_iso(),
                    "question_count": len(survey["questions"]),
                    "survey": survey,
                },
                "updated_at": now_iso(),
            },
            merge=True,
        )

        save_message(
            uid=uid,
            session_id=session_id,
            role="assistant",
            content=(
                analysis.get("reason")
                or survey.get("description", "I need a little more context.")
            ),
            message_type="survey",
            metadata={
                "survey": survey,
                "confidence": analysis.get("confidence", 0.5),
            },
        )

        old_count = int(session_data.get("message_count", 0))
        was_new = session_data.get("title") == "New conversation"
        new_title = make_session_title(message) if was_new else session_data.get(
            "title", "Conversation"
        )

        current_session_ref.set(
            {
                "title": new_title,
                "updated_at": now_iso(),
                "message_count": old_count + 1,
            },
            merge=True,
        )

        return jsonify(
            {
                "reply": "",
                "session_id": session_id,
                "title": new_title,
                "saved": True,
                "need_survey": True,
                "survey": survey,
                "confidence": analysis.get("confidence", 0.5),
                "reason": analysis.get("reason", ""),
            }
        )

    # --------------------------------------------------------
    # DIRECT ANSWER
    # --------------------------------------------------------

    try:
        direct_answer = analysis.get("answer", "").strip()

        if direct_answer:
            reply = direct_answer
        else:
            reply = generate_final_response(
                message=message,
                conversation_context=conversation_context,
                dataset_context=dataset_context,
            )

    except Exception as exc:
        print("[CHAT] Gemini error:", repr(exc))
        return jsonify(
            {"error": "CareerLens could not generate a response right now. Please try again."}
        ), 502

    # --------------------------------------------------------
    # SAVE ASSISTANT RESPONSE
    # --------------------------------------------------------

    try:
        assistant_message_id = save_message(
            uid=uid,
            session_id=session_id,
            role="assistant",
            content=reply,
            message_type="message",
        )
    except Exception as exc:
        print("[FIRESTORE] ASSISTANT SAVE FAILED:", repr(exc))
        return jsonify(
            {"error": "The response was generated, but could not be saved."}
        ), 503

    # --------------------------------------------------------
    # UPDATE SESSION
    # --------------------------------------------------------

    old_count = int(session_data.get("message_count", 0))
    old_title = session_data.get("title", "New conversation")
    new_title = make_session_title(message) if old_title == "New conversation" else old_title

    current_session_ref.set(
        {
            "title": new_title,
            "updated_at": now_iso(),
            "message_count": old_count + 2,
            "attached_document_ids": authorized_document_ids,
            "survey_state": None,
        },
        merge=True,
    )

    print(
        "[FIRESTORE] CHAT COMPLETE",
        session_id,
        user_message_id,
        assistant_message_id,
    )

    return jsonify(
        {
            "reply": reply,
            "session_id": session_id,
            "title": new_title,
            "saved": True,
            "need_survey": False,
            "survey": None,
        }
    )


# ============================================================
# SUBMIT SURVEY
# ============================================================

@app.route("/api/survey/submit", methods=["POST"])
def submit_survey():
    user, error = require_user()

    if error:
        return error

    uid = user["uid"]
    payload = request.get_json(silent=True) or {}

    session_id = str(payload.get("session_id", "")).strip()
    answers = payload.get("answers", [])
    skipped = bool(payload.get("skipped", False))

    if not valid_session_id(session_id):
        return jsonify({"error": "Invalid conversation."}), 400

    if not isinstance(answers, list):
        answers = []

    session_ref_obj = session_ref(uid, session_id)
    snapshot = session_ref_obj.get()

    if not snapshot.exists:
        return jsonify({"error": "Conversation not found."}), 404

    session_data = snapshot.to_dict() or {}

    # --------------------------------------------------------
    # SAVE SURVEY ANSWERS
    # --------------------------------------------------------

    if skipped:
        survey_answer_text = "SURVEY SKIPPED."
    else:
        lines = [
            f"{item.get('question', 'Question')}: {item.get('answer', '')}"
            for item in answers
            if isinstance(item, dict)
        ]
        survey_answer_text = "CAREERLENS SURVEY ANSWERS:\n" + "\n".join(lines)

    save_message(
        uid=uid,
        session_id=session_id,
        role="user",
        content=survey_answer_text,
        message_type="survey_answer",
        metadata={"answers": answers, "skipped": skipped},
    )

    # --------------------------------------------------------
    # CLEAR ACTIVE SURVEY
    # --------------------------------------------------------

    session_ref_obj.set({"survey_state": None, "updated_at": now_iso()}, merge=True)

    # --------------------------------------------------------
    # REBUILD CONTEXT INCLUDING ANSWERS
    # --------------------------------------------------------

    current_messages = get_current_session_context(uid, session_id)
    previous_memory = get_cross_chat_memory(uid, session_id)
    conversation_context = build_conversation_context(current_messages, previous_memory)

    document_ids = session_data.get("attached_document_ids", [])
    dataset_context = get_dataset_context(uid, document_ids)

    # --------------------------------------------------------
    # GENERATE FINAL PERSONALIZED RESPONSE
    # --------------------------------------------------------

    try:
        if skipped:
            user_instruction = (
                "The user skipped the clarification survey. "
                "Use the available context only. "
                "Do not assume missing personal facts."
            )
        else:
            user_instruction = (
                "The user completed the adaptive survey. "
                "Use those answers as important career context "
                "and now provide the personalized career guidance."
            )

        final_request = (
            f"{user_instruction}\n\n"
            "Now respond naturally to the user's original "
            "career request using the complete conversation."
        )

        reply = generate_final_response(
            message=final_request,
            conversation_context=conversation_context,
            dataset_context=dataset_context,
        )

    except Exception as exc:
        print("[SURVEY] FINAL RESPONSE ERROR:", repr(exc))
        return jsonify(
            {"error": "CareerLens could not generate the final personalized response."}
        ), 502

    # --------------------------------------------------------
    # SAVE FINAL ASSISTANT RESPONSE
    # --------------------------------------------------------

    save_message(
        uid=uid,
        session_id=session_id,
        role="assistant",
        content=reply,
        message_type="survey_result",
    )

    # --------------------------------------------------------
    # UPDATE SESSION COUNT
    # --------------------------------------------------------

    old_count = int(session_data.get("message_count", 0))

    session_ref_obj.set(
        {"message_count": old_count + 2, "updated_at": now_iso()},
        merge=True,
    )

    return jsonify(
        {
            "reply": reply,
            "session_id": session_id,
            "saved": True,
            "survey_completed": not skipped,
        }
    )


# ============================================================
# RUN
# ============================================================

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=PORT, debug=True)