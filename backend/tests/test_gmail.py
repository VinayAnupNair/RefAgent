"""Part 1: mail comes in once, stays in its conversation, and replies go out in the thread."""
import json

import agent
import gmail
import inbox
import pytest

from conftest import CUSTOMER, SUPPORT


def order_priced(rows, cents):
    return rows("SELECT id FROM orders WHERE customer_email = ? AND price_cents = ?", CUSTOMER, cents)[0]["id"]


def test_new_mail_is_saved_labelled_and_queued(box, rows):
    box.deliver("My cable broke", subject="RefAgent: broken cable")
    inbox.poll()
    saved = rows("SELECT * FROM emails")[0]
    assert (saved["from_name"], saved["from_email"], saved["subject"], saved["body"]) == (
        "Pat Lee", CUSTOMER, "RefAgent: broken cable", "My cable broke")
    assert (saved["gmail_message_id"], saved["received_at"]) == ("m1", "2026-01-01 00:00:00")
    assert rows("SELECT gmail_thread_id FROM conversations") == [{"gmail_thread_id": "t1"}]
    assert "processed" in box.mail["m1"]["labelIds"]
    assert box.submitted == [1]


def test_mail_is_never_picked_up_twice_even_if_labelling_fails(box, rows):
    box.deliver()
    box.fail_label = OSError("network down")
    with pytest.raises(gmail.GmailError):
        inbox.poll()
    box.fail_label = None
    inbox.poll()
    inbox.poll()
    assert len(rows("SELECT * FROM emails")) == len(rows("SELECT * FROM runs")) == 1
    assert "processed" in box.mail["m1"]["labelIds"]


def test_follow_up_joins_the_conversation_and_the_agent_sees_the_history(box, rows):
    box.deliver("My lamp is broken", thread="t9")
    box.deliver("It's order 2003\n\nOn Mon, 5 Jan 2026 at 10:00, Support\n<support@example.com> wrote:\n> Which order?",
                thread="t9")
    inbox.poll()
    first, second = rows("SELECT * FROM emails ORDER BY id")
    assert first["conversation_id"] == second["conversation_id"]
    assert second["body"] == "It's order 2003"
    seen = json.loads(agent.describe_email(second))
    assert seen["earlier_messages"] == [{"from": CUSTOMER, "body": "My lamp is broken"}]
    assert seen["sender_has_orders"] is True


@pytest.mark.parametrize("mail", [
    {"sender": "no-reply@accounts.google.com"},
    {"sender": SUPPORT},
    {"Auto_Submitted": "auto-replied"},
    {"List_Unsubscribe": "<mailto:x@example.com>"},
])
def test_automated_mail_is_never_answered_or_shown(box, api, rows, mail):
    box.deliver(**mail)
    inbox.poll()
    assert rows("SELECT skipped_reason FROM emails")[0]["skipped_reason"]
    assert rows("SELECT * FROM runs") == [] and box.submitted == []
    assert api.get("/emails").json() == [] and api.get("/records").json()["emails"] == []


@pytest.mark.parametrize("subject", [
    "RefAgent", "RefAgent: refund", "[RefAgent] help", "MyRefAgentTest2", "re: REFAGENT", "Ref Agent please", "ref-agent"])
def test_refagent_anywhere_in_the_subject_is_picked_up(box, rows, subject):
    box.deliver(subject=subject)
    inbox.poll()
    assert [e["subject"] for e in rows("SELECT subject FROM emails")] == [subject]


def test_mail_without_refagent_in_the_subject_is_left_alone(box, rows):
    box.deliver(subject="Lunch on Friday?")
    box.deliver(subject="Re: REFAGENT refund")
    inbox.poll()
    assert [e["subject"] for e in rows("SELECT subject FROM emails")] == ["Re: REFAGENT refund"]
    assert box.mail["m1"]["labelIds"] == ["INBOX", "UNREAD"]


def test_html_only_mail_becomes_text(box, rows):
    box.deliver(html="<style>p{color:red}</style><p>Hi,</p><p>My mouse &amp; cable broke</p>")
    inbox.poll()
    assert rows("SELECT body FROM emails")[0]["body"] == "Hi,\nMy mouse & cable broke"


def test_approved_refund_replies_in_the_same_thread(box, api, rows, propose):
    order_id = order_priced(rows, 7999)
    _, proposal_id = propose(7999, order_id, thread="t5", subject="RefAgent headphones", References="<older@mail.example.com>")
    assert box.sent == []
    assert api.post(f"/proposals/{proposal_id}/approve").status_code == 200

    thread, reply = box.sent[0]
    assert (thread, reply["To"], reply["From"], reply["Subject"]) == ("t5", CUSTOMER, SUPPORT, "Re: RefAgent headphones")
    assert reply["In-Reply-To"] == "<customer-1@mail.example.com>"
    assert reply["References"] == "<older@mail.example.com> <customer-1@mail.example.com>"
    assert rows("SELECT status, refunded_cents FROM orders WHERE id = ?", order_id) == [
        {"status": "refunded", "refunded_cents": 7999}]
    assert [e["direction"] for e in rows("SELECT direction FROM emails ORDER BY id")] == ["in", "out"]

    assert api.post(f"/proposals/{proposal_id}/approve").status_code == 409
    assert len(box.sent) == 1


def test_small_refund_is_automatic_but_a_plain_reply_waits(box, rows, propose):
    run_id, refund = propose(1999, order_priced(rows, 1999))
    assert agent.finish(run_id, refund) == "Approved automatically"
    run_id, reply = propose()
    assert agent.finish(run_id, reply) == "Proposal saved for review"
    assert len(box.sent) == 1


def test_failed_send_is_shown_and_can_be_retried_without_refunding_twice(box, api, rows, propose):
    order_id = order_priced(rows, 7999)
    _, proposal_id = propose(7999, order_id)
    box.fail_send = OSError("timed out")
    api.post(f"/proposals/{proposal_id}/approve")
    assert rows("SELECT status, reply_status FROM proposals") == [{"status": "approved", "reply_status": "failed"}]
    box.fail_send = None
    assert api.post(f"/proposals/{proposal_id}/resend").status_code == 200
    assert api.post(f"/proposals/{proposal_id}/resend").status_code == 409
    assert len(box.sent) == 1
    assert rows("SELECT refunded_cents FROM orders WHERE id = ?", order_id)[0]["refunded_cents"] == 7999


def test_nothing_is_refunded_while_gmail_is_disconnected(box, api, rows, propose, monkeypatch):
    order_id = order_priced(rows, 7999)
    _, proposal_id = propose(7999, order_id)

    def expired():
        raise gmail.GmailDisconnected("The Gmail sign-in expired")
    monkeypatch.setattr(gmail, "load_credentials", expired)
    assert api.post(f"/proposals/{proposal_id}/approve").status_code == 503
    assert rows("SELECT status FROM proposals") == [{"status": "pending"}]
    assert rows("SELECT status FROM orders WHERE id = ?", order_id) == [{"status": "delivered"}]


def test_any_other_google_account_is_refused(box, rows):
    box.address = "personal@gmail.com"
    box.deliver()
    with pytest.raises(gmail.GmailDisconnected, match="personal@gmail.com"):
        inbox.poll()
    assert rows("SELECT * FROM emails") == []


def test_missing_setup_is_reported_not_faked(box, api):
    gmail.CREDENTIALS_FILE.unlink()
    status = api.get("/gmail").json()
    assert status["connected"] is False and "credentials.json" in status["problem"]
    assert api.get("/emails").json() == []


def test_demo_addresses_get_orders_once(box, rows):
    import db
    before = rows("SELECT * FROM orders ORDER BY id")
    db.init_db()
    assert rows("SELECT * FROM orders ORDER BY id") == before
    assert sum(o["customer_email"] == CUSTOMER for o in before) == len(db.DEMO_ORDERS)


def test_sign_in_checks_the_state_and_the_account(box, monkeypatch):
    gmail.CREDENTIALS_FILE.write_text(json.dumps({"installed": {
        "client_id": "id", "client_secret": "secret", "redirect_uris": ["http://localhost"],
        "auth_uri": "https://accounts.google.com/o/oauth2/auth", "token_uri": "https://oauth2.googleapis.com/token"}}))
    gmail.TOKEN_FILE.unlink()
    monkeypatch.setattr("google_auth_oauthlib.flow.Flow.fetch_token", lambda self, code: None)
    monkeypatch.setattr("google_auth_oauthlib.flow.Flow.credentials",
                        type("Creds", (), {"to_json": lambda self: '{"token": "x"}'})())

    def begin():
        url = gmail.start_sign_in("http://127.0.0.1:8000/gmail/callback")
        assert url.startswith("https://accounts.google.com/") and "access_type=offline" in url
        return url.split("state=")[1].split("&")[0]

    begin()
    with pytest.raises(gmail.GmailDisconnected, match="expired"):
        gmail.finish_sign_in("forged", "code")
    state = begin()
    box.address = "personal@gmail.com"
    with pytest.raises(gmail.GmailDisconnected, match="personal@gmail.com"):
        gmail.finish_sign_in(state, "code")
    assert not gmail.TOKEN_FILE.exists()
    state = begin()
    box.address = SUPPORT
    gmail.finish_sign_in(state, "code")
    assert gmail.TOKEN_FILE.exists()
