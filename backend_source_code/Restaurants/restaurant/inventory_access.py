"""Who has the Inventory and Recipes module, and when stock is being tracked."""
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.db import transaction
from django.utils import timezone

from .inventory_models import InventorySettings, InventoryTrackingPause

NOT_IN_PLAN = 'Not included in your plan'
Tracking = InventorySettings.Tracking
ALERT_TYPES = ['out_of_stock', 'low_stock', 'expiring', 'expired', 'needs_recipe', 'high_variance', 'count_due', 'unpaid_orders']
DEFAULTS = {
    'expirySoonDays': 7, 'expiryWatchDays': 30, 'lowStockMode': 'minimum', 'digestTime': '09:00',
    'alertTypes': ALERT_TYPES, 'alertEmails': [],
    'costMethod': 'average', 'varianceThreshold': 10, 'ownCategoryOnly': True, 'hideOutOfStock': False,
}


def package_for(restaurant):
    from .models import OperationsPackage
    licence = getattr(restaurant, 'operations_licence', None)
    if licence:
        return licence.package
    # Restaurants created before operations licences are matched by their plan.
    key = 'Growth' if restaurant.plan in {'pro', 'enterprise'} else 'Starter'
    return OperationsPackage.objects.filter(pk=key).first()


def plan_includes(restaurant):
    package = package_for(restaurant)
    return bool(package and package.includes_inventory)


def zone_for(restaurant):
    try:
        return ZoneInfo(restaurant.timezone)
    except (ValueError, ZoneInfoNotFoundError):
        return ZoneInfo(restaurant.region_settings['timezone'])


def day_start(restaurant, day):
    return datetime.combine(day, time.min, tzinfo=zone_for(restaurant))


def licence_end(restaurant):
    """The moment the licence stops, or None when it has no end."""
    licence = getattr(restaurant, 'operations_licence', None)
    if licence:
        return day_start(restaurant, licence.end + timedelta(days=1))
    return restaurant.subscription_end


def licence_active(restaurant):
    licence = getattr(restaurant, 'operations_licence', None)
    if licence:
        return licence.start <= restaurant.service_date() <= licence.end
    return restaurant.subscription_end is None or timezone.now() < restaurant.subscription_end


def trial_active(restaurant):
    end = settings_for(restaurant).trial_ends_on
    return end is not None and restaurant.service_date() <= end


def module_end(restaurant):
    """The moment the module stops by itself, or None when it has no end."""
    ends = [licence_end(restaurant)]
    trial = settings_for(restaurant).trial_ends_on
    if trial and not plan_includes(restaurant):
        ends.append(day_start(restaurant, trial + timedelta(days=1)))
    return min(filter(None, ends), default=None)


def entitled(restaurant):
    return (plan_includes(restaurant) or trial_active(restaurant)) and licence_active(restaurant)


def settings_for(restaurant):
    return InventorySettings.objects.filter(restaurant=restaurant).first() or InventorySettings(restaurant=restaurant)


def config_for(restaurant):
    return {**DEFAULTS, **settings_for(restaurant).config}


def module_active(restaurant):
    """Plan includes it AND the licence is active AND the switch is on."""
    return restaurant.status == 'active' and entitled(restaurant) and settings_for(restaurant).enabled


def pause_reason(restaurant):
    if restaurant.status != 'active':
        return 'Restaurant inactive'
    if not plan_includes(restaurant) and not trial_active(restaurant):
        if settings_for(restaurant).trial_ends_on:
            return 'Trial ended'
        return 'Not included in the plan'
    if not licence_active(restaurant):
        return 'Licence not active'
    return 'Switched off'


def sync_tracking(restaurant):
    """Pause tracking when the module is off, at the moment it went off."""
    policy = settings_for(restaurant)
    if policy.tracking_status != Tracking.ACTIVE or module_active(restaurant):
        return policy
    with transaction.atomic():
        policy = InventorySettings.objects.select_for_update().get(pk=policy.pk)
        if policy.tracking_status != Tracking.ACTIVE:
            return policy
        now = timezone.now()
        end = module_end(restaurant)
        InventoryTrackingPause.objects.create(
            restaurant=restaurant, paused_at=min(now, end) if end else now, reason=pause_reason(restaurant),
        )
        policy.tracking_status = Tracking.PAUSED
        policy.save(update_fields=['tracking_status', 'updated_at'])
    return policy


def open_pause(restaurant):
    return InventoryTrackingPause.objects.filter(restaurant=restaurant, resumed_at__isnull=True).first()


def tracked_at(restaurant, policy, moment):
    """Whether stock was being tracked at a moment, going by the go-live record."""
    if not moment or not policy.tracking_started_at or moment < policy.tracking_started_at:
        return False
    pauses = InventoryTrackingPause.objects.filter(restaurant=restaurant, paused_at__lte=moment)
    return not any(pause.resumed_at is None or moment < pause.resumed_at for pause in pauses)
