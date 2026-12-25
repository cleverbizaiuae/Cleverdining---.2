from uuid import uuid4

from django.conf import settings
from django.db import models
from django.db.models.functions import Lower


class InventorySettings(models.Model):
    restaurant = models.OneToOneField('restaurant.Restaurant', on_delete=models.CASCADE, related_name='inventory_settings')
    enabled = models.BooleanField(default=True)
    recipes_enabled = models.BooleanField(default=True)
    config = models.JSONField(default=dict, blank=True)
    updated_at = models.DateTimeField(auto_now=True)


class InventoryCategory(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    restaurant = models.ForeignKey('restaurant.Restaurant', on_delete=models.CASCADE)
    name = models.CharField(max_length=80)

    class Meta:
        ordering = ['name', 'id']
        constraints = [models.UniqueConstraint(Lower('name'), 'restaurant', name='inventory_unique_category_name')]


class InventorySupplier(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    restaurant = models.ForeignKey('restaurant.Restaurant', on_delete=models.CASCADE)
    name = models.CharField(max_length=160)
    contact_person = models.CharField(max_length=160, blank=True)
    phone = models.CharField(max_length=80, blank=True)
    email = models.EmailField(blank=True)
    tax_number = models.CharField(max_length=120, blank=True)
    address = models.TextField(blank=True)
    notes = models.TextField(blank=True)
    archived_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['name', 'id']


class InventoryMaterial(models.Model):
    class Unit(models.TextChoices):
        GRAM = 'g', 'g'
        KILOGRAM = 'kg', 'kg'
        MILLILITRE = 'ml', 'ml'
        LITRE = 'l', 'l'
        PIECES = 'pieces', 'pieces'

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    restaurant = models.ForeignKey('restaurant.Restaurant', on_delete=models.CASCADE)
    category = models.ForeignKey(InventoryCategory, on_delete=models.PROTECT)
    name = models.CharField(max_length=120)
    unit = models.CharField(max_length=6, choices=Unit.choices)
    image = models.TextField(blank=True)
    stock_quantity = models.DecimalField(max_digits=18, decimal_places=4, default=0)
    minimum_quantity = models.DecimalField(max_digits=18, decimal_places=4, default=0)
    shelf_life_days = models.PositiveSmallIntegerField(null=True, blank=True)
    preferred_supplier = models.ForeignKey(InventorySupplier, null=True, blank=True, on_delete=models.PROTECT)
    archived_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=['restaurant', 'archived_at'])]


class InventoryPurchase(models.Model):
    class Status(models.TextChoices):
        DRAFT = 'draft', 'Draft'
        RECEIVED = 'received', 'Received'

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    restaurant = models.ForeignKey('restaurant.Restaurant', on_delete=models.CASCADE)
    supplier = models.ForeignKey(InventorySupplier, null=True, on_delete=models.PROTECT)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.DRAFT)
    purchase_date = models.DateTimeField()
    tax = models.DecimalField(max_digits=20, decimal_places=2, default=0)
    discount = models.DecimalField(max_digits=20, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=24, decimal_places=2, default=0)
    prices_missing = models.BooleanField(default=True)
    note = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    received_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-purchase_date', '-id']


class InventoryPurchaseLine(models.Model):
    purchase = models.ForeignKey(InventoryPurchase, related_name='lines', on_delete=models.PROTECT)
    material = models.ForeignKey(InventoryMaterial, on_delete=models.PROTECT)
    quantity = models.DecimalField(max_digits=18, decimal_places=4)
    unit_price = models.DecimalField(max_digits=14, decimal_places=4, null=True)
    expiry_date = models.DateField(null=True)


class InventoryBatch(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    material = models.ForeignKey(InventoryMaterial, related_name='batches', on_delete=models.PROTECT)
    purchase_line = models.ForeignKey(InventoryPurchaseLine, null=True, on_delete=models.PROTECT)
    supplier = models.ForeignKey(InventorySupplier, null=True, on_delete=models.PROTECT)
    quantity_received = models.DecimalField(max_digits=18, decimal_places=4)
    quantity_remaining = models.DecimalField(max_digits=18, decimal_places=4)
    unit_cost = models.DecimalField(max_digits=14, decimal_places=4, null=True)
    purchase_date = models.DateField()
    expiry_date = models.DateField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=['material', 'expiry_date', 'purchase_date'])]
        constraints = [models.CheckConstraint(condition=models.Q(quantity_remaining__gte=0), name='inventory_batch_nonnegative')]


class InventoryMovement(models.Model):
    material = models.ForeignKey(InventoryMaterial, related_name='movements', on_delete=models.PROTECT)
    batch = models.ForeignKey(InventoryBatch, null=True, on_delete=models.PROTECT)
    movement_type = models.CharField(max_length=24)
    reason = models.CharField(max_length=100)
    quantity_change = models.DecimalField(max_digits=18, decimal_places=4)
    quantity_before = models.DecimalField(max_digits=18, decimal_places=4)
    quantity_after = models.DecimalField(max_digits=18, decimal_places=4)
    unit_cost = models.DecimalField(max_digits=14, decimal_places=4, null=True)
    total_cost = models.DecimalField(max_digits=24, decimal_places=2, null=True)
    note = models.TextField(blank=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    recorded_at = models.DateTimeField()
    deduction = models.ForeignKey('restaurant.InventoryDeduction', null=True, on_delete=models.PROTECT, related_name='movements')
    disposition_quantity = models.DecimalField(max_digits=18, decimal_places=4, null=True)

    class Meta:
        ordering = ['-recorded_at', '-id']
        indexes = [models.Index(fields=['material', '-recorded_at'])]


class InventoryAlertState(models.Model):
    restaurant = models.ForeignKey('restaurant.Restaurant', on_delete=models.CASCADE)
    key = models.CharField(max_length=55)
    state = models.CharField(max_length=20)
    since = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['restaurant', 'key'], name='inventory_unique_alert_state')]


class InventoryRecipe(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    restaurant = models.ForeignKey('restaurant.Restaurant', on_delete=models.CASCADE)
    item = models.ForeignKey('item.Item', null=True, blank=True, on_delete=models.SET_NULL)
    name = models.CharField(max_length=120)
    category = models.CharField(max_length=80)
    portion_size = models.CharField(max_length=120)
    image = models.TextField()
    prep_minutes = models.PositiveSmallIntegerField(default=0)
    cook_minutes = models.PositiveSmallIntegerField(default=0)
    steps = models.JSONField(default=list)
    chef_note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['category', 'name', 'id']
        indexes = [models.Index(fields=['restaurant', 'item', 'created_at'])]


class InventoryRecipeLine(models.Model):
    item = models.ForeignKey('item.Item', related_name='inventory_recipe', null=True, on_delete=models.CASCADE)
    recipe = models.ForeignKey(InventoryRecipe, related_name='ingredients', null=True, on_delete=models.CASCADE)
    material = models.ForeignKey(InventoryMaterial, null=True, on_delete=models.PROTECT)
    name = models.CharField(max_length=180, blank=True)
    display_quantity = models.CharField(max_length=80, blank=True)
    quantity = models.DecimalField(max_digits=18, decimal_places=4, null=True)
    unit = models.CharField(max_length=6, choices=InventoryMaterial.Unit.choices, blank=True)

    class Meta:
        ordering = ['id']
        constraints = [models.CheckConstraint(condition=(models.Q(recipe__isnull=False, item__isnull=True) |
                                                         models.Q(recipe__isnull=True, item__isnull=False)),
                                              name='inventory_recipe_line_single_parent')]


class InventoryDeduction(models.Model):
    restaurant = models.ForeignKey('restaurant.Restaurant', on_delete=models.CASCADE)
    order_source = models.CharField(max_length=5)
    order_id = models.CharField(max_length=36)
    order_item_id = models.PositiveBigIntegerField()
    menu_item_id = models.PositiveBigIntegerField(null=True)
    item_name = models.CharField(max_length=255)
    status = models.CharField(max_length=16)
    details = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    disposition = models.CharField(max_length=20, blank=True)
    disposition_note = models.TextField(blank=True)
    disposition_at = models.DateTimeField(null=True)
    disposition_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)

    class Meta:
        ordering = ['-created_at', '-id']
        constraints = [models.UniqueConstraint(fields=['restaurant', 'order_source', 'order_item_id'],
                                               name='inventory_unique_deduction')]
        indexes = [models.Index(fields=['restaurant', 'order_source', 'order_id'])]


class InventoryOrderDeduction(models.Model):
    restaurant = models.ForeignKey('restaurant.Restaurant', on_delete=models.CASCADE)
    order_source = models.CharField(max_length=5)
    order_id = models.CharField(max_length=36)
    table_id = models.PositiveBigIntegerField(null=True)
    table_name = models.CharField(max_length=50, blank=True)
    table_number = models.CharField(max_length=20, blank=True)
    status = models.CharField(max_length=16)
    deducted_items = models.PositiveIntegerField(default=0)
    unresolved_items = models.PositiveIntegerField(default=0)
    exceeded = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']
        constraints = [models.UniqueConstraint(fields=['restaurant', 'order_source', 'order_id'],
                                               name='inventory_unique_order_deduction')]


class InventoryRecipeAudit(models.Model):
    restaurant = models.ForeignKey('restaurant.Restaurant', on_delete=models.CASCADE)
    recipe_id = models.UUIDField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    action = models.CharField(max_length=12)
    recipe_name = models.CharField(max_length=120)
    menu_item_id = models.PositiveBigIntegerField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=['restaurant', 'recipe_id'])]
