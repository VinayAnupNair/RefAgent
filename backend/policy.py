"""Refund rules and the trust score's rules, enforced in code. The prompt never decides them.

The trust score sets how much the agent may do alone: one point is one dollar. trust.py
keeps the log behind the score; every number that shapes it is here.
"""
from datetime import date

START_SCORE = 50
CENTS_PER_POINT = 100
REPLY_SCORE = 80  # from this score, replies without a refund go out on their own
POINTS = {  # what a person did with the proposal: (refund, reply without a refund)
    "approved": (10, 2),
    "edited_wording": (-2, -2),
    "edited_amount": (-15, 0),
    "mistake": (-40, -10),
    "business": (0, 0),
    "earlier_right": (0, 0),
}
MISTAKE_SHARE = 0.25  # a wrong refund costs at least this much of the score


class RuleError(Exception):
    """An action broke a business rule."""


def policy_text(window_days: int) -> str:
    """The policy as the agent sees it. It isn't told its limit or score, so it can't aim for them."""
    return (
        f"Defective items can be refunded within {window_days} days of delivery. "
        "A refund can't exceed the price paid. Each order can be refunded once."
    )


def check_eligible(order, window_days: int):
    if order["status"] != "delivered":
        raise RuleError(f"Order can't be refunded: its status is '{order['status']}'")
    days = (date.today() - date.fromisoformat(order["delivered_on"])).days
    if days > window_days:
        raise RuleError(f"Delivered {days} days ago, past the {window_days}-day window")


def check_refund(order, amount_cents: int, window_days: int):
    """Run when a refund is proposed, and again when it is carried out. Nothing lifts these rules."""
    check_eligible(order, window_days)
    if amount_cents <= 0:
        raise RuleError("Refund must be more than 0 cents")
    if amount_cents > order["price_cents"]:
        raise RuleError(f"Refund can't exceed the ${order['price_cents'] / 100:.2f} paid")


def limit_cents(score: int) -> int:
    return score * CENTS_PER_POINT


def why_not_automatic(refund_cents: int, score: int) -> str | None:
    """Why a person has to approve this at the current score, or None if the agent may go ahead."""
    if refund_cents > limit_cents(score):
        return f"The refund is above the ${score} automatic limit"
    if refund_cents == 0 and score < REPLY_SCORE:
        return f"Replies without a refund are automatic from a score of {REPLY_SCORE}, and it is {score}"
    return None


def score_change(kind: str, is_refund: bool, score: int) -> int:
    """Points for a person's decision. The score never drops below 0."""
    points = POINTS[kind][0 if is_refund else 1]
    if kind == "mistake" and is_refund:
        points = min(points, -round(score * MISTAKE_SHARE))
    return max(points, -score)


def get_customer_order(conn, order_id: str, email_id: int):
    """Find an order only if it belongs to the person who sent the email, in the same mailbox.

    A real email can't reach demo orders, whatever sender address it claims.
    """
    order = conn.execute(
        "SELECT orders.* FROM orders JOIN emails ON emails.from_email = orders.customer_email "
        "JOIN conversations ON conversations.id = emails.conversation_id AND conversations.source = orders.source "
        "WHERE orders.id = ? AND emails.id = ?", (order_id, email_id)).fetchone()
    if order is None:
        raise RuleError("No order with that ID belongs to this customer")
    return order
