"""The demo mailbox: resettable, and completely separate from Gmail."""
import re

import pytest

import agent
import db
import demo
import gmail
import inbox
import worker
from test_review import order_priced


@pytest.fixture
def no_gmail(box, monkeypatch):
    """Demo orders loaded, the connector off, and any use of Gmail an error."""
    def used(*args, **kwargs):
        raise AssertionError("Gmail was used")
    for name in ("service", "load_credentials", "send_reply"):
        monkeypatch.setattr(gmail, name, used)
    with db.connect() as conn:
        conn.execute("UPDATE settings SET gmail_enabled = 0")
    demo.setup()


@pytest.fixture
def answer(rows, finish):
    """Act as the agent on a delivered demo email."""
    def run(message_id, tool, **args):
        email = rows("SELECT * FROM emails WHERE gmail_message_id = ?", message_id)[0]
        run_id = rows("SELECT id FROM runs WHERE email_id = ?", email["id"])[0]["id"]
        assert worker.claim(run_id)
        result, is_error = agent.run_tool(run_id, email, tool, {"reason": "r", "reply": "Hello", **args})
        assert not is_error, result
        summary = finish(run_id, email and result["proposal_id"])
        with db.connect() as conn:
            conn.execute("UPDATE runs SET status = 'completed' WHERE id = ?", (run_id,))
        return result["proposal_id"], summary
    return run


def entry(case, after=None):
    return next(e for e in demo.DATA["emails"]
                if e["case"] == case and (after is None or e.get("follow_up", {}).get("after") == after))


def order_in(e):
    return re.search(r"\b4\d{3}\b", e["body"])[0]


def test_the_data_is_consistent():
    orders = {o["id"]: o for o in demo.DATA["orders"]}
    for e in demo.DATA["emails"]:
        assert e["customer"].endswith("@example.com") and e["customer"] in demo.NAMES and "{" not in e["body"]
        if e["case"] == "nonumber":
            assert not re.search(r"\b4\d{3}\b", e["subject"] + e["body"])
            continue
        order = orders[order_in(e)]
        assert (order["customer"] == e["customer"]) == (e["case"] != "wrong")
        assert order["refunded"] == (e["case"] == "refunded")
        if "refund_cents" in e["expected"]:
            assert e["expected"]["refund_cents"] == order["price_cents"] and order["delivered_days_ago"] <= 29


def test_a_demo_email_is_answered_without_gmail(no_gmail, api, rows, answer, box):
    assert api.post("/demo/send", json={"count": 10}).json()["sent"] == 10
    api.post("/demo/send")
    assert api.get("/demo").json() == {"total": 60, "sent": 60, "judged": 0, "matched": 0}
    e = entry("small")
    _, summary = answer(f"demo-{e['key']}", "propose_refund", order_id=order_in(e),
                        refund_cents=e["expected"]["refund_cents"])
    assert summary == "Approved automatically"
    assert rows("SELECT source, COUNT(*) AS n FROM emails JOIN conversations ON conversations.id = conversation_id "
                "GROUP BY source") == [{"source": "demo", "n": 61}]
    status = api.get("/demo").json()
    assert (status["judged"], status["matched"]) == (1, 1)


def test_nothing_reads_gmail_while_it_is_off(no_gmail, box):
    box.deliver()
    inbox.poll()


def test_a_gmail_reply_is_refused_while_it_is_off(box, api, rows, propose):
    _, proposal_id = propose()
    api.put("/gmail", json={"enabled": False})
    assert api.post(f"/proposals/{proposal_id}/approve").status_code == 503
    assert box.sent == [] and rows("SELECT status FROM proposals") == [{"status": "pending"}]


def test_demo_replies_stay_out_of_gmail_when_it_is_on(box, rows, answer):
    demo.setup()
    demo.send()
    e = entry("small")
    answer(f"demo-{e['key']}", "propose_refund", order_id=order_in(e), refund_cents=e["expected"]["refund_cents"])
    assert box.sent == [] and rows("SELECT reply_status FROM proposals") == [{"reply_status": "sent"}]


def test_the_customer_writes_back_once(no_gmail, api, rows, answer):
    demo.send()
    e = entry("nonumber")
    proposal_id, _ = answer(f"demo-{e['key']}", "propose_reply", kind="question")
    demo.send_follow_ups()
    assert len(rows("SELECT id FROM emails WHERE gmail_message_id LIKE '%-reply'")) == 0  # nothing sent yet
    api.post(f"/proposals/{proposal_id}/approve")
    demo.send_follow_ups()
    demo.send_follow_ups()
    follow_ups = rows("SELECT * FROM emails WHERE gmail_message_id LIKE '%-reply'")
    assert [f["body"] for f in follow_ups] == [e["follow_up"]["body"]]
    assert len(agent.describe_email(follow_ups[0])["earlier_messages"]) == 2


def test_reset_restores_the_same_data_and_leaves_gmail_alone(box, api, rows, answer, propose, set_score, score):
    propose(1999, order_priced(rows, 1999))
    tables = ("orders", "conversations", "emails", "runs", "proposals", "tool_calls", "score_events")
    everything = lambda: {t: rows(f"SELECT * FROM {t}") for t in tables}
    demo.setup()
    before = everything()
    demo.send()
    e = entry("small")
    answer(f"demo-{e['key']}", "propose_refund", order_id=order_in(e), refund_cents=e["expected"]["refund_cents"])
    set_score(200, "demo")
    assert score("demo") == 200 and score("gmail") == 50
    assert api.post("/demo/reset").json()["sent"] == 0
    assert everything() == before and score("demo") == 50


def test_reset_is_refused_during_a_run(no_gmail, api, rows):
    demo.send(1)
    assert worker.claim(rows("SELECT id FROM runs")[0]["id"])
    assert api.post("/demo/reset").status_code == 409
    assert len(rows("SELECT id FROM emails")) == 1


def test_a_real_email_cannot_reach_a_demo_order(box, rows):
    demo.setup()
    order = demo.DATA["orders"][0]
    box.deliver(sender=order["customer"])  # a forged sender address
    inbox.poll()
    email = rows("SELECT * FROM emails")[0]
    result, is_error = agent.run_tool(rows("SELECT id FROM runs")[0]["id"], email, "lookup_order",
                                      {"reason": "r", "order_id": order["id"]})
    assert is_error and agent.describe_email(email)["sender_has_orders"] is False
