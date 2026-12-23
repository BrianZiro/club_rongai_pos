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
    channel = models.ForeignKey("PaymentChannel", null=True, blank=True, on_delete=models.SET_NULL, related_name="employees")

    class Meta(AbstractUser.Meta):
        permissions = [("manage_employees", "Can manage employees"), ("manage_roles", "Can manage roles"),
                       ("view_audit_logs", "Can view audit logs"),
                       ("manage_settings", "Can manage store settings")]

class PaymentChannel(models.Model):
    KINDS = [("till", "Till"), ("paybill", "PayBill"), ("bank", "Bank")]
    PROVIDERS = [("safaricom", "Safaricom"), ("equity", "Equity Bank"), ("bank", "Bank")]
    name = models.CharField(max_length=100, unique=True)
    kind = models.CharField(max_length=10, choices=KINDS)
    provider = models.CharField(max_length=20, choices=PROVIDERS, default="safaricom")
    destination = models.CharField(max_length=40)
    account_number = models.CharField(max_length=40, blank=True)
    active = models.BooleanField(default=True)
    description = models.CharField(max_length=200, blank=True)
    # Server-side integration profile key; credentials remain in environment variables.
    integration = models.CharField(max_length=40, default="default")
    created = models.DateTimeField(auto_now_add=True)
    modified = models.DateTimeField(auto_now=True)

    class Meta:
        permissions = [("manage_channels", "Can manage payment channels")]
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.get_kind_display()})"

class Payment(models.Model):
    STATUSES = [(x, x.title()) for x in ("initiated", "pending", "successful", "failed", "cancelled", "unknown")]
    sale = models.ForeignKey("Sale", on_delete=models.PROTECT, related_name="payments")
    user = models.ForeignKey("User", on_delete=models.PROTECT)
    channel = models.ForeignKey(PaymentChannel, null=True, on_delete=models.PROTECT)
    channel_name = models.CharField(max_length=100)
    kind = models.CharField(max_length=10)
    provider = models.CharField(max_length=20, default="safaricom")
    destination = models.CharField(max_length=40)
    business_number = models.CharField(max_length=40, blank=True)
    account_number = models.CharField(max_length=40, blank=True)
    integration = models.CharField(max_length=40, blank=True)
    phone = models.CharField(max_length=12, blank=True)
    amount = models.DecimalField(**money)
    checkout_id = models.CharField(max_length=80, null=True, blank=True, unique=True)
    merchant_id = models.CharField(max_length=80, blank=True)
    receipt = models.CharField(max_length=30, null=True, blank=True, unique=True)
    status = models.CharField(max_length=10, choices=STATUSES, default="initiated")
    reason = models.CharField(max_length=200, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    callback_at = models.DateTimeField(null=True, blank=True)
    confirmed_by = models.ForeignKey("User", null=True, blank=True, on_delete=models.PROTECT, related_name="confirmed_payments")

    class Meta:
        ordering = ["-pk"]

class StoreSettings(models.Model):
    served_by = models.CharField(max_length=80, default="Club Rongai")
    updated = models.DateTimeField(auto_now=True)

    def __str__(self):
        return "Store receipt settings"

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

    def save(self, *args, **kwargs):
        if not self.sku:
            if not self.pk:
                # Allocate the primary key first, then persist the generated SKU.
                super().save(*args, **kwargs)
                base = f"CR-{self.pk:06d}"
                self.sku = base
                suffix = 1
                while Product.objects.filter(sku=self.sku).exclude(pk=self.pk).exists():
                    self.sku = f"{base}-{suffix}"
                    suffix += 1
                Product.objects.filter(pk=self.pk).update(sku=self.sku)
                return
            base = f"CR-{self.pk:06d}"
            self.sku = base
            suffix = 1
            while Product.objects.filter(sku=self.sku).exclude(pk=self.pk).exists():
                self.sku = f"{base}-{suffix}"
                suffix += 1
            if kwargs.get("update_fields"):
                kwargs["update_fields"] = ["sku"]
        return super().save(*args, **kwargs)

    class Meta:
        ordering = ["name"]
        permissions = [("change_product_price", "Can change product prices"),
                       ("manage_inventory", "Can add or remove stock"),
                       ("view_profit", "Can view profit and buying prices")]

    @property
    def profit(self):
        return self.selling_price - self.buying_price

    @property
    def low_stock(self):
        return self.quantity <= self.reorder_level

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
    def bank(self):
        return self.total("bank")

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
