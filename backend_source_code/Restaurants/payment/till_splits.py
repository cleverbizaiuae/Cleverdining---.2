from decimal import Decimal
from django.db import transaction
from django.db.models import Sum
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from order.models import Order
from order.service_orders import ServiceConflict
from .split_bill import ensure_bill_for_order, prepare_split_checkout


class SplitInput(serializers.Serializer):
    mode = serializers.ChoiceField(choices=['custom', 'equal', 'items'], default='custom')
    count = serializers.IntegerField(min_value=2, max_value=100, required=False)
    lines = serializers.ListField(child=serializers.IntegerField(min_value=1), max_length=200, default=list)


def split_plan(order, data):
    bill = ensure_bill_for_order(order)
    paid = bill.allocations.filter(participant_status='paid').aggregate(total=Sum('allocated_amount'))['total'] or 0
    if bill.paid_amount != paid or bill.allocations.filter(participant_status='unpaid').exists():
        raise ServiceConflict('Resolve existing guest payments first.')
    mode = data['mode']
    if mode == 'custom':
        if bill.split_method in ('evenly', 'my_items') and paid:
            raise ServiceConflict('Continue the existing split method.')
        bill.split_method = 'full_bill'
        bill.save(update_fields=['split_method'])
        return bill, None
    if mode == 'equal':
        count = data.get('count')
        if not count or Decimal(count) > bill.total_amount * 100:
            raise ValidationError('Choose a valid number of guests.')
        if not paid:
            bill.split_count = None
            bill.save(update_fields=['split_count'])
        plan = prepare_split_checkout(order, {'split_type': 'evenly', 'split_count': count})
        # A reversed share may be a cent larger than the next share.
        if bill.allocations.filter(participant_status='paid', allocation_type='share').count() == count - 1:
            plan['amount'] = bill.remaining_amount
            plan['plan'][0]['allocated_amount'] = bill.remaining_amount
    else:
        ids = set(data['lines'])
        items = list(bill.bill_items.filter(order_item_id__in=ids))
        if not ids or len(items) != len(data['lines']):
            raise ValidationError('Choose available lines from this order.')
        plan = prepare_split_checkout(order, {'split_type': 'my_items',
            'selected_items': [{'bill_item_id': item.pk} for item in items]})
        if not bill.bill_items.filter(unpaid_amount__gt=0).exclude(order_item_id__in=ids).exists():
            difference = bill.remaining_amount - plan['amount']
            if difference > 0:
                plan['plan'].append({'allocation_type': 'fee', 'allocated_amount': difference})
                plan['amount'] = bill.remaining_amount
    return plan['bill'], plan


@transaction.atomic
def quote(restaurant, data):
    order = get_object_or_404(Order.objects.select_for_update(of=('self',)).exclude(status='cancelled'),
        restaurant=restaurant, guest_session__is_active=True,
        pk=serializers.IntegerField(min_value=1).run_validation(data.get('orderId')))
    if order.payments.filter(status='pending').exists():
        raise ServiceConflict('Resolve the pending guest checkout first.')
    form = SplitInput(data=data)
    form.is_valid(raise_exception=True)
    bill, plan = split_plan(order, form.validated_data)
    # Pricing must never reserve a share or change the guest's split selection.
    transaction.set_rollback(True)
    return {'amount': str(plan['amount'] if plan else bill.remaining_amount)}
