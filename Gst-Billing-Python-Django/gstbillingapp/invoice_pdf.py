from io import BytesIO
from xml.sax.saxutils import escape

from django.template.defaultfilters import floatformat


def build_invoice_pdf(invoice, invoice_data, profile, total_in_words):
    return build_sales_document_pdf(
        "Invoice",
        invoice.invoice_number,
        invoice.invoice_date,
        invoice_data,
        profile,
        total_in_words=total_in_words,
    )


def build_quotation_pdf(quotation, details, profile):
    return build_sales_document_pdf(
        "Quotation", quotation.pk, quotation.created_on, details, profile
    )


def build_sales_document_pdf(title, number, date, invoice_data, profile, *, total_in_words=None):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import (
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    output = BytesIO()
    page = SimpleDocTemplate(
        output,
        pagesize=landscape(A4),
        leftMargin=28,
        rightMargin=28,
        topMargin=28,
        bottomMargin=28,
        title=f"{title} {number}",
    )
    styles = getSampleStyleSheet()
    styles["BodyText"].fontSize = 9
    styles["BodyText"].leading = 12

    def paragraph(value, style="BodyText"):
        return Paragraph(
            escape(str(value if value is not None else "")).replace("\n", "<br/>"),
            styles[style],
        )

    def party_details(name, address, phone, gst, email=None):
        fields = [name, address]
        fields.extend(
            f"{label}: {value}"
            for label, value in (("Phone", phone), ("GST No", gst), ("Email", email))
            if value
        )
        return "\n".join(str(value) for value in fields if value)

    content = [
        paragraph(title, "Title"),
        paragraph(
            f"{title} No: {number}    |    Date: {date:%d %b %Y}"
        ),
        Spacer(1, 12),
        Table(
            [
                [
                    paragraph("Billed From" if title == "Invoice" else "Prepared By", "Heading3"),
                    paragraph("Billed To" if title == "Invoice" else "Prepared For", "Heading3"),
                ],
                [
                    paragraph(
                        party_details(
                            profile.business_title,
                            profile.business_address,
                            profile.business_phone,
                            profile.business_gst,
                            profile.business_email,
                        )
                    ),
                    paragraph(
                        party_details(
                            invoice_data.get("customer_name"),
                            invoice_data.get("customer_address"),
                            invoice_data.get("customer_phone"),
                            invoice_data.get("customer_gst"),
                        )
                    ),
                ],
            ],
            colWidths=[page.width / 2] * 2,
            style=[("VALIGN", (0, 0), (-1, -1), "TOP")],
        ),
        Spacer(1, 10),
    ]
    if invoice_data.get("vehicle_number"):
        content.append(paragraph(f"Vehicle No: {invoice_data['vehicle_number']}"))

    taxes = ["IGST"] if invoice_data.get("igstcheck") else ["CGST", "SGST"]
    headings = [
        "#",
        "Item",
        "HSN / SAC",
        "Unit",
        "Qty",
        "Rate (INR)",
        "Taxable (INR)",
        "GST (%)",
    ]
    headings += [f"{tax} (INR)" for tax in taxes] + ["Total (INR)"]
    rows = [[paragraph(heading) for heading in headings]]
    for index, item in enumerate(invoice_data["items"], start=1):
        fields = [
            index,
            item.get("invoice_product"),
            item.get("invoice_hsn"),
            item.get("invoice_unit"),
            item.get("invoice_qty"),
        ]
        fields.extend(
            floatformat(item.get(key), 2)
            for key in ("invoice_rate_without_gst", "invoice_amt_without_gst")
        )
        fields.append(item.get("invoice_gst_percentage"))
        amount_keys = [f"invoice_amt_{tax.lower()}" for tax in taxes] + [
            "invoice_amt_with_gst"
        ]
        fields.extend(floatformat(item.get(key), 2) for key in amount_keys)
        rows.append([paragraph(value) for value in fields])

    widths = [26, 138, 66, 48, 52, 68, 80, 54] + [76] * len(taxes) + [84]
    line_items = Table(rows, colWidths=widths, repeatRows=1, hAlign="LEFT")
    line_items.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2e8f0")),
                (
                    "ROWBACKGROUNDS",
                    (0, 1),
                    (-1, -1),
                    [colors.white, colors.HexColor("#f8fafc")],
                ),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LINEBELOW", (0, 0), (-1, 0), 0.5, colors.grey),
            ]
        )
    )
    content.extend([line_items, Spacer(1, 12)])

    totals = [("Taxable Amount", "without_gst")]
    totals += [(tax, tax.lower()) for tax in taxes]
    totals.append((f"{title} Total", "with_gst"))
    totals_table = Table(
        [
            [
                paragraph(label),
                paragraph(
                    f"INR {floatformat(invoice_data.get('invoice_total_amt_' + key), 2)}"
                ),
            ]
            for label, key in totals
        ],
        colWidths=[175, 120],
        hAlign="RIGHT",
    )
    totals_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#e2e8f0")),
            ]
        )
    )
    content.append(totals_table)
    if total_in_words is not None:
        content.extend(
            [
                Spacer(1, 8),
                paragraph(f"Invoice Total In Words: {total_in_words} only."),
                Spacer(1, 16),
                paragraph("Authorized Signatory"),
            ]
        )
    page.build(content)
    output.seek(0)
    return output


def build_payment_receipt_pdf(payment, business_name, balance):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    invoice = payment.invoice
    customer = invoice.invoice_customer
    fields = [
        ("Invoice number", invoice.invoice_number),
        ("Customer", customer.customer_name if customer else "Unavailable"),
        ("Payment date", payment.paid_on.strftime("%d %b %Y")),
        ("Payment method", payment.get_method_display()),
        ("Reference", payment.reference or "None recorded"),
        ("Amount received", f"INR {payment.amount:,.2f}"),
        ("Balance after payment", f"INR {balance:,.2f}" if balance is not None else "Unavailable"),
    ]
    output = BytesIO()
    document = SimpleDocTemplate(output, pagesize=A4, title=f"Payment receipt {payment.pk}")
    styles = getSampleStyleSheet()
    rows = [
        [Paragraph(label, styles["BodyText"]), Paragraph(escape(str(value)), styles["BodyText"])]
        for label, value in fields
    ]
    table = Table(rows, colWidths=[140, document.width - 140])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#e8f2ef")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ("LINEABOVE", (0, -2), (-1, -2), 0.5, colors.HexColor("#80bcb0")),
    ]))
    document.build([
        Paragraph("Payment receipt", styles["Title"]),
        Paragraph(escape(business_name or "GST Billing"), styles["Heading2"]),
        Paragraph(f"Receipt #{payment.pk}", styles["BodyText"]),
        Spacer(1, 16),
        table,
    ])
    output.seek(0)
    return output
