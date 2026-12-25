"""The inbox watcher: every 15 seconds, save new mail and start the agent on it.

Gmail is only checked while its connector is on.
"""
import logging
import threading
import webbrowser

import demo
import gmail
import worker
from db import connect, gmail_enabled

POLL_SECONDS = 15
SIGN_IN_URL = "http://127.0.0.1:8000/gmail/connect"

log = logging.getLogger("uvicorn.error")
_stop = threading.Event()
_wake = threading.Event()
_thread = None


def start():
    global _thread
    _stop.clear()
    _thread = threading.Thread(target=watch, name="inbox", daemon=True)
    _thread.start()


def stop():
    _stop.set()
    _wake.set()
    _thread.join(timeout=5)


def check_now():
    """Skip the rest of the current wait, for example right after sign-in."""
    _wake.set()


def watch():
    if gmail_is_on() and gmail.setup_problem() is None and not gmail.TOKEN_FILE.exists():
        # First run: open the sign-in page once the server has had time to start.
        threading.Timer(2, webbrowser.open, [SIGN_IN_URL]).start()
    while not _stop.is_set():
        _wake.clear()
        try:
            demo.send_follow_ups()
        except Exception:
            log.exception("Sending demo follow-ups failed")
        try:
            if gmail_is_on():
                poll()
                gmail.set_status(None)
        except gmail.GmailError as e:
            gmail.set_status(str(e))
        except Exception as e:
            log.exception("Checking the inbox failed")
            gmail.set_status(f"Checking the inbox failed: {e}")
        _wake.wait(POLL_SECONDS)


def gmail_is_on() -> bool:
    with connect() as conn:
        return gmail_enabled(conn)


def poll():
    if not gmail_is_on():
        return
    svc = gmail.service()
    gmail.check_account(svc)
    message_ids = gmail.new_message_ids(svc)
    if not message_ids:
        return
    label_id = gmail.processed_label_id(svc)
    for message_id in message_ids:
        with connect() as conn:
            known = conn.execute("SELECT 1 FROM emails WHERE gmail_message_id = ?", (message_id,)).fetchone()
        if not known:
            run_id = save(gmail.fetch(svc, message_id))
            if run_id:
                worker.submit([run_id])
        # Label last. If this fails the message comes back next time, and is only labelled.
        gmail.mark_processed(svc, message_id, label_id)


def save(message: dict, source="gmail") -> int | None:
    """Store an email in its conversation and queue a run, together or not at all."""
    with connect() as conn:
        thread_id = message.pop("gmail_thread_id")
        conn.execute("INSERT OR IGNORE INTO conversations (gmail_thread_id, source) VALUES (?, ?)", (thread_id, source))
        conversation_id = conn.execute(
            "SELECT id FROM conversations WHERE gmail_thread_id = ?", (thread_id,)).fetchone()["id"]
        email_id = conn.execute(
            "INSERT INTO emails (conversation_id, direction, gmail_message_id, message_id_header, "
            "references_header, from_name, from_email, subject, body, received_at, skipped_reason) "
            "VALUES (:conversation_id, 'in', :gmail_message_id, :message_id_header, :references_header, "
            ":from_name, :from_email, :subject, :body, :received_at, :skipped_reason)",
            {**message, "conversation_id": conversation_id},
        ).lastrowid
        if message["skipped_reason"]:
            return None
        return conn.execute("INSERT INTO runs (email_id, status) VALUES (?, 'queued')", (email_id,)).lastrowid
