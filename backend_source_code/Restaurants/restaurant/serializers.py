# serializers.py
from rest_framework import serializers
from accounts.models import User
from restaurant.models import BusinessDay, Restaurant, BrandConfig
from restaurant.region_config import (
    UnsupportedRegionError,
    get_region_config,
    require_supported_region,
    resolve_region_defaults,
)

class RestaurantSerializer(serializers.ModelSerializer):
    class Meta:
        model = Restaurant
        fields = [
            'resturent_name', 'location', 'region', 'currency', 'timezone',
            'country_code', 'default_payment_provider', 'city', 'country', 'phone_number',
            'package', 'image', 'logo', 'owner', 'google_review_url',
            'qr_codes', 'table_count', 'payment_processor', 'reservation_duration_minutes',
            'reservation_slot_start', 'reservation_slot_end'
        ]


class BrandConfigSerializer(serializers.ModelSerializer):
    restaurantName = serializers.CharField(source='restaurant_name', required=False)
    logoUrl = serializers.CharField(source='logo_url', allow_null=True, allow_blank=True, required=False)
    coverImageUrl = serializers.CharField(source='cover_image_url', allow_null=True, allow_blank=True, required=False)
    coverPosition = serializers.CharField(source='cover_position', allow_blank=True, required=False, max_length=20)
    primaryColor = serializers.CharField(source='primary_color', required=False)
    secondaryColor = serializers.CharField(source='secondary_color', allow_null=True, allow_blank=True, required=False)
    accentColor = serializers.CharField(source='accent_color', allow_null=True, allow_blank=True, required=False)
    themePreset = serializers.CharField(source='theme_preset', required=False)
    fontPreset = serializers.CharField(source='font_preset', required=False)
    brandingEnabled = serializers.BooleanField(source='branding_enabled', required=False)
    payBeforeOrder = serializers.BooleanField(source='pay_before_order', required=False)
    instagramUrl = serializers.CharField(source='instagram_url', allow_null=True, allow_blank=True, required=False)
    facebookUrl = serializers.CharField(source='facebook_url', allow_null=True, allow_blank=True, required=False)
    tiktokUrl = serializers.CharField(source='tiktok_url', allow_null=True, allow_blank=True, required=False)
    twitterUrl = serializers.CharField(source='twitter_url', allow_null=True, allow_blank=True, required=False)
    websiteUrl = serializers.CharField(source='website_url', allow_null=True, allow_blank=True, required=False)
    wifiName = serializers.CharField(source='wifi_name', allow_null=True, allow_blank=True, required=False)
    wifiPassword = serializers.CharField(source='wifi_password', allow_null=True, allow_blank=True, required=False)
    googleReviewUrl = serializers.CharField(required=False, allow_null=True, allow_blank=True, write_only=True)

    class Meta:
        model = BrandConfig
        fields = [
            'id',
            'restaurantName',
            'logoUrl',
            'coverImageUrl',
            'coverPosition',
            'primaryColor',
            'secondaryColor',
            'accentColor',
            'themePreset',
            'fontPreset',
            'tagline',
            'brandingEnabled',
            'payBeforeOrder',
            'instagramUrl',
            'facebookUrl',
            'tiktokUrl',
            'twitterUrl',
            'websiteUrl',
            'wifiName',
            'wifiPassword',
            'googleReviewUrl',
            'updated_at',
        ]
        read_only_fields = ['id', 'updated_at']


class BusinessDaySerializer(serializers.ModelSerializer):
    class Meta:
        model = BusinessDay
        fields = [
            'id',
            'restaurant',
            'opened_at',
            'closed_at',
            'is_active',
            'closed_by',
            'total_revenue',
            'total_orders',
            'total_cash_payment',
            'total_card_payment',
            'total_tips',
        ]
        read_only_fields = fields

class OwnerRegisterSerializer(serializers.ModelSerializer):
    # Restaurant inputs
    resturent_name = serializers.CharField(max_length=255)
    location = serializers.CharField(max_length=255)
    region = serializers.CharField(max_length=10, required=False, default="UAE")
    city = serializers.CharField(max_length=100, required=False, default="Dubai")
    # Blank means "use the region's country label" (UAE stays "UAE" as before).
    country = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
    phone_number = serializers.CharField(max_length=20)
    
    # Manager/Owner inputs
    owner_name = serializers.CharField(max_length=150, required=True, allow_blank=False, help_text="Full name of the owner/manager")
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, required=True, allow_blank=False)
    
    # Subscription inputs
    package = serializers.CharField(max_length=100, required=False, default="Starter") # UI Display Name
    plan = serializers.ChoiceField(choices=[('standard', 'Standard'), ('pro', 'Pro'), ('enterprise', 'Enterprise')], required=False, default='standard')
    subscription_months = serializers.IntegerField(required=False, default=12, min_value=1, max_value=60)
    
    # Capacity inputs
    qr_codes = serializers.IntegerField(required=False, default=10, min_value=1)
    table_count = serializers.IntegerField(required=False, default=10, min_value=1)
    has_bar = serializers.BooleanField(required=False, default=False)
    ordering_mode = serializers.ChoiceField(choices=Restaurant.OrderingMode.choices, required=False, default=Restaurant.OrderingMode.BOTH)
    bar_label = serializers.CharField(required=False, default="Bar", max_length=40)
    payment_processor = serializers.CharField(required=False, default="stripe")

    # Logo
    logo = serializers.ImageField(required=False)

    # WhatsApp inputs (Enterprise only usually, but allowed here)
    whatsapp_enabled = serializers.BooleanField(required=False, default=False)
    
    class Meta:
        model = User
        fields = [
            'owner_name', 'email', 'password', 
            'resturent_name', 'location', 'region', 'city', 'country', 'phone_number',
            'package', 'plan', 'subscription_months',
            'qr_codes', 'table_count', 'payment_processor', 'has_bar', 'bar_label', 'ordering_mode',
            'whatsapp_enabled', 'logo'
        ]

    def validate_region(self, value):
        try:
            return require_supported_region(region=value)
        except UnsupportedRegionError as exc:
            raise serializers.ValidationError(str(exc))
    
    def validate_email(self, value):
        import re
        # Basic check, Django EmailField does most work but stricter regex can be good
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError("A user with this email already exists.")
        return value.lower()

    def validate_phone_number(self, value):
        import re
        # Strip spaces, dashes, and parentheses before validation
        cleaned = re.sub(r'[\s\-\(\)]+', '', value.strip())
        if not re.match(r'^\+?[0-9]{7,15}$', cleaned):
             raise serializers.ValidationError("Enter a valid phone number (e.g. +971501234567)")
        
        if Restaurant.objects.filter(phone_number=cleaned).exists():
             raise serializers.ValidationError("This phone number is already registered to another restaurant.")
        return cleaned

    def create(self, validated_data):
        from django.db import transaction
        from django.utils import timezone
        import uuid
        import logging
        from datetime import timedelta
        
        logger = logging.getLogger(__name__)

        # Extract fields
        owner_name = validated_data['owner_name'].strip()
        email = validated_data['email']
        password = validated_data['password']
        
        # Store raw password for response
        self._generated_password = password
        
        # Determine names
        first_name = ""
        last_name = ""
        if owner_name:
            parts = owner_name.split(' ', 1)
            first_name = parts[0]
            if len(parts) > 1:
                last_name = parts[1]
        
        # Username logic (email prefix + random)
        username = email.split('@')[0]
        username = ''.join(c for c in username if c.isalnum())
        username = f"{username}_{uuid.uuid4().hex[:4]}"

        try:
            with transaction.atomic():
                # 1. Create User
                user = User.objects.create_user(
                    username=username,
                    email=email,
                    password=password,
                    first_name=first_name,
                    last_name=last_name,
                    role='owner' 
                )
                
                # 2. Calculate Subscription
                months = validated_data.get('subscription_months', 12)
                sub_end = timezone.now() + timedelta(days=30*months)
                
                # 3. Create Restaurant
                region_defaults = resolve_region_defaults(
                    region=validated_data.get('region'),
                    country=validated_data.get('country'),
                )
                payment_provider = (
                    validated_data.get('payment_processor')
                    or region_defaults['default_payment_provider']
                )
                allowed_providers = set(get_region_config(region_defaults['region']).get('payments', []))
                if payment_provider not in allowed_providers:
                    payment_provider = region_defaults['default_payment_provider']

                restaurant = Restaurant.objects.create(
                    owner=user,
                    resturent_name=validated_data['resturent_name'],
                    location=validated_data['location'],
                    region=region_defaults['region'],
                    currency=region_defaults['currency'],
                    timezone=region_defaults['timezone'],
                    country_code=region_defaults['country_code'],
                    default_payment_provider=payment_provider,
                    city=validated_data.get('city', ''),
                    country=validated_data.get('country') or region_defaults['label'],
                    phone_number=validated_data['phone_number'],
                    package=validated_data.get('package', 'Starter'),
                    plan=validated_data.get('plan', 'standard'),
                    subscription_end=sub_end,
                    subscription_start=timezone.now(),
                    status='active',
                    whatsapp_enabled=validated_data.get('whatsapp_enabled', False),
                    qr_codes=validated_data.get('qr_codes', 10),
                    table_count=validated_data.get('table_count', 10),
                    has_bar=validated_data.get('has_bar', False),
                    ordering_mode=validated_data.get('ordering_mode', Restaurant.OrderingMode.BOTH),
                    bar_label=validated_data.get('bar_label', 'Bar'),
                    payment_processor=payment_provider,
                    logo=validated_data.get('logo'),
                    owner_password=password  # Store for Super Admin visibility
                )
                
                self.user = user
                self.restaurant = restaurant
                return user

        except Exception as e:
            logger.error(f"Registration failed: {str(e)}")
            raise serializers.ValidationError({"detail": f"Registration failed: {str(e)}"})

    def to_representation(self, instance):
        return {
            "message": "Restaurant registered successfully",
            "restaurant_id": getattr(self.restaurant, 'id', None) if hasattr(self, 'restaurant') else None,
            "has_bar": self.restaurant.has_bar,
            "bar_label": self.restaurant.bar_label,
            "ordering_mode": self.restaurant.ordering_mode,
            "credentials": {
                "email": instance.email,
                "password": getattr(self, '_generated_password', '******'),
                "username": instance.username
            }
        }
