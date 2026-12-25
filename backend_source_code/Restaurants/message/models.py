from django.db import models
from accounts.models import User
from device.models import Device
from restaurant.models import Restaurant
from django.utils import timezone
from device.models import Device

# Create your models here.

class ChatMessage(models.Model):
    sender = models.ForeignKey(User, on_delete=models.CASCADE, related_name='sent_messages', null=True, blank=True)
    receiver = models.ForeignKey(User, on_delete=models.CASCADE, related_name='received_messages', null=True, blank=True)
    device = models.ForeignKey(Device, on_delete=models.CASCADE, related_name='messages', null=True, blank=True)
    restaurant = models.ForeignKey(Restaurant, on_delete=models.CASCADE, related_name='messages', null=True, blank=True)
    business_day = models.ForeignKey('restaurant.BusinessDay', on_delete=models.SET_NULL, null=True, blank=True, related_name='messages')
    guest_session = models.ForeignKey('device.GuestSession', on_delete=models.SET_NULL, null=True, blank=True, related_name='messages') # Session Isolation

    message = models.TextField()
    is_from_device = models.BooleanField(default=False)
    timestamp = models.DateTimeField(auto_now_add=True, db_index=True) # Indexed for history sort
    room_name = models.CharField(max_length=255, blank=True, null=True)
    new_message = models.BooleanField(default=True, db_index=True) # Indexed for unread checks
    
    # Read tracking
    is_read = models.BooleanField(default=False, db_index=True) # Indexed for unread counts
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['timestamp']
        indexes = [
            models.Index(fields=['restaurant', 'is_read', 'is_from_device']),
            models.Index(fields=['device', 'timestamp']),
            models.Index(fields=['guest_session', 'timestamp']),
            models.Index(fields=['sender', 'is_read']),
        ]

    def __str__(self):
        if self.is_from_device:
            return f"Device Msg: {self.device} -> {self.restaurant}"
        else:
            return f"{self.sender} -> {self.receiver}"


class UnreadCount(models.Model):
    """Denormalized unread counts for performance"""
    user = models.OneToOneField(User, on_delete=models.CASCADE, primary_key=True)
    user_role = models.CharField(max_length=50)  # customer, staff, chef, manager
    unread_count = models.IntegerField(default=0)
    last_updated = models.DateTimeField(auto_now=True)
    
    class Meta:
        db_table = 'unread_counts'
        




class CallSession(models.Model):
    caller = models.ForeignKey(User, on_delete=models.CASCADE, related_name='outgoing_calls')
    receiver = models.ForeignKey(User, on_delete=models.CASCADE, related_name='incoming_calls')
    device = models.ForeignKey(Device, on_delete=models.CASCADE, null=True, blank=True)
    is_active = models.BooleanField(default=True)
    started_at = models.DateTimeField(auto_now_add=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    
    def end_call(self):
        self.is_active = False
        self.ended_at = timezone.now()
        self.save()


class TableMessage(models.Model):
    guest_session = models.ForeignKey('device.GuestSession', null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name='table_requests')
    TYPE_CHOICES = [
        ("chat", "Chat"),
        ("assistance", "Assistance"),
        ("call_waiter", "Call Waiter"),
        ("cash_payment", "Cash Payment"),
    ]
    STATUS_CHOICES = [
        ("pending", "Pending"),
        ("queued", "Queued"),
        ("acknowledged", "Acknowledged"),
        ("read", "Read"),
        ("resolved", "Resolved"),
    ]

    restaurant = models.ForeignKey(Restaurant, on_delete=models.SET_NULL, null=True, blank=True, related_name="table_messages")
    device = models.ForeignKey(Device, on_delete=models.SET_NULL, null=True, blank=True, related_name="table_messages")
    table_number = models.IntegerField(null=True, blank=True, db_index=True)
    table_name = models.CharField(max_length=80, blank=True, default="")
    type = models.CharField(max_length=30, choices=TYPE_CHOICES, default="chat")
    message = models.TextField()
    status = models.CharField(max_length=30, choices=STATUS_CHOICES, default="pending", db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["restaurant", "status", "created_at"]),
            models.Index(fields=["table_number", "created_at"]),
        ]

    def __str__(self):
        return f"{self.table_name or self.table_number}: {self.type}"
