from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand

ROLES = {
    "Cashier": ["add_sale"],
    "Stock Manager": ["view_product", "add_product", "change_product", "manage_inventory"],
    "Supervisor": ["view_product", "view_all_sales"],
    "Accountant": ["view_all_sales", "view_profit"],
}

class Command(BaseCommand):
    def handle(self, *args, **options):
        for name, codes in ROLES.items():
            group, created = Group.objects.get_or_create(name=name)
            if created:  # never overwrite the manager's later edits
                group.permissions.set(Permission.objects.filter(content_type__app_label="pos", codename__in=codes))
        for name in ("Supervisor", "Accountant"):
            Group.objects.get(name=name).permissions.add(Permission.objects.get(codename="view_reports"))
        self.stdout.write("Roles ready.")
