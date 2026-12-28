from django.conf import settings
from django.db import models
from django.db.models import Q


class TillShift(models.Model):
    class Portal(models.TextChoices):
        TABLE_SERVICE = 'ts', 'Table Service'
        QR = 'qr', 'QR'

    restaurant = models.ForeignKey('restaurant.Restaurant', on_delete=models.PROTECT)
    cashier = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    portal = models.CharField(max_length=2, choices=Portal.choices)
    opening_cash = models.DecimalField(max_digits=14, decimal_places=2)
    opened_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    expected_cash = models.DecimalField(max_digits=14, decimal_places=2, null=True)
    counted_cash = models.DecimalField(max_digits=14, decimal_places=2, null=True)
    closing_note = models.CharField(max_length=400, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=['restaurant', 'cashier', 'portal'], condition=Q(closed_at__isnull=True),
            name='one_open_till_per_cashier_portal',
        )]


class TillEntry(models.Model):
    class Kind(models.TextChoices):
        CASH = 'cash', 'Cash payment'
        CARD = 'card', 'Card terminal payment'
        REFUND = 'refund', 'Cash refund'
        REVERSAL = 'reversal', 'Card reversal'
        IN = 'in', 'Cash in'
        OUT = 'out', 'Cash out'
        DROP = 'drop', 'Cash drop'
        NO_SALE = 'no_sale', 'No sale'

    shift = models.ForeignKey(TillShift, related_name='entries', on_delete=models.PROTECT)
    request_id = models.UUIDField(unique=True)
    kind = models.CharField(max_length=8, choices=Kind.choices)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    tendered = models.DecimalField(max_digits=12, decimal_places=2, null=True)
    balance = models.DecimalField(max_digits=12, decimal_places=2, null=True)
    order_ref = models.CharField(max_length=36, blank=True)
    table_name = models.CharField(max_length=255, blank=True)
    reference = models.CharField(max_length=400, blank=True)
    split_request = models.JSONField(default=dict, blank=True)
    qr_payment = models.OneToOneField('payment.Payment', on_delete=models.PROTECT, null=True)
    created_at = models.DateTimeField(auto_now_add=True)


class TillReversal(models.Model):
    entry = models.ForeignKey(TillEntry, on_delete=models.PROTECT, related_name='reversals')
    reason = models.CharField(max_length=300)
    status = models.CharField(max_length=10, default='pending')
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT)
    reviewed_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    refund = models.OneToOneField(TillEntry, null=True, on_delete=models.PROTECT, related_name='reversal')

    class Meta:
        constraints = [models.UniqueConstraint(fields=['entry'], condition=~Q(status='rejected'),
                                               name='one_live_reversal_per_receipt')]


class TillDevice(models.Model):
    assignment = models.ForeignKey('accounts.ChefStaff', on_delete=models.CASCADE)
    portal = models.CharField(max_length=2, choices=TillShift.Portal.choices)
    terminal = models.CharField(max_length=80, blank=True)
    paper = models.CharField(max_length=8, default='auto')

    class Meta:
        unique_together = ('assignment', 'portal')


class BillAdjustment(models.Model):
    shift = models.ForeignKey(TillShift, on_delete=models.PROTECT)
    order = models.ForeignKey('order.Order', on_delete=models.PROTECT)
    kind = models.CharField(max_length=10, choices=[('discount', 'Discount'), ('void', 'Void')])
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    original_total = models.DecimalField(max_digits=12, decimal_places=2)
    reason = models.CharField(max_length=300)
    status = models.CharField(max_length=12, default='pending')
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT)
    reviewed_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['order'], condition=Q(status='pending'),
                                               name='one_pending_bill_adjustment')]
