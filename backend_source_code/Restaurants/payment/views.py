import stripe
from decimal import Decimal
from django.shortcuts import render, redirect
from django.http import JsonResponse
from order.models import Order
from django.db import transaction
from .models import Payment, PaymentGateway
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import ValidationError
from .models import StripeDetails
from .serializers import StripeDetailsSerializer, PaymentGatewaySerializer
from rest_framework.viewsets import ModelViewSet
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from order.serializers import OrderDetailSerializer
from message.models import ChatMessage
from restaurant.region_config import get_region_config
from .split_bill import build_bill_summary, mark_payment_failed
from .schema_guard import ensure_payment_schema
from .recovery import reconcile_legacy_stripe_gateway
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

channel_layer = get_channel_layer()


def _append_redirect_query(url, **params):
    parsed = urlparse(url or "")
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    for key, value in params.items():
        if value is not None:
            query[key] = value
    return urlunparse(parsed._replace(query=urlencode(query)))


def _payment_client_url(payment, key, fallback):
    raw = payment.raw_response if isinstance(payment.raw_response, dict) else {}
    return raw.get(key) or fallback


class PaymentGatewayViewSet(ModelViewSet):
    serializer_class = PaymentGatewaySerializer
    permission_classes = [IsAuthenticated] # Logic handled in get_queryset

    def get_queryset(self):
        user = self.request.user
        if getattr(user, 'role', '') == 'owner':
            return PaymentGateway.objects.filter(restaurant__owner=user)
        elif getattr(user, 'role', '') in ['manager']: # Staff/Chef usually shouldn't edit Gateways? User said "Manager Portal".
            # Allow manager to VIEW/EDIT gateways
            from accounts.models import ChefStaff
            chef_staff = ChefStaff.objects.filter(user=user).exclude(action='hold').first()
            if chef_staff:
                return PaymentGateway.objects.filter(restaurant=chef_staff.restaurant)
        return PaymentGateway.objects.none()

    def perform_create(self, serializer):
        user = self.request.user
        restaurant = None
        if getattr(user, 'role', '') == 'owner':
            restaurant = user.restaurants.first()
        elif getattr(user, 'role', '') in ['manager']:
            from accounts.models import ChefStaff
            chef_staff = ChefStaff.objects.filter(user=user).exclude(action='hold').first()
            if chef_staff:
                restaurant = chef_staff.restaurant
        
        if not restaurant:
            raise ValidationError("You do not have a valid restaurant association.")

        provider = serializer.validated_data.get('provider')
        if provider:
            allowed = set(get_region_config(getattr(restaurant, 'region', 'UAE')).get('payments', []))
            if provider not in allowed:
                raise ValidationError(
                    f"Provider '{provider}' is not supported for region {getattr(restaurant, 'region', 'UAE')}"
                )
        
        # If setting as active, deactivate others
        if serializer.validated_data.get('is_active', False):
             PaymentGateway.objects.filter(restaurant=restaurant).update(is_active=False)

        serializer.save(restaurant=restaurant)

    def perform_update(self, serializer):
        user = self.request.user
        restaurant = None
        if getattr(user, 'role', '') == 'owner':
            restaurant = user.restaurants.first()
        elif getattr(user, 'role', '') in ['manager']:
             from accounts.models import ChefStaff
             chef_staff = ChefStaff.objects.filter(user=user).exclude(action='hold').first()
             if chef_staff:
                 restaurant = chef_staff.restaurant

        if not restaurant:
             raise ValidationError("You do not have a valid restaurant association.")

        if serializer.instance.restaurant != restaurant:
            raise ValidationError("You cannot update settings for a restaurant that you do not own/manage.")

        provider = serializer.validated_data.get('provider')
        if provider:
            allowed = set(get_region_config(getattr(restaurant, 'region', 'UAE')).get('payments', []))
            if provider not in allowed:
                raise ValidationError(
                    f"Provider '{provider}' is not supported for region {getattr(restaurant, 'region', 'UAE')}"
                )
            
        if serializer.validated_data.get('is_active', False):
             PaymentGateway.objects.filter(restaurant=restaurant).exclude(id=serializer.instance.id).update(is_active=False)
             
        serializer.save(restaurant=restaurant)


class StripeDetailsViewSet(ModelViewSet):
    serializer_class = StripeDetailsSerializer
    permission_classes = [IsAuthenticated]
    # ... (rest of StripeDetailsViewSet logic if we keep it for legacy)
    def get_queryset(self):
        """Limit queryset to the user's restaurants only."""
        user = self.request.user
        return StripeDetails.objects.filter(restaurant__owner=user)

    def perform_create(self, serializer):
        """Automatically associate the StripeDetails with the user's first restaurant."""
        user = self.request.user
        restaurant = user.restaurants.first()

        if not restaurant:
            raise ValidationError("User does not own any restaurants.")
        if StripeDetails.objects.filter(restaurant=restaurant).exists():
            raise ValidationError("You already have StripeDetails associated with this restaurant. Please update it instead.")

        serializer.save(restaurant=restaurant)
        reconcile_legacy_stripe_gateway(restaurant, force=True)

    def perform_update(self, serializer):
        """Ensure that StripeDetails are updated with the user's restaurant."""
        user = self.request.user
        restaurant = user.restaurants.first()

        if not restaurant:
            raise ValidationError("User does not own any restaurants.")

        if serializer.instance.restaurant != restaurant:
            raise ValidationError("You cannot update StripeDetails for a restaurant that you do not own.")
        serializer.save(restaurant=restaurant)
        reconcile_legacy_stripe_gateway(restaurant, force=True)




from .services import PaymentService, even_share, table_bill_orders


from django.utils.timezone import now

def parse_tip(value):
    """The tip as money, or None when it is not a valid amount."""
    try:
        tip = Decimal(str(value or 0))
        return tip.quantize(Decimal('0.01')) if tip.is_finite() and tip >= 0 else None
    except ArithmeticError:
        return None


@transaction.atomic
def request_cash_tip(orders, tip, session):
    """Move the table's cash tip onto its first order, replacing an earlier request."""
    earlier = Payment.objects.filter(
        order__in=[order.pk for order in orders],
        provider='cash',
        status='pending',
        created_by=f'guest_bulk_cash:{session.id}',
    )
    by_order = {order.pk: order for order in orders}
    changed = {}
    for payment in earlier:
        order = by_order[payment.order_id]
        order.tip_amount -= payment.tip_amount
        order.total_price -= payment.tip_amount
        changed[order.pk] = order
    earlier.update(status='cancelled', cancelled_at=now(), cancel_reason='Replaced by a new cash request')
    if tip:
        orders[0].tip_amount += tip
        orders[0].total_price += tip
        changed[orders[0].pk] = orders[0]
    for order in changed.values():
        order.save(update_fields=['tip_amount', 'total_price', 'updated_time'])


class CreateBulkCheckoutSessionView(APIView):
    """
    API View for creating a BULK checkout session for all unpaid orders in a session.
    """
    permission_classes = []
    authentication_classes = []

    def post(self, request):
        ensure_payment_schema()
        # 1. Resolve Guest Session
        session_token = request.headers.get('X-Guest-Session-Token')
        if not session_token:
            session_token = request.data.get('guest_session_token')
            
        if not session_token:
             return Response({'error': 'Missing session token'}, status=status.HTTP_401_UNAUTHORIZED)

        from device.models import GuestSession
        try:
            # Try active session first, then fall back to most recent inactive
            # (allows returning customers to pay for orders from expired sessions)
            session = GuestSession.objects.filter(session_token=session_token).order_by('-is_active', '-created_at').first()
            if not session:
                raise GuestSession.DoesNotExist
        except GuestSession.DoesNotExist:
            return Response({'error': 'Invalid or expired session'}, status=status.HTTP_403_FORBIDDEN)

        # 2. Get Unpaid Orders
        # Include all checkout-eligible unpaid states.
        # Exclude: only orders that are already PAID
        # Include all unpaid orders for the same current table/device to avoid missing orders
        # when session records rotate or split.
        table_orders = table_bill_orders(session, session.device.restaurant)
        unpaid_orders = table_orders.exclude(payment_status='paid')
        
        if not unpaid_orders.exists():
             return Response({'error': 'No unpaid orders found'}, status=status.HTTP_400_BAD_REQUEST)

        # 3. Aggregation: charge only the outstanding table balance.
        total_amount = sum(
            max(Decimal(order.total_price or 0) - Decimal(getattr(order, "amount_paid", 0) or 0), Decimal("0"))
            for order in unpaid_orders
        )
        
        if total_amount == 0:
            return Response({'error': 'Total amount is 0'}, status=status.HTTP_400_BAD_REQUEST)

        split_count = request.data.get('split_count')
        try:
            split_count = max(2, int(split_count)) if split_count else None
        except (TypeError, ValueError):
            return Response({'error': 'split_count must be a number of 2 or more'}, status=status.HTTP_400_BAD_REQUEST)
        split_amount = even_share(list(unpaid_orders), split_count) if split_count else total_amount

        # The tip that this guest adds to this payment.
        tip_amount = parse_tip(request.data.get('tip_amount'))
        if tip_amount is None:
            return Response({'error': 'Invalid tip amount'}, status=status.HTTP_400_BAD_REQUEST)

        # Provider
        provider = request.data.get('provider') 
        if not provider:
            provider = request.query_params.get('provider')
        origin = request.headers.get('Origin') or 'https://officialcleverdiningcustomer.netlify.app'
        default_success_url = f'{origin}/thankyou'
        split_success_url = f'{origin}/dashboard/success/?payment=partial'

        if split_count:
            primary_order = unpaid_orders.last()
            try:
                result = PaymentService.create_payment(
                    order=primary_order,
                    success_url=split_success_url,
                    cancel_url=f'{origin}/dashboard/orders/?payment=cancelled',
                    provider=provider or None,
                    amount=split_amount,
                    metadata={
                        'type': 'bulk_session_evenly',
                        'guest_session_id': session.id,
                        'split_count': split_count,
                    },
                    created_by=f'guest_bulk_evenly:{session.id}:{split_count}',
                    tip_amount=tip_amount,
                )
                result.update({
                    'is_partial': True,
                    'split_count': split_count,
                    'amount': str(split_amount + tip_amount),
                    'tip_amount': str(tip_amount),
                    'total_amount': str(total_amount),
                    'remaining_amount': str(total_amount),
                    'fully_paid': False,
                })
                return Response(result)
            except ValidationError as e:
                return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
            except Exception as e:
                return Response({'error': f"Payment Init Failed: {str(e)}"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        # 4. Processing
        if provider == 'cash':
            import sys, traceback
            try:
                # 1. Cache the list of orders BEFORE update
                all_orders = list(unpaid_orders)
                
                if not all_orders:
                     return Response({'error': 'No orders to process'}, status=400)

                # Staff collect the balance shown on the order, so a cash tip is
                # added now. It replaces the tip of a cash request made before.
                request_cash_tip(all_orders, tip_amount, session)
                total_amount = sum(
                    max(Decimal(o.total_price) - Decimal(o.amount_paid or 0), Decimal("0"))
                    for o in all_orders
                )

                # Record cash as the active payment method without changing the
                # latest fulfilment status selected by kitchen/staff.
                for position, cash_order in enumerate(all_orders):
                    outstanding = max(
                        Decimal(cash_order.total_price or 0)
                        - Decimal(getattr(cash_order, "amount_paid", 0) or 0),
                        Decimal("0"),
                    )
                    cash_request = PaymentService.create_payment(
                        order=cash_order,
                        success_url='',
                        cancel_url='',
                        provider='cash',
                        amount=outstanding,
                        metadata={'suppress_cash_alert': True},
                        created_by=f'guest_bulk_cash:{session.id}',
                    )
                    if tip_amount and position == 0:
                        # Already part of the amount; kept so a new request can replace it.
                        Payment.objects.filter(transaction_id=cash_request['transaction_id']).update(
                            tip_amount=tip_amount,
                        )
                    cash_order.refresh_from_db()

                first_order = all_orders[0]
                
                # Safeguard device attribute access
                table_name = 'Unknown'
                try:
                    table_name = session.device.table_number or session.device.table_name or f'Device {session.device_id}'
                except Exception:
                    table_name = f'Device {session.device_id}'

                # Create items summary
                items_summary = []
                for o in all_orders:
                    for item in o.order_items.all():
                        items_summary.append({
                            "item_name": f"(Order #{o.id}) {item.item.item_name}", 
                            "quantity": item.quantity, 
                            "price": str(item.price)
                        })

                tip_total = sum(float(o.tip_amount or 0) for o in all_orders)
                order_total = sum(Decimal(o.total_price or 0) for o in all_orders)
                already_paid = sum(Decimal(o.amount_paid or 0) for o in all_orders)

                print(f"[CASH-PAYMENT] Processing cash | session={session.id} | orders={[o.id for o in all_orders]} | total={total_amount} | tip={tip_total} | table={table_name}", file=sys.stderr)

                # Best-effort WebSocket notifications — don't crash if Redis is down
                try:
                    async_to_sync(channel_layer.group_send)(
                        f"restaurant_{first_order.restaurant.id}",
                        {
                            "type": "cash_payment_alert",
                            "order": {
                                 "id": f"BULK-{session.id}", 
                                 "device_name": table_name,
                                 "items": items_summary,
                                 "tip_amount": tip_total,
                                 "currency": str(first_order.restaurant.currency or "AED").upper(),
                            }, 
                            "order_ids": [order.id for order in all_orders],
                            "table_number": table_name,
                            "total_amount": str(total_amount),
                            "order_total": str(order_total),
                            "already_paid": str(already_paid),
                            "currency": str(first_order.restaurant.currency or "AED").upper(),
                            "timestamp": str(now()),
                            "is_bulk": True,
                            "session_id": session.id
                        }
                    )
                except Exception as ws_err:
                    print(f"[CASH-PAYMENT] ⚠️ Redis/WS notification failed (restaurant alert): {ws_err}", file=sys.stderr)
                
                # Notify the customer about payment state only. Sending an
                # order_status_update here previously reverted every order to
                # awaiting_cash even when staff had already served it.
                try:
                    async_to_sync(channel_layer.group_send)(
                        f"session_{session.id}",
                        {
                            "type": "payment_status_update",
                            "payment_status": "pending_cash",
                            "order_ids": [order.id for order in all_orders],
                            "bulk": True,
                        }
                    )
                except Exception as ws_err:
                    print(f"[CASH-PAYMENT] ⚠️ Redis/WS notification failed (session alert): {ws_err}", file=sys.stderr)

                print(f"[CASH-PAYMENT] ✅ Success | DB updated, WS notifications attempted", file=sys.stderr)
                
                return Response({
                    'url': f"{default_success_url}?session_id=bulk_cash_{session.id}&amount={total_amount}",
                    'provider': 'cash'
                })

            except Exception as e:
                print(f"[CASH-PAYMENT] ❌ CRASH: {e}", file=sys.stderr)
                traceback.print_exc(file=sys.stderr)
                return Response({'error': f'Cash payment failed: {str(e)}'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        else:
             backend_origin = f"{request.scheme}://{request.get_host()}"
             if provider == 'payme':
                 # Payme should return through backend callback so we can verify and then redirect.
                 success_url = f"{backend_origin}/api/customer/payment/payme/return/"
                 cancel_url = f"{backend_origin}/api/customer/payment/payme/return/?status=cancelled"
             else:
                 success_url = f'{origin}/thankyou'
                 cancel_url = f'{origin}/dashboard/orders/?payment=cancelled'

             # Use latest unpaid order as anchor for session-wide checkout metadata.
             primary_order = unpaid_orders.last()
             target_provider = provider or None

             try:
                 result = PaymentService.create_payment(
                     order=primary_order,
                     success_url=success_url,
                     cancel_url=cancel_url,
                     provider=target_provider,
                     amount=total_amount,
                     metadata={
                        'type': 'bulk_session',
                        'guest_session_id': session.id,
                        'primary_order_id': primary_order.id
                     },
                     created_by='guest_bulk', # Explicitly set created_by for verification logic
                     tip_amount=tip_amount,
                 )
                 
                 # The result from PaymentService already contains 'url', 'transaction_id', etc.
                 # We no longer need to manually update the payment record as create_payment handles it.
                 
                 return Response(result)

             except ValidationError as e:
                 return Response({'error': str(e)}, status=400)
             except Exception as e:
                 return Response({'error': f"Payment Init Failed: {str(e)}"}, status=500)

class CreateCheckoutSessionView(APIView):
    """API View for creating a checkout session (Unified)"""
    permission_classes = [] # Allow guests (manual token check inside)
    authentication_classes = []

    def post(self, request, order_id):
        ensure_payment_schema()
        # 1. Resolve Guest Session
        session_token = request.headers.get('X-Guest-Session-Token')
        if not session_token:
            session_token = request.data.get('guest_session_token')
            
        if not session_token:
            session_token = request.query_params.get('guest_token')
            
        if not session_token:
             return Response({'error': 'Missing session token'}, status=status.HTTP_401_UNAUTHORIZED)

        from device.models import GuestSession
        # Resilient lookup: try active first, fall back to most recent
        session = GuestSession.objects.filter(session_token=session_token).order_by('-is_active', '-created_at').first()
        if not session:
            return Response({'error': 'Invalid or expired session'}, status=status.HTTP_403_FORBIDDEN)

        try:
            order = Order.objects.get(id=order_id, device=session.device, guest_session=session)
        except Order.DoesNotExist:
            return Response({'error': 'Order not found or access denied'}, status=status.HTTP_404_NOT_FOUND)

        # Get Provider (Optional, defaults to None -> Active Gateway)
        provider = request.data.get('provider') 
        if not provider:
            provider = request.query_params.get('provider')

        # Dynamic URL construction based on Origin
        origin = request.headers.get('Origin') or 'https://officialcleverdiningcustomer.netlify.app'
        backend_origin = f"{request.scheme}://{request.get_host()}"
        if provider == 'payme':
            success_url = f"{backend_origin}/api/customer/payment/payme/return/"
            cancel_url = f"{backend_origin}/api/customer/payment/payme/return/?status=cancelled"
        else:
            success_url = f'{origin}/thankyou'
            # User requested redirection to Orders on cancel with status
            cancel_url = f'{origin}/dashboard/orders/?payment=cancelled'

        # --- Handle Tip Update ---
        tip_amount = request.data.get('tip_amount')
        tip_type = request.data.get('tip_type')
        tip_value = request.data.get('tip_value') # Percentage or Custom Value

        split_type = str(request.data.get("split_type") or "full_bill").strip().lower()
        if parse_tip(tip_amount) is None:
            return Response({'error': 'Invalid tip amount'}, status=status.HTTP_400_BAD_REQUEST)
        # A guest who pays for their own dishes tips on their own payment.
        own_tip = parse_tip(tip_amount) if split_type == "my_items" else 0

        if tip_amount is not None and split_type != "my_items":
            try:
                tip_amount = float(tip_amount)
                if tip_amount < 0:
                    raise ValidationError("Tip amount cannot be negative")
                
                # Recalculate Total
                # 1. Calculate Subtotal from Items
                subtotal = sum(item.quantity * item.price for item in order.order_items.all())
                
                # 2. Add Tip
                # Note: If there are Taxes/Service Charges, they should be added here too.
                # Assuming current total_price might include them? 
                # Safer Approach: subtotal + tip. If taxes exist, we might be overwriting them if we don't know them.
                # Given user prompt "Total = subtotal + VAT + service charges + tip", we need those values.
                # Since we don't have tax/service fields, we will assume for now Total = Subtotal + Tip.
                # OR we can assume order.total_price currently hols Subtotal+Tax, and we just Add Tip to it.
                # Let's subtract OLD tip first (if any) then add NEW tip?
                # No, best is to Recalculate Subtotal + Tip.
                
                # Let's assume order.total_price is the source of truth for (Subtotal + Tax).
                # But wait, if we added tip previously, total_price includes it.
                # We should subtract the OLD tip_amount.
                current_total_without_tip = float(order.total_price) - float(order.tip_amount)
                
                new_total = current_total_without_tip + tip_amount
                
                order.tip_amount = tip_amount
                order.tip_type = tip_type
                if tip_type == 'percentage' or tip_type == 'custom_percentage':
                     order.tip_percentage = tip_value
                
                order.total_price = new_total
                order.save()
                
            except ValueError:
                return Response({'error': 'Invalid tip amount'}, status=status.HTTP_400_BAD_REQUEST)

        split_data = None
        if split_type in {"full_bill", "evenly", "my_items"}:
            split_data = {
                "split_type": split_type,
                "split_count": request.data.get("split_count"),
                "selected_items": request.data.get("selected_items") or [],
                "participant": request.data.get("participant"),
                "payer_id_or_name": request.data.get("payer_id_or_name"),
            }

        try:
            created_by = 'pre_order' if order.status == 'awaiting_payment' else None
            result = PaymentService.create_payment(
                order,
                success_url,
                cancel_url,
                provider=provider,
                split_data=split_data,
                created_by=created_by,
                tip_amount=own_tip,
            )
            return Response(result)
        except ValidationError as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as e:
            return Response({'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class SplitBillSummaryView(APIView):
    permission_classes = []
    authentication_classes = []

    def get(self, request, order_id):
        ensure_payment_schema()
        session_token = request.headers.get('X-Guest-Session-Token')
        if not session_token:
            session_token = request.query_params.get('guest_token')
        if not session_token:
            return Response({'error': 'Missing session token'}, status=status.HTTP_401_UNAUTHORIZED)

        from device.models import GuestSession
        session = GuestSession.objects.filter(session_token=session_token).order_by('-is_active', '-created_at').first()
        if not session:
            return Response({'error': 'Invalid or expired session'}, status=status.HTTP_403_FORBIDDEN)

        try:
            order = Order.objects.get(id=order_id, device=session.device, guest_session=session)
        except Order.DoesNotExist:
            return Response({'error': 'Order not found or access denied'}, status=status.HTTP_404_NOT_FOUND)

        try:
            payload = build_bill_summary(order)
            return Response(payload)
        except ValidationError as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as e:
            return Response({'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class VerifyPaymentView(APIView):
    """Unified Payment Verification View"""
    permission_classes = []
    authentication_classes = []

    def post(self, request):
        ensure_payment_schema()
        data = request.data
        # We need to identify the payment to verify. 
        # For Checkout.com, we get cko-session-id. For Stripe, we get session_id.
        
        transaction_id = (
            data.get('cko-session-id')
            or data.get('session_id')
            or data.get('transaction_id')
            or data.get('payment_id')
            or data.get('id')
        )
        
        if not transaction_id:
             return Response({'error': 'Transaction ID (session_id or cko-session-id) is required'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            # Try to find payment by transaction_id (or stripe_payment_intent_id for legacy)
            payment = Payment.objects.filter(transaction_id=transaction_id).first()
            if not payment:
                 # Legacy check
                 payment = Payment.objects.filter(stripe_payment_intent_id=transaction_id).first()
            
            if not payment:
                return Response({'error': 'Payment record not found'}, status=status.HTTP_404_NOT_FOUND)

            result = PaymentService.verify_payment(payment, data)
            return Response(result)

        except ValidationError as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as e:
            return Response({'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class PaymentWebhookView(APIView):
    """Unified Webhook Handler"""
    authentication_classes = [] # Webhooks are not authenticated via user token
    permission_classes = []

    def post(self, request, provider):
        try:
            PaymentService.handle_webhook(provider, request)
            return Response({'status': 'received'}, status=status.HTTP_200_OK)
        except ValidationError as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as e:
            # Log error
            print(f"Webhook Error: {e}")
            return Response({'error': 'Internal Server Error'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


# Keep legacy views for backward compatibility if needed, or redirect them
class PaymentSuccessView(APIView):
    def get(self, request):
        # This was the old Stripe success callback
        session_id = request.GET.get('session_id')
        if not session_id:
             return Response({'error': 'Session ID missing'}, status=status.HTTP_400_BAD_REQUEST)
        
        # Reuse the unified verification logic
        # We construct a mock request data
        return VerifyPaymentView().post(type('MockRequest', (), {'data': {'session_id': session_id}})())

class PaymentCancelView(APIView):
    """API view for handling canceled payments"""
    def get(self, request):
        return Response({'message': 'Payment was canceled'}, status=status.HTTP_200_OK)

class VerifyCheckoutPaymentView(APIView):
     """Checkout.com payment verification - redirects to unified view"""
     def post(self, request):
         return VerifyPaymentView().post(request)

class PayTabsReturnView(APIView):
    """
    Handles the POST redirect from PayTabs (Return URL).
    Verifies payment and redirects user to Frontend.
    """
    permission_classes = []
    authentication_classes = []

    def _payload(self, request):
        payload = {}
        if hasattr(request, 'query_params'):
            for key in request.query_params:
                payload[key] = request.query_params.get(key)
        if hasattr(request, 'data') and request.data:
            for key in request.data:
                payload[key] = request.data.get(key)
        return payload

    def _failed_redirect(self, payment=None, reason='payment_failed', payment_state='failed'):
        cancel_url = _payment_client_url(
            payment,
            '_client_cancel_url',
            'https://officialcleverdiningcustomer.netlify.app/dashboard/orders/',
        ) if payment else 'https://officialcleverdiningcustomer.netlify.app/dashboard/orders/'
        return redirect(_append_redirect_query(cancel_url, payment=payment_state, reason=reason))

    def post(self, request):
        ensure_payment_schema()
        data = self._payload(request)
        # PayTabs' browser return uses camelCase (tranRef/respStatus), while
        # server callbacks and query responses use snake_case (tran_ref).
        tran_ref = (
            data.get('tranRef')
            or data.get('tran_ref')
            or data.get('transaction_id')
        )

        if not tran_ref:
            return self._failed_redirect(reason='missing_transaction_reference')

        payment = Payment.objects.filter(transaction_id=tran_ref).first()
        if not payment:
            return self._failed_redirect(reason='checkout_not_found')

        try:
            verification = PaymentService.verify_payment(payment, {
                **data,
                'tran_ref': tran_ref,
                '_verify_with_provider': True,
            })
        except ValidationError:
            return self._failed_redirect(
                payment,
                reason='verification_unavailable',
                payment_state='pending',
            )

        verified_status = str(verification.get('status') or '').lower()
        if verified_status == 'completed':
            success_url = _payment_client_url(
                payment,
                '_client_success_url',
                'https://officialcleverdiningcustomer.netlify.app/thankyou',
            )
            return redirect(_append_redirect_query(success_url, session_id=tran_ref))

        if verified_status in {'failed', 'declined', 'cancelled', 'canceled'}:
            response_status = str(verification.get('response_status') or data.get('respStatus') or '')
            reason = 'payment_cancelled' if response_status == 'C' else 'payment_declined'
            return self._failed_redirect(payment, reason=reason)

        return self._failed_redirect(
            payment,
            reason='payment_pending',
            payment_state='pending',
        )

    def get(self, request):
        return self.post(request)


class PaymeReturnView(APIView):
    """
    Handles Payme return callback for UK open-banking flow.
    """
    permission_classes = []
    authentication_classes = []

    def _payload(self, request):
        data = {}
        if hasattr(request, "data") and request.data:
            try:
                for key in request.data:
                    value = request.data.get(key)
                    data[key] = value
            except Exception:
                data.update(dict(request.data))
        if hasattr(request, "query_params"):
            for key in request.query_params:
                data[key] = request.query_params.get(key)
        return data

    def _redirect_failed(self, reason="payme_failed"):
        payment = getattr(self, "_current_payment", None)
        cancel_url = _payment_client_url(
            payment,
            '_client_cancel_url',
            'https://officialcleverdiningcustomer.netlify.app/dashboard/orders/',
        ) if payment else 'https://officialcleverdiningcustomer.netlify.app/dashboard/orders/'
        return redirect(
            _append_redirect_query(cancel_url, payment='failed', reason=reason)
        )

    def _redirect_success(self, txn):
        payment = getattr(self, "_current_payment", None)
        success_url = _payment_client_url(
            payment,
            '_client_success_url',
            'https://officialcleverdiningcustomer.netlify.app/thankyou',
        ) if payment else 'https://officialcleverdiningcustomer.netlify.app/thankyou'
        return redirect(
            _append_redirect_query(success_url, session_id=txn)
        )

    def post(self, request):
        ensure_payment_schema()
        data = self._payload(request)
        transaction_id = (
            data.get("transaction_id")
            or data.get("payment_id")
            or data.get("id")
            or data.get("session_id")
        )
        if not transaction_id:
            return self._redirect_failed("missing_transaction")

        payment = Payment.objects.filter(transaction_id=transaction_id).first()
        if not payment:
            return self._redirect_failed("checkout_not_found")
        self._current_payment = payment

        status_value = str(data.get("status") or "").lower()
        if status_value in {"paid", "success", "succeeded", "completed"}:
            verification_payload = {
                "transaction_id": transaction_id,
                "status": "completed",
                "amount": data.get("amount"),
            }
            PaymentService.verify_payment(payment, verification_payload)
            return self._redirect_success(transaction_id)

        # Fallback verification when status is missing or unknown in redirect payload.
        if not status_value:
            verification_result = PaymentService.verify_payment(
                payment,
                {"transaction_id": transaction_id},
            )
            if verification_result.get("status") == "completed":
                return self._redirect_success(transaction_id)

        payment.status = "failed"
        payment.save(update_fields=["status", "updated_at"])
        mark_payment_failed(payment)
        return self._redirect_failed(status_value or "payme_failed")

    def get(self, request):
        return self.post(request)
