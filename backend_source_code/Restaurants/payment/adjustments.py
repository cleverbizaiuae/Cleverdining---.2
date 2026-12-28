from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsOwnerRole
from order.models import Order
from order.service_orders import ServiceConflict
from owners.operations import managed
from .services import PaymentService
from .till_models import BillAdjustment


def data(row):
    return dict(id=row.pk, order=row.order_id, restaurant=row.shift.restaurant.resturent_name,
                table=row.order.device.table_name, amount=str(row.amount), total=str(row.original_total),
                currency=row.shift.restaurant.currency, cashier=row.shift.cashier.username, kind=row.kind,
                reason=row.reason, status=row.status)


def check_order(order, kind):
    if (not order.guest_session_id or not order.guest_session.is_active or order.amount_paid
            or order.payment_status != 'unpaid' or order.total_price <= 0 or order.status == 'cancelled'
            or order.payments.filter(status__in=['pending','completed']).exists()):
        raise ServiceConflict('Only unpaid bills without an active checkout can be adjusted.')
    if kind == 'void' and (order.status not in ('pending','awaiting_payment')
                          or order.station_tickets.exclude(status='pending').exists()):
        raise ServiceConflict('Preparation has started. This bill cannot be voided.')
    if kind == 'discount' and BillAdjustment.objects.filter(order=order, kind='discount', status='approved').exists():
        raise ServiceConflict('A discount has already been applied.')


def request_adjustment(shift, payload):
    pk = serializers.IntegerField(min_value=1).run_validation(payload.get('orderId'))
    order = get_object_or_404(Order.objects.select_for_update(), restaurant=shift.restaurant, pk=pk)
    kind = serializers.ChoiceField(choices=['discount','void']).run_validation(payload.get('kind'))
    reason = serializers.CharField(max_length=300).run_validation(payload.get('reason'))
    check_order(order, kind)
    if BillAdjustment.objects.filter(order=order, status='pending').exists():
        raise ServiceConflict('A request is already awaiting review.')
    amount = order.total_price
    if kind == 'discount':
        amount = serializers.DecimalField(12, 2).run_validation(payload.get('amount'))
        if amount <= 0 or amount >= order.total_price - order.tip_amount:
            raise ValidationError('Use a positive discount below the bill excluding tips.')
    row = BillAdjustment.objects.create(shift=shift, order=order, kind=kind, original_total=order.total_price,
                                        amount=amount, reason=reason)
    return Response(data(row), status=201)


class AdjustmentReview(APIView):
    permission_classes = [IsAuthenticated, IsOwnerRole]

    def get(self, request):
        rows = BillAdjustment.objects.filter(shift__restaurant__in=managed(request.user)).select_related(
            'shift__restaurant', 'shift__cashier', 'order__device').order_by('-pk')
        return Response([data(row) for row in rows])

    @transaction.atomic
    def post(self, request, pk):
        row = get_object_or_404(BillAdjustment.objects.select_for_update(),
                                shift__restaurant__in=managed(request.user), pk=pk)
        if row.status != 'pending' or row.shift.cashier_id == request.user.pk:
            raise ServiceConflict('This request cannot be reviewed.')
        decision = serializers.ChoiceField(choices=['approved','rejected']).run_validation(request.data.get('decision'))
        if decision == 'approved':
            order = get_object_or_404(Order.objects.select_for_update(), pk=row.order_id, restaurant=row.shift.restaurant)
            check_order(order, row.kind)
            if row.original_total != order.total_price:
                raise ServiceConflict('The bill has changed. Reject and request a new review.')
            if row.kind == 'void':
                order.status = 'cancelled'
            else:
                order.total_price -= row.amount
            order.save(update_fields=['status','total_price','updated_time'])
            if hasattr(order, 'bill'):
                order.bill.total_amount = order.total_price
                order.bill.remaining_amount = order.total_price
                order.bill.save(update_fields=['total_amount','remaining_amount','updated_at'])
            transaction.on_commit(lambda: PaymentService._emit_order_update(order, event_type='order_updated'), robust=True)
        row.reviewed_by = request.user
        row.reviewed_at = timezone.now()
        row.status = decision
        row.save()
        return Response(data(row))
