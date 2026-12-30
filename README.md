# Vetra

Vetra is a web app that checks a code repository for software health problems and AI-generated code slop.

## What Vetra does
- Scans one repository from GitHub, GitLab, or a ZIP upload.
- Finds security, reliability, maintainability, architecture, and AI-slop issues.
- Shows results in a dashboard with scores, findings, and a premium report.
- Uses a light Python backend and a React frontend.

## ASD-STE100 note
Project documentation and code comments use ASD-STE100 Simplified Technical English.

Rules used in this repository:
- Use short sentences.
- Use active voice.
- Use one term for one meaning.
- Give instructions in a clear order.
- Keep comments factual.

## Project layout
- `backend/` - FastAPI API, scan pipeline, report schema.
- `frontend/` - React dashboard and report UI.
- `docs/` - Requirements and implementation plan.

## Backend quick start
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
uvicorn app.main:app --reload
```

## Frontend quick start
```bash
cd frontend
npm install
npm run dev
```

## V1 limits
- Maximum upload size: 50 MB.
- Supported languages: Python, JavaScript, TypeScript.
- One repository per scan.
