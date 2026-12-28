"""Which restaurants a signed-in dashboard user may see."""
from rest_framework.permissions import BasePermission

from restaurant.models import Restaurant

from .models import ChefStaff
from .permissions import IsSuperAdmin

# Team members are saved as "accepted"; older rows may say "active".
WORKING_STAFF_ACTIONS = ("accepted", "active")


def restaurant_ids_for_user(user):
    if not (user and user.is_authenticated):
        return []
    if IsSuperAdmin.allows_user(user):
        return list(Restaurant.objects.values_list("id", flat=True))
    if user.role == "owner":
        return list(Restaurant.objects.filter(owner=user).values_list("id", flat=True))
    if user.role in {"manager", "staff", "chef"}:
        return list(
            ChefStaff.objects.filter(user=user, action__in=WORKING_STAFF_ACTIONS)
            .values_list("restaurant_id", flat=True)
            .distinct()
        )
    return []


def restaurant_ids_for_request(request):
    """The user's restaurants, narrowed to the one the request names, if any."""
    allowed = restaurant_ids_for_user(request.user)
    requested = request.query_params.get("restaurantId") or request.query_params.get("restaurant_id")
    if not requested and hasattr(request.data, "get"):
        requested = request.data.get("restaurantId") or request.data.get("restaurant_id")
    if not requested or str(requested) == "default":
        return allowed
    return [pk for pk in allowed if str(pk) == str(requested)]


class RoleAccess(BasePermission):
    roles = frozenset()

    def has_permission(self, request, view):
        user = request.user
        if not (user and user.is_authenticated):
            return False
        return user.role in self.roles or IsSuperAdmin.allows_user(user)


class IsRestaurantManager(RoleAccess):
    """Owners, managers and Super Admins."""
    roles = frozenset({"owner", "manager"})


class IsRestaurantTeam(RoleAccess):
    """Anyone who works in a restaurant, and Super Admins."""
    roles = frozenset({"owner", "manager", "staff", "chef"})
