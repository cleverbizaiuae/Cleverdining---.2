from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework import status
from django.conf import settings
from django.core.cache import cache
from django.utils.dateparse import parse_time
import hashlib
import requests

from restaurant.models import Restaurant
from restaurant.catalog import catalog_restaurants
from accounts.models import ChefStaff


def _build_menu_image_prompt(prompt):
    item_prompt = " ".join(str(prompt or "").split())[:180]
    return (
        "Create a square professional restaurant menu photograph of exactly this "
        f"food or drink item: {item_prompt}. The main subject must clearly match "
        f"{item_prompt}. Use realistic appetizing plating on a simple restaurant "
        "background. Do not include unrelated menu items, branded packaging, cans, "
        "text, logos, watermarks, hands, or people."
    )


def _menu_image_cache_key(prompt):
    prompt_hash = hashlib.sha256(prompt.encode('utf-8')).hexdigest()
    return f"owners:generated-menu-image:{prompt_hash}"


# Image generation regularly takes longer than a normal API read. Give the
# first request enough time to finish, while keeping all retries inside the
# dashboard client's 90-second request timeout.
_MENU_IMAGE_REQUEST_TIMEOUTS = ((4, 45), (4, 15), (4, 8))


class RestaurantSettingsView(APIView):
    """
    GET/PATCH restaurant settings including Google Review URL.
    
    Accessible by: Owner, Manager
    """
    permission_classes = [IsAuthenticated]

    @staticmethod
    def settings_payload(restaurant):
        return {
            "id": restaurant.id,
            "resturent_name": getattr(restaurant, 'resturent_name', '') or '',
            "location": getattr(restaurant, 'location', '') or '',
            "phone_number": getattr(restaurant, 'phone_number', '') or '',
            "google_review_url": getattr(restaurant, 'google_review_url', None),
            "reservation_duration_minutes": int(
                getattr(restaurant, 'reservation_duration_minutes', 90) or 90
            ),
            "reservation_slot_start": restaurant.reservation_slot_start.strftime('%H:%M'),
            "reservation_slot_end": restaurant.reservation_slot_end.strftime('%H:%M'),
            "has_bar": restaurant.has_bar,
            "ordering_mode": restaurant.ordering_mode,
            "service_stations": restaurant.service_stations,
        }
    
    def get_restaurant(self, user):
        """Get restaurant for the authenticated user - BULLETPROOF"""
        try:
            if getattr(user, 'role', None) == 'owner':
                if hasattr(user, 'restaurants') and user.restaurants.exists():
                    return user.restaurants.first()
                # Fallback: Check Restaurant model directly  
                return Restaurant.objects.filter(owner=user).first()
            elif getattr(user, 'role', None) in ['manager', 'chef', 'staff']:
                staff = ChefStaff.objects.filter(user=user).exclude(action='hold').first()
                if staff:
                    return staff.restaurant
        except Exception as e:
            print(f"get_restaurant error: {e}")
        return None
    
    def get(self, request):
        try:
            restaurant = catalog_restaurants(request).first() if request.query_params.get("restaurant_id") else self.get_restaurant(request.user)
            if not restaurant:
                return Response({
                    "id": None,
                    "resturent_name": "No Restaurant",
                    "location": "",
                    "phone_number": "",
                    "google_review_url": None,
                    "error": "No restaurant found for this user"
                }, status=status.HTTP_200_OK)  # Return 200 with empty data to prevent UI crash
            
            return Response(self.settings_payload(restaurant))
        except Exception as e:
            print(f"RestaurantSettingsView.get error: {e}")
            import traceback
            traceback.print_exc()
            return Response({
                "id": None,
                "resturent_name": "Error",
                "location": "",
                "phone_number": "",
                "google_review_url": None,
                "error": str(e)
            }, status=status.HTTP_200_OK)  # Return 200 to prevent UI crash
    
    def patch(self, request):
        try:
            restaurant = self.get_restaurant(request.user)
            if not restaurant:
                return Response({"error": "No restaurant found"}, status=status.HTTP_404_NOT_FOUND)
            
            updated_fields = []

            if 'google_review_url' in request.data:
                google_review_url = request.data.get('google_review_url')
                if google_review_url:
                    google_review_url = str(google_review_url).strip()
                    if not google_review_url.startswith(('http://', 'https://')):
                        return Response(
                            {"error": "Invalid URL format. Must start with http:// or https://"},
                            status=status.HTTP_400_BAD_REQUEST,
                        )
                restaurant.google_review_url = google_review_url or None
                updated_fields.append('google_review_url')

            if 'reservation_duration_minutes' in request.data:
                try:
                    duration = int(request.data.get('reservation_duration_minutes'))
                except (TypeError, ValueError):
                    return Response(
                        {"reservation_duration_minutes": ["Enter a whole number of minutes."]},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                if not 15 <= duration <= 480:
                    return Response(
                        {"reservation_duration_minutes": ["Duration must be between 15 and 480 minutes."]},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                restaurant.reservation_duration_minutes = duration
                updated_fields.append('reservation_duration_minutes')

            start = restaurant.reservation_slot_start
            end = restaurant.reservation_slot_end
            if 'reservation_slot_start' in request.data:
                start = parse_time(str(request.data.get('reservation_slot_start') or ''))
                if start is None:
                    return Response(
                        {"reservation_slot_start": ["Enter a valid time in HH:MM format."]},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
            if 'reservation_slot_end' in request.data:
                end = parse_time(str(request.data.get('reservation_slot_end') or ''))
                if end is None:
                    return Response(
                        {"reservation_slot_end": ["Enter a valid time in HH:MM format."]},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
            if start >= end:
                return Response(
                    {"reservation_slot_end": ["Reservation end time must be after the start time."]},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if 'reservation_slot_start' in request.data:
                restaurant.reservation_slot_start = start
                updated_fields.append('reservation_slot_start')
            if 'reservation_slot_end' in request.data:
                restaurant.reservation_slot_end = end
                updated_fields.append('reservation_slot_end')

            if updated_fields:
                restaurant.save(update_fields=[*updated_fields, 'updated_at'])

            return Response({
                "message": "Settings updated successfully",
                **self.settings_payload(restaurant),
            })
        except Exception as e:
            print(f"RestaurantSettingsView.patch error: {e}")
            return Response({"error": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class GenerateImageView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        import base64
        import secrets
        from urllib.parse import quote

        prompt = str(request.data.get('prompt') or '').strip()
        if not prompt:
            return Response({"error": "Prompt is required"}, status=400)

        provider_prompt = _build_menu_image_prompt(prompt)
        encoded_prompt = quote(provider_prompt, safe='')
        cache_key = _menu_image_cache_key(provider_prompt)
        for request_timeout in _MENU_IMAGE_REQUEST_TIMEOUTS:
            seed = secrets.randbelow(2_147_483_647)
            image_url = (
                f"https://image.pollinations.ai/prompt/{encoded_prompt}"
                f"?width=1024&height=1024&nologo=true&model=flux&seed={seed}"
            )

            try:
                response = requests.get(
                    image_url,
                    headers={"Accept": "image/*", "User-Agent": "CleverDining/1.0"},
                    timeout=request_timeout,
                )
                response.raise_for_status()
            except requests.exceptions.RequestException:
                continue

            content_type = response.headers.get('Content-Type', '').split(';', 1)[0].strip().lower()
            if not content_type.startswith('image/') or len(response.content) < 1024:
                continue

            b64_data = base64.b64encode(response.content).decode('utf-8')
            image_data = f"data:{content_type};base64,{b64_data}"
            try:
                cache.set(cache_key, image_data, timeout=15 * 60)
            except Exception:
                pass
            return Response({"image": image_data})

        try:
            cached_image = cache.get(cache_key)
        except Exception:
            cached_image = None
        if isinstance(cached_image, str) and cached_image.startswith('data:image/'):
            return Response({"image": cached_image, "cached": True})

        return Response(
            {"error": "Image generation is temporarily unavailable. Please try again."},
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
