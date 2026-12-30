import re

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction
from django.db.models import Exists, OuterRef, Prefetch
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from accounts.constants import WORKING_STAFF_ACTIONS
from accounts.models import ChefStaff
from customer.allergies import saved_allergies
from customer.qr_access import qr_restaurants
from item.models import Item
from .models import Order, OrderItem, QrStationTicket, QrTicketTransition
from .service_orders import ServiceConflict, STATION_ROLES, request_data

VISIBLE_ORDERS = ('pending', 'preparing', 'served', 'awaiting_cash')
TIMING_LABELS = {'now': 'Now', 'with_food': 'With food', 'after_food': 'After food'}
Status = QrStationTicket.Status


class StatusInput(serializers.Serializer):
    status = serializers.ChoiceField(choices=Status.choices)
    expectedStatus = serializers.ChoiceField(choices=Status.choices, required=False)


def station_context(request):
    station = STATION_ROLES.get(request.user.role)
    if not station or not request.user.is_active:
        raise PermissionDenied('A station staff account is required.')
    assignments = ChefStaff.objects.filter(user=request.user, action__in=WORKING_STAFF_ACTIONS)
    restaurants = qr_restaurants().filter(pk__in=assignments.values('restaurant_id'))
    selected = request.query_params.get('restaurantId')
    if selected is not None:
        restaurants = restaurants.filter(pk=serializers.IntegerField(min_value=1).run_validation(selected))
    if station == Item.Station.BAR:
        restaurants = restaurants.filter(has_bar=True)
    restaurant = restaurants.order_by('pk').first()
    if not restaurant:
        raise PermissionDenied('No active QR restaurant is available for this role.')
    return restaurant, station


def with_items(tickets):
    """Leave out tickets that have nothing for their station to prepare."""
    return tickets.filter(Exists(OrderItem.objects.filter(order=OuterRef('order'), station_id=OuterRef('station_id'))))


def visible_tickets(restaurant, station):
    return with_items(QrStationTicket.objects.filter(order__restaurant=restaurant, order__guest_session__isnull=False,
                                                     order__status__in=VISIBLE_ORDERS, station_id=station))


def station_label(restaurant, station):
    return restaurant.bar_label if station == Item.Station.BAR else 'Kitchen'


def with_lines(tickets, station):
    lines = OrderItem.objects.filter(station_id=station).select_related('item').order_by('pk')
    return tickets.select_related('order__device', 'order__guest_session').prefetch_related(
        Prefetch('order__order_items', queryset=lines, to_attr='kds_lines'),
    )


def guest_phone(ticket):
    contact = ticket.order.guest_session.contact or {}
    return contact.get('phone') if contact.get('consent') is True else None


def ticket_rows(tickets, restaurant, station):
    tickets = list(tickets)
    label = station_label(restaurant, station)
    saved = saved_allergies(restaurant, {phone for ticket in tickets if (phone := guest_phone(ticket))})
    return [ticket_data(ticket, label, saved.get(guest_phone(ticket), '')) for ticket in tickets]


def ticket_data(ticket, label, guest_allergies):
    order = ticket.order
    notes = order.notes or ''
    timing = dict(re.findall(r'\[TIMING:([^\]=]+)=([^\]]+)\]', notes))
    notes = re.sub(r'\[(?:TIMING:[^\]]*|PAYMENT:(?:cash|card))\]', '', notes).strip()
    lines = []
    for line in order.kds_lines:
        name = line.item_name_snapshot or line.item.item_name
        instruction = timing.get(re.sub(r'[\]=]', '', name).strip(), '')
        details = [TIMING_LABELS.get(instruction, instruction), line.notes.strip()]
        lines.append({'id': line.pk, 'name': name, 'quantity': line.quantity, 'selectedOptions': {},
                      'notes': ' · '.join(filter(None, details)), 'allergies': line.allergies, 'allergy': line.allergy})
    return {'id': str(ticket.pk), 'orderId': order.pk, 'ticketGroupId': str(order.pk), 'source': 'qr',
            'tableId': order.device_id, 'tableName': order.device.table_name, 'tableNumber': order.device.table_number,
            'tableArea': order.device.region, 'stationId': ticket.station_id, 'stationLabel': label, 'status': ticket.status,
            'notes': notes, 'allergies': order.allergies, 'guestAllergies': guest_allergies, 'createdAt': order.created_time,
            'sentAt': order.created_time, 'updatedAt': ticket.updated_at, 'readyAt': ticket.ready_at,
            'preparingSince': ticket.started_at, 'items': lines}


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def snapshot(request):
    restaurant, station = station_context(request)
    tickets = with_lines(visible_tickets(restaurant, station), station).order_by('order__created_time', 'pk')
    return Response({'restaurant': {'id': restaurant.pk, 'name': restaurant.resturent_name, 'timezone': restaurant.timezone,
                                    'stationLabel': station_label(restaurant, station)},
                     'tickets': ticket_rows(tickets, restaurant, station)})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def detail(request, ticket_id):
    restaurant, station = station_context(request)
    ticket = with_lines(visible_tickets(restaurant, station), station).filter(pk=ticket_id).first()
    if not ticket:
        raise NotFound('Ticket is not available.')
    transitions = ticket.transitions.select_related('actor').order_by('created_at', 'pk')
    return Response({**ticket_rows([ticket], restaurant, station)[0], 'timeline': [
        {'id': event.pk, 'fromStatus': event.from_status, 'toStatus': event.to_status, 'createdAt': event.created_at,
         'actor': (event.actor.get_full_name() or event.actor.username) if event.actor else None}
        for event in transitions
    ]})


@api_view(['PATCH'])
@permission_classes([IsAuthenticated])
@transaction.atomic
def transition(request, ticket_id):
    restaurant, station = station_context(request)
    data = request_data(StatusInput, request)
    order_id = visible_tickets(restaurant, station).filter(pk=ticket_id).values_list('order_id', flat=True).first()
    if order_id is None:
        raise NotFound('Ticket is not available.')
    order = Order.objects.select_for_update().filter(pk=order_id, status__in=VISIBLE_ORDERS).first()
    if not order:
        raise NotFound('Ticket is not available.')
    ticket = order.station_tickets.get(pk=ticket_id)
    current, target = ticket.status, data['status']
    if data.get('expectedStatus', current) != current:
        raise ServiceConflict('Ticket status changed. Refresh and try again.')
    if current == target:
        return Response({'id': str(ticket.pk), 'status': current, 'readyAt': ticket.ready_at, 'changed': False, 'undo': None})
    transitions = {(Status.PENDING, Status.PREPARING), (Status.PREPARING, Status.READY),
                   (Status.PREPARING, Status.PENDING), (Status.READY, Status.PREPARING)}
    if (current, target) not in transitions:
        raise ServiceConflict('This station transition is unavailable.')

    stamp = timezone.now()
    ticket.status = target
    if target == Status.READY:
        ticket.ready_at, ticket.ready_by = stamp, request.user
    else:
        ticket.ready_at, ticket.ready_by = None, None
        ticket.started_at, ticket.started_by = (stamp, request.user) if target == Status.PREPARING else (None, None)
    ticket.save()
    QrTicketTransition.objects.create(ticket=ticket, actor=request.user, from_status=current, to_status=target)
    statuses = set(with_items(order.station_tickets.all()).values_list('status', flat=True))
    if order.status != 'awaiting_cash':
        combined = 'served' if statuses == {Status.READY} else 'pending' if statuses == {Status.PENDING} else 'preparing'
        if order.status != combined:
            order.status = combined
            order.save(update_fields=['status', 'updated_time'])
    transaction.on_commit(lambda: publish_status(order), robust=True)
    return Response({'id': str(ticket.pk), 'status': ticket.status, 'readyAt': ticket.ready_at, 'changed': True, 'undo': None})


def publish_status(order):
    layer = get_channel_layer()
    async_to_sync(layer.group_send)(f'session_{order.guest_session_id}', {
        'type': 'order_status_update', 'order_id': order.pk, 'status': order.status,
        'device_id': order.device_id, 'session_id': order.guest_session_id,
    })
