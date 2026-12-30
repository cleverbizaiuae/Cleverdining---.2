import uuid

from django.db import models


class Customer(models.Model):
    TIER_CHOICES = [
        ("bronze", "Bronze"),
        ("silver", "Silver"),
        ("gold", "Gold"),
        ("platinum", "Platinum"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    phone = models.TextField(unique=True)
    name = models.TextField()
    email = models.TextField(null=True, blank=True)
    restaurant = models.ForeignKey(
        "restaurant.Restaurant",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="crm_customers",
    )
    loyalty_points = models.IntegerField(default=0)
    lifetime_points = models.IntegerField(default=0)
    total_spent = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total_orders = models.PositiveIntegerField(default=0)
    tier = models.CharField(max_length=20, choices=TIER_CHOICES, default="bronze")
    notes = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "customers"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["restaurant", "created_at"]),
            models.Index(fields=["tier"]),
        ]

    def __str__(self):
        return f"{self.name} ({self.phone})"


class CustomerRestaurantLink(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    customer = models.ForeignKey(
        Customer,
        on_delete=models.CASCADE,
        related_name="restaurant_links",
    )
    restaurant = models.ForeignKey(
        "restaurant.Restaurant",
        on_delete=models.CASCADE,
        related_name="customer_links",
    )
    restaurant_name = models.TextField(null=True, blank=True)
    visit_count = models.PositiveIntegerField(default=1)
    total_spent = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    first_visit = models.DateTimeField(auto_now_add=True)
    last_visit = models.DateTimeField(auto_now=True)
    gender = models.CharField(max_length=40, blank=True)
    tag_override = models.CharField(max_length=50, blank=True)
    dietary = models.CharField(max_length=500, blank=True)
    profile_notes = models.CharField(max_length=1000, blank=True)
    allow_email_export = models.BooleanField(default=False)
    allow_phone_export = models.BooleanField(default=False)

    class Meta:
        db_table = "customer_restaurant_links"
        unique_together = ("customer", "restaurant")
        indexes = [
            models.Index(fields=["restaurant", "last_visit"]),
            models.Index(fields=["customer", "last_visit"]),
        ]

    def __str__(self):
        return f"{self.customer_id}:{self.restaurant_id}"


class LoyaltyTransaction(models.Model):
    request_id = models.UUIDField(null=True, unique=True)
    TYPE_CHOICES = [
        ("earn_order", "Earn Order"),
        ("earn_game", "Earn Game"),
        ("redeem", "Redeem"),
        ("bonus", "Bonus"),
        ("expire", "Expire"),
        ("refund", "Refund"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    customer = models.ForeignKey(
        Customer,
        on_delete=models.CASCADE,
        related_name="loyalty_transactions",
    )
    restaurant = models.ForeignKey(
        "restaurant.Restaurant",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="loyalty_transactions",
    )
    restaurant_name = models.TextField(null=True, blank=True)
    order = models.ForeignKey(
        "order.Order",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="loyalty_transactions",
    )
    points = models.IntegerField()
    type = models.CharField(max_length=30, choices=TYPE_CHOICES)
    description = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "loyalty_transactions"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["customer", "created_at"]),
            models.Index(fields=["restaurant", "created_at"]),
        ]

    def __str__(self):
        return f"{self.customer_id}:{self.type}:{self.points}"


class GameScore(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    player_name = models.TextField()
    phone = models.TextField(null=True, blank=True)
    customer = models.ForeignKey(
        Customer,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="game_scores",
    )
    game_type = models.TextField(default="snake")
    score = models.IntegerField(default=0)
    restaurant = models.ForeignKey(
        "restaurant.Restaurant",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="game_scores",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "game_scores"
        ordering = ["-score", "-created_at"]
        indexes = [
            models.Index(fields=["game_type", "score"]),
            models.Index(fields=["phone"]),
            models.Index(fields=["restaurant", "created_at"]),
        ]

    def __str__(self):
        return f"{self.player_name}:{self.game_type}:{self.score}"


class Lead(models.Model):
    STATUS_CHOICES = [
        ("new", "New"),
        ("contacted", "Contacted"),
        ("qualified", "Qualified"),
        ("converted", "Converted"),
        ("lost", "Lost"),
    ]
    SOURCE_CHOICES = [
        ("whatsapp", "WhatsApp"),
        ("walk-in", "Walk-in"),
        ("reservation", "Reservation"),
        ("other", "Other"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    restaurant = models.ForeignKey(
        "restaurant.Restaurant",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="leads",
    )
    name = models.TextField(default="Guest")
    phone = models.TextField(db_index=True)
    source = models.CharField(max_length=30, choices=SOURCE_CHOICES, default="other")
    status = models.CharField(max_length=30, choices=STATUS_CHOICES, default="new")
    notes = models.TextField(blank=True, default="")
    tags = models.JSONField(default=list, blank=True)
    total_reservation_attempts = models.PositiveIntegerField(default=0)
    total_confirmed_reservations = models.PositiveIntegerField(default=0)
    first_seen = models.DateTimeField(auto_now_add=True)
    last_seen = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "leads"
        ordering = ["-last_seen"]
        unique_together = ("restaurant", "phone")
        indexes = [
            models.Index(fields=["restaurant", "status"]),
            models.Index(fields=["phone"]),
            models.Index(fields=["last_seen"]),
        ]

    def __str__(self):
        return f"{self.name} ({self.phone})"


class WhatsAppConversation(models.Model):
    STATE_CHOICES = [
        ("idle", "Idle"),
        ("collecting", "Collecting Details"),
        ("confirming", "Confirming"),
        ("completed", "Completed"),
        ("cancelled", "Cancelled"),
        ("handoff", "Staff Handoff"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    restaurant = models.ForeignKey(
        "restaurant.Restaurant",
        on_delete=models.CASCADE,
        related_name="whatsapp_conversations",
    )
    phone = models.TextField(db_index=True)
    provider = models.CharField(max_length=30, default="360dialog")
    state = models.CharField(max_length=30, choices=STATE_CHOICES, default="idle")
    context = models.JSONField(default=dict, blank=True)
    external_chat_id = models.CharField(max_length=128, null=True, blank=True)
    last_message_id = models.CharField(max_length=128, null=True, blank=True)
    last_message = models.TextField(blank=True, default="")
    last_response = models.TextField(blank=True, default="")
    expires_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "whatsapp_reservation_conversations"
        unique_together = ("restaurant", "phone", "provider")
        indexes = [
            models.Index(
                fields=["restaurant", "state"],
                name="whatsapp_co_restaur_d203da_idx",
            ),
            models.Index(
                fields=["phone", "updated_at"],
                name="whatsapp_co_phone_21e96d_idx",
            ),
        ]

    def __str__(self):
        return f"{self.restaurant_id}:{self.phone}:{self.state}"
