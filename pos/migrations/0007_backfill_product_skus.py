from django.db import migrations


def fill_skus(apps, schema_editor):
    Product = apps.get_model("pos", "Product")
    alias = schema_editor.connection.alias
    used = set(Product.objects.using(alias).exclude(sku__isnull=True).values_list("sku", flat=True))
    for product in Product.objects.using(alias).filter(sku__isnull=True).iterator():
        base = f"CR-{product.pk:06d}"
        sku, suffix = base, 1
        while sku in used:
            sku = f"{base}-{suffix}"
            suffix += 1
        Product.objects.using(alias).filter(pk=product.pk).update(sku=sku)
        used.add(sku)


class Migration(migrations.Migration):
    dependencies = [("pos", "0006_storesettings_alter_user_options")]
    operations = [migrations.RunPython(fill_skus, migrations.RunPython.noop)]
