from decimal import Decimal

from django.db import transaction
from rest_framework import serializers
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response

from item.models import Item
from .inventory_api import InventoryView, cost, find, material_rows, number, text, validate
from .inventory_models import InventoryBatch, InventoryMaterial, InventoryRecipe, InventoryRecipeAudit, InventoryRecipeLine
from .inventory_stock import CENT, ZERO, converted, entitled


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
        return InventoryRecipe.objects.filter(restaurant=self.restaurant).select_related('item').prefetch_related('ingredients__material')

    def render(self, recipes):
        totals = {}
        if self.manager:
            ids = {line.material_id for recipe in recipes for line in recipe.ingredients.all() if line.material_id}
            for batch in InventoryBatch.objects.filter(material_id__in=ids, quantity_remaining__gt=0, unit_cost__isnull=False):
                weight, cost_total = totals.get(batch.material_id, (ZERO, ZERO))
                totals[batch.material_id] = (weight + batch.quantity_remaining, cost_total + batch.quantity_remaining * batch.unit_cost)
        data = []
        for recipe in recipes:
            ingredients = list(recipe.ingredients.all())
            item = recipe.item
            row = {'id': recipe.pk, 'restaurantId': recipe.restaurant_id,
                   'name': recipe.name, 'category': recipe.category, 'portionSize': recipe.portion_size,
                   'image': recipe.image, 'imageData': recipe.image, 'itemId': recipe.item_id, 'menuItemId': recipe.item_id,
                   'itemName': item.item_name if item else '',
                   'prepMinutes': recipe.prep_minutes, 'cookMinutes': recipe.cook_minutes, 'steps': recipe.steps,
                   'chefNote': recipe.chef_note, 'ingredients': [
                       {'materialId': line.material_id, 'name': line.material.name if line.material else line.name,
                        'quantity': line.display_quantity or format_amount(line.quantity, line.unit),
                        'quantityPerPortion': number(line.quantity), 'unit': line.unit} for line in ingredients
                   ]}
            if self.manager and item and item.price > 0 and ingredients and all(
                line.quantity is not None and line.material_id in totals and not line.material.archived_at for line in ingredients
            ):
                amount = ZERO
                try:
                    for line in ingredients:
                        weight, total = totals[line.material_id]
                        amount += converted(line.quantity, line.unit, line.material.unit) * total / weight
                except ValueError:
                    pass
                else:
                    row.update(costPerPortion=number(amount.quantize(CENT)),
                               marginPercent=number(((item.price - amount) * 100 / item.price).quantize(Decimal('0.1'))))
            data.append(row)
        return data

    def get(self, request, record_id=None, section=None):
        if section == 'feature':
            return Response({'entitled': entitled(self.restaurant), 'enabled': self.policy.recipes_enabled},
                            headers={'Cache-Control': 'no-store'})
        if section == 'menu-items':
            return Response([{'id': item.pk, 'name': item.item_name, 'category': item.category.Category_name,
                              'image': request.build_absolute_uri(item.image1.url) if item.image1 else None}
                             for item in Item.objects.filter(restaurant=self.restaurant).select_related('category').order_by('item_name')])
        if section == 'materials':
            return Response({'enabled': self.policy.enabled, 'materials': [
                {'id': item.pk, 'name': item.name, 'unit': item.unit}
                for item in material_rows(self.restaurant).order_by('name') if self.policy.enabled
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
        fields = {'name': 'name', 'category': 'category', 'portionSize': 'portion_size', 'image': 'image',
                  'prepMinutes': 'prep_minutes', 'cookMinutes': 'cook_minutes', 'steps': 'steps', 'chefNote': 'chef_note'}
        for field, target in fields.items():
            if field in data:
                setattr(recipe, target, data[field])
        if 'itemId' in data:
            selected = data['itemId']
            recipe.item = Item.objects.filter(restaurant=self.restaurant, pk=selected).first() if selected else None
            if selected and recipe.item is None:
                raise ValidationError('Choose a menu item from this restaurant.')
        recipe.save()
        if 'ingredients' in data:
            ids = {line['materialId'] for line in data['ingredients'] if line.get('materialId')}
            if ids and not self.policy.enabled:
                raise PermissionDenied('Enable Inventory before linking materials.')
            materials = {item.pk: item for item in material_rows(self.restaurant).filter(pk__in=ids).select_for_update(of=('self',)).order_by('pk')}
            if set(materials) != ids:
                raise ValidationError('Choose active materials from this restaurant.')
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
        audit_recipe(recipe, self.request.user, 'updated' if key else 'created')
        return Response(self.render([find(self.recipes(), recipe.pk)])[0], status=200 if key else 201)

    @transaction.atomic
    def delete(self, request, record_id=None, section=None):
        if not record_id:
            raise NotFound()
        recipe = find(InventoryRecipe.objects.filter(restaurant=self.restaurant).select_for_update(), record_id)
        audit_recipe(recipe, request.user, 'deleted')
        recipe.delete()
        return Response(status=204)
