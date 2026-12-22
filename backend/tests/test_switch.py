"""The start/stop button: while stopped, mail waits and nothing goes out on its own."""
import agent
import inbox
import worker

from conftest import CUSTOMER


def test_mail_waits_while_stopped_and_is_picked_up_on_start(box, api, rows):
    assert api.get("/agent").json() == {"running": True}
    api.put("/agent", json={"running": False})
    box.deliver()
    inbox.poll()
    assert worker.claim(1) is None
    assert rows("SELECT status FROM runs") == [{"status": "queued"}]
    box.submitted.clear()
    api.put("/agent", json={"running": True})
    assert box.submitted == [1]
    assert worker.claim(1)["from_email"] == CUSTOMER
    assert worker.claim(1) is None  # a second worker can't take it too


def test_stopping_mid_run_blocks_the_automatic_refund_but_not_a_human(box, api, rows, propose):
    order_id = rows("SELECT id FROM orders WHERE price_cents = 1999")[0]["id"]
    run_id, proposal_id = propose(1999, order_id)
    api.put("/agent", json={"running": False})
    assert "needs review" in agent.finish(run_id, proposal_id)
    assert box.sent == []
    assert api.post(f"/proposals/{proposal_id}/approve").status_code == 200
    assert len(box.sent) == 1


def test_stop_survives_a_restart(box, api):
    import db
    api.put("/agent", json={"running": False})
    db.init_db()
    assert api.get("/agent").json() == {"running": False}
