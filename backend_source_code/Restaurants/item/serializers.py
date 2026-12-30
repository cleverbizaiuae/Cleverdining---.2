from decimal import Decimal

from rest_framework import serializers
from django.utils.text import slugify
from category.models import Category
from .models import Item


class ItemSerializer(serializers.ModelSerializer):
    image1 = serializers.ImageField(required=False)
    video = serializers.FileField(required=False)
    category_name = serializers.CharField(source='category.Category_name', read_only=True)
    menu_section = serializers.CharField(source='category.menu_section', read_only=True)
    restaurant_name = serializers.CharField(source='restaurant.resturent_name', read_only=True)
    availability = serializers.BooleanField(required=False, default=True)
    sold_out_today = serializers.SerializerMethodField()
    option_groups = serializers.SerializerMethodField()
    allow_section_change = False

    class Meta:
        model = Item
        fields = [
            'id', 'item_name', 'price', 'description', 'slug', 'category', 'sub_category', 'restaurant',
            'category_name', 'menu_section', 'image1', 'availability', 'video', 'restaurant_name',
            'discount_percentage', 'tags', 'station_id', 'is_alcoholic', 'double_upgrade_price',
            'sold_out_today', 'sold_out_on', 'option_groups',
        ]
        read_only_fields = ['slug', 'restaurant', 'station_id', 'is_alcoholic', 'double_upgrade_price', 'sold_out_on']

    def get_sold_out_today(self, item):
        return item.sold_out_on is not None and item.sold_out_on == item.restaurant.service_date()

    def get_option_groups(self, item):
        if item.station_id != Item.Station.BAR or not item.is_alcoholic:
            return []
        return [{
            'id': 'serve',
            'name': 'Serve',
            'required': True,
            'choices': [
                {'id': 'single', 'label': 'Single', 'extraPrice': 0},
                {'id': 'double', 'label': 'Double', 'extraPrice': item.double_upgrade_price},
            ],
        }]

    def create(self, validated_data):
        restaurant = validated_data.get('restaurant')
        if restaurant is None:
            raise serializers.ValidationError({'restaurant': 'Select a restaurant before adding an item.'})
        validated_data.setdefault(
            'station_id', Item.Station.BAR if validated_data['category'].menu_section == Category.MenuSection.BAR else Item.Station.KITCHEN,
        )
        self.validate_catalog_assignment(validated_data, restaurant)
        validated_data['slug'] = slugify(validated_data['item_name'])
        if 'availability' not in validated_data:
            validated_data['availability'] = True
        return super().create(validated_data)

    def update(self, instance, validated_data):
        self.validate_catalog_assignment(validated_data, instance.restaurant, instance)
        return super().update(instance, validated_data)

    def validate_catalog_assignment(self, data, restaurant, item=None):
        category = data.get('category', item.category if item else None)
        if category.restaurant_id != restaurant.pk:
            raise serializers.ValidationError({'category': 'Select a category for this restaurant.'})
        if category.menu_section == Category.MenuSection.BAR and not restaurant.has_bar:
            raise serializers.ValidationError({'category': 'This restaurant does not have a bar.'})
        if item and not self.allow_section_change and category.menu_section != item.category.menu_section:
            raise serializers.ValidationError({'category': 'Select a category in the same menu section.'})
        if 'category' in data or 'sub_category' in data:
            subcategory = data.get('sub_category', item.sub_category if item else None)
            if subcategory and (subcategory.restaurant_id != restaurant.pk or subcategory.parent_category_id != category.pk):
                raise serializers.ValidationError({'sub_category': 'Select a sub-category of the selected category.'})


class TableServiceItemSerializer(ItemSerializer):
    image1 = serializers.ImageField(required=False, allow_null=True)
    station_id = serializers.ChoiceField(choices=Item.Station.choices, required=False)
    is_alcoholic = serializers.BooleanField(required=False)
    double_upgrade_price = serializers.DecimalField(
        max_digits=8, decimal_places=2, min_value=Decimal('0'), max_value=Decimal('100000'), required=False,
    )
    allow_section_change = True

    class Meta(ItemSerializer.Meta):
        extra_kwargs = {
            'item_name': {'max_length': 160},
            'description': {'required': False, 'allow_blank': True},
            'price': {'min_value': Decimal('0')},
            'discount_percentage': {'min_value': Decimal('0'), 'max_value': Decimal('100')},
        }

    def validate_image1(self, image):
        if image and (image.content_type not in {'image/jpeg', 'image/png', 'image/webp'} or image.size > 554_982):
            raise serializers.ValidationError('Use a prepared JPEG, PNG or WebP image under 555 KB.')
        return image

    def validate_catalog_assignment(self, data, restaurant, item=None):
        super().validate_catalog_assignment(data, restaurant, item)
        station = data.get('station_id', item.station_id if item else Item.Station.KITCHEN)
        if station == Item.Station.BAR and 'station_id' in data and not restaurant.has_bar:
            raise serializers.ValidationError({'station_id': 'This restaurant does not have a bar.'})

        alcoholic = data.get('is_alcoholic', item.is_alcoholic if item else False)
        if data.get('is_alcoholic') and station != Item.Station.BAR:
            raise serializers.ValidationError({'is_alcoholic': 'Only Bar items can be marked alcoholic.'})
        if station != Item.Station.BAR or not alcoholic:
            if 'station_id' in data or 'is_alcoholic' in data or 'double_upgrade_price' in data:
                data['is_alcoholic'] = False
                data['double_upgrade_price'] = Decimal('0')


