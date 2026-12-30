from decimal import Decimal

from django.db import transaction
from rest_framework import serializers
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response

from item.models import Item
from .inventory_api import InventoryView, cost, find, material_rows, number, text, validate
from .inventory_access import entitled, module_active
from .inventory_models import (
    InventoryMaterial, InventoryRecipe, InventoryRecipeAudit, InventoryRecipeLine, InventoryRecipeOption,
)
from .inventory_stock import CENT, ZERO, converted, recipe_cost


class StrictInput(serializers.Serializer):
    def to_internal_value(self, data):
        if isinstance(data, dict):
            unknown = data.keys() - self.fields.keys()
            if unknown:
                raise ValidationError({key: 'Unknown field.' for key in sorted(unknown)})
        return super().to_internal_value(data)


class IngredientInput(StrictInput):
    materialId = serializers.UUIDField(required=False, allow_null=True)
    name = text(180, required=False, allow_blank=True)
    quantity = text(80, required=False)
    quantityPerPortion = cost(max_value=Decimal('1000000000'), required=False, allow_null=True)
    unit = serializers.ChoiceField(choices=InventoryMaterial.Unit.choices, required=False, allow_blank=True)

    def validate(self, data):
        amount = data.get('quantityPerPortion')
        label = data.get('quantity', '')
        if data.get('materialId') and amount is None:
            # Earlier local clients sent the numeric amount as quantity.
            amount = self.fields['quantityPerPortion'].run_validation(label)
            label = ''
        if amount is not None and amount <= ZERO:
            raise ValidationError('Enter a positive amount for each ingredient.')
        if data.get('materialId') and not data.get('unit'):
            raise ValidationError('Choose a unit for the linked material.')
        if not data.get('materialId') and (not data.get('name') or not label):
            raise ValidationError('Enter the name and amount for the unlinked ingredient.')
        data['quantityPerPortion'] = amount
        data['quantity'] = label or format_amount(amount, data.get('unit', ''))
        return data


def format_amount(amount, unit):
    return f'{amount.normalize():f} {unit}'.strip() if amount is not None else ''


class OptionInput(StrictInput):
    """Amount added to one portion when this menu option is chosen. Negative removes some."""
    option = text(40)
    value = text(40)
    materialId = serializers.UUIDField()
    quantity = serializers.DecimalField(max_digits=14, decimal_places=4, min_value=Decimal('-1000000'), max_value=Decimal('1000000'))
    unit = serializers.ChoiceField(choices=InventoryMaterial.Unit.choices)

    def validate_quantity(self, value):
        if not value:
            raise ValidationError('Enter the extra amount for this option.')
        return value


class RecipeInput(StrictInput):
    name = text(120)
    category = text(80)
    portionSize = text(120)
    itemId = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    menuItemId = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    prepMinutes = serializers.IntegerField(min_value=0, max_value=1440, required=False)
    cookMinutes = serializers.IntegerField(min_value=0, max_value=1440, required=False)
    image = text(3000000, required=False)
    imageData = text(3000000, required=False)
    ingredients = IngredientInput(many=True, allow_empty=False, max_length=80)
    steps = serializers.ListField(child=text(2000), allow_empty=False, max_length=80)
    chefNote = text(2000, required=False, allow_blank=True)
    active = serializers.BooleanField(required=False)
    portions = serializers.IntegerField(min_value=1, max_value=1000, required=False)
    options = OptionInput(many=True, max_length=40, required=False)
    outputMaterialId = serializers.UUIDField(required=False, allow_null=True)
    outputQuantity = cost(required=False, allow_null=True)

    def validate(self, data):
        if 'menuItemId' in data:
            selected = data.pop('menuItemId')
            if 'itemId' in data and data['itemId'] != selected:
                raise ValidationError('Choose one menu item.')
            data['itemId'] = selected
        if 'imageData' in data:
            image = data.pop('imageData')
            if 'image' in data and data['image'] != image:
                raise ValidationError('Choose one recipe photo.')
            data['image'] = image
        image = data.get('image')
        if image is None and not self.partial:
            raise ValidationError({'imageData': 'Choose a recipe photo.'})
        if image is not None and not image.startswith((
            'data:image/png;base64,', 'data:image/jpeg;base64,', 'data:image/webp;base64,', '/media/', '/staff-menu/',
        )):
            raise ValidationError('Choose a PNG, JPEG, or WebP recipe photo.')
        return data


def audit_recipe(recipe, actor, action):
    InventoryRecipeAudit.objects.create(
        restaurant=recipe.restaurant, recipe_id=recipe.pk, actor=actor, action=action,
        recipe_name=recipe.name, menu_item_id=recipe.item_id,
    )


class RecipeLibraryView(InventoryView):
    resource = 'recipe-library'

    def recipes(self):
        return InventoryRecipe.objects.filter(restaurant=self.restaurant).prefetch_related(
            'ingredients__material', 'options__material').select_related('item', 'output_material')

    def render(self, recipes):
        data = []
        for recipe in recipes:
            ingredients = list(recipe.ingredients.all())
            item = recipe.item
            row = {'id': recipe.pk, 'restaurantId': recipe.restaurant_id,
                   'name': recipe.name, 'category': recipe.category, 'portionSize': recipe.portion_size,
                   'image': recipe.image, 'imageData': recipe.image, 'itemId': recipe.item_id, 'menuItemId': recipe.item_id,
                   'itemName': item.item_name if item else '',
                   'prepMinutes': recipe.prep_minutes, 'cookMinutes': recipe.cook_minutes, 'steps': recipe.steps,
                   'active': recipe.active, 'portions': recipe.portions, 'changedAt': recipe.updated_at,
                   'outputMaterialId': recipe.output_material_id, 'outputQuantity': number(recipe.output_quantity),
                   'outputMaterial': recipe.output_material.name if recipe.output_material else '',
                   'outputUnit': recipe.output_material.unit if recipe.output_material else '',
                   'options': [{'option': line.option, 'value': line.value, 'materialId': line.material_id, 'name': line.material.name,
                                'quantity': number(line.quantity), 'unit': line.unit} for line in recipe.options.all()],
                   'chefNote': recipe.chef_note, 'ingredients': [
                       {'materialId': line.material_id, 'name': line.material.name if line.material else line.name,
                        'quantity': line.display_quantity or format_amount(line.quantity, line.unit),
                        'quantityPerPortion': number(line.quantity), 'unit': line.unit} for line in ingredients
                   ]}
            amount = recipe_cost((line.quantity, line.unit, line.material) for line in ingredients) if self.manager and ingredients else None
            if amount is not None:
                # A cost is only as fresh as the oldest delivery behind it.
                bought = [line.material.last_purchase_date for line in ingredients if line.material]
                row['costDate'] = min(filter(None, bought), default=None)
                if recipe.output_material_id:
                    row['costPerUnit'] = number((amount / recipe.output_quantity).quantize(Decimal('0.0001')))
                else:
                    row['costPerPortion'] = number(amount.quantize(CENT))
                    if item and item.price > 0:
                        row['marginPercent'] = number(((item.price - amount) * 100 / item.price).quantize(Decimal('0.1')))
            data.append(row)
        return data

    def get(self, request, record_id=None, section=None):
        if section == 'feature':
            return Response({'entitled': entitled(self.restaurant), 'enabled': module_active(self.restaurant)},
                            headers={'Cache-Control': 'no-store'})
        if section == 'menu-items':
            return Response([{'id': item.pk, 'name': item.item_name, 'category': item.category.Category_name,
                              'requiresMeasure': item.is_alcoholic and item.station_id == Item.Station.BAR,
                              'image': request.build_absolute_uri(item.image1.url) if item.image1 else None}
                             for item in Item.objects.filter(restaurant=self.restaurant).select_related('category').order_by('item_name')])
        if section == 'materials':
            return Response({'enabled': True, 'materials': [
                {'id': item.pk, 'name': item.name, 'unit': item.unit, 'yieldPercent': number(item.yield_percent)}
                for item in self.materials().order_by('name')
            ]})
        if section is not None:
            raise NotFound()
        if record_id:
            return Response(self.render([find(self.recipes(), record_id)])[0])
        return Response(self.render(list(self.recipes())))

    @transaction.atomic
    def post(self, request, record_id=None, section=None):
        if record_id or section:
            raise NotFound()
        return self.save()

    @transaction.atomic
    def patch(self, request, record_id=None, section=None):
        if not record_id:
            raise NotFound()
        return self.save(record_id)

    def save(self, key=None):
        data = validate(RecipeInput, self.request.data, partial=bool(key))
        queryset = InventoryRecipe.objects.filter(restaurant=self.restaurant)
        recipe = find(queryset.select_for_update(), key) if key else InventoryRecipe(restaurant=self.restaurant)
        if 'outputMaterialId' in data or 'outputQuantity' in data:
            self.set_output(recipe, data)
        fields = {'active': 'active', 'portions': 'portions', 'name': 'name', 'category': 'category', 'portionSize': 'portion_size', 'image': 'image',
                  'prepMinutes': 'prep_minutes', 'cookMinutes': 'cook_minutes', 'steps': 'steps', 'chefNote': 'chef_note'}
        for field, target in fields.items():
            if field in data:
                setattr(recipe, target, data[field])
        if 'itemId' in data:
            selected = data['itemId']
            recipe.item = Item.objects.filter(restaurant=self.restaurant, pk=selected).first() if selected else None
            if selected and recipe.item is None:
                raise ValidationError('Choose a menu item from this restaurant.')
        if recipe.item_id and recipe.output_material_id:
            raise ValidationError('A prep recipe cannot be linked to a menu item. Use its prepared material in the dish instead.')
        recipe.save()
        if 'ingredients' in data:
            ids = {line['materialId'] for line in data['ingredients'] if line.get('materialId')}
            if recipe.output_material_id in ids:
                raise ValidationError('A prep recipe cannot use the material it makes.')
            materials = self.linked_materials(ids)
            lines = []
            for row in data['ingredients']:
                material = materials.get(row.get('materialId'))
                amount = row['quantityPerPortion']
                if material:
                    try:
                        if converted(amount, row['unit'], material.unit) <= ZERO:
                            raise ValueError('The amount rounds to zero in the material unit.')
                    except ValueError as failure:
                        raise ValidationError(str(failure)) from failure
                lines.append(InventoryRecipeLine(recipe=recipe, material=material, name=material.name if material else row['name'],
                                                 quantity=amount, display_quantity=row['quantity'], unit=row.get('unit', '')))
            recipe.ingredients.all().delete()
            InventoryRecipeLine.objects.bulk_create(lines)
        if 'options' in data:
            self.save_options(recipe, data['options'])
        audit_recipe(recipe, self.request.user, 'updated' if key else 'created')
        return Response(self.render([find(self.recipes(), recipe.pk)])[0], status=200 if key else 201)

    def linked_materials(self, ids):
        materials = {item.pk: item for item in material_rows(self.restaurant).filter(pk__in=ids).select_for_update(of=('self',)).order_by('pk')}
        if set(materials) != ids:
            raise ValidationError('Choose active materials from this restaurant.')
        return materials

    def set_output(self, recipe, data):
        material_id = data.get('outputMaterialId', recipe.output_material_id)
        if not material_id:
            recipe.output_material = recipe.output_quantity = None
            return
        recipe.output_material = self.linked_materials({material_id})[material_id]
        recipe.output_quantity = data.get('outputQuantity') or recipe.output_quantity
        if not recipe.output_quantity:
            raise ValidationError({'outputQuantity': 'Enter how much this prep recipe makes.'})
        if recipe.pk and 'ingredients' not in data and recipe.ingredients.filter(material_id=material_id).exists():
            raise ValidationError('A prep recipe cannot use the material it makes.')

    def save_options(self, recipe, rows):
        materials = self.linked_materials({row['materialId'] for row in rows})
        for row in rows:
            try:
                converted(row['quantity'], row['unit'], materials[row['materialId']].unit)
            except ValueError as failure:
                raise ValidationError(str(failure)) from failure
        recipe.options.all().delete()
        InventoryRecipeOption.objects.bulk_create([InventoryRecipeOption(
            recipe=recipe, option=row['option'], value=row['value'], material=materials[row['materialId']],
            quantity=row['quantity'], unit=row['unit']) for row in rows])

    @transaction.atomic
    def delete(self, request, record_id=None, section=None):
        if not record_id:
            raise NotFound()
        recipe = find(InventoryRecipe.objects.filter(restaurant=self.restaurant).select_for_update(), record_id)
        audit_recipe(recipe, request.user, 'deleted')
        recipe.delete()
        return Response(status=204)
