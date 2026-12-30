from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.response import Response

from device.models import GuestSession
from restaurant.models import Restaurant


def qr_restaurants():
    return Restaurant.objects.filter(status='active').exclude(ordering_mode=Restaurant.OrderingMode.STAFF)


def guest_session_for(request):
    token = request.headers.get('X-Guest-Session-Token')
    if not token:
        return None
    return GuestSession.objects.filter(session_token=token, is_active=True).filter(
        Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now()),
    ).select_related('device__restaurant').first()


def qr_catalog_restaurants(request):
    restaurants = qr_restaurants()
    if request.headers.get('X-Guest-Session-Token'):
        session = guest_session_for(request)
        restaurants = restaurants.filter(pk=session.device.restaurant_id) if session and session.device.action == 'active' else restaurants.none()
    selected = request.query_params.get('restaurant_id')
    if selected:
        restaurants = restaurants.filter(pk=int(selected)) if selected.isdecimal() and len(selected) <= 18 else restaurants.none()
    return restaurants


@api_view(['GET'])
@permission_classes([AllowAny])
def guest_context(request):
    session = guest_session_for(request)
    if not session or session.device.action != 'active':
        raise NotFound('Scan your table QR code to continue.')
    restaurant = session.device.restaurant
    if restaurant.status != 'active' or restaurant.ordering_mode == Restaurant.OrderingMode.STAFF:
        raise PermissionDenied('Please ask your server to place your order.')
    return Response({
        'restaurantId': restaurant.pk,
        'restaurantName': restaurant.resturent_name,
        'orderingMode': restaurant.ordering_mode,
        'tableId': session.device_id,
        'tableNumber': session.device.table_number,
        'tableName': session.device.table_name,
    })


class GuestContactInput(serializers.Serializer):
    name = serializers.CharField(max_length=100)
    phone = serializers.RegexField(r'^[+()\d. -]{5,32}$')
    email = serializers.EmailField(required=False, allow_blank=True)
    consent = serializers.BooleanField()

    def validate_consent(self, value):
        if not value:
            raise serializers.ValidationError('Allow the restaurant to use your details for this visit.')
        return value


@api_view(['POST', 'DELETE'])
@permission_classes([AllowAny])
def guest_contact(request):
    """Save or remove the contact for this visit.

    Everyone at the table uses the same session, so saved details are never read back.
    """
    session = guest_session_for(request)
    if not session or session.device.action != 'active':
        raise NotFound('Scan your table QR code to continue.')
    if not qr_restaurants().filter(pk=session.device.restaurant_id).exists():
        raise PermissionDenied('Please ask your server to place your order.')
    if request.method == 'POST':
        contact = GuestContactInput(data=request.data)
        contact.is_valid(raise_exception=True)
        GuestSession.objects.filter(pk=session.pk, is_active=True).update(contact=contact.validated_data)
        return Response(contact.validated_data)
    GuestSession.objects.filter(pk=session.pk).update(contact={})
    return Response(status=204)
