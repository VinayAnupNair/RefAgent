# RefAgent

An AI agent that answers customer support email. It looks up orders, checks the refund policy and
proposes what to do. It starts out refunding up to $50 alone; you review the rest, and each decision moves
a trust score that raises or lowers that limit. Refunds are simulated.

Mail comes from a built-in demo mailbox: 60 made-up emails you can send, and reset, as often as you like. A real
Gmail inbox can be connected too.

## Setup (first time only)

You need Python, Node.js and an [Anthropic API key](https://platform.claude.com).

From the repo root, in PowerShell:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r backend\requirements.txt
copy .env.example .env
cd frontend
npm install
```

Then put your key in `.env` as `ANTHROPIC_API_KEY`.

## Run it

Backend, from the repo root:

```powershell
cd backend
..\.venv\Scripts\python -m uvicorn main:app --reload
```

Frontend, in a second terminal, from the repo root:

```powershell
cd frontend
npm run dev
```

Open http://localhost:3000 and click **Send 10 demo emails**. The emails are made up, but the agent is real, so
each one uses your Claude API credit. Some customers write back after they get a reply.

The **Rules** page shows the trust score and what changed it. To start over, click **Reset demo** there.

- Restart the backend after changing `.env`; `--reload` only watches Python files.
- Keep the backend on port 8000. The frontend expects it there, unless you set `NEXT_PUBLIC_API_URL`.

## Connect Gmail (optional)

You need a **new Gmail account used only for this**. The agent reads and answers mail in that inbox with real emails,
so never use a personal account.

### 1. Get Gmail access

Use a browser window where you're signed in to the demo account.

1. Open https://console.cloud.google.com/projectcreate and create a project, for example `refagent-demo`.
2. Open https://console.cloud.google.com/apis/library/gmail.googleapis.com, check that your new project is
   selected at the top, and click **Enable**.
3. Open https://console.cloud.google.com/auth/overview and click **Get started**. Enter an app name and the
   demo address, choose **External** as the audience, and finish.
4. Go to **Audience**. Under **Test users**, add the demo address.
5. Go to **Clients**, click **Create client**, choose **Desktop app**, and create it.
6. Download the JSON file and save it as `backend\credentials.json`.

### 2. Fill in `.env`

- `SUPPORT_EMAIL`: the demo Gmail address. Signing in to any other account is refused.
- `DEMO_CUSTOMER_EMAILS`: the addresses you'll write from, separated by commas. Each gets 15 orders.

### 3. Turn it on

Restart the backend, open the **Rules** page and click **Turn on Gmail**, then **Connect Gmail**. Choose the demo
account. Google warns that it hasn't verified the app, because it's your own; continue and allow access.

Send an email to that address **with "RefAgent" in the subject**, and it appears within about 20 seconds. All other
mail in the inbox is left alone. Order numbers to write about are on the **Data** page.

- Gmail has its own trust score, so trust earned on demo emails doesn't apply to real customers.
- While the Google app is in testing, the sign-in expires after 7 days. The dashboard then shows
  "Gmail disconnected"; click **Connect Gmail**.

## Tests

```powershell
cd backend
..\.venv\Scripts\python -m pytest
```
