from datetime import timedelta

from django.db import transaction

from .models import Device, Reservation


TERMINAL_RESERVATION_STATUSES = {
    'cancel',
    'cancelled',
    'canceled',
    'no_show',
    'no-show',
    'noshow',
    'finished',
    'completed',
    'complete',
}


class ReservationRuleError(Exception):
    code = 'reservation_rule_error'

    def __init__(self, message, *, reservation_id=None):
        super().__init__(message)
        self.reservation_id = reservation_id


class ReservationConflictError(ReservationRuleError):
    code = 'reservation_conflict'


class ReservationCapacityError(ReservationRuleError):
    code = 'table_capacity_exceeded'


class ReservationTableUnavailableError(ReservationRuleError):
    code = 'table_unavailable'


def parse_bool(value):
    if isinstance(value, bool):
        return value
    return str(value or '').strip().lower() in {'1', 'true', 'yes', 'on'}


def reservation_end(reservation):
    if reservation.end_time:
        return reservation.end_time
    minutes = int(reservation.duration_minutes or 90) + int(reservation.buffer_minutes or 10)
    return reservation.reservation_time + timedelta(minutes=minutes)


def find_conflicting_reservation(device_id, start_time, end_time, *, exclude_id=None):
    queryset = Reservation.objects.filter(device_id=device_id).exclude(
        status__in=TERMINAL_RESERVATION_STATUSES,
    )
    if exclude_id:
        queryset = queryset.exclude(id=exclude_id)
    for reservation in queryset.only(
        'id', 'reservation_time', 'end_time', 'duration_minutes', 'buffer_minutes', 'status',
    ):
        if reservation.reservation_time < end_time and reservation_end(reservation) > start_time:
            return reservation
    return None


def _validate_device(device, guest_no):
    if int(guest_no or 0) < 1:
        raise ReservationRuleError('A reservation must include at least one guest.')
    if device.action != 'active':
        raise ReservationTableUnavailableError('This table is not available for reservations.')
    if int(guest_no or 0) > int(device.capacity or 0):
        raise ReservationCapacityError(
            f'This table seats up to {device.capacity} guests.',
        )


def _validate_payload(payload):
    if int(payload.get('guest_no') or 0) < 1:
        raise ReservationRuleError('A reservation must include at least one guest.')
    start_time = payload.get('reservation_time')
    end_time = payload.get('end_time')
    if not start_time or not end_time or end_time <= start_time:
        raise ReservationRuleError('Reservation end time must be after its start time.')


@transaction.atomic
def create_reservation_for_device(device_id, values, *, force=False, idempotency_key=None):
    if idempotency_key:
        existing = Reservation.objects.select_related('device', 'restaurant').filter(
            idempotency_key=idempotency_key,
        ).first()
        if existing:
            return existing, False

    device = Device.objects.select_for_update().select_related('restaurant').get(id=device_id)
    payload = dict(values)
    payload.pop('device', None)
    payload.pop('restaurant', None)
    _validate_payload(payload)
    _validate_device(device, payload.get('guest_no'))

    conflict = find_conflicting_reservation(
        device.id,
        payload['reservation_time'],
        payload['end_time'],
    )
    if conflict and not force:
        raise ReservationConflictError(
            'Reservation conflicts with an existing booking.',
            reservation_id=conflict.id,
        )

    reservation = Reservation.objects.create(
        **payload,
        device=device,
        restaurant=device.restaurant,
        table_name=device.table_name or '',
        table_capacity=device.capacity,
        idempotency_key=idempotency_key or None,
    )
    return reservation, True


@transaction.atomic
def create_reservation_for_available_device(
    restaurant,
    values,
    *,
    idempotency_key=None,
    allow_pending=True,
):
    if idempotency_key:
        existing = Reservation.objects.select_related('device', 'restaurant').filter(
            idempotency_key=idempotency_key,
        ).first()
        if existing:
            return existing, False

    payload = dict(values)
    payload.pop('device', None)
    payload.pop('restaurant', None)
    _validate_payload(payload)
    guest_no = int(payload.get('guest_no') or 0)
    tables = list(
        Device.objects.select_for_update()
        .filter(restaurant=restaurant, action='active', capacity__gte=guest_no)
        .order_by('capacity', 'id')
    )
    selected = next((table for table in tables if not find_conflicting_reservation(
        table.id,
        payload['reservation_time'],
        payload['end_time'],
    )), None)

    if not selected and not allow_pending:
        raise ReservationTableUnavailableError('No table is available for this time and party size.')

    if selected:
        payload['status'] = 'confirmed'
    else:
        payload['status'] = 'pending'

    reservation = Reservation.objects.create(
        **payload,
        device=selected,
        restaurant=restaurant,
        table_name=selected.table_name if selected else '',
        table_capacity=selected.capacity if selected else None,
        idempotency_key=idempotency_key or None,
    )
    return reservation, True
