from accounts.models import ChefStaff, User
from item.models import Item
from order.models import OrderItem
from order.service_models import ServiceTicket


def has_open_service_tickets(restaurant, station=None):
    tickets = ServiceTicket.objects.filter(restaurant=restaurant).exclude(
        status__in=[ServiceTicket.Status.DELIVERED, ServiceTicket.Status.CANCELLED],
    )
    return (tickets.filter(station_id=station) if station else tickets).exists()


def bar_has_open_tickets(restaurant):
    return has_open_service_tickets(restaurant, Item.Station.BAR) or OrderItem.objects.filter(order__restaurant=restaurant, station_id=Item.Station.BAR).exclude(
        order__status__in=['delivered', 'completed', 'cancelled'],
    ).exists()


def sync_bartender_access(restaurant):
    assignments = ChefStaff.objects.filter(restaurant=restaurant, user__role='bartender')
    for assignment in assignments.select_related('user'):
        if restaurant.has_bar and assignment.bar_previous_user_active is not None:
            User.objects.filter(pk=assignment.user_id).update(is_active=assignment.bar_previous_user_active)
            assignment.bar_previous_user_active = None
        elif not restaurant.has_bar and assignment.bar_previous_user_active is None:
            assignment.bar_previous_user_active = assignment.user.is_active
            User.objects.filter(pk=assignment.user_id).update(is_active=False)
        else:
            continue
        assignment.save(update_fields=['bar_previous_user_active'])
