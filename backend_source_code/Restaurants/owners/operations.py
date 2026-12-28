import os
import re
from calendar import monthrange
from datetime import date, timedelta
from zoneinfo import ZoneInfo
from django.db import transaction
from django.db.models import Count
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.constants import WORKING_STAFF_ACTIONS
from accounts.models import ChefStaff, User
from accounts.permissions import IsOwnerRole, IsSuperAdmin
from category.models import Category
from order.models import UpsellSetting
from order.service_orders import ServiceConflict
from restaurant.inventory_models import InventorySettings
from restaurant.inventory_access import licence_active, plan_includes, settings_for, sync_tracking, trial_active
from restaurant.inventory_tracking import health
from restaurant.models import (AdministrationEvent, BrandConfig, LocationGroup, OperationsLicence,
                               OperationsPackage, PlatformContact, Restaurant)
from restaurant.region_config import SUPPORTED_REGIONS, resolve_region_defaults


TRIAL_DAYS = 90


def managed(user):
    if user.role == 'owner':
        return Restaurant.objects.filter(owner=user)
    assignments = ChefStaff.objects.filter(user=user, action__in=WORKING_STAFF_ACTIONS)
    return Restaurant.objects.filter(pk__in=assignments.values('restaurant_id'))


def validate(schema, request):
    form = schema(data=request.data)
    form.is_valid(raise_exception=True)
    return form.validated_data


def term_end(start, months):
    year, month = divmod(start.month - 1 + months, 12)
    year += start.year
    if year > 9999:
        raise ValidationError('Start date is too far in the future.')
    return date(year, month + 1, min(start.day, monthrange(year, month + 1)[1]))


def licence_data(location):
    licence = getattr(location, 'operations_licence', None)
    today = location.service_date()
    policy = getattr(location, 'inventory_settings', None) or InventorySettings(restaurant=location)
    includes = plan_includes(location)
    trial = trial_active(location)
    if licence:
        start, end, term = licence.start, licence.end, licence.term
    else:
        zone = timezone.get_current_timezone()
        try:
            zone = ZoneInfo(location.timezone)
        except (ValueError, KeyError):
            pass
        start = timezone.localdate(location.subscription_start, timezone=zone)
        end = timezone.localdate(location.subscription_end, timezone=zone) if location.subscription_end else None
        term = 12
    status = ('unassigned' if not end else 'expired' if end < today else
              'expiring_soon' if end <= today + timedelta(days=30) else 'active')
    return dict(id=location.pk, name=location.resturent_name, region=location.region,
                package=licence.package_id if licence else 'Growth' if location.plan in {'pro', 'enterprise'} else 'Starter', start=start, end=end,
                term=term, status=status, currency=location.currency, today=today,
                amount=str(licence.amount) if licence else '0.00', due=licence.due if licence else None,
                frequency=licence.frequency if licence else 'monthly',
                overdue=bool(licence and licence.amount and licence.due and licence.due < today),
                includesInventory=includes, inventory=(includes or trial) and policy.enabled, trial=trial,
                trialEndsOn=policy.trial_ends_on, trialReason=policy.trial_reason,
                tracking=policy.tracking_status, trackingStartedAt=policy.tracking_started_at)


def module_record(location):
    """What the audit log keeps about a plan and its Inventory and Recipes switch."""
    row, policy = licence_data(location), settings_for(location)
    return {'package': row['package'], 'start': str(row['start']), 'end': str(row['end'] or ''), 'amount': row['amount'],
            'frequency': row['frequency'], 'inventory': row['inventory'],
            'trial': str(row['trialEndsOn'] or ''), 'trial_reason': row['trialReason'], 'tracking': policy.tracking_status}


class PriceInput(serializers.Serializer):
    monthly = serializers.DecimalField(11, 2, min_value=0)
    yearlyPerMonth = serializers.DecimalField(11, 2, min_value=0)
    setupHardware = serializers.DecimalField(11, 2, min_value=0)


class PackageInput(serializers.Serializer):
    name = serializers.CharField(max_length=60)
    description = serializers.CharField(max_length=250)
    prices = serializers.DictField(child=PriceInput())

    def validate_prices(self, values):
        if set(values) != {'UAE', 'UK', 'Ireland'}:
            raise ValidationError('Enter prices for all three markets.')
        return {region: {k: str(v) for k, v in amounts.items()} for region, amounts in values.items()}


class LicenceInput(serializers.Serializer):
    package = serializers.ChoiceField(choices=['Starter', 'Growth'])
    start = serializers.DateField()
    end = serializers.DateField(allow_null=True, required=False)
    term = serializers.ChoiceField(choices=[6, 12, 24])
    due = serializers.DateField(allow_null=True)
    amount = serializers.DecimalField(11, 2, min_value=0)
    frequency = serializers.ChoiceField(choices=['monthly', 'quarterly', 'annual', 'one_time'])
    # One switch for the Inventory and Recipes module. Left out, it follows the plan.
    inventory = serializers.BooleanField(required=False)


class TrialInput(serializers.Serializer):
    # Leave the end date empty to stop a running trial.
    end = serializers.DateField(allow_null=True)
    reason = serializers.CharField(min_length=3, max_length=300)


class GroupInput(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    color = serializers.RegexField(r'^#[0-9a-fA-F]{6}$', required=False)
    tagline = serializers.CharField(max_length=180, allow_blank=True, required=False)
    enabled = serializers.BooleanField(required=False)


def configure_group(owner, user, data):
    group, _ = LocationGroup.objects.update_or_create(owner=owner, defaults=data)
    AdministrationEvent.objects.create(actor=user, group=group, action='Group settings updated')
    return group


def contact_data():
    number = PlatformContact.objects.filter(pk=1).values_list('whatsapp_number', flat=True).first() or ''
    fallback = re.sub(r'[+\s()-]', '', os.getenv('TABLE_SERVICE_WHATSAPP_NUMBER', ''))
    return dict(whatsappNumber=number, effectiveWhatsappNumber=number or (
        fallback if re.fullmatch(r'[1-9][0-9]{6,14}', fallback) else ''))


class Contact(APIView):
    authentication_classes = []
    permission_classes = []

    def get(self, request):
        number = contact_data()['effectiveWhatsappNumber']
        return Response({'whatsappUrl': f'https://wa.me/{number}' if number else None},
                        headers={'Cache-Control': 'no-store'})


class Administration(APIView):
    permission_classes = [IsAuthenticated, IsSuperAdmin]

    def get(self, request):
        owners = User.objects.filter(role='owner', is_active=True).select_related('location_group').annotate(
            count=Count('restaurants')).order_by('email')
        groups = []
        for owner in owners:
            group = getattr(owner, 'location_group', None)
            groups.append(dict(id=owner.pk, email=owner.email, name=group.name if group else '',
                               enabled=bool(group and group.enabled), count=owner.count))
        return Response(dict(
            contact=contact_data(),
            packages=list(OperationsPackage.objects.order_by('-key').values(
                'key', 'name', 'description', 'prices', 'includes_inventory')),
            licences=[dict(licence_data(row), city=row.city, phone=row.phone_number, location=row.location,
                           createdAt=row.created_at, accountStatus=row.status, tableCount=row.table_count,
                           qrCodes=row.qr_codes, paymentProcessor=row.payment_processor)
                      for row in Restaurant.objects.select_related(
                'operations_licence__package', 'inventory_settings').order_by('resturent_name', 'pk')],
            groups=groups, events=list(AdministrationEvent.objects.order_by('-pk').values(
                'action', 'actor__email', 'restaurant__resturent_name', 'created_at', 'before', 'after')[:50]),
        ))

    @transaction.atomic
    def put(self, request, section, key):
        if section == 'settings' and key == 'contact':
            value = serializers.CharField(allow_blank=True, max_length=40).run_validation(request.data.get('whatsappNumber'))
            number = re.sub(r'[+\s()-]', '', value)
            if number and not re.fullmatch(r'[1-9][0-9]{6,14}', number):
                raise ValidationError('Enter a WhatsApp number with country code, using 7–15 digits.')
            PlatformContact.objects.update_or_create(pk=1, defaults={'whatsapp_number': number})
            AdministrationEvent.objects.create(actor=request.user, action='Platform support contact updated')
        elif section == 'packages':
            package = get_object_or_404(OperationsPackage.objects.select_for_update(), pk=key)
            data = validate(PackageInput, request)
            before = {name: getattr(package, name) for name in data}
            for name, value in data.items():
                setattr(package, name, value)
            package.save()
            AdministrationEvent.objects.create(actor=request.user, action=f'{key} pricing and details saved', before=before, after=data)
        elif section == 'licences' and key.isdigit():
            location = get_object_or_404(Restaurant.objects.select_for_update(), pk=key)
            # Record a licence that had already lapsed before the new terms replace it.
            sync_tracking(location)
            before = module_record(location)
            data = validate(LicenceInput, request)
            data['end'] = data.get('end') or term_end(data['start'], data['term'])
            if data['end'] < data['start']:
                raise ValidationError('Licence end cannot precede its start.')
            data['package_id'] = data.pop('package')
            includes = OperationsPackage.objects.get(pk=data['package_id']).includes_inventory
            trial = not includes and trial_active(location)
            enabled = data.pop('inventory', includes or (trial and settings_for(location).enabled))
            if enabled and not includes and not trial:
                raise ValidationError('Inventory and Recipes: Not in this plan.')
            InventorySettings.objects.update_or_create(restaurant=location, defaults={
                'enabled': enabled,
                # A plan with the module replaces a trial. A later downgrade must not revive its dates.
                **({'trial_ends_on': None, 'trial_reason': ''} if includes else {}),
            })
            OperationsLicence.objects.update_or_create(restaurant=location, defaults=data)
            location = Restaurant.objects.get(pk=location.pk)
            sync_tracking(location)
            after = module_record(location)
            AdministrationEvent.objects.create(actor=request.user, restaurant=location,
                action=f"{data['package_id']} licence saved through {data['end']}", before=before, after=after)
        elif section == 'trials' and key.isdigit():
            self.save_trial(request, get_object_or_404(Restaurant.objects.select_for_update(), pk=key))
        elif section == 'groups' and key.isdigit():
            owner = get_object_or_404(User.objects.select_for_update(), role='owner', pk=key, is_active=True)
            configure_group(owner, request.user, validate(GroupInput, request))
        else:
            raise ValidationError('Unknown administration record.')
        return Response({'saved': True})

    def save_trial(self, request, location):
        """Give a plan without Inventory and Recipes the module until a date, or stop that early."""
        data = validate(TrialInput, request)
        sync_tracking(location)
        if plan_includes(location):
            raise ValidationError('This plan already includes Inventory and Recipes.')
        end, today = data['end'], location.service_date()
        if end is None and not trial_active(location):
            raise ValidationError('There is no running trial to end.')
        if end is not None:
            if not licence_active(location):
                raise ValidationError('Renew the licence before giving a trial.')
            if end < today or end > today + timedelta(days=TRIAL_DAYS):
                raise ValidationError(f'Choose an end date within the next {TRIAL_DAYS} days.')
            licence_ends = licence_data(location)['end']
            if licence_ends and end > licence_ends:
                raise ValidationError('The trial cannot run past the licence end date.')
        before = module_record(location)
        InventorySettings.objects.update_or_create(restaurant=location, defaults={
            'trial_ends_on': end, 'trial_reason': data['reason'] if end else '', 'enabled': end is not None})
        location = Restaurant.objects.get(pk=location.pk)
        sync_tracking(location)
        AdministrationEvent.objects.create(
            actor=request.user, restaurant=location, before=before, after={**module_record(location), 'note': data['reason']},
            action=f'Inventory and Recipes trial until {end}' if end else 'Inventory and Recipes trial ended')


class InventoryHealth(APIView):
    """Stock accuracy of every restaurant whose plan includes Inventory and Recipes."""
    permission_classes = [IsAuthenticated, IsSuperAdmin]

    def get(self, request):
        rows = Restaurant.objects.select_related('operations_licence__package').order_by('resturent_name', 'pk')
        return Response([health(row) for row in rows if plan_includes(row) or trial_active(row)], headers={'Cache-Control': 'no-store'})


class LocationInput(serializers.Serializer):
    name = serializers.CharField(source='resturent_name', max_length=120)
    address = serializers.CharField(source='location', max_length=250)
    phone = serializers.RegexField(r'^\+?[0-9]{7,18}$', source='phone_number')
    region = serializers.ChoiceField(choices=SUPPORTED_REGIONS)
    mode = serializers.ChoiceField(source='ordering_mode', choices=Restaurant.OrderingMode.choices)


class GroupWorkspace(APIView):
    permission_classes = [IsAuthenticated, IsOwnerRole]

    def get(self, request):
        user = request.user
        group = LocationGroup.objects.filter(owner=user).first() if user.role == 'owner' else None
        enabled = bool(group and group.enabled)
        locations = managed(user).select_related('operations_licence', 'inventory_settings').order_by('pk')
        members = ChefStaff.objects.filter(restaurant__in=locations).select_related('user', 'restaurant')
        return Response(dict(
            enabled=enabled, name=group.name if enabled else 'My locations',
            color=group.color if enabled else '#0055FE', tagline=group.tagline if enabled else '',
            locations=[dict(licence_data(row), address=row.location, phone=row.phone_number,
                            mode=row.ordering_mode, state=row.status) for row in locations],
            staff=[dict(id=row.pk, name=row.user.username, role=row.user.role, location=row.restaurant.resturent_name,
                        active=row.action in WORKING_STAFF_ACTIONS and row.user.is_active) for row in members] if enabled else [],
            activity=list(AdministrationEvent.objects.filter(group=group).order_by('-pk').values(
                'action', 'created_at', 'restaurant__resturent_name')[:100]) if enabled else [],
        ))

    def write_group(self, request):
        if request.user.role != 'owner':
            raise PermissionDenied('Group owner access required.')
        group = LocationGroup.objects.select_for_update().filter(owner=request.user, enabled=True).first()
        if not group:
            raise PermissionDenied('Ask Super Admin to enable multi-location access.')
        return group

    @transaction.atomic
    def patch(self, request, pk=None):
        group = self.write_group(request)
        if pk is None:
            data = validate(GroupInput, request)
            data.pop('enabled', None)
            configure_group(request.user, request.user, data)
            return Response({'saved': True})
        location = get_object_or_404(managed(request.user).select_for_update(), pk=pk)
        data = validate(LocationInput, request)
        if data['region'] != location.region:
            raise ValidationError('The region of an existing location cannot change.')
        if Restaurant.objects.exclude(pk=pk).filter(phone_number=data['phone_number']).exists():
            raise ValidationError('Phone number already in use.')
        old_name = location.resturent_name
        for field, value in data.items():
            setattr(location, field, value)
        location.save(update_fields=[*data, 'updated_at'])
        BrandConfig.objects.filter(restaurant=location, restaurant_name=old_name).update(restaurant_name=location.resturent_name)
        AdministrationEvent.objects.create(actor=request.user, group=group, restaurant=location, action='Location updated')
        return Response({'id': location.pk})

    @transaction.atomic
    def post(self, request):
        group = self.write_group(request)
        data = validate(LocationInput, request)
        if Restaurant.objects.filter(phone_number=data['phone_number']).exists():
            raise ValidationError('Phone number already in use.')
        region = resolve_region_defaults(data['region'])
        defaults = {key: region[key] for key in (
            'region', 'currency', 'timezone', 'country_code', 'default_payment_provider')}
        defaults['country'] = region['label']
        location = Restaurant.objects.create(owner=request.user, **{**defaults, **data})
        BrandConfig.objects.update_or_create(restaurant=location, defaults=dict(
            restaurant_name=location.resturent_name, primary_color=group.color, tagline=group.tagline))
        Category.objects.create(restaurant=location, Category_name='Menu', slug='menu')
        AdministrationEvent.objects.create(actor=request.user, group=group, restaurant=location, action='Location created')
        return Response({'id': location.pk}, status=201)

    @transaction.atomic
    def delete(self, request, pk):
        group = self.write_group(request)
        location = get_object_or_404(managed(request.user).select_for_update(), pk=pk)
        if not managed(request.user).exclude(pk=pk).exists():
            raise ServiceConflict('Keep at least one location.')
        if (location.categories.exclude(Category_name='Menu').exists() or
                location.categories.filter(items__isnull=False).exists() or
                ChefStaff.objects.filter(restaurant=location).exists() or
                not AdministrationEvent.objects.filter(group=group, restaurant=location, action='Location created').exists()):
            raise ServiceConflict('Only empty group-created locations can be removed.')
        # Guard every related record, including licences and inventory, before cascade deletion.
        if any(rel.related_model.objects.filter(**{rel.field.name: location}).exists()
               for rel in Restaurant._meta.related_objects
               if rel.related_model not in (Category, BrandConfig, AdministrationEvent, UpsellSetting)):
            raise ServiceConflict('This location has service history.')
        AdministrationEvent.objects.create(actor=request.user, group=group, action=f'Removed {location.resturent_name}')
        if UpsellSetting.objects.filter(restaurant=location).exists():
            upsell = location.upsell_setting
            defaults = UpsellSetting()
            if any(getattr(upsell, f.name) != getattr(defaults, f.name) for f in UpsellSetting._meta.fields
                   if f.name not in ('id', 'restaurant', 'updated_at', 'created_at')):
                raise ServiceConflict('This location has customised upsell settings.')
        location.delete()
        return Response(status=204)


class GroupTeam(GroupWorkspace):
    @transaction.atomic
    def unavailable(self, request, **kwargs):
        self.write_group(request)
        raise ServiceConflict('A verified account invitation is required to change the group team.')

    post = patch = delete = unavailable
