"""One complete, made-up restaurant.

Used by the server tests that sweep every page and by the browser tests
(`manage.py seed_e2e`), so both check the app against the same data.
"""
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

from django.contrib.auth.hashers import make_password
from django.utils import timezone

from accounts.models import ChefStaff, User
from category.models import Category
from customer.models import Customer, CustomerRestaurantLink, Lead
from device.models import Device, GuestSession, Reservation
from item.models import Item
from message.models import ChatMessage, TableMessage
from order.models import Order, OrderItem, QrStationTicket
from restaurant.models import BrandConfig, BusinessDay, Restaurant
from review.models import Review

PASSWORD = "synthetic-pass-4821"
PASSCODE = "815902"
TEAM_ROLES = ("manager", "staff", "chef", "bartender", "cashier")


def build_restaurant(label="demo", phone="+971500100001", with_history=True):
    """Create a restaurant with a full team, menu and tables, and optionally past activity."""
    password = make_password(PASSWORD)

    def user(role, **extra):
        return User.objects.create(
            username=f"{label} {role}", email=f"{role}@{label}.test", role=role, password=password, **extra
        )

    owner = user("owner")
    restaurant = Restaurant.objects.create(
        owner=owner, resturent_name=f"{label.title()} House", location="Dubai", city="Dubai", country="UAE",
        phone_number=phone, ordering_mode="both", has_bar=True, plan="enterprise",
        package="Growth", table_count=20, qr_codes=20,
    )
    BrandConfig.objects.create(restaurant=restaurant, restaurant_name=restaurant.resturent_name)
    day = BusinessDay.objects.create(restaurant=restaurant)

    team = {"owner": owner}
    for role in TEAM_ROLES:
        team[role] = user(role)
        ChefStaff.objects.create(
            restaurant=restaurant, user=team[role], action="active",
            till_passcode=make_password(PASSCODE) if role == "cashier" else "",
        )

    tables = [
        Device.objects.create(
            restaurant=restaurant, user=owner, table_name=f"Table {number}", table_number=str(number), region="Main",
        )
        for number in range(1, 7)
    ]
    mains = Category.objects.create(restaurant=restaurant, Category_name="Mains", category_type="main")
    drinks = Category.objects.create(
        restaurant=restaurant, Category_name="Drinks", category_type="drink", menu_section="bar"
    )
    menu = {
        name: Item.objects.create(
            restaurant=restaurant, category=category, item_name=name, price=Decimal(price),
            description=f"{name} for testing", station_id=station,
        )
        for name, category, price, station in (
            ("Truffle Pasta", mains, "40.00", "kitchen"),
            ("Grilled Salmon", mains, "60.00", "kitchen"),
            ("Mint Lemonade", drinks, "20.00", "bar"),
        )
    }
    demo = SimpleNamespace(
        restaurant=restaurant, owner=owner, team=team, tables=tables, day=day,
        mains=mains, drinks=drinks, menu=menu, session=None, order=None,
    )
    if with_history:
        _add_history(demo, label)
    return demo


def _add_history(demo, label):
    restaurant, table = demo.restaurant, demo.tables[0]
    now = timezone.now()
    demo.session = GuestSession.objects.create(device=table, session_token=f"{label}-guest-token")
    demo.order = Order.objects.create(
        restaurant=restaurant, device=table, guest_session=demo.session, business_day=demo.day, total_price=100,
    )
    for name, quantity in (("Truffle Pasta", 2), ("Mint Lemonade", 1)):
        item = demo.menu[name]
        OrderItem.objects.create(
            order=demo.order, item=item, quantity=quantity, price=item.price, station_id=item.station_id,
            item_name_snapshot=name,
        )
        QrStationTicket.objects.create(order=demo.order, station_id=item.station_id)
    demo.reviewed_order = Order.objects.create(
        restaurant=restaurant, device=table, guest_session=demo.session, business_day=demo.day,
        total_price=60, status="completed", payment_status="paid", amount_paid=60, paid_at=now,
    )
    demo.review = Review.objects.create(
        order=demo.reviewed_order, device=table, name="Sam", guest_no=2, rating=4, comment="Lovely evening",
    )
    demo.message = ChatMessage.objects.create(
        sender=demo.owner, device=table, restaurant=restaurant, business_day=demo.day,
        guest_session=demo.session, message=f"Secret note for {label}", is_from_device=True,
    )
    demo.table_message = TableMessage.objects.create(
        restaurant=restaurant, device=table, table_number=1, table_name=table.table_name,
        type="call_waiter", message=f"Water please {label}",
    )
    demo.reservation = Reservation.objects.create(
        restaurant=restaurant, device=demo.tables[1], customer_name=f"Guest of {label}", guest_no=2,
        cell_number="0501112222", reservation_time=now + timedelta(hours=6), status="confirmed",
    )
    demo.customer = Customer.objects.create(
        restaurant=restaurant, name=f"Customer of {label}", phone=f"+97155{uuid4().int % 10**7:07d}",
    )
    CustomerRestaurantLink.objects.create(customer=demo.customer, restaurant=restaurant)
    demo.lead = Lead.objects.create(restaurant=restaurant, name=f"Lead of {label}", phone="0509998888")
