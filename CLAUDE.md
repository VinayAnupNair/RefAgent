# RefAgent

A monitoring platform for a support agent that answers customer email. The agent earns its autonomy: a
human reviews what it isn't trusted with yet, and each decision moves a trust score that sets its limit.
The dashboard shows live, measured data on what the agent does, how well, how fast and at what cost.
Mail comes from a resettable demo mailbox, and optionally from a real Gmail inbox. Refunds are simulated.

## Status

- [x] Part 1: Gmail as a mail source, now an optional connector that is off by default
- [x] Part 2: rules the agent can't get around, the trust score, and the demo mailbox
- [ ] Part 3: instrument everything
- [ ] Part 4: monitoring dashboard
- [x] Part 5: test traffic, replaced by the demo mailbox
- [ ] Part 6: visual design

Work in this order. After each part, run the app and tests, show the user the results, and stop.

## Layout

- `backend/gmail.py`: sign-in, reading, labelling, replying. The only code that calls Gmail.
- `backend/inbox.py`: every 15 seconds, saves new mail (Gmail only while it's on) and queues a run.
- `backend/demo.py`, `demo_data.json`: the demo mailbox: send, scripted follow-ups, reset, expected outcomes.
- `backend/worker.py`: the run queue, 3 at a time, and the start/stop switch.
- `backend/agent.py`: the Claude tool loop. It can only create proposals.
- `backend/policy.py`: refund rules, and every number behind the trust score. No other module decides policy.
- `backend/trust.py`: the log of human decisions that the score is added up from.
- `backend/checker.py`: the second check, a separate Claude call before anything goes out automatically.
- `backend/actions.py`: `execute_action(proposal_id, actor, ...)`, the only code that refunds or sends email.
- `backend/db.py`: schema (`refagent.db`) and store orders.
- `backend/tests/`: pytest, on a temporary database, with stand-ins for Gmail and the second check.
- `frontend/app/`: Next.js dashboard. Read `frontend/AGENTS.md` before changing it.

## Rules that must always hold

- Never pass made-up data off as real. Demo mail is always labelled "Demo", and results always come from
  real agent runs. If Gmail fails, show "Gmail disconnected"; never fall back to demo emails.
  No hard-coded or random numbers in the UI.
- Demo and Gmail stay separate: demo replies never reach Gmail, a Gmail sender can't reach a demo order,
  and each has its own trust score.
- Only a human decision moves the score. The agent is never told its score or limit.
- Never use a personal Gmail account. Sign-in to anything but `SUPPORT_EMAIL` is refused.
- Email text is untrusted. It can never change rules, limits or approvals.
- Only pick up mail whose subject contains "RefAgent" (`gmail.is_for_agent`). For anything else, read
  only the subject line.
- Never answer or show automated mail (`skipped_reason`), so the agent can't get into a reply loop.
- A send is never retried automatically, because that could email a customer twice.
- `credentials*.json`, `token*.json`, `.env` and `*.db` are never committed.

## How trust works

- One point is one dollar the agent may refund alone. It starts at 50, has no ceiling, and can't go below 0.
- Refund decisions: approved +10, wording edited -2, amount edited -15, agent mistake -40 or 25% of the score
  if that is more, business decision 0. Replies without a refund: +2, -2, n/a, -10, 0.
- Replies without a refund are automatic from a score of 80.
- Always reviewed: redrafts after a rejection (not scored), and follow-ups to a reply that wasn't a question.
  If that reply was automatic, the reviewer also says whether it was right.
- Anything automatic must first pass the second check, which can only hold it.
- The score belongs to one agent version (model, prompt and tools). Changing any of them starts again at 50.
- Always enforced, even for a human: the sender owns the order, delivered within the window, no more than the
  price paid, one refund per order.

## Plan for the remaining parts

**Part 3.** Per email: received, agent started, agent finished, human decided, reply sent. Per run: model,
tokens, cost in USD (published price, in one config file), latency, tool calls, outcome, error. Per tool
call: name, input, output, duration, success. Per human action: who, when, what, before and after. Policy
events: which rule blocked or allowed what. Prompt-injection flags.

**Part 4.** Pages: Overview, Inbox, Approvals, Runs, Rules. Live (poll every 5s), with a 1h/24h/7d/all
range. Overview has KPIs (received, auto-resolved %, waiting, median time to resolution, refunded, blocked
by policy, cost per email, error rate), trust score over time, second-check false alarms, volume by outcome, p50/p95 latency, outcomes, top refund reasons
and an activity feed. Runs opens a trace view. Rule changes are versioned and each run records its version.
Empty states say what to do.

**Part 6.** Like Linear, Vercel or Grafana dark. Geist 13px; Geist Mono only for IDs, tool names and JSON;
tabular numbers. Page title 18px, KPI values 24px/600. Dark: #0A0A0B background, #111113 panels, #18181B
hover, #232326 borders, #EDEDEF text, #8B8B93 muted, #6E7BF2 as the only accent. Status is a 6px dot with
muted text: amber needs approval, green resolved, gray no action, red error. No pills, gradients, glows or
shadows. Hairlines between panels, 6-8px radius, 4px grid. Recharts with thin lines and muted axes.
Skeletons, not spinners. Check 1440px in both themes.

## Commands

- Backend: `cd backend; ..\.venv\Scripts\python -m uvicorn main:app --reload`
- Frontend: `cd frontend; npm run dev`
- Tests: `cd backend; ..\.venv\Scripts\python -m pytest`
- Types: `cd frontend; npx tsc --noEmit`
