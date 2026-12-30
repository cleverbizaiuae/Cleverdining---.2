ROLE_CHOICES = (
        ('admin', 'Admin'),
        ('owner', 'Owner'),
        ('chef', 'Chef'),
        ('bartender', 'Bartender'),
        ('cashier', 'Cashier'),
        ('staff', 'Staff'),
        ('manager', 'Manager'),
        ('customer', 'Customer'),
)


ACTION_CHOICES = [
    ('active', 'Active'),
    ('hold', 'Hold'),
]

# Team members are saved as "active"; rows written by older releases say "accepted".
WORKING_STAFF_ACTIONS = ("active", "accepted")
