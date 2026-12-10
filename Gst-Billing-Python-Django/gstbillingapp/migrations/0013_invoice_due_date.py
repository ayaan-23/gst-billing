from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("gstbillingapp", "0012_invoicepayment")]

    operations = [
        migrations.AddField(
            model_name="invoice",
            name="due_date",
            field=models.DateField(blank=True, null=True),
        ),
    ]
