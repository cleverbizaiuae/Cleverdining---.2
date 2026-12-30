from decimal import Decimal, ROUND_HALF_UP
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import Exists, F, OuterRef, Prefetch, Q, Subquery
from django.db.models.functions import Coalesce
from django.utils.dateparse import parse_datetime
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import APIException, NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from accounts.constants import WORKING_STAFF_ACTIONS
from accounts.models import ChefStaff
from category.models import Category
from customer.allergies import saved_allergies
from device.models import Device, Reservation
from item.models import Item
from restaurant.models import BrandConfig, Restaurant
from restaurant.inventory_stock import snapshots_for
from restaurant.inventory_tracking import settle_free_tickets
from .service_models import ServiceTableSession, ServiceTicket, ServiceTicketChange, ServiceTicketEvent, ServiceTicketLine


class ServiceConflict(APIException):
    status_code = 409


Station = Item.Station
TicketStatus = ServiceTicket.Status
SERVICE_TEAM = {'manager', 'owner', 'staff'}
STATION_ROLES = {'chef': Station.KITCHEN, 'bartender': Station.BAR}
UNSPECIFIED_VERSION = object()
UNDO_WINDOW = timedelta(seconds=8)
COLLECTION_DELAY = timedelta(minutes=30)
# The host may seat a booking before the waiter opens the table.
SEATED_BEFORE_OPENING = timedelta(hours=2)


def actor_restaurant(request, roles):
    user = request.user
    if user.role not in roles or not user.is_active:
        raise PermissionDenied('This role cannot perform that action.')
    if user.role == 'owner':
        restaurants = Restaurant.objects.filter(owner=user)
    else:
        assignments = ChefStaff.objects.filter(user=user, action__in=WORKING_STAFF_ACTIONS)
        restaurants = Restaurant.objects.filter(pk__in=assignments.values('restaurant_id'))
    selected = request.query_params.get('restaurantId')
    if selected is not None:
        restaurants = restaurants.filter(pk=serializers.IntegerField(min_value=1).run_validation(selected))
    if user.role == 'bartender':
        restaurants = restaurants.filter(has_bar=True)
    restaurant = restaurants.first()
    if not restaurant:
        raise PermissionDenied('No active restaurant is available for this role.')
    require_table_service(restaurant)
    return restaurant


def require_table_service(restaurant):
    if restaurant.ordering_mode == Restaurant.OrderingMode.QR:
        raise PermissionDenied('Staff order-taking is not available in QR ordering mode.')


def audit(ticket, actor, action, **detail):
    return ServiceTicketEvent.objects.create(ticket=ticket, actor=actor, action=action, detail=detail)


def request_data(serializer_class, request):
    serializer = serializer_class(data=request.data)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


class TicketLineInput(serializers.Serializer):
    foodItemId = serializers.IntegerField(min_value=1)
    quantity = serializers.IntegerField(min_value=1, max_value=100)
    selectedOptions = serializers.DictField(child=serializers.CharField(max_length=40), required=False, default=dict)
    notes = serializers.CharField(max_length=1000, allow_blank=True, default='')
    allergies = serializers.CharField(max_length=1000, allow_blank=True, default='')
    allergy = serializers.BooleanField(default=False)
    complimentaryReason = serializers.CharField(max_length=40, allow_blank=True, default='')
    complimentaryDetail = serializers.CharField(max_length=200, allow_blank=True, default='')
    upsellRequestId = serializers.UUIDField(required=False, allow_null=True)


class TicketInput(serializers.Serializer):
    requestId = serializers.UUIDField()
    restaurantId = serializers.IntegerField(min_value=1)
    tableId = serializers.IntegerField(min_value=1)
    sessionId = serializers.UUIDField(allow_null=True)
    tableVersion = serializers.UUIDField(required=False, allow_null=True)
    ticketGroupId = serializers.UUIDField(required=False)
    guestCount = serializers.IntegerField(min_value=1, max_value=100)
    notes = serializers.CharField(max_length=2000, allow_blank=True, default='')
    allergies = serializers.CharField(max_length=2000, allow_blank=True, default='')
    stationId = serializers.ChoiceField(choices=Station.choices, default=Station.KITCHEN)
    drinksTiming = serializers.ChoiceField(choices=['now', 'with_food'], allow_null=True, required=False)
    items = TicketLineInput(many=True, allow_empty=False, max_length=100)


class StatusInput(serializers.Serializer):
    status = serializers.ChoiceField(choices=TicketStatus.choices)
    expectedStatus = serializers.ChoiceField(choices=TicketStatus.choices, required=False)


class NotesInput(serializers.Serializer):
    notes = serializers.CharField(max_length=2000, allow_blank=True, default='')
    allergies = serializers.CharField(max_length=2000, allow_blank=True, default='')


class ReasonInput(serializers.Serializer):
    reason = serializers.CharField(min_length=3, max_length=500)


class QuantityInput(ReasonInput):
    quantity = serializers.IntegerField(min_value=0, max_value=100)


class DecisionInput(serializers.Serializer):
    decision = serializers.ChoiceField(choices=['approve', 'reject'])
    reason = serializers.CharField(max_length=500, allow_blank=True, default='')


class PaymentInput(serializers.Serializer):
    amount = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal('0.01'))


def amount(value):
    return value.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def recalculate(ticket, lines):
    ticket.subtotal = sum((line.price * line.quantity for line in lines), Decimal(0))
    fee = amount(ticket.subtotal * ticket.service_charge_percent / 100)
    gross = ticket.subtotal + fee
    if ticket.prices_include_vat:
        ticket.vat = amount(gross * ticket.vat_percent / (100 + ticket.vat_percent))
        ticket.total = gross
    else:
        ticket.vat = amount(gross * ticket.vat_percent / 100)
        ticket.total = gross + ticket.vat
    ticket.service_charge = fee


def station_for(item, restaurant):
    return item.station_id if restaurant.has_bar else Station.KITCHEN


def quote_lines(payload, restaurant, actor):
    menu = Item.objects.filter(restaurant=restaurant, pk__in=[line['foodItemId'] for line in payload['items']]).in_bulk()
    lines = []
    snapshots = snapshots_for(restaurant, menu)
    today = restaurant.service_date()
    for line in payload['items']:
        item = menu.get(line['foodItemId'])
        if not item or not item.availability or item.sold_out_on == today:
            raise ServiceConflict('One of the menu items is unavailable. Refresh the catalog and try again.')
        if station_for(item, restaurant) != payload['stationId']:
            raise ServiceConflict("Send each station’s items on its own ticket.")
        choices = line['selectedOptions']
        original = amount(item.price * (100 - item.discount_percentage) / 100)
        if item.is_alcoholic and item.station_id == Station.BAR:
            if set(choices) != {'serve'} or choices['serve'] not in {'single', 'double'}:
                raise ValidationError({'selectedOptions': 'Choose Single or Double for this item.'})
            if choices['serve'] == 'double':
                original += item.double_upgrade_price
        elif choices:
            raise ValidationError({'selectedOptions': 'This item has no selectable options.'})
        if line.get('upsellRequestId'):
            raise ServiceConflict('This upsell is unavailable in the Table Service catalog.')
        reason = line['complimentaryReason']
        if reason and actor.role not in {'manager', 'owner'}:
            raise PermissionDenied('A manager must apply complimentary items.')
        if reason.lower() == 'other' and not line['complimentaryDetail']:
            raise ValidationError({'complimentaryDetail': 'Enter a reason for the complimentary item.'})
        lines.append(ServiceTicketLine(
            item=item, item_name=item.item_name, recipe_snapshot=snapshots.get(item.pk), quantity=line['quantity'], price=Decimal(0) if reason else original,
            original_price=original, selected_options=choices, notes=line['notes'], allergies=line['allergies'],
            allergy=line['allergy'] or bool(line['allergies']), complimentary_reason=reason, complimentary_detail=line['complimentaryDetail'],
        ))
    return lines


def locked_table(restaurant, table_id):
    table = Device.objects.select_for_update().filter(pk=table_id, restaurant=restaurant, action='active').first()
    if table is None:
        raise NotFound('Table is not available for this restaurant.')
    return table


def current_session(table, actor, requested=None, version=UNSPECIFIED_VERSION, allow_current=False):
    latest = ServiceTableSession.objects.filter(table=table).order_by('-opened_at', '-id').first()
    active = latest if latest and latest.closed_at is None else None
    if version is not UNSPECIFIED_VERSION and (latest.pk if latest else None) != version:
        raise ServiceConflict('Table changed since this ticket was prepared. Review it before sending.')
    if active and actor.role == 'staff' and active.opened_by_id != actor.pk:
        raise PermissionDenied('This table is assigned to another waiter.')
    if requested is not None and (not active or active.pk != requested):
        raise ServiceConflict('The table session has closed or changed.')
    if requested is None and active and not allow_current:
        raise ServiceConflict('This table already has an open session. Refresh before sending.')
    return active or ServiceTableSession.objects.create(table=table, opened_by=actor)


def send_response(ticket, replayed=False):
    return Response({'orderId': ticket.pk, 'sessionId': ticket.session_id, 'tableVersion': ticket.session_id,
                     'replayed': replayed, 'awaitingPayment': ticket.awaiting_payment})


def replay(ticket, restaurant, actor):
    if ticket.restaurant_id != restaurant.pk or (actor.role == 'staff' and ticket.waiter_id != actor.pk):
        raise ServiceConflict('Request identifier already used.')
    return send_response(ticket, True)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def send_ticket(request):
    return submit_ticket(request)


def submit_ticket(request):
    restaurant = actor_restaurant(request, SERVICE_TEAM)
    payload = request_data(TicketInput, request)
    if payload['restaurantId'] != restaurant.pk:
        raise PermissionDenied('Restaurant mismatch.')
    try:
        with transaction.atomic():
            restaurant = Restaurant.objects.select_for_update().get(pk=restaurant.pk)
            previous = ServiceTicket.objects.filter(request_id=payload['requestId']).first()
            if previous:
                return replay(previous, restaurant, request.user)
            require_table_service(restaurant)
            if payload['stationId'] == Station.BAR and not restaurant.has_bar:
                raise ServiceConflict('This service station is not enabled.')
            table = locked_table(restaurant, payload['tableId'])
            session = current_session(table, request.user, payload['sessionId'], payload.get('tableVersion', UNSPECIFIED_VERSION))
            lines = quote_lines(payload, restaurant, request.user)
            ticket = ServiceTicket(
                restaurant=restaurant, session=session, waiter=session.opened_by, request_id=payload['requestId'],
                group_id=payload.get('ticketGroupId', payload['requestId']), station_id=payload['stationId'],
                station_label=restaurant.bar_label if payload['stationId'] == Station.BAR else 'Kitchen',
                guest_count=payload['guestCount'], notes=payload['notes'], allergies=payload['allergies'],
                drinks_timing=payload.get('drinksTiming') or ('now' if payload['stationId'] == Station.BAR else ''),
                service_charge_percent=restaurant.service_charge_percent, vat_percent=restaurant.vat_percent,
                prices_include_vat=restaurant.prices_include_vat,
            )
            recalculate(ticket, lines)
            hold = ticket.total > 0 and BrandConfig.objects.filter(restaurant=restaurant, pay_before_order=True).exists()
            if not hold:
                ticket.sent_at = timezone.now()
            ticket.save()
            for line in lines:
                line.ticket = ticket
            ServiceTicketLine.objects.bulk_create(lines)
            audit(ticket, request.user, 'order.created', station=ticket.station_id, sessionId=str(session.pk))
            if not hold:
                audit(ticket, request.user, 'order.sent')
            return send_response(ticket)
    except IntegrityError:
        previous = ServiceTicket.objects.filter(request_id=payload['requestId']).first()
        if previous:
            return replay(previous, restaurant, request.user)
        raise


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@transaction.atomic
def open_table(request, table_id):
    restaurant = actor_restaurant(request, SERVICE_TEAM)
    restaurant = Restaurant.objects.select_for_update().get(pk=restaurant.pk)
    require_table_service(restaurant)
    table = locked_table(restaurant, table_id)
    session = current_session(table, request.user, allow_current=True)
    reservation_id = request.data.get('reservationId')
    if reservation_id:
        reservation = Reservation.objects.select_for_update().filter(pk=serializers.IntegerField(min_value=1).run_validation(reservation_id), restaurant=restaurant, device=table).first()
        if not reservation or reservation.status not in {'confirmed', 'seated'}:
            raise ServiceConflict('This reservation is not available for seating at this table.')
        if reservation.status != 'seated':
            reservation.status = 'seated'
            reservation.actual_seated_time = timezone.now()
            reservation.save(update_fields=['status', 'actual_seated_time'])
    return Response({'sessionId': session.pk, 'tableVersion': session.pk})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@transaction.atomic
def close_table(request, table_id):
    restaurant = actor_restaurant(request, SERVICE_TEAM)
    table = locked_table(restaurant, table_id)
    session = ServiceTableSession.objects.filter(table=table, closed_at__isnull=True).first()
    if session is None:
        raise NotFound('No open session for this table.')
    if request.user.role == 'staff' and session.opened_by_id != request.user.pk:
        raise PermissionDenied('This table is assigned to another waiter.')
    if session.tickets.exclude(status__in=[TicketStatus.DELIVERED, TicketStatus.CANCELLED]).exists():
        raise ServiceConflict('Serve or cancel the open tickets before closing this table.')
    # A ticket that was paid and then refunded has settled its bill.
    unpaid = list(session.tickets.filter(
        status=TicketStatus.DELIVERED, paid_at__isnull=True, total__gt=F('paid_amount'),
    ))
    if unpaid:
        if request.user.role == 'staff' or request.data.get('leaveUnpaid') is not True:
            raise ServiceConflict('Take payment for this table before closing it. A manager can close it unpaid.')
        for ticket in unpaid:
            audit(ticket, request.user, 'table.closed_unpaid', due=str(ticket.total - ticket.paid_amount))
    session.closed_at = timezone.now()
    session.save(update_fields=['closed_at'])
    settle_free_tickets(session, request.user)
    return Response({'sessionId': session.pk})


def ticket_to_dict(ticket, station_only=False):
    result = {
        'id': ticket.pk, 'ticketGroupId': ticket.group_id, 'sessionId': ticket.session_id, 'source': 'staff',
        'tableId': ticket.session.table_id, 'tableName': ticket.session.table.table_name,
        'tableNumber': ticket.session.table.table_number, 'tableArea': ticket.session.table.region,
        'guestCount': ticket.guest_count, 'stationId': ticket.station_id, 'stationLabel': ticket.station_label,
        'status': ticket.status, 'notes': ticket.notes, 'allergies': ticket.allergies, 'drinksTiming': ticket.drinks_timing or None,
        'createdAt': ticket.created_at, 'sentAt': ticket.sent_at, 'updatedAt': ticket.updated_at, 'readyAt': ticket.ready_at,
        'items': [{'id': line.pk, 'name': line.item_name, 'quantity': line.quantity, 'selectedOptions': line.selected_options,
                   'notes': line.notes, 'allergies': line.allergies, 'allergy': line.allergy, **({} if station_only else {'price': str(line.price)})}
                  for line in ticket.lines.all()],
    }
    if hasattr(ticket, 'preparing_since'):
        result['preparingSince'] = ticket.preparing_since
    if not station_only:
        result.update(waiterId=ticket.waiter_id, subtotal=str(ticket.subtotal), serviceCharge=str(ticket.service_charge),
                      vat=str(ticket.vat), total=str(ticket.total), paidAmount=str(ticket.paid_amount), awaitingPayment=ticket.awaiting_payment)
    return result


def group_states(tickets):
    groups = {}
    for ticket in tickets:
        groups.setdefault(ticket.group_id, []).append(ticket.status)
    states = {}
    for group, statuses in groups.items():
        active = [value for value in statuses if value != TicketStatus.CANCELLED]
        if not active:
            states[group] = TicketStatus.CANCELLED
        elif all(value == TicketStatus.DELIVERED for value in active):
            states[group] = TicketStatus.DELIVERED
        elif all(value in (TicketStatus.READY, TicketStatus.DELIVERED) for value in active):
            states[group] = TicketStatus.READY
        else:
            states[group] = TicketStatus.PREPARING if any(value != TicketStatus.PENDING for value in active) else TicketStatus.PENDING
    return states


def active_tickets(restaurant):
    return ServiceTicket.objects.filter(restaurant=restaurant, session__closed_at__isnull=True)


def waiter_tickets(user):
    return Q(waiter=user) | Q(session__opened_by=user)


def station_tickets(restaurant, station):
    # A ticket with no items left has nothing to prepare.
    lines = ServiceTicketLine.objects.filter(ticket=OuterRef('pk'))
    return active_tickets(restaurant).filter(Exists(lines), station_id=station, sent_at__isnull=False,
                                             status__in=[TicketStatus.PENDING, TicketStatus.PREPARING, TicketStatus.READY])


def station_rows(tickets, restaurant):
    """Tickets for the kitchen or bar, with the allergies saved for the seated booking's guest."""
    tickets = list(tickets)
    phones = {}
    bookings = Reservation.objects.filter(
        restaurant=restaurant, device__in={ticket.session.table_id for ticket in tickets},
        status='seated', actual_seated_time__isnull=False,
    ).order_by('actual_seated_time')
    for booking in bookings:
        for ticket in tickets:
            if (ticket.session.table_id == booking.device_id
                    and booking.actual_seated_time >= ticket.session.opened_at - SEATED_BEFORE_OPENING):
                phones[ticket.pk] = booking.cell_number
    saved = saved_allergies(restaurant, set(phones.values()))
    return [{**ticket_to_dict(ticket, station_only=True), 'guestAllergies': saved.get(phones.get(ticket.pk), '')}
            for ticket in tickets]


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def service_snapshot(request):
    role = request.user.role
    restaurant = actor_restaurant(request, SERVICE_TEAM | STATION_ROLES.keys())
    station = STATION_ROLES.get(role)
    if station:
        preparing_event = ServiceTicketEvent.objects.filter(
            ticket_id=OuterRef('pk'), action__in=['order.transition', 'order.transition_undone'],
            detail__toStatus=TicketStatus.PREPARING,
        ).order_by('-created_at', '-pk')
        visible = station_tickets(restaurant, station).annotate(preparing_since=Subquery(
            preparing_event.values('created_at')[:1],
        )).select_related('session__table').prefetch_related('lines')
        return Response({'restaurant': {'id': restaurant.pk, 'name': restaurant.resturent_name, 'timezone': restaurant.timezone,
                                        'stationLabel': restaurant.bar_label if station == Station.BAR else 'Kitchen'},
                         'tickets': station_rows(visible, restaurant)})
    orders = active_tickets(restaurant).select_related('session__table').prefetch_related('lines')
    if role == 'staff':
        orders = orders.filter(waiter_tickets(request.user))
    tickets = list(orders)
    groups = group_states(tickets)
    sessions = ServiceTableSession.objects.filter(closed_at__isnull=True).select_related('opened_by')
    latest = ServiceTableSession.objects.filter(table_id=OuterRef('pk')).order_by('-opened_at', '-id').values('pk')[:1]
    tables = Device.objects.filter(restaurant=restaurant, action='active').annotate(table_version=Subquery(latest)).prefetch_related(
        Prefetch('service_sessions', queryset=sessions, to_attr='open_sessions'),
    ).order_by('table_name', 'id')
    categories = Item.objects.filter(restaurant=restaurant, availability=True).select_related('category').order_by('category__display_order', 'item_name')
    if not restaurant.has_bar:
        categories = categories.exclude(category__menu_section=Category.MenuSection.BAR)
    today = restaurant.service_date()
    menu = [{'id': item.pk, 'name': item.item_name, 'category': item.category.Category_name,
             'price': str(amount(item.price * (100 - item.discount_percentage) / 100)), 'stationId': station_for(item, restaurant),
             'requiresMeasure': item.is_alcoholic and item.station_id == Station.BAR, 'doubleUpgrade': str(item.double_upgrade_price),
             'available': item.sold_out_on != today} for item in categories]
    changes = []
    if role in {'manager', 'owner'}:
        pending = ServiceTicketChange.objects.filter(ticket__restaurant=restaurant, decision='pending').select_related('requested_by')
        changes = [{'id': change.pk, 'ticketId': change.ticket_id, 'kind': change.kind, 'reason': change.reason,
                    'requestedBy': (change.requested_by.get_full_name() or change.requested_by.username) if change.requested_by else '', 'data': change.data} for change in pending]
    return Response({
        'restaurant': {'id': restaurant.pk, 'name': restaurant.resturent_name, 'currency': restaurant.currency, 'serviceStations': restaurant.service_stations},
        'tables': [{'id': table.pk, 'name': table.table_name, 'capacity': table.capacity,
                    'tableVersion': table.table_version,
                    'sessionId': table.open_sessions[0].pk if table.open_sessions else None,
                    'assignedToOtherWaiter': bool(role == 'staff' and table.open_sessions and table.open_sessions[0].opened_by_id != request.user.pk)} for table in tables],
        'menu': menu, 'tickets': [{**ticket_to_dict(ticket), 'groupStatus': groups[ticket.group_id]} for ticket in tickets],
        'notifications': [{'ticketId': ticket.pk, 'tableName': ticket.session.table.table_name, 'stationLabel': ticket.station_label, 'readyAt': ticket.ready_at} for ticket in tickets if ticket.status == TicketStatus.READY],
        'pendingChanges': changes,
    })


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def station_ticket_detail(request, ticket_id):
    restaurant = actor_restaurant(request, STATION_ROLES.keys())
    ticket = station_tickets(restaurant, STATION_ROLES[request.user.role]).filter(pk=ticket_id).select_related(
        'session__table',
    ).prefetch_related('lines').first()
    if not ticket:
        raise NotFound('Ticket is not available.')
    events = ticket.events.filter(action__in=['order.transition', 'order.transition_undone']).select_related('actor').order_by('created_at', 'pk')
    timeline = []
    for event in events:
        if event.action == 'order.transition_undone':
            timeline.append({'id': event.pk, 'undid': event.detail['transitionId'], 'createdAt': event.created_at})
        else:
            timeline.append({'id': event.pk, 'fromStatus': event.detail['fromStatus'], 'toStatus': event.detail['toStatus'],
                             'actor': (event.actor.get_full_name() or event.actor.username) if event.actor else None,
                             'createdAt': event.created_at})
    return Response({**station_rows([ticket], restaurant)[0], 'timeline': timeline})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def waiter_notifications(request):
    restaurant = actor_restaurant(request, {'staff'})
    now = timezone.now()
    ready = active_tickets(restaurant).filter(waiter_tickets(request.user), status=TicketStatus.READY,
                                             sent_at__isnull=False).select_related('session__table')
    notifications = []
    for ticket in ready.annotate(ready_since=Coalesce('ready_at', 'updated_at')).order_by('-ready_since', 'pk'):
        since = ticket.ready_since
        overdue = now - since >= COLLECTION_DELAY
        activity = 'is waiting for collection' if overdue else 'ready'
        notifications.append({
            'id': f'ready:{ticket.pk}:{since.isoformat()}',
            'type': 'ticket_ready', 'title': 'Collection overdue' if overdue else 'Ticket ready',
            'detail': f'{ticket.session.table.table_name} · {ticket.station_label} {activity}',
            'createdAt': since, 'read': False, 'urgent': overdue, 'sourceId': ticket.pk, 'sourceType': 'ticket',
            'href': f'/ts/staffadmindashboard/orders?orderId={ticket.pk}',
        })
    return Response(notifications)


def locked_ticket(request, ticket_id, roles, allow_session_waiter=False):
    restaurant = actor_restaurant(request, roles)
    orders = ServiceTicket.objects.select_for_update(of=('self',)).filter(pk=ticket_id, restaurant=restaurant, session__closed_at__isnull=True)
    role = request.user.role
    if role == 'staff':
        orders = orders.filter(waiter_tickets(request.user) if allow_session_waiter else Q(waiter=request.user))
    if role in STATION_ROLES:
        orders = orders.filter(station_id=STATION_ROLES[role])
    ticket = orders.first()
    if not ticket:
        raise NotFound('Ticket is not available.')
    return ticket


@api_view(['PATCH'])
@permission_classes([IsAuthenticated])
@transaction.atomic
def ticket_status(request, ticket_id):
    data = request_data(StatusInput, request)
    ticket = locked_ticket(request, ticket_id, SERVICE_TEAM | STATION_ROLES.keys(), allow_session_waiter=True)
    target = data['status']
    if data.get('expectedStatus', ticket.status) != ticket.status:
        raise ServiceConflict('Ticket status changed. Refresh and try again.')
    if ticket.awaiting_payment:
        raise ServiceConflict('This ticket is waiting for payment.')
    station_role = request.user.role in STATION_ROLES
    if station_role:
        transitions = {(TicketStatus.PENDING, TicketStatus.PREPARING), (TicketStatus.PREPARING, TicketStatus.READY),
                       (TicketStatus.PREPARING, TicketStatus.PENDING), (TicketStatus.READY, TicketStatus.PREPARING)}
        if target in (TicketStatus.PENDING, TicketStatus.PREPARING, TicketStatus.READY) and data.get('expectedStatus') == target:
            return Response({'id': ticket.pk, 'status': ticket.status, 'readyAt': ticket.ready_at, 'changed': False,
                             'transitionId': None, 'undo': None})
        if 'expectedStatus' not in data or (ticket.status, target) not in transitions:
            raise ServiceConflict('This station transition is unavailable.')
    elif (ticket.status, target) != (TicketStatus.READY, TicketStatus.DELIVERED):
        raise ServiceConflict('Only a ready ticket can be marked served.')
    old_status, old_ready = ticket.status, ticket.ready_at
    ticket.status = target
    if target == TicketStatus.READY:
        ticket.ready_at = timezone.now()
    elif target in (TicketStatus.PENDING, TicketStatus.PREPARING):
        ticket.ready_at = None
    ticket.save(update_fields=['status', 'ready_at', 'updated_at'])
    event = audit(ticket, request.user, 'order.transition', fromStatus=old_status, toStatus=target,
                  readyAt=old_ready.isoformat() if old_ready else None, version=ticket.updated_at.isoformat())
    return Response({'id': ticket.pk, 'status': ticket.status, 'readyAt': ticket.ready_at, 'changed': True,
                     'transitionId': event.pk if station_role else None,
                     'undo': {'token': event.pk, 'expiresAt': event.created_at + UNDO_WINDOW} if station_role else None})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@transaction.atomic
def undo_ticket_transition(request, ticket_id, transition_id):
    ticket = locked_ticket(request, ticket_id, STATION_ROLES.keys())
    event = ticket.events.filter(pk=transition_id, action='order.transition', actor=request.user).first()
    if not event or (timezone.now() - event.created_at) > UNDO_WINDOW or event.detail['version'] != ticket.updated_at.isoformat():
        raise ServiceConflict('This transition can no longer be undone.')
    ticket.status = event.detail['fromStatus']
    ticket.ready_at = parse_datetime(event.detail['readyAt']) if event.detail['readyAt'] else None
    ticket.save(update_fields=['status', 'ready_at', 'updated_at'])
    audit(ticket, request.user, 'order.transition_undone', transitionId=event.pk, toStatus=ticket.status)
    return Response({'status': ticket.status})


def editable(ticket):
    if ticket.is_closed or ticket.paid_amount:
        raise ServiceConflict('This ticket is closed or already has a payment.')


def apply_change(ticket, kind, data):
    editable(ticket)
    if kind == 'cancel':
        ticket.status = TicketStatus.CANCELLED
        ticket.save(update_fields=['status', 'updated_at'])
        return
    line = ticket.lines.filter(pk=data['lineId']).first()
    if not line or data['quantity'] >= line.quantity:
        raise ServiceConflict('Only a reduction of the current quantity is allowed.')
    if data['quantity'] == 0:
        line.delete()
    else:
        line.quantity = data['quantity']
        line.save(update_fields=['quantity'])
    remaining = list(ticket.lines.all())
    if not remaining:
        ticket.status = TicketStatus.CANCELLED
    recalculate(ticket, remaining)
    ticket.save(update_fields=['status', 'subtotal', 'service_charge', 'vat', 'total', 'updated_at'])


def request_change(request, ticket, kind, data, reason):
    editable(ticket)
    if request.user.role == 'staff' and (kind == 'cancel' or ticket.status != TicketStatus.PENDING):
        change = ServiceTicketChange.objects.create(ticket=ticket, requested_by=request.user, kind=kind, data=data, reason=reason)
        audit(ticket, request.user, 'order.change_requested', changeId=change.pk, reason=reason)
        return Response({'status': 'pending_approval', 'requestId': change.pk}, status=202)
    apply_change(ticket, kind, data)
    audit(ticket, request.user, f'order.{kind}', reason=reason, **data)
    return Response({'status': ticket.status})


@api_view(['PATCH'])
@permission_classes([IsAuthenticated])
@transaction.atomic
def edit_ticket_quantity(request, ticket_id, line_id):
    ticket = locked_ticket(request, ticket_id, SERVICE_TEAM)
    data = request_data(QuantityInput, request)
    line = ticket.lines.filter(pk=line_id).first()
    if not line or data['quantity'] >= line.quantity:
        raise ServiceConflict('Only a reduction of the current quantity is allowed.')
    return request_change(request, ticket, 'quantity', {'lineId': line_id, 'quantity': data['quantity']}, data['reason'])


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@transaction.atomic
def cancel_ticket(request, ticket_id):
    ticket = locked_ticket(request, ticket_id, SERVICE_TEAM)
    return request_change(request, ticket, 'cancel', {}, request_data(ReasonInput, request)['reason'])


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@transaction.atomic
def decide_change(request, change_id):
    restaurant = actor_restaurant(request, {'owner', 'manager'})
    prior = ServiceTicketChange.objects.filter(pk=change_id, ticket__restaurant=restaurant).first()
    if not prior:
        raise NotFound('Change request is not available.')
    ticket = locked_ticket(request, prior.ticket_id, {'owner', 'manager'})
    change = ServiceTicketChange.objects.select_for_update().get(pk=prior.pk)
    if change.decision != 'pending':
        raise ServiceConflict('This change request has already been decided.')
    data = request_data(DecisionInput, request)
    if data['decision'] == 'approve':
        apply_change(ticket, change.kind, change.data)
    change.decision = 'approved' if data['decision'] == 'approve' else 'rejected'
    change.save(update_fields=['decision'])
    audit(ticket, request.user, 'order.change_decided', changeId=change.pk, decision=change.decision, reason=data['reason'])
    return Response({'status': change.decision})


@api_view(['PATCH'])
@permission_classes([IsAuthenticated])
@transaction.atomic
def edit_ticket_notes(request, ticket_id):
    ticket = locked_ticket(request, ticket_id, SERVICE_TEAM)
    data = request_data(NotesInput, request)
    if ticket.is_closed:
        raise ServiceConflict('This ticket is closed.')
    ticket.notes, ticket.allergies = data['notes'], data['allergies']
    ticket.save(update_fields=['notes', 'allergies', 'updated_at'])
    audit(ticket, request.user, 'order.notes_updated')
    return Response(data)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@transaction.atomic
def record_ticket_cash(request, ticket_id):
    ticket = locked_ticket(request, ticket_id, {'owner', 'manager'})
    received = request_data(PaymentInput, request)['amount']
    remaining = ticket.total - ticket.paid_amount
    if ticket.status == TicketStatus.CANCELLED or (remaining > 0 and received != remaining):
        raise ServiceConflict('Enter the full outstanding ticket total to record cash.')
    if remaining > 0:
        ticket.paid_amount += received
        ticket.paid_by = request.user
        released = ticket.awaiting_payment
        ticket.sent_at = ticket.sent_at or timezone.now()
        ticket.save(update_fields=['paid_amount', 'sent_at', 'updated_at'])
        audit(ticket, request.user, 'payment.cash_recorded', amount=str(received))
        if released:
            audit(ticket, request.user, 'order.sent')
    return Response({'paidAmount': str(ticket.paid_amount), 'awaitingPayment': ticket.awaiting_payment})
