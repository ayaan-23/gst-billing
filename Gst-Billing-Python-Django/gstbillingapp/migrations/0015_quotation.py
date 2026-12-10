from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("gstbillingapp", "0014_product_reorder_level"),
    ]

    operations = [
        migrations.CreateModel(
            name="Quotation",
            fields=[
                ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_on", models.DateField(auto_now_add=True)),
                ("details", models.TextField()),
                ("customer", models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, to="gstbillingapp.Customer")),
                ("invoice", models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="quotation", to="gstbillingapp.Invoice")),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
            ],
        ),
    ]
