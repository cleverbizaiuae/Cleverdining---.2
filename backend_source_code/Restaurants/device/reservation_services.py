from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.db import transaction
from django.utils import timezone

from .models import Device, Reservation


OCCUPYING_STATUSES = {'confirmed', 'accept', 'overdue', 'seated', 'extended'}


class ReservationRuleError(ValueError):
    """A booking that breaks one of the restaurant's reservation rules."""

    code = 'reservation_rule_error'

    def __init__(self, message, reservation=None):
        super().__init__(message)
        self.reservation = reservation

    @property
    def reservation_id(self):
        return self.reservation.pk if self.reservation else None


class ReservationConflictError(ReservationRuleError):
    code = 'reservation_conflict'

    def __init__(self, message='No table is available for that time.', reservation=None):
        super().__init__(message, reservation)


class ReservationCapacityError(ReservationConflictError):
    code = 'table_capacity_exceeded'


class ReservationTableUnavailableError(ReservationConflictError):
    code = 'table_unavailable'


def parse_bool(value):
    if isinstance(value, bool):
        return value
    return str(value or '').strip().lower() in {'1', 'true', 'yes', 'on'}


def default_duration(restaurant) -> int:
    return max(15, int(getattr(restaurant, 'reservation_duration_minutes', 90) or 90))


def reservation_end(reservation: Reservation):
    if reservation.end_time:
        return reservation.end_time
    minutes = int(reservation.duration_minutes or 90) + int(reservation.buffer_minutes or 0)
    return reservation.reservation_time + timedelta(minutes=minutes)


def conflicting_reservation(device_id, start, end, exclude_id=None):
    queryset = Reservation.objects.filter(
        device_id=device_id,
        status__in=OCCUPYING_STATUSES,
        reservation_time__lt=end,
    )
    if exclude_id:
        queryset = queryset.exclude(pk=exclude_id)
    for existing in queryset.only(
        'id', 'reservation_time', 'end_time', 'duration_minutes', 'buffer_minutes'
    ):
        if reservation_end(existing) > start:
            return existing
    return None


def _eligible_tables(restaurant, guests, lock=False):
    queryset = Device.objects.filter(
        restaurant=restaurant,
        action='active',
        capacity__gte=max(1, int(guests)),
    ).order_by('capacity', 'id')
    return queryset.select_for_update() if lock else queryset


def available_tables(restaurant, start, guests, duration_minutes=None, buffer_minutes=0, exclude_id=None):
    duration = int(duration_minutes or default_duration(restaurant))
    end = start + timedelta(minutes=duration + int(buffer_minutes or 0))
    return [
        table for table in _eligible_tables(restaurant, guests)
        if not conflicting_reservation(table.id, start, end, exclude_id=exclude_id)
    ]


def _already_booked(idempotency_key):
    if not idempotency_key:
        return None
    return Reservation.objects.select_related('device', 'restaurant').filter(idempotency_key=idempotency_key).first()


def _booking_values(values, restaurant):
    """Validate a booking and drop the fields that the chosen table decides."""
    values = dict(values)
    for field in ('device', 'restaurant', 'table_name', 'table_capacity', 'end_time'):
        values.pop(field, None)
    guests = int(values.get('guest_no') or 0)
    if guests < 1:
        raise ReservationRuleError('A reservation must include at least one guest.')
    if not values.get('reservation_time'):
        raise ReservationRuleError('A reservation needs a start time.')
    values['guest_no'] = guests
    values['duration_minutes'] = int(values.get('duration_minutes') or default_duration(restaurant))
    values['buffer_minutes'] = int(values.get('buffer_minutes') or 0)
    if values['duration_minutes'] < 1 or values['buffer_minutes'] < 0:
        raise ReservationRuleError('Reservation end time must be after its start time.')
    end = values['reservation_time'] + timedelta(minutes=values['duration_minutes'] + values['buffer_minutes'])
    return values, end


def _book(device, values, end, idempotency_key):
    return Reservation.objects.create(
        **values,
        device=device,
        restaurant=device.restaurant,
        table_name=device.table_name or '',
        table_capacity=device.capacity,
        end_time=end,
        idempotency_key=idempotency_key or None,
    )


@transaction.atomic
def create_reservation_for_device(device_id, values, *, force=False, idempotency_key=None):
    """Book one table. Returns the reservation and whether it is new."""
    device = Device.objects.select_for_update(of=('self',)).select_related('restaurant').get(pk=device_id)
    existing = _already_booked(idempotency_key)
    if existing:
        return existing, False
    values, end = _booking_values(values, device.restaurant)
    if device.action != 'active':
        raise ReservationTableUnavailableError('This table is not available for reservations.')
    if values['guest_no'] > device.capacity:
        raise ReservationCapacityError(f'This table seats up to {device.capacity} guests.')
    conflict = conflicting_reservation(device.id, values['reservation_time'], end)
    if conflict and not force:
        raise ReservationConflictError('Reservation conflicts with an existing booking.', conflict)
    return _book(device, values, end, idempotency_key), True


@transaction.atomic
def create_reservation_for_available_device(restaurant, values, *, idempotency_key=None):
    """Book the smallest free table. Returns the reservation and whether it is new."""
    values, end = _booking_values(values, restaurant)
    tables = list(_eligible_tables(restaurant, values['guest_no'], lock=True))
    existing = _already_booked(idempotency_key)
    if existing:
        return existing, False
    for table in tables:
        if not conflicting_reservation(table.id, values['reservation_time'], end):
            return _book(table, values, end, idempotency_key), True
    raise ReservationTableUnavailableError('No table is available for that time.')


def create_for_device(*, device, **values):
    return create_reservation_for_device(device.pk, values)[0]


def create_for_available_table(*, restaurant, **values):
    return create_reservation_for_available_device(restaurant, values)[0]


@transaction.atomic
def reschedule(reservation, *, reservation_time, guest_no=None, duration_minutes=None, buffer_minutes=None, device=None, allow_reassign=False):
    # Lock only the reservation row. Both foreign keys are nullable for legacy
    # data, and PostgreSQL rejects FOR UPDATE across their outer joins.
    reservation = Reservation.objects.select_for_update().get(pk=reservation.pk)
    schedule_changed = reservation.reservation_time != reservation_time
    guests = int(guest_no or reservation.guest_no)
    duration = int(duration_minutes or reservation.duration_minutes or default_duration(reservation.restaurant))
    buffer = int(reservation.buffer_minutes if buffer_minutes is None else buffer_minutes)
    end = reservation_time + timedelta(minutes=duration + buffer)
    preferred = device or reservation.device
    candidates = []
    if preferred:
        candidates.append(Device.objects.select_for_update().get(pk=preferred.pk))
    if allow_reassign:
        candidates.extend(
            table for table in _eligible_tables(reservation.restaurant, guests, lock=True)
            if not preferred or table.pk != preferred.pk
        )
    for table in candidates:
        if table.restaurant_id != reservation.restaurant_id or table.action != 'active' or table.capacity < guests:
            continue
        if conflicting_reservation(table.id, reservation_time, end, exclude_id=reservation.id):
            continue
        reservation.device = table
        reservation.table_name = table.table_name
        reservation.table_capacity = table.capacity
        reservation.reservation_time = reservation_time
        reservation.end_time = end
        reservation.guest_no = guests
        reservation.duration_minutes = duration
        reservation.buffer_minutes = buffer
        if schedule_changed:
            reservation.reminder_24h_sent_at = None
            reservation.reminder_2h_sent_at = None
        reservation.save()
        return reservation
    raise ReservationConflictError()


def available_slots(restaurant, reservation_date, guests, *, exclude_id=None, now=None):
    try:
        restaurant_tz = ZoneInfo(restaurant.timezone or 'Asia/Dubai')
    except Exception:
        restaurant_tz = ZoneInfo('Asia/Dubai')
    cursor = datetime.combine(reservation_date, restaurant.reservation_slot_start, tzinfo=restaurant_tz)
    closing = datetime.combine(reservation_date, restaurant.reservation_slot_end, tzinfo=restaurant_tz)
    current = (now or timezone.now()).astimezone(restaurant_tz)
    slots = []
    while cursor <= closing:
        utc_start = cursor.astimezone(ZoneInfo('UTC'))
        if cursor > current and available_tables(restaurant, utc_start, guests, exclude_id=exclude_id):
            slots.append({'time': cursor.strftime('%H:%M'), 'label': cursor.strftime('%I:%M %p'), 'start': utc_start.isoformat()})
        cursor += timedelta(minutes=30)
    return slots


def next_available_date(restaurant, start_date, guests, days=14):
    for offset in range(1, days + 1):
        candidate = start_date + timedelta(days=offset)
        slots = available_slots(restaurant, candidate, guests)
        if slots:
            return candidate, slots
    return None, []
