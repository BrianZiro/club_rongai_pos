from decimal import Decimal
from django.contrib.auth.models import AbstractUser
from django.core.validators import MinValueValidator
from django.db import models

money = dict(max_digits=12, decimal_places=2)

class User(AbstractUser):
    phone = models.CharField(max_length=20, blank=True)
    employee_number = models.CharField(max_length=20, blank=True)
    job_title = models.CharField(max_length=60, blank=True)
    must_change = models.BooleanField(default=False)

    class Meta(AbstractUser.Meta):
        permissions = [("manage_employees", "Can manage employees"), ("manage_roles", "Can manage roles"),
                       ("view_audit_logs", "Can view audit logs")]

class Product(models.Model):
    name = models.CharField(max_length=150)
    sku = models.CharField("SKU or barcode", max_length=60, unique=True, null=True, blank=True)
    brand = models.CharField(max_length=60, blank=True)
    barcode = models.CharField(max_length=60, null=True, blank=True, unique=True)
    description = models.TextField(blank=True)
    category = models.CharField(max_length=60, blank=True)
    bottle_size = models.CharField(max_length=20, blank=True)
    buying_price = models.DecimalField(**money, validators=[MinValueValidator(Decimal("0"))])
    selling_price = models.DecimalField(**money, validators=[MinValueValidator(Decimal("0.01"))])
    quantity = models.PositiveIntegerField(default=0)
    reorder_level = models.PositiveIntegerField(default=5)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        permissions = [("change_product_price", "Can change product prices"),
                       ("manage_inventory", "Can add or remove stock"),
                       ("view_profit", "Can view profit and buying prices")]

    @property
    def profit(self):
        return self.selling_price - self.buying_price

    def __str__(self):
        return f"{self.name} {self.bottle_size}"

class CashShift(models.Model):
    user = models.ForeignKey(User, on_delete=models.PROTECT)
    opening = models.DecimalField(**money, validators=[MinValueValidator(Decimal("0"))])
    opened = models.DateTimeField(auto_now_add=True)
    closed = models.DateTimeField(null=True, blank=True)
    counted = models.DecimalField(**money, null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user"], condition=models.Q(closed=None), name="one_open_shift")]

    def total(self, method):
        return self.sale_set.filter(method=method, status="paid").aggregate(t=models.Sum("total"))["t"] or Decimal("0")

    @property
    def cash(self):
        return self.total("cash")

    @property
    def mpesa(self):
        return self.total("mpesa")

    @property
    def expected(self):
        return self.opening + self.cash

    @property
    def difference(self):
        return None if self.counted is None else self.counted - self.expected

class AuditLog(models.Model):
    user = models.ForeignKey(User, on_delete=models.PROTECT, null=True)
    action = models.CharField(max_length=40)
    detail = models.CharField(max_length=300)
    ip = models.GenericIPAddressField(null=True)
    created = models.DateTimeField(auto_now_add=True)

class Sale(models.Model):
    token = models.UUIDField(unique=True)  # blocks double submission
    cashier = models.ForeignKey(User, on_delete=models.PROTECT)
    total = models.DecimalField(**money)
    received = models.DecimalField(**money)
    created = models.DateTimeField(auto_now_add=True)
    shift = models.ForeignKey(CashShift, on_delete=models.PROTECT, null=True)
    method = models.CharField(max_length=5, default="cash")
    status = models.CharField(max_length=7, default="paid")  # paid, pending, failed
    phone = models.CharField(max_length=12, blank=True)
    checkout_id = models.CharField(max_length=80, null=True, unique=True)
    mpesa_receipt = models.CharField(max_length=30, null=True, unique=True)

    class Meta:
        permissions = [("view_all_sales", "Can view all sales"), ("view_reports", "Can view reports"), ("manage_payments", "Can resolve stuck payments")]

    @property
    def change(self):
        return self.received - self.total

    @property
    def number(self):
        return f"CR-{self.pk:06d}"

class SaleItem(models.Model):
    sale = models.ForeignKey(Sale, on_delete=models.PROTECT, related_name="items")
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    name = models.CharField(max_length=180)
    quantity = models.PositiveIntegerField()
    price = models.DecimalField(**money)
    cost = models.DecimalField(**money)

    @property
    def subtotal(self):
        return self.price * self.quantity

class StockMovement(models.Model):
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    change = models.IntegerField()
    before = models.PositiveIntegerField()
    after = models.PositiveIntegerField()
    kind = models.CharField(max_length=10, default="adjustment")
    reason = models.CharField(max_length=200)
    user = models.ForeignKey(User, on_delete=models.PROTECT)
    created = models.DateTimeField(auto_now_add=True)
