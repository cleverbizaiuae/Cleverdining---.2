from datetime import timedelta
from decimal import Decimal
from uuid import UUID

from django.contrib.auth.hashers import check_password
from django.db import transaction
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import MethodNotAllowed, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.constants import WORKING_STAFF_ACTIONS
from accounts.models import ChefStaff
from order.models import Order
from order.service_models import ServiceTicket
from order.service_orders import ServiceConflict, audit
from restaurant.models import Restaurant
from .models import Payment
from .services import PaymentService
from .split_bill import apply_successful_payment, register_pending_allocations
from .till_splits import SplitInput, split_plan, quote
from .till_models import TillEntry, TillShift, TillDevice, TillReversal
from .adjustments import request_adjustment, data as adjustment_data
from .till_models import BillAdjustment
from .reversals import payout, request_refund, reversal_data


ZERO = Decimal('0.00')
Kind = TillEntry.Kind


def money(*, positive=False, **kwargs):
    return serializers.DecimalField(max_digits=12, decimal_places=2,
                                    min_value=Decimal('0.01') if positive else ZERO, **kwargs)


class OpenInput(serializers.Serializer):
    openingCash = money()
    passcode = serializers.RegexField(r'^[0-9]{6,10}$', write_only=True)


class CloseInput(serializers.Serializer):
    countedCash = money()
    note = serializers.CharField(max_length=400, required=False, allow_blank=True, default='')


class MovementInput(serializers.Serializer):
    requestId = serializers.UUIDField()
    kind = serializers.ChoiceField(choices=[Kind.IN, Kind.OUT, Kind.DROP, Kind.NO_SALE])
    amount = money()
    note = serializers.CharField(max_length=400)


class PaymentInput(SplitInput):
    requestId = serializers.UUIDField()
    orderId = serializers.CharField(max_length=36)
    amount = money(positive=True)
    provider = serializers.ChoiceField(choices=[Kind.CASH, Kind.CARD])
    cashTendered = money(required=False)
    reference = serializers.CharField(max_length=150, allow_blank=True, default='')

    def validate(self, data):
        if data['provider'] == Kind.CARD:
            if not data['reference'] or 'cashTendered' in data:
                raise ValidationError('Enter the terminal receipt reference for a completed card payment.')
        elif data.get('cashTendered', ZERO) < data['amount']:
            raise ValidationError('Cash tendered must cover the payment amount.')
        return data


def till_totals(shift):
    batches = {row['kind']: row['total'] for row in shift.entries.values('kind').annotate(total=Sum('amount'))}
    expected = (shift.opening_cash + batches.get(Kind.CASH, ZERO) + batches.get(Kind.IN, ZERO)
                - batches.get(Kind.REFUND, ZERO) - batches.get(Kind.OUT, ZERO) - batches.get(Kind.DROP, ZERO))
    return expected, batches


def shift_data(shift):
    expected, totals = till_totals(shift)
    return {'id': shift.pk, 'openedAt': shift.opened_at, 'closedAt': shift.closed_at, 'openingCash': str(shift.opening_cash),
            'expectedCash': str(expected if shift.closed_at is None else shift.expected_cash),
            'countedCash': str(shift.counted_cash) if shift.counted_cash is not None else None,
            'variance': str(shift.counted_cash - shift.expected_cash) if shift.closed_at else None,
            'closingNote': shift.closing_note, 'totals': {kind: str(value) for kind, value in totals.items()}}


def entry_data(entry):
    return {'id': entry.pk, 'kind': entry.kind, 'orderId': entry.order_ref, 'table': entry.table_name,
            'amount': str(entry.amount), 'tendered': str(entry.tendered) if entry.tendered is not None else None,
            'change': str(entry.tendered - entry.amount) if entry.tendered is not None else None,
            'remaining': str(entry.balance) if entry.balance is not None else None,
            'reference': entry.reference, 'createdAt': entry.created_at}


def split_request(data):
    if data.get('mode') == 'equal':
        return {'mode': 'equal', 'count': data.get('count')}
    if data.get('mode') == 'items':
        return {'mode': 'items', 'lines': sorted(data['lines'])}
    return {}


def order_data(restaurant, portal):
    if portal == TillShift.Portal.TABLE_SERVICE:
        rows = ServiceTicket.objects.filter(restaurant=restaurant, session__closed_at__isnull=True).exclude(status='cancelled')
        return [{'id': str(row.pk), 'table': row.session.table.table_name, 'station': row.station_label,
                 'total': str(row.total), 'paid': str(row.paid_amount)}
                for row in rows.select_related('session__table').order_by('-created_at')[:100]]
    rows = Order.objects.filter(restaurant=restaurant, guest_session__isnull=False).exclude(status='cancelled')
    rows = rows.filter(Q(guest_session__is_active=True) | Q(status='awaiting_cash'))
    return [{'id': str(row.pk), 'table': row.device.table_name, 'station': '',
             'total': str(row.total_price), 'paid': str(row.amount_paid),
             'canVoid': row.status in ('pending','awaiting_payment'),
             'split': row.bill.split_method if hasattr(row, 'bill') and row.amount_paid else '',
             'count': row.bill.split_count if hasattr(row, 'bill') else None,
             'lines': [dict(id=line.pk, name=line.item_name_snapshot or line.item.item_name,
                            quantity=line.quantity, amount=str(line.get_total_price()))
                       for line in row.order_items.all()
                       if not hasattr(line, 'bill_item') or line.bill_item.unpaid_amount > ZERO]}
            for row in rows.select_related('device','bill').prefetch_related(
                'order_items__item', 'order_items__bill_item').order_by('-created_time')[:100]]


class CashierTillView(APIView):
    permission_classes = [IsAuthenticated]

    def assignment(self, portal, *, lock=False):
        if self.request.user.role != 'cashier' or not self.request.user.is_active:
            raise PermissionDenied('Sign in with a cashier account.')
        mode = Restaurant.OrderingMode
        allowed = [mode.BOTH, mode.STAFF if portal == TillShift.Portal.TABLE_SERVICE else mode.QR]
        assignments = ChefStaff.objects.select_related('restaurant').filter(
            user=self.request.user, action__in=WORKING_STAFF_ACTIONS, restaurant__status='active',
            restaurant__ordering_mode__in=allowed,
        )
        if lock:
            assignments = assignments.select_for_update(of=('self',))
        assignment = assignments.first()
        if assignment is None:
            raise PermissionDenied('Cashier access is unavailable in this portal.')
        return assignment

    def get(self, request, portal, action=None):
        if action is not None:
            raise MethodNotAllowed('GET')
        assignment = self.assignment(portal)
        restaurant = assignment.restaurant
        shifts = TillShift.objects.filter(restaurant=restaurant, cashier=request.user, portal=portal)
        shift = shifts.filter(closed_at__isnull=True).first()
        last = shifts.filter(closed_at__isnull=False).order_by('-closed_at').first()
        device = TillDevice.objects.filter(assignment=assignment, portal=portal).values('paper', 'terminal').first()
        refunds = TillReversal.objects.filter(entry__shift__in=shifts).select_related(
            'entry__shift__restaurant', 'entry__shift__cashier').order_by('-pk')
        history = TillEntry.objects.filter(shift__in=shifts, kind__in=[Kind.CASH, Kind.CARD]).order_by('-pk')
        if 'receipt' in request.query_params:
            if not shift:
                raise ServiceConflict('Open a shift first.')
            term = serializers.CharField(max_length=120).run_validation(request.query_params['receipt'])
            matches = Q(table_name__icontains=term)
            if term.isascii() and term.isdigit() and 0 < int(term) < 2**63:
                # An exact receipt ID wins even when many tables contain this number.
                exact = history.filter(pk=int(term)).first()
                if exact:
                    history = history.exclude(pk=exact.pk)
                    return Response([entry_data(exact), *[entry_data(row) for row in history.filter(matches)[:199]]])
            return Response([entry_data(row) for row in history.filter(matches)[:200]])
        return Response({'device': device or {'paper': 'auto', 'terminal': ''}, 'both': restaurant.ordering_mode == 'both',
                         'adjustments': [adjustment_data(row) for row in BillAdjustment.objects.filter(
                             shift__in=shifts).select_related('shift__restaurant','shift__cashier','order__device')
                             .order_by('-pk')[:50]] if shift and portal == 'qr' else [],
                         'refunds': [reversal_data(row) for row in refunds] if shift else [],
                         'history': [entry_data(row) for row in history[:200]] if shift else [],
                         'restaurant': restaurant.resturent_name, 'currency': restaurant.currency,
                         'shift': shift_data(shift) if shift else None, 'lastShift': shift_data(last) if last else None,
                         'orders': order_data(restaurant, portal) if shift else [],
                         'entries': [entry_data(row) for row in shifts_entries(shift or last)]})

    @transaction.atomic
    def post(self, request, portal, action=None):
        if action is None:
            raise MethodNotAllowed('POST')
        assignment = self.assignment(portal, lock=True)
        shifts = TillShift.objects.filter(restaurant=assignment.restaurant, cashier=request.user, portal=portal)
        shift = shifts.select_for_update().filter(closed_at__isnull=True).first()
        if action == 'open':
            return self.open_shift(assignment, shifts, shift)
        if action == 'adjust' and portal == 'qr':
            if not shift:
                raise ServiceConflict('Open a shift first.')
            return request_adjustment(shift, request.data)
        if action == 'quote' and portal == 'qr':
            if not shift:
                raise ServiceConflict('Open a shift first.')
            return Response(quote(assignment.restaurant, request.data))
        if action in ('refund', 'payout', 'device'):
            if not shift:
                raise ServiceConflict('Open a shift first.')
            if action == 'refund':
                return request_refund(shifts, request.data)
            if action == 'payout':
                return Response(entry_data(payout(shift, shifts, request.data, till_totals(shift)[0])))
            paper = serializers.ChoiceField(choices=['auto', '58mm', '80mm']).run_validation(request.data.get('paper'))
            terminal = serializers.CharField(max_length=80, allow_blank=True).run_validation(request.data.get('terminal', ''))
            TillDevice.objects.update_or_create(assignment=assignment, portal=portal,
                                                defaults={'terminal': terminal, 'paper': paper})
            return Response({'saved': True})
        if action in ('payment', 'movement'):
            data = self.validated(PaymentInput if action == 'payment' else MovementInput)
            if portal == 'ts' and data.get('mode', 'custom') != 'custom':
                raise ValidationError('Select a custom tender for Table Service.')
            prior = TillEntry.objects.filter(shift__in=shifts, request_id=data['requestId']).first()
            if prior:
                same = prior.kind == data.get('provider', data.get('kind')) and prior.amount == data['amount']
                same = (same and prior.split_request == split_request(data)
                        and prior.order_ref == data.get('orderId', '') and prior.tendered == data.get('cashTendered')
                        and prior.reference == data.get('reference', data.get('note', '')))
                if not same:
                    raise ServiceConflict('This request ID was already used for a different entry.')
                return Response(entry_data(prior))
            if not shift:
                raise ServiceConflict('Open a shift before recording activity.')
            entry = self.record_payment(shift, data) if action == 'payment' else self.record_movement(shift, data)
            return Response(entry_data(entry), status=201)
        if action != 'close':
            raise MethodNotAllowed('POST')
        if not shift:
            last = shifts.filter(closed_at__isnull=False).order_by('-closed_at').first()
            if last:
                return Response(shift_data(last))
            raise ServiceConflict('Open a shift first.')
        data = self.validated(CloseInput)
        expected, _ = till_totals(shift)
        if data['countedCash'] != expected and not data['note']:
            raise ValidationError('Explain the difference before closing the shift.')
        shift.closed_at = timezone.now()
        shift.expected_cash = expected
        shift.counted_cash = data['countedCash']
        shift.closing_note = data['note']
        shift.save(update_fields=['closed_at', 'expected_cash', 'counted_cash', 'closing_note'])
        return Response(shift_data(shift))

    def validated(self, serializer_type):
        serializer = serializer_type(data=self.request.data)
        serializer.is_valid(raise_exception=True)
        return serializer.validated_data

    def open_shift(self, assignment, shifts, existing):
        if existing:
            return Response(shift_data(existing))
        data = self.validated(OpenInput)
        now = timezone.now()
        if not assignment.till_passcode:
            raise PermissionDenied('Ask your manager to set a till passcode.')
        if assignment.till_locked_until and assignment.till_locked_until > now:
            return Response({'detail': 'Till is locked. Ask your manager or try again later.'}, status=423)
        if not check_password(data['passcode'], assignment.till_passcode):
            assignment.till_failed_attempts += 1
            if assignment.till_failed_attempts >= 5:
                assignment.till_locked_until = now + timedelta(minutes=15)
                assignment.till_failed_attempts = 0
            assignment.save(update_fields=['till_failed_attempts', 'till_locked_until'])
            return Response({'detail': 'Incorrect till passcode.'}, status=403)
        assignment.till_failed_attempts = 0
        assignment.till_locked_until = None
        assignment.save(update_fields=['till_failed_attempts', 'till_locked_until'])
        return Response(shift_data(shifts.create(restaurant=assignment.restaurant, cashier=self.request.user,
                                                 portal=self.kwargs['portal'], opening_cash=data['openingCash'])), status=201)

    def record_movement(self, shift, data):
        kind, amount = data['kind'], data['amount']
        if (amount == ZERO) != (kind == Kind.NO_SALE):
            raise ValidationError('Use a positive amount for a cash movement and zero for No sale.')
        if kind in (Kind.OUT, Kind.DROP) and amount > till_totals(shift)[0]:
            raise ValidationError('This amount exceeds the cash in the till.')
        return self.create_entry(shift, request_id=data['requestId'], kind=kind, amount=amount, reference=data['note'])

    def record_payment(self, shift, data):
        amount = data['amount']
        is_ts = shift.portal == TillShift.Portal.TABLE_SERVICE
        try:
            order_id = UUID(data['orderId']) if is_ts else int(data['orderId'])
        except ValueError:
            raise ValidationError({'orderId': 'Enter a valid order ID.'})
        if is_ts:
            ticket = get_object_or_404(ServiceTicket.objects.select_for_update(of=('self',)).select_related('session__table'),
                                      pk=order_id, restaurant=shift.restaurant, session__closed_at__isnull=True)
            total, paid, table = ticket.total, ticket.paid_amount, ticket.session.table.table_name
        else:
            ticket = get_object_or_404(Order.objects.select_for_update(of=('self',)).select_related('device'),
                                      pk=order_id, restaurant=shift.restaurant, guest_session__isnull=False)
            if not ticket.guest_session.is_active and ticket.status != 'awaiting_cash':
                raise ServiceConflict('This guest session is closed.')
            total, paid, table = ticket.total_price, ticket.amount_paid, ticket.device.table_name
        # A guest who asked to pay for their own dishes in cash may have added a tip.
        guest_tip = 0 if is_ts else ticket.payments.filter(
            status='pending', provider='cash', bill__isnull=False,
        ).aggregate(tip=Sum('tip_amount'))['tip'] or 0
        if ticket.status == 'cancelled' or amount > total - paid + guest_tip:
            raise ServiceConflict('Enter an amount within the outstanding balance for an active order.')
        payment = None
        if is_ts:
            ticket.paid_amount += amount
            ticket.paid_by = self.request.user
            release = ticket.awaiting_payment and ticket.paid_amount == ticket.total
            if release:
                ticket.sent_at = timezone.now()
            ticket.save(update_fields=['paid_amount', 'sent_at', 'updated_at'])
            audit(ticket, self.request.user, 'payment.till_recorded', amount=str(amount), method=data['provider'])
            if release:
                audit(ticket, self.request.user, 'order.sent')
            balance = ticket.total - ticket.paid_amount
        else:
            payment, balance = self.record_qr_payment(ticket, data)
        return self.create_entry(shift, request_id=data['requestId'], kind=data['provider'], amount=amount,
                                 tendered=data.get('cashTendered'), balance=balance, table_name=table,
                                 order_ref=str(ticket.pk), reference=data['reference'], qr_payment=payment,
                                 split_request=split_request(data))

    def record_qr_payment(self, order, data):
        if BillAdjustment.objects.filter(order=order, status='pending').exists():
            raise ServiceConflict('Ask a manager to review the pending adjustment first.')
        pending = list(order.payments.select_for_update().filter(status='pending')[:2])
        amount = data['amount']
        if pending:
            payment = pending[0]
            origin = payment.created_by or ''
            if (data['mode'] != 'custom' or len(pending) != 1 or payment.provider != 'cash' or data['provider'] != Kind.CASH
                    or payment.amount != amount or origin == 'guest_bulk' or origin.startswith('guest_bulk_evenly')):
                raise ServiceConflict('Resolve the pending guest checkout before starting another payment.')
        else:
            bill, plan = split_plan(order, data)
            if plan and amount != plan['amount']:
                raise ServiceConflict('The split amount changed. Recalculate this share.')
            payment = Payment.objects.create(
                restaurant=order.restaurant, device=order.device, order=order, bill=bill,
                amount=amount, provider='cash' if data['provider'] == Kind.CASH else 'manual_card',
                created_by=f'cashier:{self.request.user.pk}', split_type=plan['split_type'] if plan else 'full_bill',
            )
            if plan:
                register_pending_allocations(payment, plan['plan'])
        payment.status = 'completed'
        payment.confirmed_at = timezone.now()
        payment.save(update_fields=['status', 'confirmed_at', 'updated_at'])
        if payment.bill_id:
            balance = apply_successful_payment(payment).remaining_amount
        else:
            PaymentService._settle_orders_with_payment_amount(payment, [order])
            balance = order.total_price - order.amount_paid

        def notify():
            PaymentService._emit_order_update(Order.objects.get(pk=order.pk), event_type='order_paid')
            PaymentService._emit_payment_update(payment)
            if balance == ZERO:
                PaymentService._close_session_and_clear_chat_if_settled(order)

        transaction.on_commit(notify, robust=True)
        return payment, balance

    def create_entry(self, shift, **values):
        entry, created = TillEntry.objects.get_or_create(request_id=values.pop('request_id'), defaults={'shift': shift, **values})
        if not created:
            raise ServiceConflict('This request ID was already used.')
        return entry


def shifts_entries(shift):
    return shift.entries.order_by('-created_at', '-pk')[:100] if shift else []
