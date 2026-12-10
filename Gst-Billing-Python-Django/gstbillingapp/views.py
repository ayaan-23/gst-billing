import datetime
import json
from decimal import Decimal
import num2words

from django.shortcuts import render
from django.shortcuts import redirect
from django.shortcuts import get_object_or_404
from django.http import FileResponse, HttpResponse
from django.http import JsonResponse
from django.db import transaction
from django.db.models import F, Max

from django.contrib.auth.decorators import login_required
from django.contrib.auth import login
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.views import LoginView
from django.urls import reverse

from .models import Customer
from .models import Invoice
from .models import Product, Quotation
from .models import UserProfile
from .models import Inventory
from .models import InventoryLog
from .models import Book
from .models import BookLog


from .utils import invoice_data_validator
from .utils import invoice_data_processor
from .utils import update_products_from_invoice
from .utils import update_inventory
from .utils import create_inventory
from .utils import add_customer_book
from .utils import auto_deduct_book_from_invoice
from .utils import remove_inventory_entries_for_invoice

from .forms import CustomerForm, InvoiceDueDateForm
from .forms import ProductForm
from .forms import UserProfileForm
from .forms import InventoryLogForm
from .forms import BookLogForm

# Create your views here.


# User Management =====================================


@login_required
def user_profile_edit(request):
    context = {}
    user_profile = get_object_or_404(UserProfile, user=request.user)
    context["user_profile_form"] = UserProfileForm(instance=user_profile)

    if request.method == "POST":
        user_profile_form = UserProfileForm(request.POST, instance=user_profile)
        user_profile_form.save()
        return redirect("user_profile")
    return render(request, "gstbillingapp/user_profile_edit.html", context)


@login_required
def user_profile(request):
    context = {}
    user_profile = get_object_or_404(UserProfile, user=request.user)
    context["user_profile"] = user_profile
    return render(request, "gstbillingapp/user_profile.html", context)


class BillingLoginView(LoginView):
    template_name = "gstbillingapp/login.html"
    redirect_authenticated_user = True

    def get_success_url(self):
        return self.get_redirect_url() or reverse("billing_dashboard")


def signup_view(request):
    if request.user.is_authenticated:
        return redirect("billing_dashboard")
    context = {}
    signup_form = UserCreationForm()
    profile_edit_form = UserProfileForm()
    context["signup_form"] = signup_form
    context["profile_edit_form"] = profile_edit_form

    if request.method == "POST":
        signup_form = UserCreationForm(request.POST)
        profile_edit_form = UserProfileForm(request.POST)
        context["signup_form"] = signup_form
        context["profile_edit_form"] = profile_edit_form

        if signup_form.is_valid():
            user = signup_form.save()
        else:
            context["error_message"] = signup_form.errors
            return render(request, "gstbillingapp/signup.html", context)
        if profile_edit_form.is_valid():
            userprofile = profile_edit_form.save(commit=False)
            userprofile.user = user
            userprofile.save()
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
            return redirect("billing_dashboard")

    return render(request, "gstbillingapp/signup.html", context)


# Invoice, products and customers ===============================================


@login_required
def invoice_create(request):
    # if business info is blank redirect to update it
    user_profile = get_object_or_404(UserProfile, user=request.user)
    if not user_profile.business_title:
        return redirect("user_profile_edit")

    context = {}
    context["default_invoice_number"] = Invoice.objects.filter(
        user=request.user
    ).aggregate(Max("invoice_number"))["invoice_number__max"]
    if not context["default_invoice_number"]:
        context["default_invoice_number"] = 1
    else:
        context["default_invoice_number"] += 1

    context["default_invoice_date"] = datetime.datetime.strftime(
        datetime.datetime.now(), "%Y-%m-%d"
    )

    context["due_date_form"] = InvoiceDueDateForm()
    if request.method != "POST":
        return render(request, "gstbillingapp/invoice_create.html", context)

    invoice_data = request.POST
    validation_error = invoice_data_validator(invoice_data)
    if validation_error:
        context["error_message"] = validation_error
        return render(request, "gstbillingapp/invoice_create.html", context)

    invoice_date = datetime.datetime.strptime(
        invoice_data["invoice-date"], "%Y-%m-%d"
    ).date()
    due_date_form = InvoiceDueDateForm(request.POST, invoice_date=invoice_date)
    if not due_date_form.is_valid():
        context["due_date_form"] = due_date_form
        context["default_invoice_date"] = invoice_date.isoformat()
        context["error_message"] = due_date_form.errors["due_date"][0]
        return render(request, "gstbillingapp/invoice_create.html", context)

    invoice_details = invoice_data_processor(invoice_data)
    with transaction.atomic():
        customer_fields = dict(
            user=request.user,
            customer_name=invoice_details["customer_name"],
            customer_address=invoice_details["customer_address"],
            customer_phone=invoice_details["customer_phone"],
            customer_gst=invoice_details["customer_gst"],
        )
        customer = Customer.objects.filter(**customer_fields).order_by("pk").first()
        if customer is None:
            customer = Customer.objects.create(**customer_fields)
            add_customer_book(customer)

        update_products_from_invoice(invoice_details, request)
        invoice = Invoice.objects.create(
            user=request.user,
            invoice_number=int(invoice_details["invoice_number"]),
            invoice_date=invoice_date,
            due_date=due_date_form.cleaned_data["due_date"],
            invoice_customer=customer,
            invoice_json=json.dumps(invoice_details),
        )
        update_inventory(invoice, request)
        auto_deduct_book_from_invoice(invoice)

    return redirect("invoice_viewer", invoice_id=invoice.pk)


@login_required
def invoice_viewer(request, invoice_id, download_pdf=False):
    invoice_obj = get_object_or_404(Invoice, user=request.user, id=invoice_id)
    user_profile = get_object_or_404(UserProfile, user=request.user)

    context = {}
    context["invoice"] = invoice_obj
    context["invoice_data"] = json.loads(invoice_obj.invoice_json)
    context["currency"] = "₹"
    context["total_in_words"] = num2words.num2words(
        int(Decimal(str(context["invoice_data"]["invoice_total_amt_with_gst"]))), lang="en_IN"
    ).title()
    context["user_profile"] = user_profile
    if download_pdf:
        from .invoice_pdf import build_invoice_pdf

        pdf = build_invoice_pdf(
            invoice_obj,
            context["invoice_data"],
            user_profile,
            context["total_in_words"],
        )
        response = FileResponse(
            pdf,
            as_attachment=True,
            filename=f"invoice-{invoice_obj.invoice_number}.pdf",
        )
        response["Cache-Control"] = "private, no-store"
        return response
    return render(request, "gstbillingapp/invoice_printer.html", context)


@login_required
def invoice_delete(request):
    if request.method == "POST":
        invoice_id = request.POST["invoice_id"]
        owned = Invoice.objects.filter(user=request.user, id=invoice_id)
        with transaction.atomic():
            owned.update(invoice_number=F("invoice_number"))
            invoice_obj = get_object_or_404(owned)
            quotation = Quotation.objects.filter(invoice=invoice_obj).first()
            if quotation:
                return redirect("quotation_detail", quotation_id=quotation.pk)
            if invoice_obj.payments.exists():
                return redirect("invoice_payments", invoice_id=invoice_obj.pk)
            if request.POST.getlist("inventory-del"):
                remove_inventory_entries_for_invoice(invoice_obj, request.user)
            invoice_obj.delete()
    return redirect("invoices")


@login_required
def customers(request):
    context = {}
    context["customers"] = Customer.objects.filter(user=request.user)
    return render(request, "gstbillingapp/customers.html", context)


@login_required
def products(request):
    context = {}
    context["products"] = Product.objects.filter(user=request.user)
    return render(request, "gstbillingapp/products.html", context)


@login_required
def customersjson(request):
    customers = list(Customer.objects.filter(user=request.user).values())
    return JsonResponse(customers, safe=False)


@login_required
def productsjson(request):
    products = list(Product.objects.filter(user=request.user).values())
    return JsonResponse(products, safe=False)


@login_required
def customer_edit(request, customer_id):
    customer_obj = get_object_or_404(Customer, user=request.user, id=customer_id)
    if request.method == "POST":
        customer_form = CustomerForm(request.POST, instance=customer_obj)
        if customer_form.is_valid():
            new_customer = customer_form.save()
            return redirect("customers")
    context = {}
    context["customer_form"] = CustomerForm(instance=customer_obj)
    return render(request, "gstbillingapp/customer_edit.html", context)


@login_required
def customer_delete(request):
    if request.method == "POST":
        customer_id = request.POST["customer_id"]
        customer_obj = get_object_or_404(Customer, user=request.user, id=customer_id)
        customer_obj.delete()
    return redirect("customers")


@login_required
def customer_add(request):
    if request.method == "POST":
        customer_form = CustomerForm(request.POST)
        new_customer = customer_form.save(commit=False)
        new_customer.user = request.user
        new_customer.save()
        # create customer book
        add_customer_book(new_customer)
        return redirect("customers")
    context = {}
    context["customer_form"] = CustomerForm()
    return render(request, "gstbillingapp/customer_edit.html", context)


@login_required
def product_edit(request, product_id):
    product = get_object_or_404(Product, user=request.user, pk=product_id)
    form = ProductForm(
        request.POST if request.method == "POST" else None, instance=product
    )
    if request.method == "POST" and form.is_valid():
        form.save()
        return redirect("products")
    return render(
        request,
        "gstbillingapp/product_edit.html",
        {"product_form": form, "heading": "Edit product"},
    )


@login_required
def product_add(request):
    form = ProductForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            product = form.save(commit=False)
            product.user = request.user
            product.save()
            create_inventory(product)
        return redirect("products")
    return render(
        request,
        "gstbillingapp/product_edit.html",
        {"product_form": form, "heading": "Add product"},
    )


@login_required
def product_delete(request):
    if request.method == "POST":
        product_id = request.POST["product_id"]
        product_obj = get_object_or_404(Product, user=request.user, id=product_id)
        product_obj.delete()
    return redirect("products")


# ================= Inventory Views ===========================
@login_required
def inventory(request):
    context = {}
    inventory_list = Inventory.objects.filter(
        user=request.user, product__user=request.user
    ).select_related("product", "last_log")
    context["low_stock_only"] = request.GET.get("stock") == "low"
    if context["low_stock_only"]:
        inventory_list = inventory_list.filter(
            current_stock__lte=F("product__reorder_level")
        )
    context["inventory_list"] = inventory_list
    context["untracked_products"] = Product.objects.filter(
        user=request.user, inventory=None
    )
    return render(request, "gstbillingapp/inventory.html", context)


@login_required
def inventory_logs(request, inventory_id):
    context = {}
    inventory = get_object_or_404(Inventory, id=inventory_id, user=request.user)
    inventory_logs = InventoryLog.objects.filter(
        user=request.user, product=inventory.product
    ).order_by("-id")
    context["inventory"] = inventory
    context["inventory_logs"] = inventory_logs
    return render(request, "gstbillingapp/inventory_logs.html", context)


@login_required
def inventory_logs_add(request, inventory_id):
    context = {}
    inventory = get_object_or_404(Inventory, id=inventory_id, user=request.user)
    inventory_logs = Inventory.objects.filter(
        user=request.user, product=inventory.product
    )
    context["inventory"] = inventory
    context["inventory_logs"] = inventory_logs
    context["form"] = InventoryLogForm()

    if request.method == "POST":
        inventory_log_form = InventoryLogForm(request.POST)
        invoice_no = request.POST["invoice_no"]
        invoice = None
        if invoice_no:
            try:
                invoice_no = int(invoice_no)
                invoice = Invoice.objects.get(
                    user=request.user, invoice_number=invoice_no
                )
            except (ValueError, Invoice.DoesNotExist, Invoice.MultipleObjectsReturned):
                context["error_message"] = "Incorrect invoice number %s" % (invoice_no,)
                return render(request, "gstbillingapp/inventory_logs_add.html", context)

        inventory_log = inventory_log_form.save(commit=False)
        inventory_log.user = request.user
        inventory_log.product = inventory.product
        if invoice:
            inventory_log.associated_invoice = invoice
        inventory_log.save()
        inventory.current_stock = inventory.current_stock + inventory_log.change
        inventory.last_log = inventory_log
        inventory.save()
        return redirect("inventory_logs", inventory.id)

    return render(request, "gstbillingapp/inventory_logs_add.html", context)


# ===================== Book views =============================


@login_required
def books(request):
    context = {}
    context["book_list"] = Book.objects.filter(user=request.user)
    return render(request, "gstbillingapp/books.html", context)


@login_required
def book_logs(request, book_id):
    context = {}
    book = get_object_or_404(Book, id=book_id, user=request.user)
    book_logs = BookLog.objects.filter(parent_book=book).order_by("-id")
    context["book"] = book
    context["book_logs"] = book_logs
    return render(request, "gstbillingapp/book_logs.html", context)


@login_required
def book_logs_add(request, book_id):
    context = {}
    book = get_object_or_404(Book, id=book_id, user=request.user)
    book_logs = BookLog.objects.filter(parent_book=book)
    context["book"] = book
    context["book_logs"] = book_logs
    context["form"] = BookLogForm()

    if request.method == "POST":
        book_log_form = BookLogForm(request.POST)
        invoice_no = request.POST["invoice_no"]
        invoice = None
        if invoice_no:
            try:
                invoice_no = int(invoice_no)
                invoice = Invoice.objects.get(
                    user=request.user, invoice_number=invoice_no
                )
            except (ValueError, Invoice.DoesNotExist, Invoice.MultipleObjectsReturned):
                context["error_message"] = "Incorrect invoice number %s" % (invoice_no,)
                return render(request, "gstbillingapp/book_logs_add.html", context)

        book_log = book_log_form.save(commit=False)
        book_log.parent_book = book
        if invoice:
            book_log.associated_invoice = invoice
        book_log.save()

        book.current_balance = book.current_balance + book_log.change
        book.last_log = book_log
        book.save()
        return redirect("book_logs", book.id)

    return render(request, "gstbillingapp/book_logs_add.html", context)
