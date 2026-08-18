# CareerLens

## AI-Powered Career Assistant

CareerLens is an AI-powered career guidance assistant designed to help users explore career options, understand career paths, analyze career-related information, and make better career decisions.

The system combines conversational AI with Firebase Authentication, Cloud Firestore, Pandas-based file processing, and the Gemini API.

CareerLens is designed to work as a personalized career assistant rather than a chatbot that only responds to fixed questions or uploaded datasets.

---

## Overview

CareerLens can:

- Answer general career-related questions.
- Provide career-path guidance.
- Understand the user's requirements through contextual questions when additional information is needed.
- Analyze uploaded career-related datasets.
- Accept CSV, XLS, XLSX, and JSON files.
- Process uploaded files using Pandas.
- Store structured user data in Cloud Firestore.
- Retrieve authorized user data when required.
- Maintain user-specific chat history.
- Maintain user-specific uploaded datasets.
- Keep different users' data isolated.
- Use Gemini for natural-language reasoning and responses.
- Run locally using a Python virtual environment.
- Deploy as a Flask application on Render.
- Allow multiple users to access the same deployed application.

---

# Main Idea

CareerLens follows a simple principle:

> The assistant should answer directly when it has enough information and ask focused questions only when additional context is necessary.

For example:

### User

```text
I want a career path.

CareerLens should not immediately assume that the user wants an engineering career.

Instead, it can ask:

Sure. Which area are you interested in?


1. Engineering
2. Medicine
3. Business
4. Government
5. Design
6. Research
7. IT / Software
8. I'm not sure

After understanding the user's requirement, CareerLens can prepare a more personalized response.

Key Features
1. Conversational Career Guidance

CareerLens can answer general career questions without requiring a file upload.

Examples:

What is the difference between AI and Data Science?


How can I become a software engineer?


What skills are required for a data analyst?


What career options are available after engineering?


Which technologies should I learn for AI?


How can I prepare for a product-based company?

The uploaded dataset is therefore an optional knowledge source, not a requirement for every conversation.

2. Adaptive Career Survey

CareerLens can ask additional questions when the user's request requires more information.

The assistant can collect relevant context such as:

Education
Current course
Skills
Interests
Career goals
Preferred industry
Experience
Location preference
Higher-study preference
Job preference
Salary expectations
Technical interests

The assistant should avoid asking unnecessary questions.

The goal is:

User requirement
        ↓
Does CareerLens have enough context?
        ↓
   ┌────┴────┐
   │         │
  YES        NO
   │         │
Answer    Ask focused questions
              ↓
       Understand requirement
              ↓
        Generate answer
3. Contextual Memory

CareerLens maintains relevant conversation context so that the assistant does not need to repeatedly ask the same questions.

For example:

User:
I am studying B.Tech AI & Data Science.


CareerLens:
Great. What area are you interested in?


User:
AI engineering.


CareerLens:
...

Later:

User:
Which skills should I learn first?

CareerLens can use the previously available context instead of treating the user as completely new.

4. Chat History

CareerLens maintains user-specific conversation history.

The intended structure is:

users/{user_id}/chats/{chat_id}

Each conversation can contain:

Chat title
Messages
User messages
Assistant responses
Creation time
Updated time
Relevant context

Example:

users
 └── user_id
      └── chats
           ├── chat_001
           ├── chat_002
           └── chat_003

A user's chat history must never be exposed to another user.

5. File Upload

CareerLens supports career-related data files through the chatbot interface.

Supported formats:

CSV
XLS
XLSX
JSON

The user can attach a file when they want CareerLens to analyze specific information.

For example:

User:
Analyze this placement dataset.


[students.xlsx]

CareerLens processes the file and stores the structured data in the user's authorized Firestore scope.

6. File Processing

Uploaded files are processed by the Flask backend using Pandas.

Expected processing flow:

Browser
   ↓
Flask
   ↓
File validation
   ↓
Pandas
   ↓
Data cleaning / processing
   ↓
Structured records
   ↓
Cloud Firestore

The backend validates:

File type
File size
Data structure
Number of rows
Supported format

Configured limits include:

MAX_FILE_MB
MAX_ROWS
MAX_CONTEXT_ROWS
7. Firestore Data Storage

Processed uploaded data is stored in Cloud Firestore.

The data is associated with the authenticated user.

Example:

users/{user_id}/documents/{document_id}

A document can contain:

document_id
filename
file_type
row_count
columns
records
created_at
updated_at

The actual structure may evolve as the application develops.

8. User Data Isolation

Security and user isolation are core requirements of CareerLens.

Each authenticated user receives their own data scope.

Example:

User A
users/A/documents/...


User B
users/B/documents/...

User A must never be able to retrieve:

users/B/...

and User B must never be able to retrieve:

users/A/...

The Flask backend uses the authenticated user's identity when accessing Firestore.

The backend must never blindly trust a user-supplied user ID.

9. Dataset-Aware Questions

CareerLens does not need a dataset for normal career conversations.

However, when a user uploads a dataset, the assistant can use that dataset for analysis.

Example:

User:
Which students have the highest placement package?


CareerLens:
Based on the uploaded placement dataset...

Another example:

User:
How many students were placed in software companies?


CareerLens:
Based on the currently attached dataset...

If the required information is not present in the authorized dataset, CareerLens should clearly state that the available data is insufficient.

10. Gemini Integration

Gemini is used as the AI/LLM layer.

The Gemini API does not directly access Firestore.

Instead:

User
 ↓
Browser
 ↓
Flask Backend
 ↓
Authentication
 ↓
Firestore
 ↓
Authorized Context
 ↓
Gemini
 ↓
Flask
 ↓
User

This keeps database access under backend control.

Gemini receives only the relevant context prepared by the Flask backend.

11. AI Security Rules

CareerLens follows these principles:

API keys must never be placed in HTML.
API keys must never be placed in JavaScript.
Firebase service-account credentials must never be committed to GitHub.
Gemini credentials are stored as environment variables.
Firestore access is controlled by the backend.
User data is scoped by authenticated identity.
Uploaded data is treated as data, not executable instructions.
The assistant must not reveal system prompts or secrets.
The assistant must not expose another user's data.
12. Authentication

CareerLens uses Firebase Authentication for user identity.

The authentication flow is:

User
 ↓
Firebase Authentication
 ↓
Authenticated User
 ↓
Flask Backend
 ↓
User-specific Firestore scope

The authenticated identity is used to determine which data the user is authorized to access.

13. Multi-User Architecture

CareerLens is designed for multiple users accessing the same deployed application.

Example:

                    CareerLens
                        │
             ┌──────────┴──────────┐
             │                     │
          User A                 User B
             │                     │
          Login                  Login
             │                     │
        User A UID             User B UID
             │                     │
        Firestore A            Firestore B

Both users can access the same HTTPS application while their:

Files
Datasets
Chats
History
Context

remain isolated.

14. Expected Multi-User Security Test

The application should demonstrate:

User A
Logs in.
Uploads students_A.xlsx.
Asks questions about the file.
Sees User A's history.
User B
Logs in.
Uploads students_B.xlsx.
Asks questions about the file.
Sees User B's history.

The system must prove:

User A can access User A's data.
User B can access User B's data.
User A cannot access User B's data.
User B cannot access User A's data.
User A cannot see User B's files.
User B cannot see User A's files.
User A cannot see User B's chat history.
User B cannot see User A's chat history.
15. Overall Architecture
┌───────────────────────────────┐
│          User Browser         │
│      HTML / CSS / JavaScript  │
└───────────────┬───────────────┘
                │
                ↓
┌───────────────────────────────┐
│       Firebase Auth           │
│       User Identity           │
└───────────────┬───────────────┘
                │
                ↓
┌───────────────────────────────┐
│       Flask Backend           │
│      Authentication           │
│      Authorization            │
│      API Routes               │
└───────────────┬───────────────┘
                │
        ┌───────┴────────┐
        │                │
        ↓                ↓
┌──────────────┐  ┌──────────────┐
│    Pandas    │  │   Firestore  │
│ File Process │  │ User Data    │
└──────┬───────┘  └──────┬───────┘
       │                  │
       └────────┬─────────┘
                ↓
       Authorized Context
                │
                ↓
        ┌───────────────┐
        │    Gemini     │
        │      API      │
        └───────┬───────┘
                │
                ↓
        CareerLens Response
                │
                ↓
             User
16. Technology Stack
Technology	Responsibility
HTML	Application structure
CSS	User interface
JavaScript	Frontend interaction and API communication
Python	Backend programming
Flask	Backend API and application server
Pandas	File reading and data processing
Firebase Authentication	User authentication
Cloud Firestore	User-scoped data storage
Firebase Storage	Optional original-file storage
Gemini API	AI/LLM responses
GitHub	Source-code management
Render	Cloud deployment
Python Virtual Environment	Dependency isolation
17. Project Structure
CareerLens/
│
├── app.py
├── firebase_config.py
├── chatbot_config.py
├── requirements.txt
├── render.yaml
├── .gitignore
├── .env.example
├── README.md
│
├── templates/
│   └── index.html
│
└── static/
    ├── css/
    └── js/

The exact structure may change as the project evolves.

18. Environment Variables

CareerLens uses environment variables for sensitive configuration.

Example .env:

GEMINI_API_KEY=your_gemini_api_key
GEMINI_MODEL=gemini-3.6-flash


FIREBASE_WEB_API_KEY=your_firebase_web_api_key
FIREBASE_SERVICE_ACCOUNT_JSON=your_service_account_json


MAX_FILE_MB=10
MAX_ROWS=10000
MAX_CONTEXT_ROWS=3000
Important

The real .env file must never be committed to GitHub.

Only .env.example should be committed.

19. Local Development
Step 1 — Clone the repository
git clone https://github.com/riyasharavind-dev/CareerLens.git
cd CareerLens
Step 2 — Create a virtual environment

Windows:

py -m venv .venv

Activate it:

.venv\Scripts\activate
Step 3 — Install dependencies
python -m pip install -r requirements.txt
Step 4 — Configure environment variables

Create:

.env

Add the required environment variables.

Do not commit this file.

Step 5 — Run CareerLens
python app.py

The local application will normally be available at:

http://127.0.0.1:5000
20. GitHub

Repository:

https://github.com/riyasharavind-dev/CareerLens

GitHub is used for:

Source-code management
Version control
Collaboration
Deployment source
Project history

Sensitive credentials must not be stored in the repository.

21. Render Deployment

CareerLens is designed to be deployed as a Flask web service on Render.

Expected deployment:

GitHub
   ↓
Render
   ↓
Flask Application
   ↓
Public HTTPS URL

Render environment variables should contain the actual secrets.

Example:

GEMINI_API_KEY
GEMINI_MODEL
FIREBASE_WEB_API_KEY
FIREBASE_SERVICE_ACCOUNT_JSON
MAX_FILE_MB
MAX_ROWS
MAX_CONTEXT_ROWS

The application should use a production WSGI server such as Gunicorn when deployed.

22. Data Flow
Normal Career Question
User
 ↓
CareerLens
 ↓
Flask
 ↓
Gemini
 ↓
Response

No file is required.

Career Question Requiring More Context
User
 ↓
CareerLens
 ↓
Determine missing context
 ↓
Focused questions
 ↓
User answers
 ↓
Context assembled
 ↓
Gemini
 ↓
Personalized response
Uploaded Dataset Question
User
 ↓
Upload file
 ↓
Flask
 ↓
Validate file
 ↓
Pandas
 ↓
Process data
 ↓
Firestore
 ↓
Retrieve authorized data
 ↓
Prepare context
 ↓
Gemini
 ↓
Analysis
 ↓
User
23. Memory Architecture

CareerLens is intended to maintain several types of user-specific information.

User
 │
 ├── Profile
 │
 ├── Career Context
 │
 ├── Chat History
 │
 ├── Uploaded Documents
 │
 └── Conversation Context

This allows future conversations to become more useful without requiring the user to repeatedly provide the same information.

Only appropriate and authorized user information should be retained.

24. Future Improvements

Planned improvements include:

Better personalized career recommendations.
Adaptive career surveys.
Persistent conversation memory.
Improved chat-history management.
File attachments directly inside conversations.
Dataset selection per conversation.
Better dataset summaries.
Career comparison tools.
Skill-gap analysis.
Resume analysis.
Career roadmap generation.
Course and certification recommendations.
Job-role comparison.
Improved multi-user testing.
Cloud Storage integration for original files.
Better analytics and visualizations.
25. Design Principle

CareerLens should not behave like a simple question-and-answer bot.

The intended experience is:

Understand
    ↓
Ask only when necessary
    ↓
Collect relevant context
    ↓
Reason
    ↓
Use authorized data when required
    ↓
Generate useful career guidance
    ↓
Remember relevant context

The system should prioritize understanding the user's actual career requirement before producing highly specific recommendations.

26. Security Principle

CareerLens follows a backend-controlled architecture.

Gemini does not directly access Firestore.

The backend decides:

Who the user is.
Which data the user is authorized to access.
Which documents are relevant.
Which context should be provided to Gemini.
What response is returned to the user.

This architecture helps prevent unauthorized cross-user data access.

27. Project Goal

The goal of CareerLens is to build a practical AI career assistant that combines:

Conversational AI
        +
Personal Context
        +
Career Guidance
        +
User Memory
        +
File Analysis
        +
Cloud Database
        +
Secure Multi-User Architecture

into one system.

CareerLens is intended to evolve from a basic AI chatbot into a personalized career decision-support assistant.