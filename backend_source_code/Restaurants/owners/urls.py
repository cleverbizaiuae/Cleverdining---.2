from django.urls import path, include
from rest_framework.routers import DefaultRouter
from restaurant.views import OwnerRegisterView
from accounts.simple_views import SimpleOwnerRegisterView
from category.views import CategoryViewSet, SubCategoryViewSet
from item.views import ItemViewSet,MostSellingItemsAPIView
from accounts.views import ChefStaffViewSet
from device.views import DeviceViewSet, ReservationViewSet, SimpleDeviceListView, SimpleDeviceListAllView, SimpleDeviceStatsView
from order.views import OwnerRestaurantOrdersAPIView,OwnerUpdateOrderStatusAPIView,OrderAnalyticsAPIView,MonthlySalesReportView, ConfirmCashPaymentAPIView, OwnerOrderDetailAPIView
from review.views import OwnerRestaurantReviewListAPIView
from device.views import DeviceViewSetall
from vapi.views import CreateAssistantView,UpdateAssistantNumber,GetRestaurantAssistanceView
from payment.views import StripeDetailsViewSet, PaymentGatewayViewSet
from payment.admin_views import PaymentAdminViewSet
from .views import GenerateImageView, RestaurantSettingsView
from integrations.views import Dialog360SettingsView



router = DefaultRouter()
router.register('categories', CategoryViewSet, basename='category')
router.register('sub-categories', SubCategoryViewSet, basename='subcategory')
router.register('items', ItemViewSet, basename='item')
router.register('chef-staff', ChefStaffViewSet, basename='chef-staff')
router.register('devices', DeviceViewSet, basename='device')  # Re-enabled for Create/Update/Delete operations
router.register('reservations', ReservationViewSet, basename='reservation')
# router.register('devicesall', DeviceViewSetall, basename='deviceall')  # DISABLED - Using bulletproof SimpleDeviceListAllView
router.register(r'stripe', StripeDetailsViewSet, basename='stripe-details')
router.register(r'payment-gateways', PaymentGatewayViewSet, basename='payment-gateways')
router.register('payments', PaymentAdminViewSet, basename='admin-payments')

# Business Day
from restaurant.views import BusinessDayViewSet
router.register('business-days', BusinessDayViewSet, basename='business-days')

from .location_reports import LocationPerformanceView

from .operations import Administration, GroupWorkspace, GroupTeam, InventoryHealth
from payment.adjustments import AdjustmentReview
from payment.reversals import ReversalReview

urlpatterns = [
    path('adjustments/', AdjustmentReview.as_view(http_method_names=['get'])),
    path('adjustments/<int:pk>/', AdjustmentReview.as_view(http_method_names=['post'])),
    path('administration/', Administration.as_view(http_method_names=['get'])),
    path('administration/inventory-health/', InventoryHealth.as_view()),
    path('administration/<str:section>/<str:key>/', Administration.as_view(http_method_names=['put'])),
    path('group/', GroupWorkspace.as_view(http_method_names=['get','post','patch'])),
    path('group/locations/<int:pk>/', GroupWorkspace.as_view(http_method_names=['patch','delete'])),
    path('group/team/', GroupTeam.as_view(http_method_names=['post','patch','delete'])),
    path('group/team/<int:pk>/', GroupTeam.as_view(http_method_names=['post','patch','delete'])),
    path('refunds/', ReversalReview.as_view(http_method_names=['get'])),
    path('refunds/<int:pk>/', ReversalReview.as_view(http_method_names=['post'])),
    path('location-performance/', LocationPerformanceView.as_view(), name='location-performance'),
    # BULLETPROOF device endpoints - MUST BE BEFORE router.urls to intercept
    path('devices/', SimpleDeviceListView.as_view(), name='simple-device-list'),
    path('devices/stats/', SimpleDeviceStatsView.as_view(), name='device-stats'),
    path('devicesall/', SimpleDeviceListAllView.as_view(), name='simple-device-list-all'),
    
    path('', include(router.urls)),
    path('register/', SimpleOwnerRegisterView.as_view(), name='ownerRegister'),  # Bulletproof simple registration
    path('register-old/', OwnerRegisterView.as_view(), name='ownerRegister-old'),  # Backup complex registration
    path('registered-restaurants/', OwnerRegisterView.as_view(), name='registered-restaurants'), # GET list + POST
    path('registered-restaurants/<int:pk>/', OwnerRegisterView.as_view(), name='registered-restaurant-detail'), # PATCH/DELETE
    path('orders/', OwnerRestaurantOrdersAPIView.as_view(), name='owner-orders'),
    path('orders/<int:pk>/', OwnerOrderDetailAPIView.as_view(), name='owner-order-detail'), # New
    path('orders/status/<int:pk>/', OwnerUpdateOrderStatusAPIView.as_view(), name='update-order-status'),
    path('orders/confirm-cash/<int:pk>/', ConfirmCashPaymentAPIView.as_view(), name='confirm-order-cash'), # New Endpoint
    path('reviews/', OwnerRestaurantReviewListAPIView.as_view(), name='owner-reviews'),
    path('most-selling-items/', MostSellingItemsAPIView.as_view(), name='most-selling-items'),
    path('orders/analytics/', OrderAnalyticsAPIView.as_view(), name='owner-order-analytics'),
    path('create-assistant/', CreateAssistantView.as_view(), name='create_assistant'),
    path('update-assistant-number/', UpdateAssistantNumber.as_view(), name='update_assistant_number'),
    path('get-restaurant-assistance/', GetRestaurantAssistanceView.as_view(), name='get_restaurant_assistance'),
    path('sales-report/monthly/', MonthlySalesReportView.as_view(), name='monthly-sales-report'),
    path('generate-image/', GenerateImageView.as_view(), name='generate-image'),
    path('restaurant-settings/', RestaurantSettingsView.as_view(), name='restaurant-settings'),
    path('whatsapp/360dialog-settings/', Dialog360SettingsView.as_view(), name='360dialog-settings'),
]
