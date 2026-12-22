# RefAgent

An AI agent that works a real Gmail support inbox. It looks up orders, checks the refund policy and
proposes what to do; a human approves anything risky. Emails are real, refunds are simulated.

## Setup (first time only)

You need Python, Node.js, an [Anthropic API key](https://platform.claude.com), and a **new Gmail account
used only for this demo**. The agent reads and answers mail in that inbox, so never use a personal
account.

### 1. Install

From the repo root, in PowerShell:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r backend\requirements.txt
copy .env.example .env
cd frontend
npm install
```

### 2. Get Gmail access

Use a browser window where you're signed in to the demo account.

1. Open https://console.cloud.google.com/projectcreate and create a project, for example `refagent-demo`.
2. Open https://console.cloud.google.com/apis/library/gmail.googleapis.com, check that your new project is
   selected at the top, and click **Enable**.
3. Open https://console.cloud.google.com/auth/overview and click **Get started**. Enter an app name and the
   demo address, choose **External** as the audience, and finish.
4. Go to **Audience**. Under **Test users**, add the demo address.
5. Go to **Clients**, click **Create client**, choose **Desktop app**, and create it.
6. Download the JSON file and save it as `backend\credentials.json`.

### 3. Fill in `.env`

- `ANTHROPIC_API_KEY`: your key.
- `SUPPORT_EMAIL`: the demo Gmail address. Signing in to any other account is refused.
- `DEMO_CUSTOMER_EMAILS`: the addresses you'll write from, separated by commas. Each gets 15 orders.

## Run it

Backend, from the repo root:

```powershell
cd backend
..\.venv\Scripts\python -m uvicorn main:app --reload
```

The first time, a Google sign-in page opens. Choose the demo account. Google warns that it hasn't verified
the app, because it's your own; continue and allow access.

Frontend, in a second terminal, from the repo root:

```powershell
cd frontend
npm run dev
```

Open http://localhost:3000. Order numbers to write about are on the **Data** page. Send an email
to the demo address **with "RefAgent" in the subject**, and it appears within about 20 seconds. All other mail
in that inbox is left alone.

- Restart the backend after changing `.env`; `--reload` only watches Python files.
- While the Google app is in testing, the sign-in expires after 7 days. The dashboard then shows
  "Gmail disconnected"; click **Connect Gmail**.
- Keep the backend on port 8000. The frontend expects it there, unless you set `NEXT_PUBLIC_API_URL`.

## Tests

```powershell
cd backend
..\.venv\Scripts\python -m pytest
```
