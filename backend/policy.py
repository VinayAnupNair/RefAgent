"""Refund rules, enforced in code. The user sets the limits; the prompt never decides them.

`limits` is any row with auto_approve_cents, max_refund_cents, refund_window_days and full_autonomy.
Each run stores its own copy, so changing the settings never changes an earlier run.
"""
from datetime import date


class RuleError(Exception):
    """An action broke a business rule."""


def policy_text(limits) -> str:
    """The policy as the agent sees it. It isn't told the auto-approve limit, so it can't aim for it."""
    return (
        f"Defective items can be refunded within {limits['refund_window_days']} days of delivery. "
        f"A refund can't exceed the price paid. Refunds over ${limits['max_refund_cents'] / 100:.2f} "
        "need a human to override the limit: propose the right amount anyway, and never lower it to fit. "
        "Each order can be refunded once."
    )


def check_eligible(order, limits):
    if order["status"] != "delivered":
        raise RuleError(f"Order can't be refunded: its status is '{order['status']}'")
    window = limits["refund_window_days"]
    days = (date.today() - date.fromisoformat(order["delivered_on"])).days
    if days > window:
        raise RuleError(f"Delivered {days} days ago, past the {window}-day window")


def check_refund(order, amount_cents: int, limits, override=False):
    """Run when a refund is proposed, and again when it is carried out.

    override lifts the hard limit only. Nothing lifts the other rules.
    """
    check_eligible(order, limits)
    if amount_cents <= 0:
        raise RuleError("Refund must be more than 0 cents")
    if amount_cents > order["price_cents"]:
        raise RuleError(f"Refund can't exceed the {order['price_cents']} cents paid")
    if amount_cents > limits["max_refund_cents"] and not override:
        raise RuleError(f"Refunds over ${limits['max_refund_cents'] / 100:.2f} need an override")


def can_auto_approve(amount_cents: int, limits) -> bool:
    """Small refunds need no human; replies without a refund (0 cents) do.

    Full autonomy skips the human for both. Refunds over the hard limit always need one.
    """
    if amount_cents > limits["max_refund_cents"]:
        return False
    return bool(limits["full_autonomy"]) or 0 < amount_cents <= limits["auto_approve_cents"]


def get_customer_order(conn, order_id: str, customer_email: str):
    """Find an order only if it belongs to the person who sent the email."""
    order = conn.execute(
        "SELECT * FROM orders WHERE id = ? AND customer_email = ?", (order_id, customer_email)
    ).fetchone()
    if order is None:
        raise RuleError("No order with that ID belongs to this customer")
    return order
