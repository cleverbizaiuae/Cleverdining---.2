from rest_framework.exceptions import ValidationError

from accounts.models import ChefStaff
from restaurant.models import Restaurant


def catalog_restaurants(request):
    user = request.user
    role = getattr(user, "role", None)
    if role == "owner":
        restaurants = Restaurant.objects.filter(owner=user)
    elif role in {"chef", "staff", "manager"}:
        assignments = ChefStaff.objects.filter(user=user).exclude(action="hold")
        restaurants = Restaurant.objects.filter(pk__in=assignments.values("restaurant_id"))
    else:
        return Restaurant.objects.none()

    restaurant_id = request.query_params.get("restaurant_id")
    if restaurant_id:
        if not restaurant_id.isascii() or not restaurant_id.isdecimal() or len(restaurant_id) > 18:
            raise ValidationError({"restaurant_id": "Select a valid restaurant."})
        restaurants = restaurants.filter(pk=restaurant_id)
    return restaurants
