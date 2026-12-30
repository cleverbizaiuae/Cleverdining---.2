from django.urls import path, include
from order import qr_stations, service_orders
from payment.till_api import CashierTillView
from restaurant.recipe_api import RecipeLibraryView
from rest_framework.routers import DefaultRouter
from .views import AdminLoginView
from item.views import StaffItemViewSet
from order.views import ChefStaffOrdersAPIView, ChefStaffUpdateOrderStatusAPIView
from device.views import DeviceViewSetall, CloseTableSessionView, DeviceViewSet

router = DefaultRouter()
router.register('items', StaffItemViewSet, basename='staff-items')
router.register('devicesall', DeviceViewSetall, basename='deviceall')
router.register('devices', DeviceViewSet, basename='staff-devices')
# Expose Reservations for Staff
from device.views import ReservationViewSet
from category.views import SubCategoryViewSet, CategoryViewSet

router.register('reservations', ReservationViewSet, basename='staff-reservations')
router.register('sub-categories', SubCategoryViewSet, basename='staff-subcategories')
router.register('categories', CategoryViewSet, basename='staff-categories')


class StaffOrdersEndpoint(ChefStaffOrdersAPIView):
    def post(self, request, *args, **kwargs):
        return service_orders.submit_ticket(request)


service_routes = [
    ('snapshot', service_orders.service_snapshot),
    ('qr/stations', qr_stations.snapshot),
    ('qr/stations/<int:ticket_id>', qr_stations.detail),
    ('qr/stations/<int:ticket_id>/status', qr_stations.transition),
    ('notifications', service_orders.waiter_notifications),
    ('tables/<int:table_id>/open', service_orders.open_table),
    ('tables/<int:table_id>/close', service_orders.close_table),
    ('orders/<uuid:ticket_id>/status', service_orders.ticket_status),
    ('orders/<uuid:ticket_id>/station-detail', service_orders.station_ticket_detail),
    ('orders/<uuid:ticket_id>/transitions/<int:transition_id>/undo', service_orders.undo_ticket_transition),
    ('orders/<uuid:ticket_id>/items/<int:line_id>', service_orders.edit_ticket_quantity),
    ('orders/<uuid:ticket_id>/notes', service_orders.edit_ticket_notes),
    ('orders/<uuid:ticket_id>/cancel', service_orders.cancel_ticket),
    ('orders/<uuid:ticket_id>/cash', service_orders.record_ticket_cash),
    ('order-changes/<int:change_id>/decision', service_orders.decide_change),
]

urlpatterns = [
    path('cashier/qr/adjust/', CashierTillView.as_view(), {'portal':'qr','action':'adjust'}),
    path('cashier/qr/quote/', CashierTillView.as_view(), {'portal':'qr','action':'quote'}),
    *(path(f'cashier/{portal}/', CashierTillView.as_view(), {'portal': portal}) for portal in ('ts', 'qr')),
    *(path(f'cashier/{portal}/{action}/', CashierTillView.as_view(), {'portal': portal, 'action': action})
      for portal in ('ts', 'qr') for action in ('open', 'close', 'movement', 'payment', 'refund', 'payout', 'device')),
    path('inventory/', include('restaurant.inventory_urls')),
    *(path('recipes' + suffix, RecipeLibraryView.as_view()) for suffix in ('', '/')),
    *(path('recipes/<uuid:record_id>' + suffix, RecipeLibraryView.as_view()) for suffix in ('', '/')),
    *(path('recipes/<str:section>' + suffix, RecipeLibraryView.as_view()) for suffix in ('', '/')),
    path('orders', service_orders.send_ticket, name='table-service-order-create'),
    *(path(pattern + suffix, view) for pattern, view in service_routes for suffix in ('', '/')),
    path('', include(router.urls)),
    path('login/', AdminLoginView.as_view(), name='admin-login'),
    path('orders/', StaffOrdersEndpoint.as_view(), name='staff-orders'),
    path('orders/status/<int:pk>/', ChefStaffUpdateOrderStatusAPIView.as_view(), name='staff-update-order-status'),
    path('sessions/<int:session_id>/close/', CloseTableSessionView.as_view(), name='staff-close-session'),
]
