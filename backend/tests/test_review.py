"""Over-limit refunds need an explicit override, and a rejection leads to a new draft."""
import agent
import worker


def order_priced(rows, cents):
    return rows("SELECT id FROM orders WHERE price_cents = ?", cents)[0]["id"]


def test_over_limit_waits_for_an_override_which_is_recorded(box, api, rows, propose):
    order_id = order_priced(rows, 24900)
    api.put("/settings", json={"auto_approve_cents": 5000, "max_refund_cents": 20000,
                               "refund_window_days": 30, "full_autonomy": True})
    run_id, proposal_id = propose(24900, order_id)
    assert agent.finish(run_id, proposal_id) == "Proposal saved for review"  # even with full autonomy
    refused = api.post(f"/proposals/{proposal_id}/approve")
    assert refused.status_code == 409 and "override" in refused.json()["detail"]
    assert box.sent == [] and rows("SELECT status FROM orders WHERE id = ?", order_id)[0]["status"] == "delivered"

    assert api.post(f"/proposals/{proposal_id}/approve", json={"override": True}).status_code == 200
    assert rows("SELECT status, overridden, approved_by FROM proposals") == [
        {"status": "approved", "overridden": 1, "approved_by": "human"}]
    assert len(box.sent) == 1


def test_an_override_does_not_lift_the_other_rules(box, api, rows, propose):
    order_id = order_priced(rows, 24900)
    _, proposal_id = propose(24900, order_id)
    import db
    with db.connect() as conn:
        conn.execute("UPDATE orders SET status = 'refunded' WHERE id = ?", (order_id,))
    assert api.post(f"/proposals/{proposal_id}/approve", json={"override": True}).status_code == 409
    assert box.sent == []


def test_reject_sends_nothing_and_queues_a_decline_that_needs_approval(box, api, rows, propose):
    order_id = order_priced(rows, 7999)
    _, proposal_id = propose(7999, order_id)
    assert api.post(f"/proposals/{proposal_id}/reject", json={"note": "Damage looks accidental"}).status_code == 200
    assert box.sent == [] and rows("SELECT status FROM orders WHERE id = ?", order_id)[0]["status"] == "delivered"
    assert api.post(f"/proposals/{proposal_id}/approve").status_code == 409
    assert api.post(f"/proposals/{proposal_id}/reject").status_code == 409

    email = rows("SELECT * FROM emails")[0]
    run_id = rows("SELECT id FROM runs WHERE status = 'queued'")[0]["id"]
    assert run_id in box.submitted and worker.claim(run_id)
    assert "Damage looks accidental" in agent.describe_rejection(email["id"])
    args = {"reason": "r", "reply": "Hi"}
    _, refund_refused = agent.run_tool(run_id, email, "propose_refund",
                                       {**args, "order_id": order_id, "refund_cents": 1999})
    assert refund_refused
    result, _ = agent.run_tool(run_id, email, "propose_reply", args)
    assert agent.finish(run_id, result["proposal_id"]) == "Proposal saved for review"
    assert api.get("/emails").json()[0]["proposal"]["refund_cents"] == 0


def test_rejecting_before_the_run_has_finished_changes_nothing(box, api, rows, propose):
    import db
    run_id, proposal_id = propose(7999, order_priced(rows, 7999))
    with db.connect() as conn:
        conn.execute("UPDATE runs SET status = 'running' WHERE id = ?", (run_id,))
    assert api.post(f"/proposals/{proposal_id}/reject").status_code == 409
    assert rows("SELECT status FROM proposals") == [{"status": "pending"}]
