from decimal import Decimal

from django.db.models import Sum

SUCCESSFUL_PAYMENT_STATUSES = ["completed", "paid", "succeeded", "success"]


def _money(value):
    return Decimal(str(value or 0)).quantize(Decimal("0.01"))


def order_paid_amount(order):
    """How much of this order is paid.

    A payment for a whole table is attached to one order but covers several, so
    its amount says nothing about a single order. The amount recorded on each
    order (and on its bill) does.
    """
    total = _money(order.total_price)
    paid = _money(getattr(order, "amount_paid", 0))
    try:
        bill = order.bill
    except Exception:
        bill = None

    if bill is not None:
        paid = max(paid, _money(bill.paid_amount))
    elif paid <= 0:
        # Orders paid before amounts were recorded on the order itself.
        from payment.models import Payment

        paid = _money(
            Payment.objects.filter(order=order, status__in=SUCCESSFUL_PAYMENT_STATUSES)
            .exclude(created_by__startswith="guest_bulk")
            .aggregate(total=Sum("amount"))["total"]
        )

    if str(order.payment_status or "").lower() in SUCCESSFUL_PAYMENT_STATUSES:
        paid = max(paid, total)
    return min(max(paid, Decimal("0.00")), total)


def order_cash_due(order):
    """Cash that staff were asked to collect now, or None when nothing is asked.

    A guest who pays a share of the table owes something other than the balance
    of the order that the request is attached to.
    """
    if str(order.payment_status or "").lower() != "pending_cash":
        return None
    # Order lists prefetch `payments`, so this does not query per order.
    amounts = [
        payment.amount for payment in order.payments.all()
        if payment.provider == "cash" and payment.status == "pending"
    ]
    return _money(sum(amounts)) if amounts else None
