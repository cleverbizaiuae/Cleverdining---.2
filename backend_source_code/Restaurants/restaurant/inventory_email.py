"""The daily stock alert email."""
import logging
from datetime import time

from django.conf import settings
from django.core.cache import cache
from django.core.mail import EmailMessage, get_connection
from django.db.models import Q
from django.utils import timezone

from .inventory_access import Tracking, config_for, module_active, zone_for
from .inventory_models import InventorySettings

logger = logging.getLogger(__name__)
RETRY_SECONDS = 15 * 60


def email_ready():
    """Without a mail account the app only prints emails to its log."""
    return not settings.EMAIL_BACKEND.endswith(('console.EmailBackend', 'dummy.EmailBackend'))


def digest_due(restaurant, policy):
    config = config_for(restaurant)
    if not (email_ready() and config['alertEmails'] and policy.tracking_status == Tracking.ACTIVE and module_active(restaurant)):
        return None
    now = timezone.localtime(timezone=zone_for(restaurant))
    if now.time() < time.fromisoformat(config['digestTime']) or policy.digest_sent_on == now.date():
        return None
    return now.date()


def digest_lines(alerts):
    lines, title = [], None
    for alert in alerts:
        if alert['title'] != title:
            title = alert['title']
            lines += ['', title]
        detail = ''
        if alert.get('currentQuantity') is not None:
            detail = f": {float(alert['currentQuantity']):g} {alert['unit']} left, minimum {float(alert['minimumQuantity']):g} {alert['unit']}"
        elif alert.get('batchNumber'):
            detail = f": batch {alert['batchNumber']}"
        lines.append(f"- {alert['message']}{detail}")
    return lines


def send_digest(restaurant, policy):
    """Email today's stock alerts once. Returns True when an email was sent."""
    from .inventory_api import restaurant_alerts
    today = digest_due(restaurant, policy)
    if not today:
        return False
    # Claim the day first, so two servers cannot both send it.
    claimed = InventorySettings.objects.filter(Q(digest_sent_on__isnull=True) | ~Q(digest_sent_on=today), pk=policy.pk)
    previous = policy.digest_sent_on
    if not claimed.update(digest_sent_on=today):
        return False
    policy.digest_sent_on = today
    try:
        alerts = restaurant_alerts(restaurant, policy)
        if not alerts:
            return False
        count = f"{len(alerts)} stock {'alert' if len(alerts) == 1 else 'alerts'}"
        name = ' '.join(restaurant.resturent_name.split())
        body = [f'{name} has {count} today.', *digest_lines(alerts), '', 'Open Inventory in your dashboard to deal with them.',
                'You can change who gets this email, and when, in Inventory settings.']
        # Recipients are hidden from each other.
        EmailMessage(f'{name}: {count}', '\n'.join(body), settings.DEFAULT_FROM_EMAIL, bcc=config_for(restaurant)['alertEmails'],
                     connection=get_connection(timeout=10)).send()
    except Exception:
        logger.exception('Stock alert email failed for restaurant %s', restaurant.pk)
        InventorySettings.objects.filter(pk=policy.pk, digest_sent_on=today).update(digest_sent_on=previous)
        policy.digest_sent_on = previous
        return False
    return True


def send_digest_if_due(restaurant, policy):
    """Called while people use the app. After a failure it waits before trying again."""
    if digest_due(restaurant, policy) and cache.add(f'inventory-digest:{restaurant.pk}', 1, RETRY_SECONDS):
        send_digest(restaurant, policy)
