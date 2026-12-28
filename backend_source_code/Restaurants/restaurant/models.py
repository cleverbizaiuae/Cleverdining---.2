from django.db import models
from accounts.models import User
from django.core.exceptions import ValidationError
from django.utils import timezone as dj_timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import uuid
from datetime import time

class Restaurant(models.Model):
    class OrderingMode(models.TextChoices):
        BOTH = 'both', 'Both portals'
        QR = 'qr', 'QR ordering'
        STAFF = 'staff', 'Table Service'

    REGION_CHOICES = [
        ('UAE', 'UAE'),
        ('UK', 'UK'),
        ('IE', 'Ireland'),
        ('GH', 'Ghana'),
    ]

    resturent_name = models.CharField(max_length=255)
    location = models.CharField(max_length=255)
    region = models.CharField(max_length=10, choices=REGION_CHOICES, default='UAE', db_index=True)
    currency = models.CharField(max_length=10, default='AED')
    timezone = models.CharField(max_length=64, default='Asia/Dubai')
    country_code = models.CharField(max_length=8, default='+971')
    default_payment_provider = models.CharField(max_length=30, default='stripe')
    city = models.CharField(max_length=100, blank=True, default="")
    country = models.CharField(max_length=100, blank=True, default="")
    phone_number = models.CharField(max_length=20, unique=True)
    package = models.CharField(max_length=100, blank=True, null=True)
    image = models.ImageField(upload_to='media/restaurant_images/', null=True, blank=True)
    logo = models.ImageField(upload_to='media/restaurant_logos/', null=True, blank=True)
    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name='restaurants')
    
    # Google Review URL - configured by owner in dashboard
    google_review_url = models.URLField(max_length=500, null=True, blank=True, help_text="Google Business Profile review URL")
    
    # Plan & Status
    PLAN_CHOICES = [
        ('standard', 'Standard'),
        ('enterprise', 'Enterprise'),
    ]
    STATUS_CHOICES = [
        ('active', 'Active'),
        ('on_hold', 'On Hold'),
    ]

    plan = models.CharField(max_length=20, choices=PLAN_CHOICES, default='standard')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='active')
    
    # Owner password (stored for Super Admin visibility)
    owner_password = models.CharField(max_length=255, null=True, blank=True)
    
    # Capacity
    qr_codes = models.PositiveIntegerField(default=10)
    table_count = models.PositiveIntegerField(default=10)
    has_bar = models.BooleanField(default=False)
    ordering_mode = models.CharField(max_length=5, choices=OrderingMode.choices, default=OrderingMode.BOTH)
    bar_label = models.CharField(max_length=40, default="Bar")
    service_charge_percent = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    vat_percent = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    prices_include_vat = models.BooleanField(default=False)
    payment_processor = models.CharField(max_length=30, default='stripe')
    reservation_duration_minutes = models.PositiveIntegerField(default=90)
    reservation_slot_start = models.TimeField(default=time(18, 0))
    reservation_slot_end = models.TimeField(default=time(22, 0))
    
    # Subscription
    subscription_start = models.DateTimeField(default=dj_timezone.now)
    subscription_end = models.DateTimeField(null=True, blank=True)
    
    # WhatsApp Configuration (Enterprise)
    whatsapp_enabled = models.BooleanField(default=False)
    whatsapp_provider = models.CharField(max_length=30, default='manual')
    whatsapp_waba_id = models.CharField(max_length=255, null=True, blank=True)
    whatsapp_phone_number_id = models.CharField(max_length=255, null=True, blank=True)
    whatsapp_business_display_number = models.CharField(max_length=50, null=True, blank=True)
    whatsapp_access_token = models.TextField(null=True, blank=True) # Encrypt in production!
    whatsapp_360dialog_channel_id = models.CharField(max_length=255, null=True, blank=True)
    whatsapp_app_id = models.CharField(max_length=255, null=True, blank=True)
    whatsapp_app_secret = models.CharField(max_length=255, null=True, blank=True)
    whatsapp_webhook_verify_token = models.CharField(max_length=255, null=True, blank=True)
    whatsapp_webhook_callback_url = models.URLField(max_length=500, null=True, blank=True)
    whatsapp_api_version = models.CharField(max_length=10, default="v20.0")
    whatsapp_chatbot_enabled = models.BooleanField(default=False)
    whatsapp_greeting_tone = models.CharField(max_length=30, default='classic')
    whatsapp_emoji_style = models.CharField(max_length=30, default='minimal')
    whatsapp_signoff = models.CharField(max_length=255, blank=True, default='We look forward to hosting you.')
    whatsapp_special_phrases = models.JSONField(default=dict, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.resturent_name
    
    @property
    def active_business_day(self):
        return self.business_days.filter(is_active=True).last()

    @property
    def service_stations(self):
        return [{"id": "bar", "label": self.bar_label}] if self.has_bar else []

    def service_date(self):
        try:
            zone = ZoneInfo(self.timezone)
        except (ValueError, ZoneInfoNotFoundError):
            zone = ZoneInfo(self.region_settings["timezone"])
        return dj_timezone.localdate(timezone=zone)

    @property
    def region_settings(self):
        from restaurant.region_config import get_region_config
        return get_region_config(self.region)


class BrandConfig(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    restaurant = models.OneToOneField(
        Restaurant,
        on_delete=models.CASCADE,
        related_name='brand_config',
    )
    restaurant_name = models.TextField(default='My Restaurant')
    logo_url = models.TextField(null=True, blank=True)
    cover_image_url = models.TextField(null=True, blank=True)
    cover_position = models.CharField(max_length=20, default='50% 50%')
    primary_color = models.CharField(max_length=7, default='#0055FE')
    secondary_color = models.CharField(max_length=7, null=True, blank=True)
    accent_color = models.CharField(max_length=7, null=True, blank=True)
    theme_preset = models.TextField(default='classic_clean')
    font_preset = models.TextField(default='modern')
    tagline = models.TextField(null=True, blank=True)
    branding_enabled = models.BooleanField(default=False)
    pay_before_order = models.BooleanField(default=False)
    instagram_url = models.TextField(null=True, blank=True)
    facebook_url = models.TextField(null=True, blank=True)
    tiktok_url = models.TextField(null=True, blank=True)
    twitter_url = models.TextField(null=True, blank=True)
    website_url = models.TextField(null=True, blank=True)
    wifi_name = models.TextField(null=True, blank=True)
    wifi_password = models.TextField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'brand_configs'

    def __str__(self):
        return f"BrandConfig(restaurant={self.restaurant_id})"


class BusinessDay(models.Model):
    restaurant = models.ForeignKey(Restaurant, on_delete=models.CASCADE, related_name='business_days')
    opened_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    closed_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='closed_business_days')
    
    # Snapshot stats for easy historical querying
    total_revenue = models.DecimalField(max_digits=15, decimal_places=2, default=0.00)
    total_orders = models.PositiveIntegerField(default=0)
    
    # Close Day Snapshots
    total_cash_payment = models.DecimalField(max_digits=15, decimal_places=2, default=0.00)
    total_card_payment = models.DecimalField(max_digits=15, decimal_places=2, default=0.00)
    total_tips = models.DecimalField(max_digits=15, decimal_places=2, default=0.00)
    
    class Meta:
        ordering = ['-opened_at']

    def __str__(self):
        status = "Open" if self.is_active else "Closed"
        return f"{self.restaurant.resturent_name} - {self.opened_at.strftime('%Y-%m-%d')} ({status})"


# Register the inventory models in the restaurant app.
from .inventory_models import (
    InventoryAlertState, InventoryBatch, InventoryCategory, InventoryDeduction,
    InventoryMaterial, InventoryMovement, InventoryPurchase, InventoryPurchaseLine,
    InventoryOrderDeduction, InventoryRecipe, InventoryRecipeAudit, InventoryRecipeLine, InventorySettings, InventorySupplier,
)


class OperationsPackage(models.Model):
    key = models.CharField(primary_key=True, max_length=12, choices=[('Starter', 'Starter'), ('Growth', 'Growth')])
    name = models.CharField(max_length=60)
    description = models.CharField(max_length=250)
    prices = models.JSONField()
    # Feature matrix. The Inventory and Recipes entitlement reads this and nothing else.
    includes_inventory = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)


class OperationsLicence(models.Model):
    restaurant = models.OneToOneField(Restaurant, on_delete=models.CASCADE, related_name='operations_licence')
    package = models.ForeignKey(OperationsPackage, on_delete=models.PROTECT)
    start = models.DateField()
    end = models.DateField()
    term = models.PositiveSmallIntegerField()
    due = models.DateField(null=True)
    amount = models.DecimalField(max_digits=11, decimal_places=2, default=0)
    frequency = models.CharField(max_length=12, default='monthly')
    updated_at = models.DateTimeField(auto_now=True)


class LocationGroup(models.Model):
    owner = models.OneToOneField(User, on_delete=models.CASCADE, related_name='location_group')
    name = models.CharField(max_length=120)
    color = models.CharField(max_length=7, default='#0055FE')
    tagline = models.CharField(max_length=180, blank=True)
    enabled = models.BooleanField(default=True)


class AdministrationEvent(models.Model):
    actor = models.ForeignKey(User, null=True, on_delete=models.SET_NULL)
    restaurant = models.ForeignKey(Restaurant, null=True, on_delete=models.SET_NULL)
    group = models.ForeignKey(LocationGroup, null=True, on_delete=models.SET_NULL)
    action = models.CharField(max_length=180)
    before = models.JSONField(default=dict, blank=True)
    after = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class PlatformContact(models.Model):
    whatsapp_number = models.CharField(max_length=15, blank=True)
