"""The queue: runs wait in the database as 'queued' and a few worker threads process them."""
import logging
from concurrent.futures import ThreadPoolExecutor

import anthropic

import trust
from agent import AGENT_VERSION, run_agent
from db import connect
from policy import limit_cents

WORKERS = 3
log = logging.getLogger("uvicorn.error")
pool = None


def start():
    """Start the workers and pick up anything still queued from before a restart."""
    global pool
    pool = ThreadPoolExecutor(WORKERS, thread_name_prefix="agent")
    submit_waiting()


def submit_waiting():
    with connect() as conn:
        waiting = [row["id"] for row in conn.execute("SELECT id FROM runs WHERE status = 'queued' ORDER BY id")]
    submit(waiting)


def stop():
    """Let current runs finish. Queued ones stay in the database for the next start."""
    pool.shutdown(cancel_futures=True)


def submit(run_ids):
    """Call after the queued rows are committed, so a worker can see them."""
    for run_id in run_ids:
        pool.submit(process, run_id)


def is_running() -> bool:
    with connect() as conn:
        return bool(conn.execute("SELECT running FROM agent_switch").fetchone()["running"])


def switch(running: bool):
    """Start or stop the agent. Stopping lets current runs finish; starting picks up what waited."""
    with connect() as conn:
        conn.execute("UPDATE agent_switch SET running = ?", (running,))
    if running:
        submit_waiting()


def claim(run_id):
    """Mark a queued run as running and return its email, or None if the agent is stopped
    or another worker already took it.

    The refund window and the earned limit are copied now, not when the run was queued.
    The limit is a record: actions.py checks the score again before anything goes out.
    """
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        email = conn.execute(
            "SELECT emails.*, source FROM emails JOIN runs ON runs.email_id = emails.id "
            "JOIN conversations ON conversations.id = conversation_id WHERE runs.id = ?", (run_id,)).fetchone()
        if email is None:  # a reset removed it
            return None
        limit = limit_cents(trust.get_score(conn, email["source"], AGENT_VERSION))
        claimed = conn.execute(
            "UPDATE runs SET status = 'running', auto_approve_cents = ?, agent_version = ?, "
            "refund_window_days = s.refund_window_days FROM settings AS s "
            "WHERE runs.id = ? AND runs.status = 'queued' "
            "AND (SELECT running FROM agent_switch)", (limit, AGENT_VERSION, run_id)).rowcount
        return dict(email) if claimed else None


def process(run_id):
    try:
        email = claim(run_id)
        if email is None:
            return
        status = "failed"
        try:
            summary = run_agent(run_id, email)
            status = "completed"
        except anthropic.AuthenticationError:
            summary = "Claude rejected the API key. Check .env, then restart the backend"
        except anthropic.APIStatusError as e:
            summary = f"Claude API error {e.status_code}: {e.message}"
        except anthropic.APIConnectionError:
            summary = "Couldn't reach the Claude API"
        except Exception as e:
            log.exception("Agent run %s failed", run_id)
            summary = f"Agent run failed: {e}"
        with connect() as conn:
            conn.execute("UPDATE runs SET status = ?, summary = ? WHERE id = ?", (status, summary, run_id))
    except Exception:  # a pool thread would otherwise swallow this silently
        log.exception("Could not process run %s", run_id)
