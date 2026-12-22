"""HTTP API: refund settings, agent runs, approvals and the records behind them."""
import json
import logging
import os
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path

import anthropic
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from agent import run_agent
from db import connect, init_db
from policy import RuleError, apply_refund, check_refund, get_customer_order

load_dotenv(Path(__file__).parent.parent / ".env")
log = logging.getLogger("uvicorn.error")


@asynccontextmanager
async def lifespan(app):
    init_db()
    yield


app = FastAPI(lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_methods=["GET", "POST", "PUT"],
)


class Settings(BaseModel):
    auto_approve_cents: int = Field(ge=0, le=100_000_000)
    max_refund_cents: int = Field(ge=0, le=100_000_000)
    refund_window_days: int = Field(ge=0, le=3650)
    full_autonomy: bool


@app.get("/settings")
def read_settings() -> Settings:
    with connect() as conn:
        return Settings(**conn.execute("SELECT * FROM settings").fetchone())


@app.put("/settings")
def save_settings(settings: Settings) -> Settings:
    """Change the refund rules. Only runs started after this use them."""
    if settings.auto_approve_cents > settings.max_refund_cents:
        raise HTTPException(400, "The automatic limit can't be higher than the rejection limit")
    with connect() as conn:
        conn.execute(
            "UPDATE settings SET auto_approve_cents = :auto_approve_cents, "
            "max_refund_cents = :max_refund_cents, refund_window_days = :refund_window_days, "
            "full_autonomy = :full_autonomy",
            settings.model_dump(),
        )
    return settings


@app.get("/records")
def read_records():
    """The stored data, so a person can check the agent's work against it."""
    with connect() as conn:
        orders, emails, runs, calls = (
            [dict(row) for row in conn.execute(query)] for query in (
                "SELECT * FROM orders ORDER BY id",
                "SELECT * FROM emails ORDER BY id",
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
    email = conn.execute("SELECT * FROM emails WHERE id = ?", (email_id,)).fetchone()
    if email is None:
        raise HTTPException(404, "Email not found")
    return dict(email)


@app.get("/emails/{email_id}")
def read_email(email_id: int):
    """Everything the page shows: the email, its latest run, the proposal and its order."""
    with connect() as conn:
        email = get_email(conn, email_id)
        run = conn.execute(
            "SELECT * FROM runs WHERE email_id = ? ORDER BY id DESC LIMIT 1", (email_id,)
        ).fetchone()
        proposal = conn.execute(
            "SELECT * FROM proposals WHERE email_id = ? ORDER BY id DESC LIMIT 1", (email_id,)
        ).fetchone()
        order = proposal and conn.execute(
            "SELECT * FROM orders WHERE id = ?", (proposal["order_id"],)
        ).fetchone()
    return {"email": email, "run": run and dict(run),
            "proposal": proposal and dict(proposal), "order": order and dict(order)}


@app.post("/emails/{email_id}/run")
def start_run(email_id: int):
    """Run the agent on an email and wait for it to finish."""
    if not os.getenv("ANTHROPIC_API_KEY"):
        raise HTTPException(500, "Add ANTHROPIC_API_KEY to .env, then restart the backend")
    try:
        with connect() as conn:
            email = get_email(conn, email_id)
            if conn.execute("SELECT 1 FROM proposals WHERE email_id = ?", (email_id,)).fetchone():
                raise HTTPException(409, "This email already has a proposal")
            run_id = conn.execute(
                "INSERT INTO runs (email_id, auto_approve_cents, max_refund_cents, refund_window_days, "
                "full_autonomy) SELECT ?, auto_approve_cents, max_refund_cents, refund_window_days, "
                "full_autonomy FROM settings",
                (email_id,),
            ).lastrowid
    except sqlite3.IntegrityError:
        raise HTTPException(409, "The agent is already working on this email")

    error = None
    try:
        status, summary = "completed", run_agent(run_id, email)
    except anthropic.AuthenticationError:
        error = "Claude rejected the API key. Check .env, then restart the backend"
    except anthropic.APIStatusError as e:
        error = f"Claude API error {e.status_code}: {e.message}"
    except anthropic.APIConnectionError:
        error = "Couldn't reach the Claude API"
    except Exception as e:
        log.exception("Agent run %s failed", run_id)
        error = f"Agent run failed: {e}"
    if error:
        status, summary = "failed", error

    with connect() as conn:
        conn.execute("UPDATE runs SET status = ?, summary = ? WHERE id = ?", (status, summary, run_id))
    if error:
        raise HTTPException(502, error)
    return read_email(email_id)


@app.post("/proposals/{proposal_id}/approve")
def approve(proposal_id: int):
    """A person approves a pending proposal. The refund and reply are simulated."""
    with connect() as conn:
        # Take the write lock first, so two clicks can't both see 'pending'.
        conn.execute("BEGIN IMMEDIATE")
        proposal = conn.execute("SELECT * FROM proposals WHERE id = ?", (proposal_id,)).fetchone()
        if proposal is None:
            raise HTTPException(404, "Proposal not found")
        if proposal["status"] != "pending":
            raise HTTPException(409, f"Proposal is already {proposal['status']}")

        # Check the run's rules again: the order may have changed since the proposal.
        limits = conn.execute("SELECT * FROM runs WHERE id = ?", (proposal["run_id"],)).fetchone()
        email = get_email(conn, proposal["email_id"])
        try:
            order = get_customer_order(conn, proposal["order_id"], email["from_email"])
            check_refund(order, proposal["refund_cents"], limits)
        except RuleError as e:
            raise HTTPException(409, str(e))

        apply_refund(conn, proposal_id, "human")
    return read_email(proposal["email_id"])
