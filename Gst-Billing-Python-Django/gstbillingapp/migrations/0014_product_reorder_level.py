from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("gstbillingapp", "0013_invoice_due_date")]

    operations = [
        migrations.AddField(
            model_name="product",
            name="reorder_level",
            field=models.PositiveIntegerField(default=5),
        ),
    ]
