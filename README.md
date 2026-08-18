# SINCET AI Agent — Phase 2

This version extends the original Flask + Firestore + Gemini chatbot to satisfy the Phase 2 requirements.

## Architecture

Browser (HTML/CSS/JS)
→ Firebase Authentication (email/password)
→ Flask on Render
→ Pandas file processing
→ Firestore user-scoped documents
→ Flask retrieves authorized context
→ Gemini API
→ Browser

Gemini never connects to Firestore directly.

## Implemented requirements

- CSV, XLS, XLSX and JSON upload
- Pandas parsing, validation and normalization
- Firestore storage under `users/{uid}/documents/{document_id}/rows/{row_id}`
- User-specific dataset list
- Firebase Authentication
- Flask verifies Firebase ID tokens
- No user-supplied UID is trusted for authorization
- Chat history stored under `users/{uid}/sessions/{session_id}/messages/{message_id}`
- User A cannot read User B's datasets or chats through backend routes
- New uploads are fetched on the next chat request, so changes appear in subsequent answers
- Gemini API key is backend-only
- Firebase Admin service-account credential is backend-only
- Render/Gunicorn deployment configuration
- Firestore client-side access disabled by rules

## Important security action

The supplied ZIP contained a Gemini API key and a Firebase service-account private key. Treat both as compromised.

1. Revoke/rotate the Gemini API key in Google AI Studio.
2. Delete/revoke the exposed Firebase service-account key and create a new one.
3. Never commit `.env` or `firebase-key.json`.
4. Put the new secrets in Render Environment Variables.
5. The included code uses `FIREBASE_SERVICE_ACCOUNT_JSON` so the service account does not need to be committed as a file.

## Local setup

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

Fill `.env` with:
- `GEMINI_API_KEY`
- `FIREBASE_WEB_API_KEY`
- `FIREBASE_SERVICE_ACCOUNT_JSON`

Enable Email/Password in Firebase Authentication.

Run:

```bash
python app.py
```

Open `http://127.0.0.1:5000`.

## Firebase

Create/keep the Firestore database in the Firebase project.

Enable:
- Authentication → Sign-in method → Email/Password
- Cloud Firestore

The Flask Admin SDK is the only Firestore data path used by this application.

## Render

Push the project to GitHub, then create a Render Web Service from the repository.

Build:
`pip install -r requirements.txt`

Start:
`gunicorn app:app`

Set the environment variables shown in `render.yaml`. Render supports environment variables/secrets specifically so credentials do not need to be committed to source control.

## Demonstration plan

Use two different browser profiles (for example Chrome normal + Chrome Incognito).

### User A
1. Create account A.
2. Upload `students_A.xlsx`.
3. Ask: `What is the average mark?`
4. Confirm only A's file appears in the sidebar.
5. Add/change A's dataset and upload the changed version.
6. Ask the same question again and show the new result.

### User B
1. Create account B.
2. Upload `students_B.xlsx`.
3. Ask a question about B's dataset.
4. Confirm only B's file appears.

### Isolation proof
- A's file list does not contain B's file.
- B's file list does not contain A's file.
- Chat sessions are stored beneath each verified UID.
- The backend never accepts a `uid` parameter for data access.
- All protected routes derive UID from the Firebase ID token.
- The chat endpoint retrieves Firestore data only from the verified UID.
- Client-side Firestore access is disabled.

## Firestore shape

```text
users/
  {uid}/
    documents/
      {document_id}
        filename
        rows
        columns
        column_names
        uploaded_at
        rows/
          00000000
          00000001
    sessions/
      {session_id}
        updated_at
        messages/
          {message_id}
            role
            content
            created_at
```
