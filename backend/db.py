"""SQLite schema, store data and connection helper. All times are stored in UTC."""
import os
import sqlite3
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path

DB_PATH = Path(__file__).parent / "refagent.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL DEFAULT 'gmail',         -- demo | gmail: the mailbox it belongs to
    customer_name TEXT NOT NULL,
    customer_email TEXT NOT NULL,
    item TEXT NOT NULL,
    price_cents INTEGER NOT NULL,
    delivered_on TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'delivered',      -- delivered | refunded
    refunded_cents INTEGER NOT NULL DEFAULT 0
);
-- One row per email thread. Demo threads have made-up ids starting with 'demo-'.
CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL DEFAULT 'gmail',
    gmail_thread_id TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
-- Every message in those threads: customer mail ('in') and the replies we sent ('out').
CREATE TABLE IF NOT EXISTS emails (
    id INTEGER PRIMARY KEY,
    conversation_id INTEGER NOT NULL REFERENCES conversations(id),
    direction TEXT NOT NULL,                       -- in | out
    gmail_message_id TEXT NOT NULL UNIQUE,         -- the database itself blocks double pickup
    message_id_header TEXT NOT NULL DEFAULT '',    -- Message-ID, needed to thread our reply
    references_header TEXT NOT NULL DEFAULT '',
    from_name TEXT NOT NULL DEFAULT '',
    from_email TEXT NOT NULL,
    subject TEXT NOT NULL,
    body TEXT NOT NULL,
    received_at TEXT NOT NULL,                     -- for 'out', when it was sent
    skipped_reason TEXT,                           -- set when the agent must not answer it
    proposal_id INTEGER REFERENCES proposals(id)   -- for 'out', the proposal it carried out
);
-- What the user can set: a single row. The refund window is copied onto each run when it starts.
CREATE TABLE IF NOT EXISTS settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    refund_window_days INTEGER NOT NULL DEFAULT 30,
    gmail_enabled INTEGER NOT NULL DEFAULT 0            -- 0: Gmail is never read or used to send
);
INSERT OR IGNORE INTO settings (id) VALUES (1);
-- The start/stop switch. While it's off, mail still arrives but waits as 'queued'.
CREATE TABLE IF NOT EXISTS agent_switch (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    running INTEGER NOT NULL DEFAULT 1
);
INSERT OR IGNORE INTO agent_switch (id) VALUES (1);
-- One row each time the agent works on an email.
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY,
    email_id INTEGER NOT NULL REFERENCES emails(id),
    status TEXT NOT NULL DEFAULT 'running',        -- queued | running | completed | failed
    summary TEXT,                                  -- agent's closing text, or the error
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    auto_approve_cents INTEGER NOT NULL DEFAULT 0, -- the limit the agent had earned when it started
    refund_window_days INTEGER NOT NULL DEFAULT 30,
    agent_version TEXT                             -- model, prompt and tools, hashed
);
-- Every tool call, its result, and the agent's stated reason.
CREATE TABLE IF NOT EXISTS tool_calls (
    id INTEGER PRIMARY KEY,
    run_id INTEGER NOT NULL REFERENCES runs(id),
    tool_name TEXT NOT NULL,
    input_json TEXT NOT NULL,
    reason TEXT NOT NULL,
    result_json TEXT NOT NULL,
    is_error INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
-- What the agent wants to do: refund and reply, or only reply (order_id NULL, 0 cents).
CREATE TABLE IF NOT EXISTS proposals (
    id INTEGER PRIMARY KEY,
    run_id INTEGER NOT NULL REFERENCES runs(id),
    email_id INTEGER NOT NULL REFERENCES emails(id),
    order_id TEXT REFERENCES orders(id),
    refund_cents INTEGER NOT NULL DEFAULT 0,
    reply TEXT NOT NULL,
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',        -- pending | approved | rejected
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    approved_at TEXT,
    approved_by TEXT,                              -- auto | human
    reply_status TEXT,                             -- sending | sent | failed, once approved
    reply_error TEXT,
    rejected_at TEXT,
    reject_note TEXT,
    reject_reason TEXT,                            -- agent_mistake | business
    reply_kind TEXT,                               -- question | answer | decline; NULL for a refund
    hold_reason TEXT,                              -- why a person has to look at it
    check_ok INTEGER,                              -- the second check; NULL if it didn't run
    check_reason TEXT,
    original_reply TEXT,                           -- the agent's version, if a person edited it
    original_refund_cents INTEGER,
    CHECK ((order_id IS NULL) = (refund_cents = 0))
);
-- Every change to the trust score. The score is the start value plus these points.
CREATE TABLE IF NOT EXISTS score_events (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,                          -- demo | gmail
    agent_version TEXT NOT NULL,
    proposal_id INTEGER REFERENCES proposals(id),  -- NULL for a reset
    basis TEXT NOT NULL,                           -- decision | follow_up | reset
    kind TEXT NOT NULL,                            -- a key of policy.POINTS, or reset
    points INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
-- A proposal is scored once per basis, however often someone clicks.
CREATE UNIQUE INDEX IF NOT EXISTS one_score_per_basis ON score_events(proposal_id, basis);
-- The database itself blocks two open runs, or two pending proposals, for one email.
CREATE UNIQUE INDEX IF NOT EXISTS one_open_run
    ON runs(email_id) WHERE status IN ('queued', 'running');
CREATE UNIQUE INDEX IF NOT EXISTS one_pending_proposal
    ON proposals(email_id) WHERE status = 'pending';
"""

# For Gmail, every address in DEMO_CUSTOMER_EMAILS gets these: item, price in cents, days since delivery.
DEMO_ORDERS = [
    ("Braided USB-C Cable", 1999, 4),
    ("Glide Wireless Mouse", 3499, 7),
    ("Halo Desk Lamp", 4500, 12),
    ("Slim Phone Case", 1499, 3),
    ("Volt Power Bank", 3999, 15),
    ("Travel Wall Charger", 2499, 9),
    ("Aurora Wireless Headphones", 7999, 6),
    ("Quartz Mechanical Keyboard", 8900, 11),
    ("Pulse Bluetooth Speaker", 5999, 8),
    ("Orbit Smart Watch", 14900, 14),
    ("Clarity HD Webcam", 6900, 5),
    ("Vista 27-inch Monitor", 24900, 10),
    ("Nimbus Robot Vacuum", 32900, 13),
    ("Echo Studio Microphone", 11900, 48),
    ("Drift Gaming Controller", 5499, 62),
]


# Columns added since the first Gmail version, for databases created before them.
ADDED_COLUMNS = [
    ("orders", "source", "TEXT NOT NULL DEFAULT 'gmail'"),
    ("conversations", "source", "TEXT NOT NULL DEFAULT 'gmail'"),
    ("emails", "proposal_id", "INTEGER REFERENCES proposals(id)"),
    ("settings", "gmail_enabled", "INTEGER NOT NULL DEFAULT 0"),
    ("runs", "agent_version", "TEXT"),
    ("proposals", "rejected_at", "TEXT"),
    ("proposals", "reject_note", "TEXT"),
    ("proposals", "reject_reason", "TEXT"),
    ("proposals", "reply_kind", "TEXT"),
    ("proposals", "hold_reason", "TEXT"),
    ("proposals", "check_ok", "INTEGER"),
    ("proposals", "check_reason", "TEXT"),
    ("proposals", "original_reply", "TEXT"),
    ("proposals", "original_refund_cents", "INTEGER"),
]


@contextmanager
def connect():
    """Open a connection; commit on success, roll back on any exception."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def init_db():
    with connect() as conn:
        conn.executescript(SCHEMA)
        for table, column, definition in ADDED_COLUMNS:
            if column not in [row["name"] for row in conn.execute(f"PRAGMA table_info({table})")]:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
        # Anything still in progress at startup was cut off by a shutdown.
        conn.execute(
            "UPDATE runs SET status = 'failed', summary = 'Server stopped during the run' "
            "WHERE status = 'running'"
        )
        conn.execute(
            "UPDATE proposals SET reply_status = 'failed', reply_error = "
            "'The server stopped while sending. Check the thread in Gmail before you retry' "
            "WHERE reply_status = 'sending'"
        )
        if gmail_enabled(conn):
            seed_orders(conn)


def gmail_enabled(conn) -> bool:
    return bool(conn.execute("SELECT gmail_enabled FROM settings").fetchone()[0])


def demo_customers() -> list[str]:
    addresses = os.getenv("DEMO_CUSTOMER_EMAILS", "").split(",")
    return list(dict.fromkeys(a.strip().lower() for a in addresses if a.strip()))


def seed_orders(conn):
    """Give each demo address its set of orders, unless it already has some."""
    def delivered(days):
        return (date.today() - timedelta(days=days)).isoformat()

    for address in demo_customers():
        if conn.execute("SELECT 1 FROM orders WHERE customer_email = ? AND source = 'gmail'", (address,)).fetchone():
            continue
        last = conn.execute("SELECT MAX(CAST(id AS INTEGER)) FROM orders").fetchone()[0]
        start = max(last or 0, 2000) + 1
        conn.executemany(
            "INSERT INTO orders (id, customer_name, customer_email, item, price_cents, delivered_on) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            [(str(start + i), address.split("@")[0], address, item, cents, delivered(days))
             for i, (item, cents, days) in enumerate(DEMO_ORDERS)],
        )
