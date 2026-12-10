import csv
import json
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django import forms
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import F, Q, Sum
from django.http import FileResponse, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_safe
from django.utils.timezone import localdate

from .forms import InvoiceDueDateForm
from .models import Customer, Inventory, Invoice, InvoicePayment, UserProfile

PAYMENT_STATUSES = [
    ("unpaid", "Unpaid"),
    ("partial", "Partially paid"),
    ("paid", "Paid"),
    ("outstanding", "Any outstanding balance"),
    ("overdue", "Overdue"),
]


class InvoiceFilters(forms.Form):
    q = forms.CharField(
        label="Invoice number or customer", required=False, max_length=200
    )
    start = forms.DateField(
        label="From", required=False, widget=forms.DateInput(attrs={"type": "date"})
    )
    end = forms.DateField(
        label="To", required=False, widget=forms.DateInput(attrs={"type": "date"})
    )
    status = forms.ChoiceField(
        choices=[("", "All payments")] + PAYMENT_STATUSES, required=False
    )

    def clean(self):
        values = super().clean()
        start, end = values.get("start"), values.get("end")
        if start and end and start > end:
            self.add_error("end", "End date must be on or after the start date.")
        return values


class PaymentForm(forms.ModelForm):
    amount = forms.DecimalField(
        min_value=Decimal("0.01"), max_digits=14, decimal_places=2
    )

    class Meta:
        model = InvoicePayment
        fields = ("amount", "paid_on", "method", "reference")
        widgets = {"paid_on": forms.DateInput(attrs={"type": "date"})}

    def clean_paid_on(self):
        paid_on = self.cleaned_data["paid_on"]
        if paid_on > localdate():
            raise forms.ValidationError("Use today or an earlier date.")
        return paid_on


def invoice_total(invoice):
    try:
        amount = Decimal(
            str(json.loads(invoice.invoice_json)["invoice_total_amt_with_gst"])
        )
        return (
            amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if amount.is_finite()
            else None
        )
    except (InvalidOperation, ValueError, TypeError, KeyError):
        return None


def payment_summary(invoice, today=None):
    invoice.total = invoice_total(invoice)
    invoice.paid = (invoice.paid_amount or Decimal("0")).quantize(Decimal("0.01"))
    invoice.balance = (
        None
        if invoice.total is None
        else max(invoice.total - invoice.paid, Decimal("0"))
    )
    if invoice.balance is None:
        invoice.status = "unknown"
    elif invoice.balance == 0:
        invoice.status = "paid"
    else:
        invoice.status = "partial" if invoice.paid else "unpaid"
    invoice.status_label = dict(PAYMENT_STATUSES).get(
        invoice.status, "Total unavailable"
    )
    invoice.is_overdue = (
        bool(invoice.balance)
        and invoice.due_date is not None
        and invoice.due_date < (today or localdate())
    )
    return invoice


def invoice_summaries(queryset):
    today = localdate()
    return [
        payment_summary(invoice, today)
        for invoice in queryset.annotate(paid_amount=Sum("payments__amount"))
    ]


@login_required
def invoices(request):
    filters = InvoiceFilters(request.GET)
    queryset = (
        Invoice.objects.filter(user=request.user)
        .select_related("invoice_customer", "quotation")
        .order_by("-id")
    )
    status = ""
    if filters.is_valid():
        values = filters.cleaned_data
        if values["q"]:
            query = Q(invoice_customer__customer_name__icontains=values["q"])
            try:
                number = int(values["q"])
            except ValueError:
                pass
            else:
                if -(2**31) <= number < 2**31:
                    query |= Q(invoice_number=number)
            queryset = queryset.filter(query)
        if values["start"]:
            queryset = queryset.filter(invoice_date__gte=values["start"])
        if values["end"]:
            queryset = queryset.filter(invoice_date__lte=values["end"])
        status = values["status"]

    rows = invoice_summaries(queryset)
    if status == "outstanding":
        rows = [invoice for invoice in rows if invoice.status in ("unpaid", "partial")]
    elif status == "overdue":
        rows = [invoice for invoice in rows if invoice.is_overdue]
    elif status:
        rows = [invoice for invoice in rows if invoice.status == status]
    return render(
        request, "gstbillingapp/invoices.html", {"invoices": rows, "filters": filters}
    )


@login_required
def invoice_payments(request, invoice_id):
    owned = Invoice.objects.filter(user=request.user, pk=invoice_id)
    invoice = get_object_or_404(owned.annotate(paid_amount=Sum("payments__amount")))
    is_post = request.method == "POST"
    updating_due_date = is_post and request.POST.get("action") == "save_due_date"
    due_date_form = InvoiceDueDateForm(
        request.POST if updating_due_date else None,
        initial={"due_date": invoice.due_date},
        invoice_date=invoice.invoice_date,
    )
    if updating_due_date and due_date_form.is_valid():
        invoice.due_date = due_date_form.cleaned_data["due_date"]
        invoice.save(update_fields=["due_date"])
        return redirect("invoice_payments", invoice_id=invoice.pk)

    form = PaymentForm(
        request.POST if is_post and not updating_due_date else None,
        initial={"paid_on": localdate()},
    )
    if is_post and not updating_due_date and form.is_valid():
        with transaction.atomic():
            # Obtain a write lock before reading the balance, including on SQLite.
            owned.update(invoice_number=F("invoice_number"))
            invoice = get_object_or_404(
                owned.annotate(paid_amount=Sum("payments__amount"))
            )
            payment_summary(invoice)
            if invoice.balance is None or form.cleaned_data["amount"] > invoice.balance:
                form.add_error(
                    "amount", "Payment must fit within the remaining invoice balance."
                )
            else:
                payment = form.save(commit=False)
                payment.invoice = invoice
                payment.save()
                return redirect("invoice_payments", invoice_id=invoice.pk)
    return render(
        request,
        "gstbillingapp/invoice_payments.html",
        {
            "invoice": payment_summary(invoice),
            "payments": invoice.payments.all(),
            "due_date_form": due_date_form,
            "form": form,
        },
    )


@login_required
@require_safe
def payment_receipt(request, invoice_id, payment_id):
    payment = get_object_or_404(
        InvoicePayment.objects.select_related("invoice__invoice_customer"),
        pk=payment_id,
        invoice_id=invoice_id,
        invoice__user=request.user,
    )
    invoice = payment.invoice
    total = invoice_total(invoice)
    balance = None
    if total is not None:
        paid_through = invoice.payments.filter(
            Q(paid_on__lt=payment.paid_on)
            | Q(paid_on=payment.paid_on, pk__lte=payment.pk)
        ).aggregate(total_paid=Sum("amount"))["total_paid"]
        balance = max(total - paid_through, Decimal("0.00"))

    business_name = UserProfile.objects.filter(user=request.user).values_list(
        "business_title", flat=True
    ).first()
    from .invoice_pdf import build_payment_receipt_pdf

    pdf = build_payment_receipt_pdf(payment, business_name, balance)
    response = FileResponse(
        pdf, as_attachment=True, filename=f"payment-receipt-{payment.pk}.pdf"
    )
    response["Cache-Control"] = "private, no-store"
    return response


@login_required
def dashboard(request):
    month_start = localdate().replace(day=1)
    invoices = invoice_summaries(Invoice.objects.filter(user=request.user))
    collected = InvoicePayment.objects.filter(
        invoice__user=request.user,
        paid_on__gte=month_start,
    ).aggregate(total=Sum("amount"))["total"]
    low_stock = (
        Inventory.objects.filter(
            user=request.user,
            product__user=request.user,
            current_stock__lte=F("product__reorder_level"),
        )
        .select_related("product")
        .order_by("current_stock", "id")
    )
    return render(
        request,
        "gstbillingapp/dashboard.html",
        {
            "sales": sum(
                (
                    invoice.total
                    for invoice in invoices
                    if invoice.total is not None and invoice.invoice_date >= month_start
                ),
                Decimal("0"),
            ),
            "collected": collected or Decimal("0"),
            "outstanding": sum(
                (
                    invoice.balance
                    for invoice in invoices
                    if invoice.balance is not None
                ),
                Decimal("0"),
            ),
            "overdue": sum(
                (invoice.balance for invoice in invoices if invoice.is_overdue),
                Decimal("0"),
            ),
            "month_start": month_start,
            "low_stock": low_stock,
        },
    )


@login_required
@require_safe
def customer_statement(request, customer_id):
    customer = get_object_or_404(Customer, user=request.user, pk=customer_id)
    invoices = Invoice.objects.filter(
        user=request.user, invoice_customer=customer
    ).prefetch_related("payments")

    entries = []
    payment_methods = dict(InvoicePayment.METHODS)
    for invoice in invoices:
        entries.append(
            {
                "date": invoice.invoice_date,
                "invoice": invoice,
                "kind": "Invoice",
                "charge": invoice_total(invoice),
                "payment": None,
                "method": "",
                "reference": "",
                "order": (invoice.invoice_date, 0, invoice.pk),
            }
        )
        for payment in invoice.payments.all():
            entries.append(
                {
                    "date": payment.paid_on,
                    "invoice": invoice,
                    "kind": "Payment",
                    "charge": Decimal("0"),
                    "payment": payment.amount,
                    "method": payment_methods.get(payment.method, "Other"),
                    "reference": payment.reference,
                    "order": (payment.paid_on, 1, payment.pk),
                }
            )

    entries.sort(key=lambda entry: entry["order"])
    total_billed = total_paid = Decimal("0.00")
    balance_available = True
    for entry in entries:
        if entry["charge"] is None:
            balance_available = False
        else:
            total_billed += entry["charge"]
        total_paid += entry["payment"] or Decimal("0")
        entry["balance"] = total_billed - total_paid if balance_available else None

    if request.GET.get("format") == "csv":
        return statement_csv(customer, entries)

    return render(
        request,
        "gstbillingapp/customer_statement.html",
        {
            "customer": customer,
            "entries": entries,
            "total_billed": total_billed,
            "total_paid": total_paid,
            "balance": total_billed - total_paid if balance_available else None,
            "balance_available": balance_available,
        },
    )


def statement_csv(customer, entries):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = (
        f'attachment; filename="customer-{customer.pk}-statement.csv"'
    )
    writer = csv.writer(response)
    writer.writerow(
        (
            "Date",
            "Type",
            "Invoice number",
            "Billed",
            "Payment",
            "Method",
            "Reference",
            "Balance",
        )
    )
    for entry in entries:
        reference = entry["reference"]
        # Keep customer-entered text from being evaluated as a spreadsheet formula.
        if reference.lstrip().startswith(("=", "+", "-", "@")) or reference.startswith(
            ("\t", "\r", "\n")
        ):
            reference = "'" + reference
        charge = entry["charge"]
        writer.writerow(
            (
                entry["date"],
                entry["kind"],
                entry["invoice"].invoice_number,
                (
                    ("Unavailable" if charge is None else charge)
                    if entry["kind"] == "Invoice"
                    else ""
                ),
                entry["payment"],
                entry["method"],
                reference,
                entry["balance"] if entry["balance"] is not None else "Unavailable",
            )
        )
    return response
