"""HTTP API: the mailboxes, the queue, approvals, the trust score and the records behind them."""
import json
import os
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

import demo
import gmail
import inbox
import trust
import worker
from actions import execute_action, reject, retry_reply
from agent import AGENT_VERSION
from db import connect, gmail_enabled, init_db, seed_orders
from policy import REPLY_SCORE, RuleError, limit_cents

load_dotenv(Path(__file__).parent.parent / ".env")
DASHBOARD_URL = "http://localhost:3000"


@asynccontextmanager
async def lifespan(app):
    init_db()
    demo.setup()
    worker.start()
    inbox.start()
    yield
    inbox.stop()
    worker.stop()


app = FastAPI(lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_methods=["GET", "POST", "PUT"],
)


class Settings(BaseModel):
    refund_window_days: int = Field(ge=0, le=3650)


@app.get("/settings")
def read_settings() -> Settings:
    with connect() as conn:
        return Settings(**conn.execute("SELECT * FROM settings").fetchone())


@app.put("/settings")
def save_settings(settings: Settings) -> Settings:
    """Change the refund window. Runs that have already started keep the old one."""
    with connect() as conn:
        conn.execute("UPDATE settings SET refund_window_days = ?", (settings.refund_window_days,))
    return settings


def describe_trust(conn, source):
    score = trust.get_score(conn, source, AGENT_VERSION)
    events = conn.execute(
        "SELECT score_events.id, basis, kind, points, score_events.created_at, proposals.email_id, subject, "
        "refund_cents FROM score_events LEFT JOIN proposals ON proposals.id = score_events.proposal_id "
        "LEFT JOIN emails ON emails.id = proposals.email_id "
        "WHERE source = ? AND agent_version = ? ORDER BY score_events.id DESC LIMIT 50", (source, AGENT_VERSION))
    return {"score": score, "limit_cents": limit_cents(score), "replies_automatic": score >= REPLY_SCORE,
            "reply_score": REPLY_SCORE, "agent_version": AGENT_VERSION, "events": [dict(e) for e in events]}


@app.get("/trust")
def read_trust():
    """The agent's score in each mailbox, and what changed it."""
    with connect() as conn:
        return {source: describe_trust(conn, source) for source in ("demo", "gmail")}


class Mailbox(BaseModel):
    source: Literal["demo", "gmail"]


@app.post("/trust/reset")
def reset_trust(mailbox: Mailbox):
    """Take the agent back to its starting limit. The reset is logged like any other change."""
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        trust.reset(conn, mailbox.source, AGENT_VERSION)
    return read_trust()


@app.get("/demo")
def read_demo():
    with connect() as conn:
        return demo.status(conn)


class DemoBatch(BaseModel):
    count: int | None = Field(default=None, ge=1)  # None: all that are left


@app.post("/demo/send", status_code=202)
def send_demo(batch: DemoBatch = DemoBatch()):
    """Deliver demo emails. The agent answers them for real, so this uses the Claude API."""
    require_api_key()
    demo.send(batch.count)
    return read_demo()


@app.post("/demo/reset")
def reset_demo():
    carry_out(demo.reset)
    return read_demo()


@app.get("/records")
def read_records():
    """The stored data, so a person can check the agent's work against it."""
    with connect() as conn:
        orders, emails, runs, calls = (
            [dict(row) for row in conn.execute(query)] for query in (
                "SELECT * FROM orders ORDER BY id",
                "SELECT emails.*, source FROM emails JOIN conversations ON conversations.id = conversation_id "
                "WHERE skipped_reason IS NULL ORDER BY emails.id DESC",
                "SELECT * FROM runs ORDER BY id DESC",
                "SELECT * FROM tool_calls ORDER BY id",
            )
        )
    for call in calls:
        call["input"] = json.loads(call.pop("input_json"))
        call["result"] = json.loads(call.pop("result_json"))
    for run in runs:
        run["tool_calls"] = [call for call in calls if call["run_id"] == run["id"]]
    return {"orders": orders, "emails": emails, "runs": runs}


def get_email(conn, email_id):
    email = conn.execute(
        "SELECT emails.*, source FROM emails JOIN conversations ON conversations.id = conversation_id "
        "WHERE emails.id = ?", (email_id,)).fetchone()
    if email is None:
        raise HTTPException(404, "Email not found")
    return dict(email)


def email_state(conn, email_id):
    """Everything the page shows: the email, its thread, latest run, proposal and order."""
    email = get_email(conn, email_id)
    run = conn.execute(
        "SELECT * FROM runs WHERE email_id = ? ORDER BY id DESC LIMIT 1", (email_id,)
    ).fetchone()
    # Only the latest run's proposal: after a rejection, a new run drafts the next one.
    proposal = run and conn.execute("SELECT * FROM proposals WHERE run_id = ?", (run["id"],)).fetchone()
    order = proposal and conn.execute(
        "SELECT * FROM orders WHERE id = ?", (proposal["order_id"],)
    ).fetchone()
    thread = conn.execute(
        "SELECT id, direction, from_name, from_email, body, received_at FROM emails "
        "WHERE conversation_id = ? AND id != ? AND skipped_reason IS NULL ORDER BY id", (email["conversation_id"], email_id)).fetchall()
    answered = trust.get_answered(conn, email)
    follow_up = answered and {
        "reply": answered["reply"], "refund_cents": answered["refund_cents"], "approved_by": answered["approved_by"],
        "needs_verdict": trust.needs_verdict(conn, answered)}
    return {"email": email, "follow_up": follow_up, "thread": [dict(m) for m in thread], "run": run and dict(run),
            "proposal": proposal and dict(proposal), "order": order and dict(order)}


@app.get("/emails")
def list_emails():
    with connect() as conn:
        ids = [row["id"] for row in conn.execute(
            "SELECT id FROM emails WHERE direction = 'in' AND skipped_reason IS NULL ORDER BY id DESC")]
        return [email_state(conn, email_id) for email_id in ids]


def require_api_key():
    if not os.getenv("ANTHROPIC_API_KEY"):
        raise HTTPException(500, "Add ANTHROPIC_API_KEY to .env, then restart the backend")


@app.post("/emails/{email_id}/run", status_code=202)
def queue_email(email_id: int):
    """Queue one email. Also used to retry one that failed or got no refund."""
    require_api_key()
    try:
        with connect() as conn:
            email = get_email(conn, email_id)
            if email["direction"] == "out" or email["skipped_reason"]:
                raise HTTPException(409, "The agent doesn't answer this kind of email")
            if conn.execute("SELECT 1 FROM proposals WHERE email_id = ? AND status != 'rejected'", (email_id,)).fetchone():
                raise HTTPException(409, "This email already has a proposal")
            run_id = conn.execute(
                "INSERT INTO runs (email_id, status) VALUES (?, 'queued')", (email_id,)).lastrowid
    except sqlite3.IntegrityError:
        raise HTTPException(409, "This email is already in the queue")
    worker.submit([run_id])
    return list_emails()


@app.post("/queue", status_code=202)
def queue_all():
    """Queue every email the agent hasn't handled yet, including failed ones."""
    require_api_key()
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        ids = [row["id"] for row in conn.execute(
            "SELECT id FROM emails WHERE direction = 'in' AND skipped_reason IS NULL "
            "AND COALESCE((SELECT status FROM runs WHERE email_id = emails.id ORDER BY id DESC LIMIT 1), 'failed') "
            "= 'failed' ORDER BY id")]
        run_ids = [conn.execute(
            "INSERT INTO runs (email_id, status) VALUES (?, 'queued')", (i,)).lastrowid for i in ids]
    worker.submit(run_ids)
    return list_emails()


class AgentSwitch(BaseModel):
    running: bool


@app.get("/agent")
def read_agent() -> AgentSwitch:
    return AgentSwitch(running=worker.is_running())


@app.put("/agent")
def switch_agent(agent: AgentSwitch) -> AgentSwitch:
    """Start or stop the agent. Mail keeps arriving while it's stopped, and waits."""
    if agent.running:
        require_api_key()
    worker.switch(agent.running)
    return agent


def carry_out(action, *args):
    """Run an action and turn its refusals into HTTP errors."""
    try:
        action(*args)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except RuleError as e:
        raise HTTPException(409, str(e))
    except gmail.GmailError as e:
        raise HTTPException(503, f"Nothing was sent or refunded. {e}")
    return list_emails()


class Approval(BaseModel):
    reply: str | None = Field(default=None, max_length=20_000)  # both only when the reviewer changed them
    refund_cents: int | None = None
    earlier_was_right: bool | None = None  # needed on a follow-up to an automatic reply


class Rejection(BaseModel):
    reason: Literal["agent_mistake", "business"]
    note: str = Field(default="", max_length=1000)
    earlier_was_right: bool | None = None


@app.post("/proposals/{proposal_id}/approve")
def approve(proposal_id: int, approval: Approval = Approval()):
    """A person approves a pending proposal, as it is or edited: refund (simulated) and send the reply."""
    return carry_out(execute_action, proposal_id, "human", approval.reply, approval.refund_cents,
                     approval.earlier_was_right)


@app.post("/proposals/{proposal_id}/reject")
def reject_proposal(proposal_id: int, rejection: Rejection):
    """A person turns a proposal down. The agent then drafts another reply, which also needs approval."""
    require_api_key()
    return carry_out(lambda: worker.submit(
        [reject(proposal_id, rejection.reason, rejection.note, rejection.earlier_was_right)]))


@app.post("/proposals/{proposal_id}/resend")
def resend(proposal_id: int):
    """Send an approved reply again after it failed."""
    return carry_out(retry_reply, proposal_id)


@app.get("/gmail")
def gmail_status():
    with connect() as conn:
        return {**gmail.status(), "enabled": gmail_enabled(conn)}


class GmailSwitch(BaseModel):
    enabled: bool


@app.put("/gmail")
def switch_gmail(switch: GmailSwitch):
    """Turn the Gmail connector on or off. The saved sign-in is kept."""
    with connect() as conn:
        conn.execute("UPDATE settings SET gmail_enabled = ?", (switch.enabled,))
        if switch.enabled:
            seed_orders(conn)
    if switch.enabled:
        gmail.set_status("Checking Gmail…")
        inbox.check_now()
    return gmail_status()


@app.get("/gmail/connect")
def gmail_connect(request: Request):
    """Open this in the browser to sign in. Problems show in the dashboard's banner."""
    try:
        return RedirectResponse(gmail.start_sign_in(str(request.url_for("gmail_callback"))))
    except gmail.GmailError as e:
        gmail.set_status(str(e))
        return RedirectResponse(DASHBOARD_URL)


@app.get("/gmail/callback")
def gmail_callback(state: str = "", code: str = "", error: str = ""):
    try:
        if error:
            raise gmail.GmailDisconnected(f"Google sign-in was cancelled: {error}")
        gmail.finish_sign_in(state, code)
        gmail.set_status(None)
        inbox.check_now()
    except gmail.GmailError as e:
        gmail.set_status(str(e))
    return RedirectResponse(DASHBOARD_URL)
