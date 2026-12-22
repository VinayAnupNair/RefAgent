"""Refund rules, enforced in code. The prompt never decides these."""
from datetime import date

REFUND_WINDOW_DAYS = 30
MAX_REFUND_CENTS = 20_000

POLICY_TEXT = (
    f"Defective items can be refunded within {REFUND_WINDOW_DAYS} days of delivery. "
    f"A refund can't exceed the price paid or ${MAX_REFUND_CENTS / 100:.2f}, whichever is lower. "
    "Each order can be refunded once. Every refund needs human approval."
)


class RuleError(Exception):
    """An action broke a business rule."""


def max_refund_cents(order) -> int:
    return min(order["price_cents"], MAX_REFUND_CENTS)


def check_eligible(order):
    if order["status"] != "delivered":
        raise RuleError(f"Order can't be refunded: its status is '{order['status']}'")
    days = (date.today() - date.fromisoformat(order["delivered_on"])).days
    if days > REFUND_WINDOW_DAYS:
        raise RuleError(f"Delivered {days} days ago, past the {REFUND_WINDOW_DAYS}-day window")


def check_refund(order, amount_cents: int):
    """Run when a refund is proposed, and again when it is approved."""
    check_eligible(order)
    limit = max_refund_cents(order)
    if not 0 < amount_cents <= limit:
        raise RuleError(f"Refund must be between 1 and {limit} cents")


def get_customer_order(conn, order_id: str, customer_email: str):
    """Find an order only if it belongs to the person who sent the email."""
    order = conn.execute(
        "SELECT * FROM orders WHERE id = ? AND customer_email = ?", (order_id, customer_email)
    ).fetchone()
    if order is None:
        raise RuleError("No order with that ID belongs to this customer")
    return order
