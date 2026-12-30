import re

from .models import CustomerRestaurantLink


def phone_forms(phone):
    """The ways one number may have been saved, such as with or without the leading plus."""
    text = str(phone or '').strip()
    digits = re.sub(r'\D', '', text)
    return {text, digits, f'+{digits}'} if digits else set()


def saved_allergies(restaurant, phones):
    """Allergies and dietary needs saved on the guests' CRM profiles at this restaurant, by phone as given."""
    forms = {phone: phone_forms(phone) for phone in phones}
    wanted = set().union(*forms.values())
    if not wanted:
        return {}
    saved = dict(CustomerRestaurantLink.objects.filter(
        restaurant=restaurant, customer__phone__in=wanted,
    ).exclude(dietary='').values_list('customer__phone', 'dietary'))
    found = {}
    for phone, options in forms.items():
        text = next((saved[option].strip() for option in sorted(options) if option in saved), '')
        if text:
            found[phone] = text
    return found
