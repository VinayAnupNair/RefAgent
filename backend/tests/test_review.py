"""What a person can do with a proposal: approve, edit or reject, always within the refund rules."""
import agent
import db
import worker


def order_priced(rows, cents):
    return rows("SELECT id FROM orders WHERE price_cents = ?", cents)[0]["id"]


def reject(api, proposal_id, reason="agent_mistake", **body):
    return api.post(f"/proposals/{proposal_id}/reject", json={"reason": reason, **body})


def test_an_edited_reply_and_amount_are_what_goes_out(box, api, rows, propose):
    order_id = order_priced(rows, 7999)
    _, proposal_id = propose(7999, order_id)
    edit = {"reply": "Hi Pat,\n\nHere is $60 back.", "refund_cents": 6000}
    assert api.post(f"/proposals/{proposal_id}/approve", json=edit).status_code == 200
    assert box.sent[0][1].get_content().strip() == edit["reply"]
    assert rows("SELECT refunded_cents FROM orders WHERE id = ?", order_id) == [{"refunded_cents": 6000}]
    kept = rows("SELECT original_refund_cents, original_reply FROM proposals")[0]
    assert kept["original_refund_cents"] == 7999 and "Thanks." in kept["original_reply"]


def test_an_edit_that_breaks_a_rule_changes_nothing(box, api, rows, propose, score):
    _, proposal_id = propose(7999, order_priced(rows, 7999))
    before = rows("SELECT * FROM proposals")
    for edit in ({"refund_cents": 8000}, {"refund_cents": 0}, {"refund_cents": -5}, {"reply": "  "}):
        assert api.post(f"/proposals/{proposal_id}/approve", json=edit).status_code == 409, edit
    assert rows("SELECT * FROM proposals") == before and box.sent == [] and score() == 50


def test_a_reply_cannot_be_turned_into_a_refund(box, api, propose):
    _, proposal_id = propose()
    assert api.post(f"/proposals/{proposal_id}/approve", json={"refund_cents": 1000}).status_code == 409
    assert box.sent == []


def test_a_person_cannot_lift_the_other_rules(box, api, rows, propose, score):
    order_id = order_priced(rows, 24900)
    _, proposal_id = propose(24900, order_id)
    with db.connect() as conn:
        conn.execute("UPDATE orders SET status = 'refunded' WHERE id = ?", (order_id,))
    assert api.post(f"/proposals/{proposal_id}/approve").status_code == 409
    assert box.sent == [] and score() == 50


def test_reject_sends_nothing_and_queues_a_decline_that_needs_approval(box, api, rows, propose, finish, set_score):
    order_id = order_priced(rows, 7999)
    _, proposal_id = propose(7999, order_id)
    assert api.post(f"/proposals/{proposal_id}/reject", json={"note": "no reason given"}).status_code == 422
    assert reject(api, proposal_id, note="Damage looks accidental").status_code == 200
    assert box.sent == [] and rows("SELECT status FROM orders WHERE id = ?", order_id)[0]["status"] == "delivered"
    assert api.post(f"/proposals/{proposal_id}/approve").status_code == 409
    assert reject(api, proposal_id).status_code == 409

    email = rows("SELECT * FROM emails")[0]
    run_id = rows("SELECT id FROM runs WHERE status = 'queued'")[0]["id"]
    assert run_id in box.submitted and worker.claim(run_id)
    assert "Damage looks accidental" in agent.describe_rejection(email["id"])
    args = {"reason": "r", "reply": "Hi"}
    _, refund_refused = agent.run_tool(run_id, email, "propose_refund",
                                       {**args, "order_id": order_id, "refund_cents": 1999})
    assert refund_refused
    result, _ = agent.run_tool(run_id, email, "propose_reply", {**args, "kind": "decline"})
    set_score(500)  # even a very trusted agent has its second draft read
    assert "rejected the first draft" in finish(run_id, result["proposal_id"])
    assert api.get("/emails").json()[0]["proposal"]["refund_cents"] == 0


def test_rejecting_before_the_run_has_finished_changes_nothing(box, api, rows, propose, score):
    run_id, proposal_id = propose(7999, order_priced(rows, 7999))
    with db.connect() as conn:
        conn.execute("UPDATE runs SET status = 'running' WHERE id = ?", (run_id,))
    assert reject(api, proposal_id).status_code == 409
    assert rows("SELECT status FROM proposals") == [{"status": "pending"}] and score() == 50
