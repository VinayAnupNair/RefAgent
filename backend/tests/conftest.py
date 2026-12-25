"""Tests run on a temporary database, with stand-ins for Gmail and the second check. Nothing reaches the network."""
import base64
import email
import email.policy
import sys
from email.message import EmailMessage
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

import agent  # noqa: E402
import db  # noqa: E402
import gmail  # noqa: E402
import inbox  # noqa: E402
import main  # noqa: E402
import trust  # noqa: E402
import worker  # noqa: E402

SUPPORT = "support@example.com"
CUSTOMER = "pat@example.com"


class Call:
    def __init__(self, action):
        self.action = action

    def execute(self, num_retries=0):
        return self.action()


class FakeGmail:
    """The few Gmail API calls RefAgent makes, kept in memory."""

    def __init__(self):
        self.address, self.labels, self.mail, self.sent = SUPPORT, [], {}, []
        self.fail_label = self.fail_send = None

    def users(self): return self
    def messages(self): return Messages(self)

    def getProfile(self, userId):
        return Call(lambda: {"emailAddress": self.address})

    def deliver(self, body="Hello", sender=f"Pat Lee <{CUSTOMER}>", subject="RefAgent help", thread=None, html=None, **headers):
        number = len(self.mail) + 1
        message = EmailMessage()
        message["From"], message["To"], message["Subject"] = sender, SUPPORT, subject
        message["Message-ID"] = f"<customer-{number}@mail.example.com>"
        for name, value in headers.items():
            message[name.replace("_", "-")] = value
        if html:
            message.set_content(html, subtype="html")
        else:
            message.set_content(body)
        self.mail[f"m{number}"] = {
            "id": f"m{number}", "subject": subject, "threadId": thread or f"t{number}", "internalDate": "1767225600000",
            "labelIds": ["INBOX", "UNREAD"], "raw": base64.urlsafe_b64encode(message.as_bytes()).decode()}
        return f"m{number}"


class Messages:
    def __init__(self, box): self.box = box

    def list(self, userId, labelIds, q, maxResults):
        new = [m for m in self.box.mail.values() if "processed" not in m["labelIds"]]
        return Call(lambda: {"messages": [{"id": m["id"]} for m in reversed(new)]})

    def get(self, userId, id, format, metadataHeaders=None):
        mail = self.box.mail[id]
        if format == "metadata":
            return Call(lambda: {"id": id, "payload": {"headers": [{"name": "Subject", "value": mail["subject"]}]}})
        return Call(lambda: mail)

    def modify(self, userId, id, body):
        def run():
            if self.box.fail_label:
                raise self.box.fail_label
            self.box.mail[id]["labelIds"] += body["addLabelIds"]
        return Call(run)

    def send(self, userId, body):
        def run():
            if self.box.fail_send:
                raise self.box.fail_send
            raw = base64.urlsafe_b64decode(body["raw"])
            self.box.sent.append((body["threadId"], email.message_from_bytes(raw, policy=email.policy.default)))
            return {"id": f"s{len(self.box.sent)}"}
        return Call(run)


@pytest.fixture
def box(tmp_path, monkeypatch):
    fake = FakeGmail()
    monkeypatch.setenv("SUPPORT_EMAIL", SUPPORT)
    monkeypatch.setenv("DEMO_CUSTOMER_EMAILS", CUSTOMER)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test.db")
    for name in ("CREDENTIALS_FILE", "TOKEN_FILE"):
        path = tmp_path / name
        path.write_text("{}")
        monkeypatch.setattr(gmail, name, path)
    monkeypatch.setattr(gmail, "load_credentials", lambda: None)
    monkeypatch.setattr(gmail, "_build", lambda creds: fake)
    monkeypatch.setattr(gmail, "processed_label_id", lambda svc: "processed")
    fake.submitted = []
    monkeypatch.setattr(worker, "submit", fake.submitted.extend)
    monkeypatch.setattr(gmail, "_other_mail", set())
    monkeypatch.setattr(agent, "check", lambda *args: (True, "Looks right"))
    db.init_db()
    with db.connect() as conn:
        conn.execute("UPDATE settings SET gmail_enabled = 1")
        db.seed_orders(conn)
    return fake


@pytest.fixture
def api(box):
    from fastapi.testclient import TestClient
    return TestClient(main.app)  # not entered, so no background threads start


@pytest.fixture
def rows(box):
    def query(sql, *args):
        with db.connect() as conn:
            return [dict(r) for r in conn.execute(sql, args)]
    return query


@pytest.fixture
def propose(box, rows):
    """Deliver an email and act as the agent proposing something for it."""
    def run(cents=0, order_id=None, kind="answer", **mail):
        box.deliver(**mail)
        inbox.poll()
        email_row = rows("SELECT * FROM emails WHERE direction = 'in' ORDER BY id DESC LIMIT 1")[0]
        run_id = rows("SELECT id FROM runs WHERE email_id = ?", email_row["id"])[0]["id"]
        worker.claim(run_id)
        args = {"reason": "test", "reply": "Hi Pat,\n\nThanks.\n\nSupport Team"}
        if cents:
            args.update(order_id=order_id, refund_cents=cents)
        else:
            args["kind"] = kind
        result, is_error = agent.run_tool(run_id, email_row, "propose_refund" if cents else "propose_reply", args)
        assert not is_error, result
        with db.connect() as conn:
            conn.execute("UPDATE runs SET status = 'completed' WHERE id = ?", (run_id,))
        return run_id, result["proposal_id"]
    return run


@pytest.fixture
def finish(rows):
    """What happens after the agent's proposal: hold it, or check it and carry it out."""
    def run(run_id, proposal_id):
        email_row = rows("SELECT * FROM emails WHERE id = (SELECT email_id FROM runs WHERE id = ?)", run_id)[0]
        return agent.finish(run_id, email_row, proposal_id)
    return run


@pytest.fixture
def set_score(box):
    """Give the agent a score, as if people had judged its work."""
    def run(score, source="gmail"):
        with db.connect() as conn:
            now = trust.get_score(conn, source, agent.AGENT_VERSION)
            conn.execute("INSERT INTO score_events (source, agent_version, basis, kind, points) "
                         "VALUES (?, ?, 'reset', 'reset', ?)", (source, agent.AGENT_VERSION, score - now))
    return run


@pytest.fixture
def score(box):
    def run(source="gmail"):
        with db.connect() as conn:
            return trust.get_score(conn, source, agent.AGENT_VERSION)
    return run
