"""Carrying out an approved proposal. This is the only code that refunds or sends email."""
import logging
import sqlite3

import gmail
from db import connect
from policy import RuleError, check_refund, get_customer_order

log = logging.getLogger("uvicorn.error")


def execute_action(proposal_id: int, actor: str, override=False):
    """Refund (simulated) and send the reply. actor is 'auto' or 'human'.

    override lets a human go over the hard limit, and is recorded on the proposal.

    Raises RuleError or GmailError before anything changes. Once the refund is
    recorded, a failed send is stored on the proposal so it can be retried.
    """
    gmail.load_credentials()  # don't refund if the customer can't be told
    with connect() as conn:
        # Take the write lock first, so two clicks can't both see 'pending'.
        conn.execute("BEGIN IMMEDIATE")
        proposal = conn.execute("SELECT * FROM proposals WHERE id = ?", (proposal_id,)).fetchone()
        if proposal is None:
            raise LookupError("Proposal not found")
        if proposal["status"] != "pending":
            raise RuleError(f"Proposal is already {proposal['status']}")
        if proposal["order_id"]:
            # Check the rules again: the order may have changed since the proposal.
            limits = conn.execute("SELECT * FROM runs WHERE id = ?", (proposal["run_id"],)).fetchone()
            sender = conn.execute(
                "SELECT from_email FROM emails WHERE id = ?", (proposal["email_id"],)).fetchone()["from_email"]
            order = get_customer_order(conn, proposal["order_id"], sender)
            override = override and actor == "human"
            check_refund(order, proposal["refund_cents"], limits, override)
            if proposal["refund_cents"] > limits["max_refund_cents"]:
                conn.execute("UPDATE proposals SET overridden = 1 WHERE id = ?", (proposal_id,))
            conn.execute("UPDATE orders SET status = 'refunded', refunded_cents = ? WHERE id = ?",
                         (proposal["refund_cents"], order["id"]))
        conn.execute(
            "UPDATE proposals SET status = 'approved', approved_by = ?, approved_at = CURRENT_TIMESTAMP, "
            "reply_status = 'sending' WHERE id = ?", (actor, proposal_id))
    _send(proposal_id)


def reject(proposal_id: int, note: str) -> int:
    """Turn a proposal down and queue a run that drafts a different reply. Returns the run's id."""
    with connect() as conn:
        rejected = conn.execute(
            "UPDATE proposals SET status = 'rejected', rejected_at = CURRENT_TIMESTAMP, reject_note = ? "
            "WHERE id = ? AND status = 'pending'", (note.strip() or None, proposal_id)).rowcount
        if not rejected:
            raise RuleError("Only a pending proposal can be rejected")
        try:
            return conn.execute(
                "INSERT INTO runs (email_id, status) SELECT email_id, 'queued' FROM proposals WHERE id = ?",
                (proposal_id,)).lastrowid
        except sqlite3.IntegrityError:  # its run hasn't been marked finished yet; undoes the rejection
            raise RuleError("The agent is still finishing this email. Try again in a moment")


def retry_reply(proposal_id: int):
    """Try a failed reply again. The refund isn't repeated."""
    gmail.load_credentials()
    with connect() as conn:
        claimed = conn.execute(
            "UPDATE proposals SET reply_status = 'sending', reply_error = NULL "
            "WHERE id = ? AND reply_status = 'failed'", (proposal_id,)).rowcount
    if not claimed:
        raise RuleError("There is no failed reply to send again")
    _send(proposal_id)


def _send(proposal_id):
    with connect() as conn:
        proposal = conn.execute("SELECT * FROM proposals WHERE id = ?", (proposal_id,)).fetchone()
        incoming = conn.execute(
            "SELECT emails.*, gmail_thread_id FROM emails JOIN conversations "
            "ON conversations.id = conversation_id WHERE emails.id = ?", (proposal["email_id"],)).fetchone()
    try:
        sent = gmail.send_reply(incoming, incoming["gmail_thread_id"], proposal["reply"])
    except Exception as e:
        if not isinstance(e, gmail.GmailError):
            log.exception("Sending the reply for proposal %s failed", proposal_id)
        with connect() as conn:
            conn.execute("UPDATE proposals SET reply_status = 'failed', reply_error = ? WHERE id = ?",
                         (str(e), proposal_id))
        return
    with connect() as conn:
        conn.execute("UPDATE proposals SET reply_status = 'sent' WHERE id = ?", (proposal_id,))
        conn.execute(
            "INSERT INTO emails (conversation_id, direction, gmail_message_id, from_email, subject, body, "
            "received_at) VALUES (?, 'out', ?, ?, ?, ?, CURRENT_TIMESTAMP)",
            (incoming["conversation_id"], sent["gmail_message_id"], gmail.support_email(), sent["subject"],
             proposal["reply"]))
