import csv
import json
from datetime import timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from urllib.parse import urlencode

from django import forms
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import render
from django.utils.timezone import localdate
from django.views.decorators.http import require_safe

from .models import Invoice


AMOUNT_COLUMNS = (
    ("without_gst", "Taxable sales"),
    ("cgst", "CGST"),
    ("sgst", "SGST"),
    ("igst", "IGST"),
    ("with_gst", "Total billed"),
)


class SalesReportDates(forms.Form):
    start = forms.DateField(
        label="From", widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"})
    )
    end = forms.DateField(
        label="To", widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"})
    )

    def clean(self):
        dates = super().clean()
        start, end = dates.get("start"), dates.get("end")
        if start and end and end < start:
            self.add_error("end", "End date must be on or after the start date.")
        return dates


def reported_amount(value):
    try:
        amount = Decimal(str(value))
        if amount.is_finite():
            return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        pass
    return None


def report_rows(invoices):
    for invoice in invoices:
        try:
            details = json.loads(invoice.invoice_json)
        except (TypeError, ValueError):
            details = {}
        if not isinstance(details, dict):
            details = {}
        customer = details.get("customer_name")
        if not isinstance(customer, str) or not customer.strip():
            customer = invoice.invoice_customer.customer_name if invoice.invoice_customer else ""
        amounts = [
            reported_amount(details.get(f"invoice_total_amt_{key}"))
            for key, _ in AMOUNT_COLUMNS
        ]
        yield {"invoice": invoice, "customer": customer, "amounts": amounts}


def export_sales(start, end, rows):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="sales-gst-{start}-to-{end}.csv"'
    response["Cache-Control"] = "private, no-store"
    response.write("\ufeff")
    writer = csv.writer(response)
    writer.writerow(
        ["Invoice number", "Invoice date", "Customer"]
        + [f"{label} (INR)" for _, label in AMOUNT_COLUMNS]
    )
    for row in rows:
        invoice, customer = row["invoice"], row["customer"]
        if customer.lstrip().startswith(("=", "+", "-", "@")) or customer.startswith(("\t", "\r", "\n")):
            customer = "'" + customer
        writer.writerow([invoice.invoice_number, invoice.invoice_date, customer, *row["amounts"]])
    return response


@login_required
@require_safe
def sales_report(request):
    today = localdate()
    month_start = today.replace(day=1)
    last_month_end = month_start - timedelta(days=1)
    presets = (
        ("This month", urlencode({"start": month_start, "end": today})),
        ("Last month", urlencode({"start": last_month_end.replace(day=1), "end": last_month_end})),
    )
    dates = (
        request.GET
        if "start" in request.GET or "end" in request.GET
        else {"start": month_start.isoformat(), "end": today.isoformat()}
    )
    filters = SalesReportDates(dates)
    context = {"filters": filters, "presets": presets, "columns": AMOUNT_COLUMNS}
    if filters.is_valid():
        start, end = filters.cleaned_data["start"], filters.cleaned_data["end"]
        invoices = Invoice.objects.filter(
            user=request.user, invoice_date__range=(start, end)
        ).select_related("invoice_customer").order_by("invoice_date", "pk")
        rows = report_rows(invoices)
        if request.GET.get("format") == "csv":
            return export_sales(start, end, rows)
        rows = list(rows)
        summaries = [
            (label, sum(
                (row["amounts"][index] for row in rows if row["amounts"][index] is not None),
                Decimal("0.00"),
            ))
            for index, (_, label) in enumerate(AMOUNT_COLUMNS)
        ]
        context.update(
            rows=rows,
            summaries=summaries,
            missing_amounts=any(None in row["amounts"] for row in rows),
            export_query=urlencode({"start": start, "end": end, "format": "csv"}),
        )
    response = render(request, "gstbillingapp/sales_report.html", context)
    response["Cache-Control"] = "private, no-store"
    return response
