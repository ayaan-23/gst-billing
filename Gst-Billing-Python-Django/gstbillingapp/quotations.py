import json
from decimal import Decimal, ROUND_HALF_UP

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import F, Max
from django.forms import BaseFormSet, formset_factory
from django.http import FileResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.timezone import localdate
from django.views.decorators.http import require_POST, require_safe

from .models import Customer, Invoice, Product, Quotation, UserProfile
from .utils import (
    add_customer_book,
    auto_deduct_book_from_invoice,
    create_inventory,
    update_inventory,
)


class QuotationForm(forms.Form):
    customer = forms.ModelChoiceField(queryset=Customer.objects.none())
    interstate = forms.BooleanField(label="Interstate sale (IGST)", required=False)

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["customer"].queryset = Customer.objects.filter(user=user).order_by("customer_name")


class QuotationItemForm(forms.Form):
    product = forms.ModelChoiceField(queryset=Product.objects.none())
    quantity = forms.IntegerField(min_value=1, max_value=1000000, initial=1)

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["product"].queryset = Product.objects.filter(user=user).order_by("product_name")

    def clean_product(self):
        product = self.cleaned_data["product"]
        rate = Decimal(str(product.product_rate_with_gst))
        tax = Decimal(str(product.product_gst_percentage))
        if not rate.is_finite() or not 0 <= rate <= 100000000:
            raise forms.ValidationError("Set a valid price on the product first.")
        if not tax.is_finite() or not 0 <= tax <= 100:
            raise forms.ValidationError("Set a valid GST percentage on the product first.")
        return product


class QuotationItems(BaseFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return
        product_ids = [item["product"].pk for item in self.cleaned_data if item]
        if len(product_ids) != len(set(product_ids)):
            raise forms.ValidationError("Use one row per product and enter the combined quantity.")


ItemFormSet = formset_factory(
    QuotationItemForm, formset=QuotationItems, extra=0, min_num=1,
    validate_min=True, max_num=50, validate_max=True,
)


def money(value):
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def quotation_details(customer, items, interstate):
    details = {
        "customer_name": customer.customer_name,
        "customer_address": customer.customer_address or "",
        "customer_phone": customer.customer_phone or "",
        "customer_gst": customer.customer_gst or "",
        "vehicle_number": "",
        "igstcheck": interstate,
        "items": [],
    }
    totals = dict.fromkeys(("without_gst", "sgst", "cgst", "igst", "with_gst"), Decimal("0.00"))
    for row in items:
        if not row:
            continue
        product, quantity = row["product"], row["quantity"]
        rate = money(Decimal(str(product.product_rate_with_gst)))
        gst = Decimal(str(product.product_gst_percentage))
        gross = rate * quantity
        net = money(gross * 100 / (100 + gst))
        tax = gross - net
        cgst = money(tax / 2) if not interstate else Decimal("0.00")
        amounts = {
            "without_gst": net,
            "sgst": tax - cgst if not interstate else Decimal("0.00"),
            "cgst": cgst,
            "igst": tax if interstate else Decimal("0.00"),
            "with_gst": gross,
        }
        item = {
            "product_id": product.pk,
            "invoice_product": product.product_name,
            "invoice_hsn": product.product_hsn or "",
            "invoice_unit": product.product_unit,
            "invoice_qty": quantity,
            "invoice_rate_with_gst": str(rate),
            "invoice_rate_without_gst": str(money(rate * 100 / (100 + gst))),
            "invoice_gst_percentage": str(gst),
        }
        for key, amount in amounts.items():
            item[f"invoice_amt_{key}"] = str(amount)
            totals[key] += amount
        details["items"].append(item)
    for key, amount in totals.items():
        details[f"invoice_total_amt_{key}"] = str(amount)
    return details


@login_required
def list_quotations(request):
    quotations = Quotation.objects.filter(user=request.user).select_related("customer", "invoice").order_by("-pk")
    return render(request, "gstbillingapp/quotations.html", {"quotations": quotations})


@login_required
def create_quotation(request):
    data = request.POST if request.method == "POST" else None
    form = QuotationForm(data, user=request.user)
    items = ItemFormSet(data, form_kwargs={"user": request.user})
    if data is not None and all((form.is_valid(), items.is_valid())):
        customer = form.cleaned_data["customer"]
        details = quotation_details(customer, items.cleaned_data, form.cleaned_data["interstate"])
        quotation = Quotation.objects.create(user=request.user, customer=customer, details=json.dumps(details))
        return redirect("quotation_detail", quotation_id=quotation.pk)
    return render(request, "gstbillingapp/quotation_create.html", {"form": form, "items": items})


@login_required
def quotation_detail(request, quotation_id):
    quotation = get_object_or_404(Quotation, user=request.user, pk=quotation_id)
    return render_quotation(request, quotation)


@login_required
@require_safe
def quotation_pdf(request, quotation_id):
    from .invoice_pdf import build_quotation_pdf

    quotation = get_object_or_404(Quotation, user=request.user, pk=quotation_id)
    profile = UserProfile.objects.filter(user=request.user).first()
    if profile is None:
        profile = UserProfile(business_title="GST Billing")

    pdf = build_quotation_pdf(quotation, json.loads(quotation.details), profile)
    response = FileResponse(
        pdf, as_attachment=True, filename=f"quotation-{quotation.pk}.pdf"
    )
    response["Cache-Control"] = "private, no-store"
    return response


def render_quotation(request, quotation, error=None):
    return render(request, "gstbillingapp/quotation_detail.html", {
        "quotation": quotation, "details": json.loads(quotation.details), "error_message": error,
    })


@login_required
@require_POST
def convert_quotation(request, quotation_id):
    owned = Quotation.objects.filter(user=request.user, pk=quotation_id)
    with transaction.atomic():
        # Lock the quotation before checking whether it has already been converted.
        owned.update(details=F("details"))
        quotation = get_object_or_404(owned)
        if quotation.invoice_id:
            return redirect("invoice_viewer", invoice_id=quotation.invoice_id)
        if not UserProfile.objects.filter(user=request.user).exclude(business_title="").filter(business_title__isnull=False).exists():
            return render_quotation(request, quotation, "Complete your business profile before converting.")
        if not Customer.objects.filter(user=request.user, pk=quotation.customer_id).exists():
            return render_quotation(request, quotation, "The quotation customer is no longer available.")

        # Serialize number allocation across quotations for the same account.
        get_user_model().objects.select_for_update().get(pk=request.user.pk)
        details = json.loads(quotation.details)
        product_ids = {item["product_id"] for item in details["items"]}
        products = list(Product.objects.select_for_update().filter(user=request.user, pk__in=product_ids).order_by("pk"))
        if len(products) != len(product_ids):
            return render_quotation(request, quotation, "A product is no longer available. Create a new quotation.")

        invoice_date = localdate()
        last_number = Invoice.objects.filter(user=request.user).aggregate(last=Max("invoice_number"))["last"]
        invoice_number = (last_number or 0) + 1
        details.update(invoice_number=str(invoice_number), invoice_date=invoice_date.isoformat())
        invoice = Invoice.objects.create(
            user=request.user, invoice_number=invoice_number, invoice_date=invoice_date,
            invoice_customer=quotation.customer, invoice_json=json.dumps(details),
        )
        for product in products:
            create_inventory(product)
        add_customer_book(quotation.customer)
        update_inventory(invoice, request)
        auto_deduct_book_from_invoice(invoice)
        quotation.invoice = invoice
        quotation.save(update_fields=["invoice"])
    return redirect("invoice_viewer", invoice_id=invoice.pk)
