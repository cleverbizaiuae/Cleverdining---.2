# views.py
from rest_framework.viewsets import ReadOnlyModelViewSet
from rest_framework.response import Response
from rest_framework import permissions
from django.utils import timezone
from .models import ChatMessage
from django.db.models import Q
from .serializers import ChatMessageSerializer
from accounts.access import restaurant_ids_for_request

class ChatMessageViewSet(ReadOnlyModelViewSet):
    """Chat history. Messages are written over the websocket."""
    queryset = ChatMessage.objects.all()
    serializer_class = ChatMessageSerializer
    # Guests identify themselves with their table session token, so an anonymous
    # request is allowed in but only ever sees its own session's messages.
    permission_classes = [permissions.AllowAny]
    pagination_class = None

    def get_authenticators(self):
        # A guest's phone may hold an expired account token; the table session
        # decides what a guest sees, so that token must not cause a failure.
        if self.request is not None and self.request.headers.get('X-Guest-Session-Token'):
            return []
        return super().get_authenticators()

    def get_queryset(self):
        messages = ChatMessage.objects.select_related('device', 'restaurant', 'guest_session').order_by('timestamp')
        session_token = self.request.headers.get('X-Guest-Session-Token')
        if session_token:
            from device.models import GuestSession
            session = GuestSession.objects.filter(session_token=session_token, is_active=True).first()
            if not session:
                return messages.none()
            own = Q(guest_session=session)
            if not session.is_private:
                # Older messages were saved without a session.
                own |= Q(guest_session__isnull=True, timestamp__gte=session.created_at)
            return messages.filter(own, device=session.device)

        messages = messages.filter(restaurant_id__in=restaurant_ids_for_request(self.request))
        device_id = self.request.query_params.get('device_id')
        if self.action == 'list':
            if not str(device_id or '').isdecimal():
                return messages.none()
            # Guests who have left take their conversation with them.
            messages = messages.filter(
                Q(guest_session__is_active=True) | Q(guest_session__isnull=True), device_id=device_id,
            )
        return messages


# SEPARATE FAST VIEW for unread-count to bypass ChatMessageViewSet's slow get_queryset
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated

class FastUnreadCountView(APIView):
    """
    Fast endpoint for total unread count across all devices.
    Calculates sum of unread device-originated messages for user's restaurant(s).
    """
    permission_classes = [IsAuthenticated]
    
    def get(self, request, *args, **kwargs):
        try:
            user = request.user
            
            # Get restaurant IDs for this user - BULLETPROOF
            restaurant_ids = []
            role = getattr(user, 'role', None)
            
            try:
                if role == 'owner':
                    # Safely get restaurants
                    if hasattr(user, 'restaurants'):
                        try:
                            restaurant_ids = list(user.restaurants.values_list('id', flat=True))
                        except Exception:
                            # Fallback: direct query
                            from restaurant.models import Restaurant
                            restaurant_ids = list(Restaurant.objects.filter(owner=user).values_list('id', flat=True))
                elif role in ['staff', 'chef', 'manager']:
                    from accounts.models import ChefStaff
                    cs = ChefStaff.objects.filter(user=user).exclude(action='hold').first()
                    if cs:
                        restaurant_ids = [cs.restaurant_id]
                    else:
                        try:
                            from staff.models import Staff
                            ls = Staff.objects.filter(user=user).first()
                            if ls and ls.restaurant:
                                restaurant_ids = [ls.restaurant.id]
                        except Exception:
                            pass
            except Exception as e:
                print(f"Error getting restaurant_ids: {e}")
            
            if not restaurant_ids:
                return Response({'unread_count': 0})
            
            # Count unread messages FROM devices (customer messages) for all devices in user's restaurants
            try:
                total_unread = ChatMessage.objects.filter(
                    restaurant_id__in=restaurant_ids,
                    is_read=False,
                    is_from_device=True,
                    guest_session__is_active=True,
                ).count()
            except Exception as e:
                print(f"Error counting messages: {e}")
                total_unread = 0
            
            return Response({'unread_count': total_unread})
            
        except Exception as e:
            # Fail-safe: return 0 on error to prevent crashes
            import traceback
            traceback.print_exc()
            return Response({'unread_count': 0})


class MarkAllReadView(APIView):
    """
    Authenticated endpoint to mark all messages as read for a specific device.
    Separate from ChatMessageViewSet to ensure authentication works.
    """
    permission_classes = [IsAuthenticated]
    
    def post(self, request, *args, **kwargs):
        try:
            device_id = request.query_params.get('device_id') or request.data.get('device_id')
            user = request.user
            
            if not device_id:
                return Response({'error': 'device_id required'}, status=400)

            # Identify restaurant(s) for the user
            restaurant_ids = []
            if getattr(user, 'role', '') == 'owner':
                restaurant_ids = list(user.restaurants.values_list('id', flat=True)) if hasattr(user, 'restaurants') else []
            elif getattr(user, 'role', '') in ['staff', 'chef', 'manager']:
                from accounts.models import ChefStaff
                cs = ChefStaff.objects.filter(user=user).exclude(action='hold').first()
                if cs:
                    restaurant_ids = [cs.restaurant_id]
                else:
                    from staff.models import Staff
                    ls = Staff.objects.filter(user=user).first()
                    if ls and ls.restaurant:
                        restaurant_ids = [ls.restaurant.id]
            
            if not restaurant_ids:
                return Response({'status': 'no access', 'count': 0}, status=200)

            # Mark unread messages FROM device TO restaurant as read
            updated_count = ChatMessage.objects.filter(
                device_id=device_id,
                restaurant_id__in=restaurant_ids,
                is_read=False,
                is_from_device=True
            ).update(is_read=True, read_at=timezone.now())
            
            return Response({'status': 'marked all read', 'count': updated_count})
            
        except Exception as e:
            import traceback
            traceback.print_exc()
            return Response({'status': 'error_handled', 'error': str(e), 'count': 0}, status=200)


class ClearChatView(APIView):
    """
    Authenticated endpoint for clearing chat history for a specific device/table.
    """
    permission_classes = [IsAuthenticated]
    
    def post(self, request, *args, **kwargs):
        try:
            device_id = request.data.get('device_id') or request.query_params.get('device_id')
            user = request.user
            
            if not device_id:
                return Response({'error': 'device_id required'}, status=400)
            
            # Identify restaurant(s) for the user to ensure permission
            restaurant_ids = []
            if getattr(user, 'role', '') == 'owner':
                if hasattr(user, 'restaurants') and user.restaurants.exists():
                    restaurant_ids = list(user.restaurants.values_list('id', flat=True))
            elif getattr(user, 'role', '') in ['staff', 'chef', 'manager']:
                from accounts.models import ChefStaff
                cs = ChefStaff.objects.filter(user=user).exclude(action='hold').first()
                if cs:
                    restaurant_ids = [cs.restaurant_id]
                else:
                    from staff.models import Staff
                    ls = Staff.objects.filter(user=user).first()
                    if ls and ls.restaurant:
                        restaurant_ids = [ls.restaurant.id]
            
            if not restaurant_ids:
                return Response({'error': 'You do not have permission to clear this chat.'}, status=403)
            
            # Delete messages for this device in user's restaurant(s)
            deleted_count, _ = ChatMessage.objects.filter(
                device_id=device_id,
                restaurant_id__in=restaurant_ids
            ).delete()

            # Broadcast clear event so dashboard/mobile can remove this table thread live
            from asgiref.sync import async_to_sync
            from channels.layers import get_channel_layer
            channel_layer = get_channel_layer()
            for rid in restaurant_ids:
                try:
                    async_to_sync(channel_layer.group_send)(
                        f"restaurant_{rid}",
                        {
                            "type": "chat_cleared",
                            "device_id": str(device_id)
                        }
                    )
                except Exception as ws_err:
                    print(f"WS Emit Error (restaurant group): {ws_err}")
                try:
                    async_to_sync(channel_layer.group_send)(
                        f"restaurant_chat_{rid}",
                        {
                            "type": "chat_cleared",
                            "device_id": str(device_id)
                        }
                    )
                except Exception as ws_err:
                    print(f"WS Emit Error (chat group): {ws_err}")
            
            return Response({'status': 'chat cleared', 'count': deleted_count})
        except Exception as e:
            import traceback
            traceback.print_exc()
            return Response({'error': str(e)}, status=500)
