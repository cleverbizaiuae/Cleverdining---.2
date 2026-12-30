from django.db import models
from restaurant.models import Restaurant
from django.utils.text import slugify

# Create your models here.


class Category(models.Model):
    class MenuSection(models.TextChoices):
        MENU = "menu", "Menu"
        BAR = "bar", "Bar"

    CATEGORY_TYPE_CHOICES = [
        ("main", "Main"),
        ("drink", "Drink"),
        ("dessert", "Dessert"),
        ("starter", "Starter"),
        ("other", "Other"),
    ]

    restaurant = models.ForeignKey(Restaurant, on_delete=models.CASCADE, related_name='categories')
    Category_name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=120)
    image = models.ImageField(upload_to='media/category_images/', null=True, blank=True)
    icon = models.CharField(max_length=50, blank=True, null=True)
    icon_image = models.ImageField(upload_to='media/category_icons/', null=True, blank=True)
    category_type = models.CharField(
        max_length=20,
        choices=CATEGORY_TYPE_CHOICES,
        default="other",
        db_index=True,
    )
    display_order = models.PositiveIntegerField(default=0, db_index=True)
    menu_section = models.CharField(max_length=4, choices=MenuSection.choices, default=MenuSection.MENU)
    
    # Hierarchical fields
    parent_category = models.ForeignKey('self', null=True, blank=True, on_delete=models.CASCADE, related_name='subcategories')
    level = models.IntegerField(default=0)

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.Category_name)
        
        # Auto-calculate level
        if self.parent_category:
            self.level = self.parent_category.level + 1
        else:
            self.level = 0
            
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.Category_name

    class Meta:
        ordering = ["display_order", "id"]
