"""Carrying out an approved proposal. This is the only code that refunds or sends email."""
import logging
import sqlite3

import gmail
import trust
from db import connect, gmail_enabled
from policy import RuleError, check_refund, get_customer_order, why_not_automatic

log = logging.getLogger("uvicorn.error")
REJECT_REASONS = {"agent_mistake": "mistake", "business": "business"}


def get_proposal(conn, proposal_id):
    proposal = conn.execute("SELECT * FROM proposals WHERE id = ?", (proposal_id,)).fetchone()
    if proposal is None:
        raise LookupError("Proposal not found")
    return proposal


def is_redraft(conn, proposal) -> bool:
    """True if a person already turned down an earlier proposal for this email."""
    return conn.execute("SELECT 1 FROM proposals WHERE email_id = ? AND status = 'rejected' AND id < ?",
                        (proposal["email_id"], proposal["id"])).fetchone() is not None


def check_can_send(proposal_id):
    """Raise unless the reply can be delivered. Demo replies are only saved, so they always can."""
    with connect() as conn:
        get_proposal(conn, proposal_id)
        if trust.get_origin(conn, proposal_id)["source"] == "demo":
            return
        if not gmail_enabled(conn):
            raise gmail.GmailDisconnected("The Gmail connector is off. Turn it on to answer this email")
    gmail.load_credentials()


def judge_earlier(conn, proposal, earlier_was_right):
    """On a follow-up to an automatic reply, the reviewer also says whether that reply was right."""
    email = conn.execute("SELECT * FROM emails WHERE id = ?", (proposal["email_id"],)).fetchone()
    answered = trust.get_answered(conn, email)
    if not trust.needs_verdict(conn, answered):
        return
    if earlier_was_right is None:
        raise RuleError("Say whether the agent's earlier automatic reply was right")
    trust.record(conn, answered, "follow_up", "earlier_right" if earlier_was_right else "mistake")


def execute_action(proposal_id: int, actor: str, reply: str | None = None, refund_cents: int | None = None,
                   earlier_was_right: bool | None = None):
    """Refund (simulated) and send the reply. actor is 'auto' or 'human'.

    A human can change the reply or the amount, which is then checked like any other.

    Raises RuleError or GmailError before anything changes. Once the refund is
    recorded, a failed send is stored on the proposal so it can be retried.
    """
    check_can_send(proposal_id)  # don't refund if the customer can't be told
    with connect() as conn:
        # Take the write lock first, so two clicks can't both see 'pending'.
        conn.execute("BEGIN IMMEDIATE")
        proposal = get_proposal(conn, proposal_id)
        if proposal["status"] != "pending":
            raise RuleError(f"Proposal is already {proposal['status']}")
        kind = "approved"
        if actor == "human":
            judge_earlier(conn, proposal, earlier_was_right)
            kind = apply_edits(conn, proposal, reply, refund_cents)
            proposal = get_proposal(conn, proposal_id)
        else:
            # Check again: the score may have dropped, or the agent been stopped, since the proposal.
            source, version = trust.get_origin(conn, proposal_id)
            if not conn.execute("SELECT running FROM agent_switch").fetchone()["running"]:
                raise RuleError("The agent was stopped")
            if problem := why_not_automatic(proposal["refund_cents"], trust.get_score(conn, source, version)):
                raise RuleError(problem)
        if proposal["order_id"]:
            # Check the rules again: the order may have changed since the proposal.
            window = conn.execute(
                "SELECT refund_window_days FROM runs WHERE id = ?", (proposal["run_id"],)).fetchone()[0]
            order = get_customer_order(conn, proposal["order_id"], proposal["email_id"])
            check_refund(order, proposal["refund_cents"], window)
            conn.execute("UPDATE orders SET status = 'refunded', refunded_cents = ? WHERE id = ?",
                         (proposal["refund_cents"], order["id"]))
        if actor == "human" and not is_redraft(conn, proposal):
            trust.record(conn, proposal, "decision", kind)
        conn.execute(
            "UPDATE proposals SET status = 'approved', approved_by = ?, approved_at = CURRENT_TIMESTAMP, "
            "reply_status = 'sending' WHERE id = ?", (actor, proposal_id))
    _send(proposal_id)


def apply_edits(conn, proposal, reply, refund_cents) -> str:
    """Save the reviewer's changes, keeping the agent's version, and return what they amount to."""
    reply = proposal["reply"] if reply is None else reply.replace("\r\n", "\n").strip()
    refund_cents = proposal["refund_cents"] if refund_cents is None else refund_cents
    if not reply:
        raise RuleError("The reply can't be empty")
    if refund_cents != proposal["refund_cents"] and (not proposal["order_id"] or refund_cents <= 0):
        raise RuleError("Only a refund's amount can be changed, and it must be more than 0. "
                        "To refuse a refund, reject it")
    new_wording = reply != proposal["reply"].strip()
    new_amount = refund_cents != proposal["refund_cents"]
    if not new_wording and not new_amount:
        return "approved"
    conn.execute(
        "UPDATE proposals SET original_reply = reply, original_refund_cents = refund_cents, reply = ?, "
        "refund_cents = ? WHERE id = ?", (reply, refund_cents, proposal["id"]))
    return "edited_amount" if new_amount else "edited_wording"


def reject(proposal_id: int, reason: str, note: str = "", earlier_was_right: bool | None = None) -> int:
    """Turn a proposal down and queue a run that drafts a different reply. Returns the run's id.

    reason is 'agent_mistake', which costs the agent points, or 'business', which doesn't.
    """
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        proposal = get_proposal(conn, proposal_id)
        if proposal["status"] != "pending":
            raise RuleError("Only a pending proposal can be rejected")
        judge_earlier(conn, proposal, earlier_was_right)
        if not is_redraft(conn, proposal):
            trust.record(conn, proposal, "decision", REJECT_REASONS[reason])
        conn.execute(
            "UPDATE proposals SET status = 'rejected', rejected_at = CURRENT_TIMESTAMP, reject_reason = ?, "
            "reject_note = ? WHERE id = ?", (reason, note.strip() or None, proposal_id))
        try:
            return conn.execute("INSERT INTO runs (email_id, status) VALUES (?, 'queued')",
                                (proposal["email_id"],)).lastrowid
        except sqlite3.IntegrityError:  # its run hasn't been marked finished yet; undoes the rejection
            raise RuleError("The agent is still finishing this email. Try again in a moment")


def retry_reply(proposal_id: int):
    """Try a failed reply again. The refund isn't repeated."""
    check_can_send(proposal_id)
    with connect() as conn:
        claimed = conn.execute(
            "UPDATE proposals SET reply_status = 'sending', reply_error = NULL "
            "WHERE id = ? AND reply_status = 'failed'", (proposal_id,)).rowcount
    if not claimed:
        raise RuleError("There is no failed reply to send again")
    _send(proposal_id)


def _send(proposal_id):
    with connect() as conn:
        proposal = get_proposal(conn, proposal_id)
        incoming = conn.execute(
            "SELECT emails.*, gmail_thread_id, source FROM emails JOIN conversations "
            "ON conversations.id = conversation_id WHERE emails.id = ?", (proposal["email_id"],)).fetchone()
    if incoming["source"] == "demo":
        sender = "support@example.com"
        subject = incoming["subject"]
        sent = {"gmail_message_id": f"sent-demo-{proposal_id}",
                "subject": subject if subject.lower().startswith("re:") else f"Re: {subject}"}
    else:
        sender = gmail.support_email()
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
            "received_at, proposal_id) VALUES (?, 'out', ?, ?, ?, ?, CURRENT_TIMESTAMP, ?)",
            (incoming["conversation_id"], sent["gmail_message_id"], sender, sent["subject"], proposal["reply"],
             proposal_id))
