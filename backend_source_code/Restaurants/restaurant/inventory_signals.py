"""Stock follows payments. These receivers cover every way an order can be paid."""
from django.db.models.signals import post_save
from django.dispatch import receiver

from order.models import Order
from order.service_models import ServiceTicket
from .inventory_access import sync_tracking
from .inventory_tracking import mark_paid
from .models import OperationsLicence, Restaurant


def touched(update_fields, name):
    return update_fields is None or name in update_fields


@receiver(post_save, sender=Order, dispatch_uid='inventory_order_paid')
def order_saved(sender, instance, raw=False, update_fields=None, **kwargs):
    if not raw and touched(update_fields, 'payment_status') and instance.payment_status == 'paid' and instance.status != 'cancelled':
        mark_paid(instance, 'qr', getattr(instance, 'paid_by', None))


@receiver(post_save, sender=ServiceTicket, dispatch_uid='inventory_ticket_paid')
def ticket_saved(sender, instance, raw=False, update_fields=None, **kwargs):
    if not raw and touched(update_fields, 'paid_amount') and instance.paid_amount >= instance.total > 0 and instance.status != 'cancelled':
        mark_paid(instance, 'staff', getattr(instance, 'paid_by', None))


@receiver(post_save, sender=Restaurant, dispatch_uid='inventory_restaurant_changed')
def restaurant_saved(sender, instance, raw=False, created=False, **kwargs):
    if not raw and not created:
        sync_tracking(instance)


@receiver(post_save, sender=OperationsLicence, dispatch_uid='inventory_licence_changed')
def licence_saved(sender, instance, raw=False, **kwargs):
    if not raw:
        # Read the restaurant again so a cached licence cannot hide the change.
        sync_tracking(Restaurant.objects.get(pk=instance.restaurant_id))
