import uuid
from decimal import Decimal
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from .models import CashShift, Product, Sale, User
from .services import cash_sale, create_sale, settle
from .mpesa import signature

@override_settings(SECURE_SSL_REDIRECT=False, SECRET_KEY="test")
class CoreTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("cashier", password="x")
        self.p = Product.objects.create(name="Black Label", buying_price=2500, selling_price=3500, quantity=2)
        CashShift.objects.create(user=self.user, opening=1000)

    def test_sale_deducts_stock_once(self):
        token = uuid.uuid4()
        for _ in range(2):
            cash_sale(token, {self.p.pk: 1}, Decimal("4000"), self.user)
        self.p.refresh_from_db()
        self.assertEqual((self.p.quantity, Sale.objects.count()), (1, 1))

    def test_oversell_saves_nothing(self):
        with self.assertRaises(ValidationError):
            cash_sale(uuid.uuid4(), {self.p.pk: 3}, Decimal("20000"), self.user)
        self.assertEqual(Sale.objects.count(), 0)

    def test_permissions_enforced(self):
        self.client.force_login(self.user)
        for url in ("/products/new/", "/sell/", f"/products/{self.p.pk}/stock/"):
            self.assertEqual(self.client.get(url).status_code, 403)

    def test_failed_mpesa_releases_stock_once(self):
        sale, _ = create_sale(uuid.uuid4(), {self.p.pk: 2}, self.user, "mpesa", phone="254712345678")
        settle(sale.pk, False)
        settle(sale.pk, False)
        self.p.refresh_from_db()
        self.assertEqual(self.p.quantity, 2)

    def test_callback_confirms_once_and_rejects_forgery(self):
        sale, _ = create_sale(uuid.uuid4(), {self.p.pk: 1}, self.user, "mpesa", phone="254712345678")
        body = {"Body": {"stkCallback": {"CheckoutRequestID": "c1", "ResultCode": 0, "CallbackMetadata": {"Item": [
            {"Name": "Amount", "Value": 3500}, {"Name": "MpesaReceiptNumber", "Value": "ABC123"}]}}}}
        bad = self.client.post(f"/mpesa/{sale.pk}/wrong/", body, content_type="application/json")
        self.assertEqual(bad.status_code, 403)
        for _ in range(2):
            self.client.post(f"/mpesa/{sale.pk}/{signature(sale.pk)}/", body, content_type="application/json")
        sale.refresh_from_db()
        self.p.refresh_from_db()
        self.assertEqual((sale.status, self.p.quantity), ("paid", 1))

    def test_pages_render_and_exports_are_protected(self):
        self.assertEqual(self.client.get("/accounts/login/").status_code, 200)
        cash_sale(uuid.uuid4(), {self.p.pk: 1}, Decimal("4000"), self.user)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get("/reports/?export=csv").status_code, 403)
        boss = User.objects.create_superuser("boss", password="x")
        self.client.force_login(boss)
        for url in ("/", "/reports/", "/reports/?export=csv", "/reports/?export=xlsx", "/payments/", "/movements/",
                    "/products/", "/products/new/", f"/products/{self.p.pk}/stock/", "/shifts/", "/sell/", "/sw.js"):
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_login_is_throttled(self):
        for _ in range(5):
            self.client.login(username="cashier", password="wrong")
        self.assertFalse(self.client.login(username="cashier", password="x"))

    def test_first_login_and_no_privilege_escalation(self):
        User.objects.filter(pk=self.user.pk).update(must_change=True)
        self.client.force_login(self.user)
        self.assertRedirects(self.client.get("/"), "/accounts/password_change/")
        hr = User.objects.create_user("hr", password="x")
        hr.user_permissions.add(Permission.objects.get(codename="manage_employees"))
        boss = User.objects.create_superuser("boss", password="x")
        self.client.force_login(hr)
        for pk, code in ((boss.pk, 404), (hr.pk, 403)):
            self.assertEqual(self.client.get(f"/employees/{pk}/").status_code, code)
        data = {"username": "new", "password": "Str0ng-pass-99", "is_active": "on",
                "user_permissions": [Permission.objects.get(codename="view_profit").pk]}
        self.assertEqual(self.client.post("/employees/new/", data).status_code, 200)
        self.assertFalse(User.objects.filter(username="new").exists())
        self.client.force_login(boss)
        self.assertEqual(self.client.post("/employees/new/", data).status_code, 302)
        for url in ("/employees/", "/roles/", "/audit/?q=new", "/accounts/password_reset/"):
            self.assertEqual(self.client.get(url).status_code, 200, url)
