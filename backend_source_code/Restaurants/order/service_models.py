import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q

from item.models import Item


class ServiceTableSession(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    table = models.ForeignKey('device.Device', on_delete=models.CASCADE, related_name='service_sessions')
    opened_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    opened_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['table'], condition=Q(closed_at__isnull=True), name='one_open_service_session')]


class ServiceTicket(models.Model):
    class Status(models.TextChoices):
        PENDING = 'pending', 'New'
        PREPARING = 'preparing', 'Preparing'
        READY = 'ready', 'Ready'
        DELIVERED = 'delivered', 'Delivered'
        CANCELLED = 'cancelled', 'Cancelled'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    request_id = models.UUIDField(unique=True)
    group_id = models.UUIDField()
    restaurant = models.ForeignKey('restaurant.Restaurant', on_delete=models.CASCADE)
    session = models.ForeignKey(ServiceTableSession, on_delete=models.CASCADE, related_name='tickets')
    waiter = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    station_id = models.CharField(max_length=7, choices=Item.Station.choices)
    station_label = models.CharField(max_length=40)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    guest_count = models.PositiveSmallIntegerField()
    notes = models.TextField(blank=True)
    allergies = models.TextField(blank=True)
    drinks_timing = models.CharField(max_length=9, blank=True)
    subtotal = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    service_charge = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    vat = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    paid_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    # First time the whole ticket was paid. Kept if the payment is later refunded.
    paid_at = models.DateTimeField(null=True, blank=True, editable=False)
    service_charge_percent = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    vat_percent = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    prices_include_vat = models.BooleanField(default=False)
    sent_at = models.DateTimeField(null=True, blank=True)
    ready_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=['restaurant', 'station_id', 'status']), models.Index(fields=['restaurant', 'group_id'])]
        ordering = ['created_at', 'id']

    @property
    def awaiting_payment(self):
        return self.sent_at is None

    @property
    def is_closed(self):
        return self.status in (self.Status.DELIVERED, self.Status.CANCELLED)


class ServiceTicketLine(models.Model):
    ticket = models.ForeignKey(ServiceTicket, on_delete=models.CASCADE, related_name='lines')
    item = models.ForeignKey(Item, null=True, on_delete=models.SET_NULL)
    item_name = models.CharField(max_length=255)
    recipe_snapshot = models.JSONField(null=True, blank=True)
    quantity = models.PositiveSmallIntegerField()
    price = models.DecimalField(max_digits=12, decimal_places=2)
    original_price = models.DecimalField(max_digits=12, decimal_places=2)
    selected_options = models.JSONField(default=dict)
    notes = models.TextField(blank=True)
    allergies = models.TextField(blank=True)
    allergy = models.BooleanField(default=False)
    complimentary_reason = models.CharField(max_length=40, blank=True)
    complimentary_detail = models.CharField(max_length=200, blank=True)


class ServiceTicketEvent(models.Model):
    ticket = models.ForeignKey(ServiceTicket, on_delete=models.CASCADE, related_name='events')
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    action = models.CharField(max_length=40)
    detail = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)


class ServiceTicketChange(models.Model):
    ticket = models.ForeignKey(ServiceTicket, on_delete=models.CASCADE, related_name='changes')
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    kind = models.CharField(max_length=12)
    data = models.JSONField(default=dict)
    reason = models.CharField(max_length=500)
    decision = models.CharField(max_length=8, default='pending')
    created_at = models.DateTimeField(auto_now_add=True)
