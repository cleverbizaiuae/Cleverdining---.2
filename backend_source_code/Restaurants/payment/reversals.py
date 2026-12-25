from decimal import Decimal
from uuid import uuid4

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsOwnerRole
from customer.models import Customer, CustomerRestaurantLink, LoyaltyTransaction
from customer.views import _compute_tier
from order.models import Order
from order.service_models import ServiceTicket
from order.service_orders import ServiceConflict, audit
from owners.operations import managed
from .models import Payment, OrderBill
from .services import PaymentService
from .split_bill import ensure_bill_for_order, _q, _refresh_evenly_counters
from .till_models import TillEntry, TillReversal

Kind = TillEntry.Kind


def reversal_data(row):
    entry = row.entry
    shift = entry.shift
    return dict(id=row.pk, receipt=entry.pk, reason=row.reason, status=row.status, table=entry.table_name,
                portal=shift.portal, restaurant=shift.restaurant.resturent_name, cashier=shift.cashier.username,
                amount=str(entry.amount), currency=shift.restaurant.currency, kind=entry.kind,
                created=row.created_at, refund=row.refund_id)


class ReversalReview(APIView):
    permission_classes = [IsAuthenticated, IsOwnerRole]

    def scoped(self):
        return TillReversal.objects.filter(entry__shift__restaurant__in=managed(self.request.user)).select_related(
            'entry__shift__restaurant', 'entry__shift__cashier')

    def get(self, request):
        return Response([reversal_data(row) for row in self.scoped().order_by('-pk')])

    @transaction.atomic
    def post(self, request, pk):
        row = get_object_or_404(self.scoped().select_for_update(of=('self',)), pk=pk)
        if row.status != 'pending' or row.entry.shift.cashier_id == request.user.pk:
            raise ServiceConflict('This request cannot be reviewed.')
        row.status = serializers.ChoiceField(choices=['approved', 'rejected']).run_validation(request.data.get('decision'))
        row.reviewed_by = request.user
        row.reviewed_at = timezone.now()
        row.save()
        return Response(reversal_data(row))


def request_refund(shifts, data):
    pk = serializers.IntegerField(min_value=1).run_validation(data.get('receipt'))
    entry = get_object_or_404(TillEntry.objects.select_for_update(), shift__in=shifts,
                              kind__in=[Kind.CASH, Kind.CARD], pk=pk)
    reason = serializers.CharField(max_length=300).run_validation(data.get('reason'))
    row = entry.reversals.exclude(status='rejected').first()
    if not row:
        row = TillReversal.objects.create(entry=entry, reason=reason)
    return Response(reversal_data(row))


def undo_visit(order):
    award = order.loyalty_transactions.filter(type='earn_order').first()
    if not award:
        return
    customer = Customer.objects.select_for_update().get(pk=award.customer_id)
    customer.loyalty_points -= award.points
    customer.lifetime_points = max(0, customer.lifetime_points - award.points)
    customer.tier = _compute_tier(customer.lifetime_points)
    customer.total_orders = max(0, customer.total_orders - 1)
    customer.total_spent = max(0, customer.total_spent - order.total_price)
    customer.save()
    link = CustomerRestaurantLink.objects.select_for_update().filter(customer=customer, restaurant=order.restaurant).first()
    if link:
        link.visit_count = max(0, link.visit_count - 1)
        link.total_spent = max(0, link.total_spent - order.total_price)
        link.save(update_fields=['visit_count', 'total_spent'])
    LoyaltyTransaction.objects.create(customer=customer, restaurant=order.restaurant, order=order,
        points=-award.points, type='refund', description=f'Refund of order #{order.pk}')


def reverse_qr(entry):
    order = get_object_or_404(Order.objects.select_for_update(), pk=entry.order_ref, restaurant=entry.shift.restaurant)
    payment = get_object_or_404(Payment.objects.select_for_update(), pk=entry.qr_payment_id, order=order)
    if (payment.status != 'completed' or payment.amount != entry.amount or payment.provider not in ('cash', 'manual_card')
            or order.amount_paid < entry.amount or order.payments.filter(status='pending').exists()):
        raise ServiceConflict('Payment changed or a checkout is pending. Reconcile this order first.')
    if payment.bill_id:
        bill = OrderBill.objects.select_for_update().get(pk=payment.bill_id, order=order)
        payment.allocations.update(participant_status='refunded')
    if order.payment_status == 'paid':
        undo_visit(order)
    payment.status = 'refunded'
    payment.save(update_fields=['status', 'updated_at'])
    order.amount_paid -= entry.amount
    order.payment_status = 'partially_paid' if order.amount_paid else 'unpaid'
    order.save(update_fields=['amount_paid', 'payment_status', 'updated_time'])
    bill = ensure_bill_for_order(order)
    if bill.paid_amount != order.amount_paid:
        raise ServiceConflict('The payment allocations do not match the order.')
    # Pooled payments distribute in item ID order, exactly as at settlement.
    _refresh_evenly_counters(bill)
    allocated = {}
    if bill.split_method == 'my_items':
        for part in bill.allocations.filter(participant_status='paid', allocation_type='item'):
            allocated[part.bill_item_id] = allocated.get(part.bill_item_id, Decimal(0)) + part.allocated_amount
    left = order.amount_paid
    for item in bill.bill_items.select_for_update().order_by('id'):
        item.paid_amount = allocated.get(item.pk, Decimal(0)) if bill.split_method == 'my_items' else min(left, item.total_price)
        left -= item.paid_amount
        item.unpaid_amount = item.total_price - item.paid_amount
        item.paid_quantity = min(item.quantity, _q(item.paid_amount / item.unit_price)) if item.unit_price else 0
        item.item_status = 'paid' if not item.unpaid_amount else 'partially_paid' if item.paid_amount else 'unpaid'
        item.save()
    transaction.on_commit(lambda: PaymentService._emit_order_update(order, event_type='order_updated'), robust=True)
    transaction.on_commit(lambda: PaymentService._emit_payment_update(payment), robust=True)
    return bill.remaining_amount


def payout(shift, shifts, data, available):
    pk = serializers.IntegerField(min_value=1).run_validation(data.get('id'))
    row = get_object_or_404(TillReversal.objects.select_for_update(), pk=pk, entry__shift__in=shifts)
    if row.refund_id:
        return row.refund
    if row.status != 'approved':
        raise ServiceConflict('A manager must approve this request first.')
    entry = row.entry
    cash = entry.kind == Kind.CASH
    reference = f'Receipt {entry.pk}'
    if cash:
        if entry.amount > available:
            raise ServiceConflict('Insufficient cash in this shift.')
    else:
        reference += ' · ' + serializers.CharField(max_length=150).run_validation(data.get('reference'))
    if shift.portal == 'qr':
        balance = reverse_qr(entry)
    else:
        ticket = get_object_or_404(ServiceTicket.objects.select_for_update(), pk=entry.order_ref,
                                   restaurant=shift.restaurant)
        if ticket.paid_amount < entry.amount:
            raise ServiceConflict('The ticket no longer covers this payment.')
        ticket.paid_amount -= entry.amount
        ticket.save(update_fields=['paid_amount', 'updated_at'])
        balance = ticket.total - ticket.paid_amount
        audit(ticket, shift.cashier, 'payment.refunded', receipt=entry.pk, amount=str(entry.amount),
              approvedBy=row.reviewed_by_id, reason=row.reason)
    row.refund = TillEntry.objects.create(shift=shift, request_id=uuid4(), reference=reference,
        kind=Kind.REFUND if cash else Kind.REVERSAL, amount=entry.amount, order_ref=entry.order_ref,
        table_name=entry.table_name, balance=balance)
    row.status = 'completed'
    row.save(update_fields=['status', 'refund'])
    return row.refund
