"""The trust score: a log of what people decided about the agent's work, added up.

Each version of the agent, and each mailbox (demo or gmail), has its own score. Trust earned
on demo emails never applies to real customers.
"""
from policy import START_SCORE, score_change


def get_score(conn, source: str, version: str) -> int:
    return START_SCORE + conn.execute(
        "SELECT COALESCE(SUM(points), 0) FROM score_events WHERE source = ? AND agent_version = ?",
        (source, version)).fetchone()[0]


def get_origin(conn, proposal_id: int):
    """The mailbox and agent version a proposal came from."""
    return conn.execute(
        "SELECT source, agent_version FROM proposals JOIN runs ON runs.id = run_id "
        "JOIN emails ON emails.id = proposals.email_id JOIN conversations ON conversations.id = conversation_id "
        "WHERE proposals.id = ?", (proposal_id,)).fetchone()


def record(conn, proposal, basis: str, kind: str):
    """Log a person's verdict on a proposal. basis is 'decision' or 'follow_up'.

    Call inside a write transaction, so the score can't change between reading and logging.
    """
    source, version = get_origin(conn, proposal["id"])
    if version is None:  # from before the score existed
        return
    points = score_change(kind, proposal["order_id"] is not None, get_score(conn, source, version))
    conn.execute(
        "INSERT INTO score_events (source, agent_version, proposal_id, basis, kind, points) VALUES (?, ?, ?, ?, ?, ?)",
        (source, version, proposal["id"], basis, kind, points))


def reset(conn, source: str, version: str):
    conn.execute(
        "INSERT INTO score_events (source, agent_version, basis, kind, points) VALUES (?, ?, 'reset', 'reset', ?)",
        (source, version, START_SCORE - get_score(conn, source, version)))


def get_answered(conn, email):
    """The proposal this customer is writing back about, or None if this isn't a follow-up.

    An answer to a question we asked isn't one either: it carries on normally.
    """
    last = conn.execute(
        "SELECT proposals.* FROM emails JOIN proposals ON proposals.id = emails.proposal_id "
        "WHERE emails.conversation_id = ? AND emails.direction = 'out' AND emails.id < ? "
        "ORDER BY emails.id DESC LIMIT 1", (email["conversation_id"], email["id"])).fetchone()
    return None if last is None or last["reply_kind"] == "question" else last


def needs_verdict(conn, answered) -> bool:
    """True if nobody has judged that reply yet, because it went out automatically."""
    return answered is not None and answered["approved_by"] == "auto" and conn.execute(
        "SELECT 1 FROM score_events WHERE proposal_id = ? AND basis = 'follow_up'", (answered["id"],)).fetchone() is None
