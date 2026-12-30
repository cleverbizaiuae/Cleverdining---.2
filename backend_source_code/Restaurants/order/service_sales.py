"""What Table Service adds to the owner's sales figures.

Table Service keeps its orders as station tickets, apart from guests' QR orders,
so every sales figure has to add both. Tickets sent together are one order.
"""
from django.db.models import Count, Sum

from .service_models import ServiceTicket, ServiceTicketLine


def _tickets(restaurant_ids, start=None, end=None):
    tickets = ServiceTicket.objects.filter(restaurant_id__in=restaurant_ids).exclude(status='cancelled').order_by()
    if start is not None:
        tickets = tickets.filter(created_at__gte=start)
    if end is not None:
        tickets = tickets.filter(created_at__lt=end)
    return tickets


def service_sales(restaurant_ids, start, end=None):
    """Money taken and orders placed between the two times."""
    totals = _tickets(restaurant_ids, start, end).aggregate(
        revenue=Sum('paid_amount'), orders=Count('group_id', distinct=True))
    return totals['revenue'] or 0, totals['orders']


def service_sales_by_period(restaurant_ids, start, end, trunc):
    rows = (_tickets(restaurant_ids, start, end).annotate(period=trunc('created_at')).values('period')
            .annotate(revenue=Sum('paid_amount'), orders=Count('group_id', distinct=True)))
    return {row['period']: (row['revenue'] or 0, row['orders']) for row in rows}


def service_items_sold(restaurant_ids):
    return dict(ServiceTicketLine.objects.filter(ticket__in=_tickets(restaurant_ids)).order_by()
                .values('item_name').annotate(sold=Sum('quantity')).values_list('item_name', 'sold'))
