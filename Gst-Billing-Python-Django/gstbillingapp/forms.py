from django import forms
from django.forms import ModelForm
from .models import Customer
from .models import Product
from .models import UserProfile
from .models import InventoryLog
from .models import BookLog


class CustomerForm(ModelForm):
    class Meta:
        model = Customer
        fields = ["customer_name", "customer_address", "customer_phone", "customer_gst"]


class ProductForm(ModelForm):
    reorder_level = forms.IntegerField(
        min_value=0,
        required=False,
        help_text="Flag this product when stock reaches this quantity or lower.",
    )

    def clean_reorder_level(self):
        level = self.cleaned_data["reorder_level"]
        return self.instance.reorder_level if level is None else level

    class Meta:
        model = Product
        fields = [
            "product_name",
            "product_hsn",
            "product_unit",
            "product_gst_percentage",
            "product_rate_with_gst",
            "reorder_level",
        ]


class UserProfileForm(ModelForm):
    def __init__(self, *args, **kwargs):
        # first call parent's constructor
        super(UserProfileForm, self).__init__(*args, **kwargs)
        # there's a `fields` property now
        self.fields["business_title"].required = True

    class Meta:
        model = UserProfile
        fields = [
            "business_title",
            "business_address",
            "business_email",
            "business_phone",
            "business_gst",
        ]


class InventoryLogForm(ModelForm):
    class Meta:
        model = InventoryLog
        fields = ["date", "change", "change_type", "description"]


class BookLogForm(ModelForm):
    class Meta:
        model = BookLog
        fields = ["date", "change", "change_type", "description"]


class InvoiceDueDateForm(forms.Form):
    due_date = forms.DateField(
        required=False,
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
    )

    def __init__(self, *args, invoice_date=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.invoice_date = invoice_date
        if invoice_date is not None:
            self.fields["due_date"].widget.attrs["min"] = invoice_date.isoformat()

    def clean_due_date(self):
        due_date = self.cleaned_data["due_date"]
        if due_date and self.invoice_date and due_date < self.invoice_date:
            raise forms.ValidationError(
                "Due date must be on or after the invoice date."
            )
        return due_date
