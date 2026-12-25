"""The demo mailbox: fictional customers, orders and emails that can be reset at any time.

The emails are made up, but the agent that answers them is real. Demo mail never touches Gmail.
"""
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import inbox
import worker
from db import connect
from policy import RuleError

DATA = json.loads((Path(__file__).parent / "demo_data.json").read_text(encoding="utf-8"))
NAMES = {c["email"]: c["name"] for c in DATA["customers"]}


def load_orders(conn):
    """Add the demo orders if they're missing. Dates count back from today, so the refund window holds."""
    if conn.execute("SELECT 1 FROM orders WHERE source = 'demo'").fetchone():
        return
    conn.executemany(
        "INSERT INTO orders (id, source, customer_name, customer_email, item, price_cents, delivered_on, status, "
        "refunded_cents) VALUES (?, 'demo', ?, ?, ?, ?, ?, ?, ?)",
        [(o["id"], NAMES[o["customer"]], o["customer"], o["item"], o["price_cents"],
          (date.today() - timedelta(days=o["delivered_days_ago"])).isoformat(),
          "refunded" if o["refunded"] else "delivered", o["price_cents"] if o["refunded"] else 0)
         for o in DATA["orders"]])


def setup():
    with connect() as conn:
        load_orders(conn)


def reset():
    """Put the demo mailbox back to its first state. Gmail's data stays."""
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        demo_emails = ("SELECT emails.id FROM emails JOIN conversations ON conversations.id = conversation_id "
                       "WHERE source = 'demo'")
        if conn.execute(
                f"SELECT 1 FROM runs WHERE status = 'running' AND email_id IN ({demo_emails}) UNION ALL "
                f"SELECT 1 FROM proposals WHERE reply_status = 'sending' AND email_id IN ({demo_emails})").fetchone():
            raise RuleError("The agent is working on a demo email. Stop it, or try again when it has finished")
        conn.execute("DELETE FROM score_events WHERE source = 'demo'")
        conn.execute(f"DELETE FROM tool_calls WHERE run_id IN (SELECT id FROM runs WHERE email_id IN ({demo_emails}))")
        conn.execute(f"UPDATE emails SET proposal_id = NULL WHERE id IN ({demo_emails})")
        conn.execute(f"DELETE FROM proposals WHERE email_id IN ({demo_emails})")
        conn.execute(f"DELETE FROM runs WHERE email_id IN ({demo_emails})")
        conn.execute("DELETE FROM emails WHERE conversation_id IN (SELECT id FROM conversations WHERE source = 'demo')")
        conn.execute("DELETE FROM conversations WHERE source = 'demo'")
        conn.execute("DELETE FROM orders WHERE source = 'demo'")
        load_orders(conn)


def arrived(conn) -> set[str]:
    return {row["gmail_message_id"] for row in conn.execute(
        "SELECT gmail_message_id FROM emails WHERE direction = 'in' AND gmail_message_id LIKE 'demo-%'")}


def deliver(entry, message_id, subject, body) -> int:
    return inbox.save({
        "gmail_message_id": message_id, "gmail_thread_id": f"demo-{entry['key']}", "message_id_header": "",
        "references_header": "", "from_name": NAMES[entry["customer"]], "from_email": entry["customer"],
        "subject": subject, "body": body, "skipped_reason": None,
        "received_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
    }, source="demo")


def send(count: int | None = None):
    """Deliver the next demo emails, or all that are left, and queue the agent for them."""
    with connect() as conn:
        done = arrived(conn)
    waiting = [e for e in DATA["emails"] if f"demo-{e['key']}" not in done]
    worker.submit([deliver(e, f"demo-{e['key']}", e["subject"], e["body"]) for e in waiting[:count]])


def send_follow_ups():
    """Customers write back once our reply is out, if it is the kind of reply their script waits for."""
    with connect() as conn:
        done = arrived(conn)
        answered = {row["gmail_message_id"]: row["kind"] for row in conn.execute(
            "SELECT gmail_message_id, COALESCE(reply_kind, 'refund') AS kind FROM proposals "
            "JOIN emails ON emails.id = proposals.email_id "
            "WHERE reply_status = 'sent' AND gmail_message_id LIKE 'demo-%'")}
    for e in DATA["emails"]:
        follow_up, message_id = e.get("follow_up"), f"demo-{e['key']}-reply"
        if follow_up and message_id not in done and answered.get(f"demo-{e['key']}") == follow_up["after"]:
            worker.submit([deliver(e, message_id, f"Re: {e['subject']}", follow_up["body"])])


def status(conn) -> dict:
    """How much has been sent, and how often the agent's first proposal was the expected one."""
    expected = {f"demo-{e['key']}": e["expected"] for e in DATA["emails"]}
    expected |= {f"demo-{e['key']}-reply": e["follow_up"]["expected"] for e in DATA["emails"] if "follow_up" in e}
    firsts = conn.execute(
        "SELECT gmail_message_id, COALESCE(original_refund_cents, refund_cents) AS cents, reply_kind FROM proposals "
        "JOIN emails ON emails.id = proposals.email_id WHERE gmail_message_id LIKE 'demo-%' "
        "AND proposals.id = (SELECT MIN(id) FROM proposals AS p WHERE p.email_id = emails.id)").fetchall()

    def matches(row):
        want = expected[row["gmail_message_id"]]
        return row["cents"] == want["refund_cents"] if "refund_cents" in want else (
            row["cents"] == 0 and row["reply_kind"] in want["kinds"])

    done = arrived(conn)
    return {"total": len(DATA["emails"]), "sent": sum(f"demo-{e['key']}" in done for e in DATA["emails"]),
            "judged": len(firsts), "matched": sum(map(matches, firsts))}
