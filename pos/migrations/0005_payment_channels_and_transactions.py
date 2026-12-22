from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("pos", "0004_alter_user_options_user_job_title_user_must_change"),
    ]

    operations = [
        migrations.CreateModel(
            name="PaymentChannel",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=100, unique=True)),
                ("kind", models.CharField(choices=[("till", "Till"), ("paybill", "PayBill"), ("bank", "Bank")], max_length=10)),
                ("destination", models.CharField(max_length=40)),
                ("active", models.BooleanField(default=True)),
                ("description", models.CharField(blank=True, max_length=200)),
                ("integration", models.CharField(default="default", max_length=40)),
            ],
            options={"ordering": ["name"], "permissions": [("manage_channels", "Can manage payment channels")]},
        ),
        migrations.AddField(
            model_name="user", name="channel",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="employees", to="pos.paymentchannel"),
        ),
        migrations.CreateModel(
            name="Payment",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("channel_name", models.CharField(max_length=100)), ("kind", models.CharField(max_length=10)),
                ("destination", models.CharField(max_length=40)), ("phone", models.CharField(blank=True, max_length=12)),
                ("amount", models.DecimalField(decimal_places=2, max_digits=12)),
                ("checkout_id", models.CharField(blank=True, max_length=80, null=True, unique=True)),
                ("merchant_id", models.CharField(blank=True, max_length=80)),
                ("receipt", models.CharField(blank=True, max_length=30, null=True, unique=True)),
                ("status", models.CharField(choices=[("initiated", "Initiated"), ("pending", "Pending"), ("successful", "Successful"), ("failed", "Failed"), ("cancelled", "Cancelled"), ("unknown", "Unknown")], default="initiated", max_length=10)),
                ("reason", models.CharField(blank=True, max_length=200)), ("created", models.DateTimeField(auto_now_add=True)),
                ("callback_at", models.DateTimeField(blank=True, null=True)),
                ("channel", models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, to="pos.paymentchannel")),
                ("sale", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="payments", to="pos.sale")),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["-pk"]},
        ),
    ]
