from datetime import timedelta

from django.test import TestCase
from django.core.cache import cache
from rest_framework.test import APIClient

from accounts.models import ChefStaff, User
from category.models import Category
from device.models import Device
from item.models import Item
from order.models import Order
from restaurant.models import BrandConfig, Restaurant


class BrandConfigPaymentTimingTests(TestCase):
    def setUp(self):
        cache.clear()
        self.owner = User.objects.create_user(
            email="payment-settings-owner@example.com",
            username="Payment Settings Owner",
            password="test-password",
            role="owner",
        )
        self.restaurant = Restaurant.objects.create(
            resturent_name="Payment Settings Restaurant",
            location="Dubai",
            phone_number="+971500001234",
            owner=self.owner,
        )
        self.config = BrandConfig.objects.create(
            restaurant=self.restaurant,
            restaurant_name="Configured Restaurant",
            primary_color="#123456",
            pay_before_order=False,
        )
        self.client = APIClient()
        self.client.force_authenticate(self.owner)

    def test_partial_payment_timing_update_preserves_branding(self):
        response = self.client.put(
            "/api/brand-config/",
            {"payBeforeOrder": True},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.config.refresh_from_db()
        self.assertTrue(self.config.pay_before_order)
        self.assertEqual(self.config.restaurant_name, "Configured Restaurant")
        self.assertEqual(self.config.primary_color, "#123456")
        self.assertTrue(response.json()["payBeforeOrder"])

    def test_public_config_returns_payment_timing(self):
        self.config.pay_before_order = True
        self.config.save(update_fields=["pay_before_order"])

        self.client.force_authenticate(user=None)
        response = self.client.get(
            "/api/brand-config/",
            {"restaurant_id": self.restaurant.id},
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["payBeforeOrder"])
        self.assertEqual(response.json()["restaurantId"], self.restaurant.id)

    def test_public_config_falls_back_to_restaurant_name_and_logo(self):
        self.config.restaurant_name = "My Restaurant"
        self.config.logo_url = None
        self.config.save(update_fields=["restaurant_name", "logo_url"])
        self.restaurant.logo.name = "media/restaurant_logos/fallback-logo.png"
        self.restaurant.save(update_fields=["logo"])

        self.client.force_authenticate(user=None)
        response = self.client.get(
            "/api/brand-config/",
            {"restaurant_id": self.restaurant.id},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["restaurantName"], "Payment Settings Restaurant")
        self.assertEqual(
            response.json()["logoUrl"],
            "http://testserver/media/media/restaurant_logos/fallback-logo.png",
        )

    def test_public_config_can_resolve_restaurant_from_paid_order(self):
        device = Device.objects.create(
            table_name="T1",
            user=self.owner,
            restaurant=self.restaurant,
        )
        order = Order.objects.create(
            device=device,
            restaurant=self.restaurant,
            payment_status="paid",
        )
        self.config.instagram_url = "https://instagram.com/configured-restaurant"
        self.config.save(update_fields=["instagram_url"])
        self.restaurant.google_review_url = "https://g.page/r/configured-restaurant/review"
        self.restaurant.save(update_fields=["google_review_url"])

        self.client.force_authenticate(user=None)
        response = self.client.get(
            "/api/brand-config/",
            {"order_id": order.id},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["restaurantId"], self.restaurant.id)
        self.assertEqual(response.json()["restaurantName"], "Configured Restaurant")
        self.assertEqual(
            response.json()["googleReviewUrl"],
            "https://g.page/r/configured-restaurant/review",
        )
        self.assertEqual(
            response.json()["instagramUrl"],
            "https://instagram.com/configured-restaurant",
        )

    def test_public_config_does_not_resolve_an_unpaid_order(self):
        device = Device.objects.create(
            table_name="T2",
            user=self.owner,
            restaurant=self.restaurant,
        )
        order = Order.objects.create(
            device=device,
            restaurant=self.restaurant,
            payment_status="unpaid",
        )

        self.client.force_authenticate(user=None)
        response = self.client.get(
            "/api/brand-config/",
            {"order_id": order.id},
        )

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["restaurantId"])
        self.assertEqual(response.json()["restaurantName"], "My Restaurant")


class NewRestaurantMenuIsolationTests(TestCase):
    def setUp(self):
        self.existing_owner = User.objects.create_user(
            email="existing-menu-owner@example.com",
            username="Existing Menu Owner",
            password="test-password",
            role="owner",
        )
        self.existing_restaurant = Restaurant.objects.create(
            resturent_name="Existing Menu Restaurant",
            location="Dubai",
            phone_number="+971500001235",
            owner=self.existing_owner,
        )
        self.existing_category = Category.objects.create(
            restaurant=self.existing_restaurant,
            Category_name="Mains",
            slug="mains",
        )
        self.existing_subcategory = Category.objects.create(
            restaurant=self.existing_restaurant,
            Category_name="Burgers",
            slug="burgers",
            parent_category=self.existing_category,
        )
        Item.objects.create(
            item_name="House Burger",
            price="42.00",
            description="Restaurant-specific test item",
            slug="house-burger",
            category=self.existing_category,
            sub_category=self.existing_subcategory,
            restaurant=self.existing_restaurant,
        )
        self.client = APIClient()

    def register_new_restaurant(self):
        response = self.client.post(
            "/owners/register/",
            {
                "email": "empty-menu-owner@example.com",
                "password": "test-password",
                "username": "Empty Menu Owner",
                "resturent_name": "Empty Menu Restaurant",
                "location": "Dubai",
                "phone_number": "+971500009999",
                "region": "UAE",
                "country": "UAE",
                "city": "Dubai",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.json())
        owner = User.objects.get(email="empty-menu-owner@example.com")
        return owner, owner.restaurants.get()

    def test_registration_creates_no_categories_subcategories_or_items(self):
        _, restaurant = self.register_new_restaurant()

        self.assertFalse(Category.objects.filter(restaurant=restaurant).exists())
        self.assertFalse(
            Category.objects.filter(restaurant=restaurant, level__gt=0).exists()
        )
        self.assertFalse(Item.objects.filter(restaurant=restaurant).exists())

    def test_super_admin_registration_creates_an_empty_menu(self):
        super_admin = User.objects.create_user(
            email="platform-admin@example.com",
            username="Platform Admin",
            password="test-password",
            role="admin",
            is_staff=True,
            is_superuser=True,
        )
        self.client.force_authenticate(super_admin)
        response = self.client.post(
            "/owners/registered-restaurants/",
            {
                "owner_name": "Admin Created Owner",
                "email": "admin-created-owner@example.com",
                "password": "test-password",
                "resturent_name": "Admin Created Restaurant",
                "location": "Dubai",
                "phone_number": "+971500009998",
                "has_bar": True,
                "bar_label": "Terrace Bar",
                "region": "UAE",
                "country": "UAE",
                "city": "Dubai",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.json())
        restaurant = Restaurant.objects.get(
            owner__email="admin-created-owner@example.com"
        )
        self.assertTrue(restaurant.has_bar)
        self.assertEqual(restaurant.bar_label, "Terrace Bar")
        self.assertFalse(Category.objects.filter(restaurant=restaurant).exists())
        self.assertFalse(Item.objects.filter(restaurant=restaurant).exists())

    def test_super_admin_restaurant_address_update_is_persisted_and_returned(self):
        self.client.force_authenticate(User.objects.create_user(
            username="platform", email="platform@example.com", password="test-password",
            role="admin", is_staff=True, is_superuser=True,
        ))
        owner = User.objects.create_user(
            email="address-owner@example.com",
            username="Address Owner",
            password="test-password",
            role="owner",
        )
        restaurant = Restaurant.objects.create(
            resturent_name="Address Restaurant",
            location="Old Address",
            phone_number="+971500009997",
            owner=owner,
        )

        response = self.client.patch(
            f"/owners/registered-restaurants/{restaurant.id}/",
            {"location": "New Address, Level 2"},
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.json())
        restaurant.refresh_from_db()
        self.assertEqual(restaurant.location, "New Address, Level 2")

        response = self.client.get("/owners/registered-restaurants/")
        self.assertEqual(response.status_code, 200, response.json())
        payload = next(item for item in response.json() if item["id"] == str(restaurant.id))
        self.assertEqual(payload["location"], "New Address, Level 2")

    def test_new_owner_menu_endpoints_do_not_return_another_restaurants_menu(self):
        owner, _ = self.register_new_restaurant()
        self.client.force_authenticate(owner)

        categories_response = self.client.get("/owners/categories/")
        subcategories_response = self.client.get("/owners/sub-categories/")
        items_response = self.client.get("/owners/items/")

        self.assertEqual(categories_response.status_code, 200)
        self.assertEqual(categories_response.json(), [])
        self.assertEqual(subcategories_response.status_code, 200)
        self.assertEqual(subcategories_response.json(), [])
        self.assertEqual(items_response.status_code, 200)
        items_payload = items_response.json()
        if isinstance(items_payload, dict):
            self.assertEqual(items_payload.get("count"), 0)
            self.assertEqual(items_payload.get("results"), [])
        else:
            self.assertEqual(items_payload, [])

    def test_super_admin_can_toggle_bar_and_manager_can_read_it(self):
        restaurant = self.existing_restaurant
        path = f"/owners/registered-restaurants/{restaurant.pk}/"
        self.assertFalse(restaurant.has_bar)
        self.client.force_authenticate(self.existing_owner)
        self.assertEqual(self.client.patch(path, {"hasBar": True}, format="json").status_code, 403)

        admin = User.objects.create_user(
            username="bar-test-admin", email="bar-admin@example.com", role="admin", is_staff=True, is_superuser=True,
        )
        self.client.force_authenticate(admin)
        invalid = self.client.patch(path, {"hasBar": "maybe"}, format="json")
        self.assertEqual(invalid.status_code, 400, invalid.data)
        invalid_label = self.client.patch(path, {"hasBar": True, "barLabel": "  "}, format="json")
        self.assertEqual(invalid_label.status_code, 400, invalid_label.data)
        restaurant.refresh_from_db()
        self.assertFalse(restaurant.has_bar)
        enabled = self.client.patch(path, {"hasBar": True, "barLabel": "  Cocktail Bar  "}, format="json")
        self.assertEqual(enabled.status_code, 200, enabled.data)
        self.assertIs(enabled.data["hasBar"], True)
        self.assertEqual(enabled.data["barLabel"], "Cocktail Bar")
        self.client.patch(path, {"location": "Updated location"}, format="json")
        restaurant.refresh_from_db()
        self.assertTrue(restaurant.has_bar)

        manager = User.objects.create_user(username="bar-test-manager", email="bar-manager@example.com", role="manager")
        ChefStaff.objects.create(restaurant=restaurant, user=manager, action="active")
        self.client.force_authenticate(manager)
        settings = self.client.get(f"/owners/restaurant-settings/?restaurant_id={restaurant.pk}")
        self.assertEqual(settings.data["id"], restaurant.pk)
        self.assertIs(settings.data["has_bar"], True)
        self.assertEqual(settings.data["service_stations"], [{"id": "bar", "label": "Cocktail Bar"}])

        self.client.force_authenticate(admin)
        disabled = self.client.patch(path, {"has_bar": False}, format="json")
        self.assertEqual(disabled.status_code, 200, disabled.data)
        self.assertIs(disabled.data["hasBar"], False)
        self.assertEqual(disabled.data["barLabel"], "Cocktail Bar")
        self.client.force_authenticate(manager)
        self.assertEqual(self.client.get(f"/owners/restaurant-settings/?restaurant_id={restaurant.pk}").data["service_stations"], [])

    def test_manager_can_add_and_edit_bar_items_only_when_enabled(self):
        restaurant = self.existing_restaurant
        manager = User.objects.create_user(username="catalog-test-manager", email="catalog-manager@example.com", role="manager")
        ChefStaff.objects.create(restaurant=restaurant, user=manager, action="active")
        self.client.force_authenticate(manager)
        scope = f"?restaurant_id={restaurant.pk}"
        category_data = {"Category_name": "Cocktails", "menu_section": "bar"}

        disabled_category = self.client.post(f"/owners/categories/{scope}", category_data, format="json")
        self.assertEqual(disabled_category.status_code, 400, disabled_category.data)

        Restaurant.objects.filter(pk=restaurant.pk).update(has_bar=True)
        category = self.client.post(f"/owners/categories/{scope}", category_data, format="json")
        self.assertEqual(category.status_code, 201, category.data)
        category_id = category.data["id"]
        subcategory = self.client.post(f"/owners/sub-categories/{scope}", {
            "Category_name": "Classics", "parent_category": category_id,
        }, format="json")
        self.assertEqual(subcategory.status_code, 201, subcategory.data)

        item_data = {
            "item_name": "House cocktail", "description": "Synthetic test item", "price": "24.00",
            "category": category_id, "sub_category": subcategory.data["id"],
        }
        item = self.client.post(f"/owners/items/{scope}", item_data, format="json")
        self.assertEqual(item.status_code, 201, item.data)
        self.assertEqual(item.data["menu_section"], "bar")
        self.assertEqual(item.data["restaurant"], restaurant.pk)
        item_path = f"/owners/items/{item.data['id']}/"
        edited = self.client.patch(item_path, {"price": "25.00"}, format="json")
        self.assertEqual(edited.status_code, 200, edited.data)
        self.assertEqual(edited.data["price"], "25.00")

        Restaurant.objects.filter(pk=restaurant.pk).update(has_bar=False)
        listed = self.client.get(f"/owners/items/{scope}").data["results"]
        self.assertEqual([row["menu_section"] for row in listed], ["menu"])
        self.assertEqual(self.client.get(item_path).status_code, 404)
        self.assertEqual(self.client.post(f"/owners/items/{scope}", item_data, format="json").status_code, 400)

        Restaurant.objects.filter(pk=restaurant.pk).update(has_bar=True)
        restored = self.client.get(item_path)
        self.assertEqual(restored.status_code, 200, restored.data)
        self.assertEqual(restored.data["price"], "25.00")

    def test_table_service_item_destination_and_sold_out_are_independent(self):
        restaurant = self.existing_restaurant
        self.client.force_authenticate(self.existing_owner)
        scope = f"?restaurant_id={restaurant.pk}&catalog_mode=table-service"
        data = {
            "item_name": "House spritz", "category": self.existing_category.pk, "price": "32.00",
            "station_id": "bar", "is_alcoholic": True, "double_upgrade_price": "12.50",
        }
        invalid = self.client.post(f"/owners/items/{scope}", data, format="json")
        self.assertEqual(invalid.status_code, 400, invalid.data)
        self.assertIn("station_id", invalid.data)

        Restaurant.objects.filter(pk=restaurant.pk).update(has_bar=True)
        created = self.client.post(f"/owners/items/{scope}", data, format="json")
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(created.data["station_id"], "bar")
        self.assertEqual(created.data["menu_section"], "menu")
        self.assertEqual(created.data["description"], "")
        self.assertEqual(created.json()["option_groups"][0]["choices"], [
            {"id": "single", "label": "Single", "extraPrice": 0},
            {"id": "double", "label": "Double", "extraPrice": 12.50},
        ])

        path = f"/owners/items/{created.data['id']}/"
        sold_out = self.client.patch(f"{path}sold-out/{scope}", {"soldOut": True}, format="json")
        self.assertEqual(sold_out.status_code, 200, sold_out.data)
        self.assertTrue(sold_out.data["sold_out_today"])
        self.assertTrue(sold_out.data["availability"])
        Item.objects.filter(pk=created.data["id"]).update(sold_out_on=restaurant.service_date() - timedelta(days=1))
        self.assertFalse(self.client.get(f"{path}{scope}").data["sold_out_today"])

        moved = self.client.patch(f"{path}{scope}", {"station_id": "kitchen"}, format="json")
        self.assertEqual(moved.status_code, 200, moved.data)
        self.assertFalse(moved.data["is_alcoholic"])
        self.assertEqual(moved.data["double_upgrade_price"], "0.00")
        self.assertEqual(moved.data["option_groups"], [])

        other_owner, other_restaurant = self.register_new_restaurant()
        self.client.force_authenticate(other_owner)
        self.assertEqual(self.client.get(f"{path}?restaurant_id={other_restaurant.pk}").status_code, 404)
