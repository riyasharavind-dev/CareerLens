# Phase 2 requirement mapping

| Requirement | Implementation |
|---|---|
| CSV upload | `/api/files/upload` + Pandas `read_csv` |
| XLS/XLSX upload | Pandas `read_excel` + `xlrd`/`openpyxl` |
| JSON upload | `json.loads` + `pandas.json_normalize` |
| Validation | extension, empty file, columns, duplicate columns, row limit |
| Firestore integration | `users/{uid}/documents/{document_id}/rows/{row_id}` |
| Original file Storage | Optional; not required for the rubric |
| Retrieval before Gemini | Flask `build_user_dataset_context()` |
| Data changes reflected | Firestore is queried again for every chat request |
| Firebase Authentication | Email/password Firebase Auth REST endpoints |
| Authorization | Flask verifies Firebase ID token with Admin SDK |
| Data isolation | Every query starts from verified `uid`; no trusted client UID |
| Chat isolation | `users/{uid}/sessions/{session_id}/messages/{message_id}` |
| File-list isolation | `/api/files` is scoped to verified UID |
| Gemini secret | `GEMINI_API_KEY` environment variable |
| Firebase service account | `FIREBASE_SERVICE_ACCOUNT_JSON` environment variable |
| GitHub | Repository-ready project with `.gitignore` |
| Render | `render.yaml`, Gunicorn start command |
| HTTPS | Render Web Service provides deployed HTTPS endpoint |
| Multiple devices | Same deployed URL + Firebase accounts |
| Firestore client access | Denied in `firestore.rules` because Flask Admin SDK is used |
