from django.urls import path

from .inventory_api import InventoryView, PhotoView


routes = [
    ('feature', 'feature'), ('overview', 'overview'), ('materials', 'materials'),
    ('materials/<uuid:record_id>', 'materials'), ('materials/<uuid:record_id>/archive', 'material-archive'),
    ('materials/<uuid:record_id>/add-stock', 'add-stock'), ('materials/<uuid:record_id>/count', 'count'),
    ('usage', 'usage'), ('categories', 'categories'), ('categories/<uuid:record_id>', 'categories'),
    ('suppliers', 'suppliers'), ('suppliers/<uuid:record_id>', 'suppliers'),
    ('suppliers/<uuid:record_id>/archive', 'supplier-archive'),
    ('purchases', 'purchases'), ('purchases/<uuid:record_id>', 'purchases'),
    ('purchases/<uuid:record_id>/receive', 'receive'), ('purchases/<uuid:record_id>/prices', 'prices'),
    ('expiry', 'expiry'), ('batches', 'batches'), ('alerts', 'alerts'), ('settings', 'settings'), ('reports', 'reports'),
    ('setup', 'setup'), ('start-tracking', 'start-tracking'), ('untracked-items', 'untracked-items'),
    ('unpaid-orders', 'unpaid-orders'), ('dish-use', 'dish-use'), ('prep', 'prep'),
    ('recipe-links', 'recipes'), ('recipe-deductions', 'recipe-deductions'), ('served-item-dispositions', 'dispositions'),
    ('served-item-dispositions/<int:record_id>', 'dispositions'),
]

urlpatterns = [path(route + suffix, InventoryView.as_view(resource=resource)) for route, resource in routes for suffix in ('', '/')]
urlpatterns += [path(route + suffix, PhotoView.as_view()) for route in ('image-generation', 'material-image') for suffix in ('', '/')]
