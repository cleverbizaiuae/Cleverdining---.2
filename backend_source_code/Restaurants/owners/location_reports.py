import csv
from datetime import datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.db.models import Count, Sum
from django.http import HttpResponse
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.constants import WORKING_STAFF_ACTIONS
from accounts.models import ChefStaff
from accounts.permissions import IsOwnerRole
from order.models import Order
from order.service_models import ServiceTicket
from restaurant.models import Restaurant


class LocationReportInput(serializers.Serializer):
    start = serializers.DateField()
    end = serializers.DateField()
    locationId = serializers.IntegerField(min_value=1, required=False)

    def validate(self, data):
        days = (data['end'] - data['start']).days
        if not 0 <= days <= 365 or data['end'].year == 9999:
            raise ValidationError('Select an ordered date range of up to 366 days.')
        return data


class LocationPerformanceView(APIView):
    permission_classes = [IsAuthenticated, IsOwnerRole]

    def get(self, request):
        params = LocationReportInput(data=request.query_params)
        params.is_valid(raise_exception=True)
        data = params.validated_data
        if request.user.role == 'owner':
            locations = Restaurant.objects.filter(owner=request.user)
        else:
            assignments = ChefStaff.objects.filter(user=request.user, action__in=WORKING_STAFF_ACTIONS)
            locations = Restaurant.objects.filter(pk__in=assignments.values('restaurant_id'))
        if 'locationId' in data:
            locations = locations.filter(pk=data['locationId'])
        rows = [self.report(location, data['start'], data['end']) for location in locations.order_by('resturent_name', 'pk')]
        if request.query_params.get('download') == 'csv':
            return self.csv_report(rows)
        return Response(rows)

    def report(self, location, start, end):
        try:
            zone = ZoneInfo(location.timezone)
        except (ValueError, ZoneInfoNotFoundError):
            zone = ZoneInfo(location.region_settings['timezone'])
        lower = datetime.combine(start, time.min, tzinfo=zone)
        upper = datetime.combine(end + timedelta(days=1), time.min, tzinfo=zone)
        qr = Order.objects.filter(restaurant=location, created_time__gte=lower, created_time__lt=upper,
                                  amount_paid__gt=0).exclude(status='cancelled').aggregate(paid=Sum('amount_paid'), orders=Count('pk'))
        service = ServiceTicket.objects.filter(restaurant=location, created_at__gte=lower, created_at__lt=upper,
                                              paid_amount__gt=0).exclude(status='cancelled').aggregate(
            paid=Sum('paid_amount'), orders=Count('group_id', distinct=True),
        )
        staff = ChefStaff.objects.filter(restaurant=location, action__in=WORKING_STAFF_ACTIONS, user__is_active=True).values('user').distinct().count()
        return {'id': location.pk, 'name': location.resturent_name, 'currency': location.currency,
                'paid': str(((qr['paid'] or Decimal(0)) + (service['paid'] or Decimal(0))).quantize(Decimal('0.01'))),
                'orders': qr['orders'] + service['orders'], 'activeStaff': staff}

    def csv_report(self, rows):
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = 'attachment; filename="location-performance.csv"'
        response['Cache-Control'] = 'no-store'
        writer = csv.writer(response)
        writer.writerow(['Location', 'Currency', 'Recorded payments', 'Orders with payments', 'Active staff'])
        for row in rows:
            name = row['name']
            if name.lstrip().startswith(('=', '+', '-', '@')):
                name = "'" + name
            writer.writerow([name, row['currency'], row['paid'], row['orders'], row['activeStaff']])
        return response
