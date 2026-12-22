# RefAgent

## Running the backend

### Setup (first time only)

From the repo root, in PowerShell:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r backend\requirements.txt
copy .env.example .env
```

Then open `.env` and paste in your `ANTHROPIC_API_KEY` from https://platform.claude.com.

### Start the server

```powershell
cd backend
..\.venv\Scripts\python -m uvicorn main:app --reload
```

The API runs at http://127.0.0.1:8000, with interactive docs at http://127.0.0.1:8000/docs. The SQLite database is set up automatically on startup. Press Ctrl+C to stop.

- Run the server from `backend/`; the imports won't resolve from the repo root.
- Restart the server after changing `.env`; `--reload` only watches Python files.

## Running the frontend

The frontend is a [Next.js](https://nextjs.org/docs) app. Start the backend first, then in a second terminal, from the repo root:

```powershell
cd frontend
npm install   # first time only
npm run dev
```

Open http://localhost:3000. The page is `frontend/app/page.tsx` and updates as you edit it.

The frontend calls the backend at `http://127.0.0.1:8000`. To use a different address, set `NEXT_PUBLIC_API_URL`.
