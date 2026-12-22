"""SQLite schema, seed data and connection helper."""
import sqlite3
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path

DB_PATH = Path(__file__).parent / "support.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (
    id TEXT PRIMARY KEY,
    customer_name TEXT NOT NULL,
    customer_email TEXT NOT NULL,
    item TEXT NOT NULL,
    price_cents INTEGER NOT NULL,
    delivered_on TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'delivered',      -- delivered | refunded
    refunded_cents INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS emails (
    id INTEGER PRIMARY KEY,
    from_email TEXT NOT NULL,
    subject TEXT NOT NULL,
    body TEXT NOT NULL
);
-- The user's current refund rules: a single row, copied onto each run when it starts.
CREATE TABLE IF NOT EXISTS settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    auto_approve_cents INTEGER NOT NULL DEFAULT 5000,   -- up to this: no human needed
    max_refund_cents INTEGER NOT NULL DEFAULT 20000,    -- above this: rejected
    refund_window_days INTEGER NOT NULL DEFAULT 30,
    full_autonomy INTEGER NOT NULL DEFAULT 0            -- 1: no refund waits for a human
);
INSERT OR IGNORE INTO settings (id) VALUES (1);
-- One row each time the agent works on an email.
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY,
    email_id INTEGER NOT NULL REFERENCES emails(id),
    status TEXT NOT NULL DEFAULT 'running',        -- running | completed | failed
    summary TEXT,                                  -- agent's closing text, or the error
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    -- The rules this run used. Defaults match how runs worked before settings existed.
    auto_approve_cents INTEGER NOT NULL DEFAULT 0,
    max_refund_cents INTEGER NOT NULL DEFAULT 20000,
    refund_window_days INTEGER NOT NULL DEFAULT 30,
    full_autonomy INTEGER NOT NULL DEFAULT 0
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
CREATE TABLE IF NOT EXISTS proposals (
    id INTEGER PRIMARY KEY,
    run_id INTEGER NOT NULL REFERENCES runs(id),
    email_id INTEGER NOT NULL REFERENCES emails(id),
    order_id TEXT NOT NULL REFERENCES orders(id),
    refund_cents INTEGER NOT NULL,
    reply TEXT NOT NULL,
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',        -- pending | approved
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    approved_at TEXT,
    approved_by TEXT                               -- auto | human
);
-- The database itself blocks two runs, or two pending proposals, for one email.
CREATE UNIQUE INDEX IF NOT EXISTS one_active_run
    ON runs(email_id) WHERE status = 'running';
CREATE UNIQUE INDEX IF NOT EXISTS one_pending_proposal
    ON proposals(email_id) WHERE status = 'pending';
"""

# Columns added after the first version, for databases created before them.
ADDED_COLUMNS = [
    ("runs", "auto_approve_cents", "INTEGER NOT NULL DEFAULT 0"),
    ("runs", "max_refund_cents", "INTEGER NOT NULL DEFAULT 20000"),
    ("runs", "refund_window_days", "INTEGER NOT NULL DEFAULT 30"),
    ("proposals", "approved_by", "TEXT"),
    ("settings", "full_autonomy", "INTEGER NOT NULL DEFAULT 0"),
    ("runs", "full_autonomy", "INTEGER NOT NULL DEFAULT 0"),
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
        # A run still marked running at startup was cut off by a shutdown.
        conn.execute(
            "UPDATE runs SET status = 'failed', summary = 'Server stopped during the run' "
            "WHERE status = 'running'"
        )
        if conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0:
            seed(conn)


def seed(conn):
    conn.execute(
        "INSERT INTO orders (id, customer_name, customer_email, item, price_cents, delivered_on) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        ("1001", "Maya Chen", "maya@example.com", "Aurora Wireless Headphones", 7999,
         (date.today() - timedelta(days=10)).isoformat()),
    )
    conn.execute(
        "INSERT INTO emails (from_email, subject, body) VALUES (?, ?, ?)",
        ("maya@example.com", "Headphones stopped working",
         "Hi,\n\nMy Aurora headphones from order #1001 arrived last week and the left side "
         "has already stopped working. I tried resetting them and charging them overnight, "
         "but there's still no sound on that side.\n\nCould I get a refund?\n\nThanks,\nMaya"),
    )
