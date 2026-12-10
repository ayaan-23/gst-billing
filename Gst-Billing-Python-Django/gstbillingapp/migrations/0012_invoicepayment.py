from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('gstbillingapp', '0011_auto_20200609_1944')]

    operations = [
        migrations.CreateModel(
            name='InvoicePayment',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('amount', models.DecimalField(decimal_places=2, max_digits=14)),
                ('paid_on', models.DateField()),
                ('method', models.CharField(
                    choices=[('cash', 'Cash'), ('upi', 'UPI'), ('card', 'Card'),
                             ('bank', 'Bank transfer'), ('other', 'Other')],
                    max_length=8,
                )),
                ('reference', models.CharField(blank=True, max_length=100)),
                ('invoice', models.ForeignKey(
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name='payments', to='gstbillingapp.Invoice',
                )),
            ],
            options={'ordering': ('-paid_on', '-pk')},
        ),
        migrations.AddConstraint(
            model_name='invoicepayment',
            constraint=models.CheckConstraint(check=models.Q(amount__gt=0), name='invoice_payment_positive'),
        ),
    ]
