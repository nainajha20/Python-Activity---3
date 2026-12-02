import base64
import uuid
from datetime import datetime
from decimal import Decimal
from io import BytesIO
from urllib.parse import urlencode

import qrcode
from django.conf import settings
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.db import transaction
from django.db.models import Avg, Count, Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from .analytics import build_dashboard_data, competitor_price_position
from .forms import CheckoutForm, PriceLookupForm, ProductFilterForm, ReportRangeForm, ReviewForm
from .models import Category, CompetitorPrice, Customer, Order, OrderItem, Payment, Product
from .queueing import OrderQueue, advance_order, cancel_order, process_next_order
from .reports import (
    build_sales_report, refresh_transaction_files, report_json, save_sales_report,
    transaction_rows, write_csv,
)
from .services import calculate_bill, scrape_product_page


def home(request):
    featured = Product.objects.filter(active=True, featured=True, stock__gt=0).select_related("category")[:4]
    categories = Category.objects.annotate(product_count=Count("products", filter=Q(products__active=True)))
    new_arrivals = Product.objects.filter(active=True).select_related("category").order_by("-created_at")[:4]
    return render(request, "store/home.html", {
        "featured_products": featured,
        "categories": categories,
        "new_arrivals": new_arrivals,
    })


def products(request):
    form = ProductFilterForm(request.GET or None)
    product_list = Product.objects.filter(active=True).select_related("category")
    if form.is_valid():
        data = form.cleaned_data
        if data.get("q"):
            term = data["q"].strip()
            product_list = product_list.filter(
                Q(name__icontains=term) | Q(brand__icontains=term) | Q(description__icontains=term) | Q(sku__icontains=term)
            )
        if data.get("category"):
            product_list = product_list.filter(category=data["category"])
        if data.get("code"):
            product_list = product_list.filter(sku__iexact=data["code"].strip())
        if data.get("min_price") is not None:
            product_list = product_list.filter(price__gte=data["min_price"])
        if data.get("max_price") is not None:
            product_list = product_list.filter(price__lte=data["max_price"])
        sort = data.get("sort")
        if sort == "price_asc":
            product_list = product_list.order_by("price", "name")
        elif sort == "price_desc":
            product_list = product_list.order_by("-price", "name")
        elif sort == "name":
            product_list = product_list.order_by("name")
    return render(request, "store/products.html", {
        "products": product_list,
        "filter_form": form,
        "result_count": product_list.count(),
    })


def product_detail(request, slug):
    product = get_object_or_404(Product.objects.select_related("category"), slug=slug, active=True)
    review_form = ReviewForm(request.POST or None)
    if request.method == "POST":
        if review_form.is_valid():
            review = review_form.save(commit=False)
            review.product = product
            review.save()
            messages.success(request, "Your review has been added.")
            return redirect("product_detail", slug=product.slug)
        messages.error(request, "Please correct the review form and try again.")
    reviews = product.reviews.all()
    rating_data = reviews.aggregate(average=Avg("rating"), count=Count("id"))
    return render(request, "store/product_detail.html", {
        "product": product,
        "reviews": reviews,
        "average_rating": rating_data["average"],
        "review_count": rating_data["count"],
        "review_form": review_form,
    })


def _cart_rows(request):
    cart_data = request.session.get("cart", {})
    rows = []
    cleaned_cart = {}
    ids = []
    for key, value in cart_data.items():
        try:
            product_id, quantity = int(key), int(value)
        except (TypeError, ValueError):
            continue
        if quantity > 0:
            ids.append(product_id)
            cleaned_cart[str(product_id)] = quantity
    product_map = {p.id: p for p in Product.objects.filter(id__in=ids, active=True)}
    for product_id, quantity in ((int(k), v) for k, v in cleaned_cart.items()):
        product = product_map.get(product_id)
        if not product or product.stock < 1:
            continue
        quantity = min(quantity, product.stock)
        cleaned_cart[str(product_id)] = quantity
        rows.append({
            "product": product,
            "quantity": quantity,
            "unit_price": product.price,
            "line_total": product.price * quantity,
        })
    if cleaned_cart != cart_data:
        request.session["cart"] = cleaned_cart
        request.session.modified = True
    rows.sort(key=lambda row: row["product"].name.lower())
    return rows


def cart(request):
    rows = _cart_rows(request)
    bill = calculate_bill(rows)
    return render(request, "store/cart.html", {"cart_rows": rows, "bill": bill})


@require_POST
def cart_add(request, product_id):
    product = get_object_or_404(Product, id=product_id, active=True)
    try:
        quantity = int(request.POST.get("quantity", "1"))
    except (TypeError, ValueError):
        quantity = 1
    quantity = max(1, min(quantity, 20))
    if product.stock < 1:
        messages.error(request, "This product is currently out of stock.")
        return redirect("product_detail", slug=product.slug)
    cart_data = request.session.get("cart", {})
    current = int(cart_data.get(str(product.id), 0))
    if current + quantity > product.stock:
        messages.warning(request, f"Only {product.stock} unit(s) are available. Your bag quantity was adjusted.")
        quantity = max(0, product.stock - current)
    if quantity:
        cart_data[str(product.id)] = current + quantity
        request.session["cart"] = cart_data
        request.session.modified = True
        messages.success(request, f"{product.name} added to your bag.")
    else:
        messages.info(request, "Your bag already contains all available stock for this product.")
    next_url = request.POST.get("next")
    return redirect(next_url if next_url in {"/cart/", "/products/"} else "cart")


@require_POST
def cart_update(request, product_id):
    product = get_object_or_404(Product, id=product_id, active=True)
    try:
        quantity = int(request.POST.get("quantity", "1"))
    except (TypeError, ValueError):
        quantity = 1
    cart_data = request.session.get("cart", {})
    if quantity <= 0:
        cart_data.pop(str(product_id), None)
        messages.info(request, "Item removed from your bag.")
    elif quantity > product.stock:
        cart_data[str(product_id)] = product.stock
        messages.warning(request, f"Only {product.stock} unit(s) are available. Quantity updated to match stock.")
    else:
        cart_data[str(product_id)] = quantity
        messages.success(request, "Bag quantity updated.")
    request.session["cart"] = cart_data
    request.session.modified = True
    return redirect("cart")


@require_POST
def cart_remove(request, product_id):
    cart_data = request.session.get("cart", {})
    cart_data.pop(str(product_id), None)
    request.session["cart"] = cart_data
    request.session.modified = True
    messages.info(request, "Item removed from your bag.")
    return redirect("cart")


def checkout(request):
    rows = _cart_rows(request)
    if not rows:
        messages.info(request, "Your bag is empty. Add a product before checkout.")
        return redirect("products")
    bill = calculate_bill(rows)
    form = CheckoutForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                # Recheck stock inside the transaction before confirming the order.
                locked_rows = []
                for row in rows:
                    product = Product.objects.select_for_update().get(pk=row["product"].pk, active=True)
                    quantity = row["quantity"]
                    if product.stock < quantity:
                        raise ValueError(f"Only {product.stock} unit(s) of {product.name} remain. Please update your bag.")
                    locked_rows.append({"product": product, "quantity": quantity, "unit_price": product.price})

                final_bill = calculate_bill(locked_rows)
                data = form.cleaned_data
                customer = Customer.objects.filter(email__iexact=data["email"], phone=data["phone"]).first()
                if customer:
                    customer.full_name = data["full_name"]
                    customer.address = data["address"]
                    customer.city = data["city"]
                    customer.pincode = data["pincode"]
                    customer.save()
                else:
                    customer = Customer.objects.create(
                        full_name=data["full_name"], email=data["email"], phone=data["phone"],
                        address=data["address"], city=data["city"], pincode=data["pincode"],
                    )

                order = Order.objects.create(
                    order_number=f"VST-{datetime.now().strftime('%y%m%d')}-{uuid.uuid4().hex[:7].upper()}",
                    customer=customer,
                    status="PLACED",
                    subtotal=final_bill["subtotal"],
                    discount=final_bill["discount"],
                    tax=final_bill["tax"],
                    delivery=final_bill["delivery"],
                    grand_total=final_bill["grand_total"],
                )
                for row in locked_rows:
                    product = row["product"]
                    quantity = row["quantity"]
                    unit_price = product.price
                    OrderItem.objects.create(
                        order=order, product=product, product_name=product.name, product_code=product.sku,
                        quantity=quantity, unit_price=unit_price, line_total=unit_price * quantity,
                    )
                    product.stock -= quantity
                    product.save(update_fields=["stock", "updated_at"])

                method = data["payment_method"]
                payment_status = "PENDING" if method == "COD" else "SIMULATED"
                Payment.objects.create(
                    order=order,
                    method=method,
                    status=payment_status,
                    amount=final_bill["grand_total"],
                    reference=f"VSTPAY-{uuid.uuid4().hex[:12].upper()}",
                )
        except Product.DoesNotExist:
            messages.error(request, "A product in your bag is no longer available. Please review your bag.")
            return redirect("cart")
        except ValueError as exc:
            messages.error(request, str(exc))
            return redirect("cart")

        request.session["cart"] = {}
        # Only the browser that placed an order may view its confirmation page.
        request.session["my_orders"] = (request.session.get("my_orders", []) + [order.id])[-20:]
        request.session.modified = True
        refresh_transaction_files()
        return redirect("order_success", order_id=order.id)

    upi_payload = urlencode({
        "pa": settings.DEMO_UPI_ID,
        "pn": "VISTORA Demo",
        "am": f"{bill['grand_total']:.2f}",
        "cu": "INR",
        "tn": "VISTORA demo order",
    })
    qr_image = qrcode.make(f"upi://pay?{upi_payload}")
    qr_buffer = BytesIO()
    qr_image.save(qr_buffer, format="PNG")
    upi_qr_data_uri = "data:image/png;base64," + base64.b64encode(qr_buffer.getvalue()).decode("ascii")
    return render(request, "store/checkout.html", {
        "form": form,
        "cart_rows": rows,
        "bill": bill,
        "upi_qr_data_uri": upi_qr_data_uri,
        "demo_upi_id": settings.DEMO_UPI_ID,
    })


def order_success(request, order_id):
    order = get_object_or_404(Order.objects.select_related("customer", "payment").prefetch_related("items"), pk=order_id)
    if not (request.user.is_staff or order.id in request.session.get("my_orders", [])):
        raise Http404("Order not found.")
    return render(request, "store/order_success.html", {"order": order})


@staff_member_required
def insights(request):
    data = build_dashboard_data()
    return render(request, "store/insights.html", data)


def price_compare(request):
    form = PriceLookupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        scraped = None
        scrape_error = None
        try:
            scraped = scrape_product_page(data["page_url"])
        except Exception as exc:
            scrape_error = str(exc)

        final_price = scraped["price"] if scraped and scraped["price"] is not None else data["manual_price"]
        if final_price is None:
            messages.error(request, f"No product price could be extracted. {scrape_error or 'Enter the displayed price in the fallback field and submit again.'}")
        else:
            is_scraped = scraped is not None and scraped["price"] is not None
            CompetitorPrice.objects.create(
                product=data["product"],
                source_name=data["source_name"],
                source_url=(scraped["url"] if scraped else data["page_url"]),
                extracted_name=(scraped["title"] if scraped else "Manually entered price"),
                price=final_price,
                currency=(scraped["currency"] if is_scraped else "INR"),
                description=(scraped["description"] if scraped else "Price entered manually because automatic extraction was unavailable."),
                source_type="SCRAPED" if is_scraped else "MANUAL",
            )
            if is_scraped:
                messages.success(request, f"Price extracted and saved for {data['product'].name}.")
            else:
                messages.success(request, f"Comparison price saved for {data['product'].name} using your manual entry.")
            if scrape_error:
                messages.info(request, "The website did not provide readable price metadata; the fallback price was saved.")
            return redirect("price_compare")

    selected_product_id = request.GET.get("product")
    comparisons = CompetitorPrice.objects.select_related("product").all()
    selected_product = None
    if selected_product_id and selected_product_id.isdigit():
        selected_product = Product.objects.filter(pk=int(selected_product_id), active=True).first()
        if selected_product:
            comparisons = comparisons.filter(product=selected_product)
    else:
        comparisons = comparisons[:30]
    return render(request, "store/price_compare.html", {
        "form": form,
        "comparisons": comparisons,
        "selected_product": selected_product,
        "products": Product.objects.filter(active=True).order_by("name"),
        "position_rows": competitor_price_position(
            Product.objects.filter(active=True, pk=selected_product.pk) if selected_product else Product.objects.filter(active=True)
        ),
    })


@staff_member_required
def export_orders_csv(request):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="vistora-orders.csv"'
    response.write("\ufeff")
    orders = Order.objects.select_related("customer", "payment").prefetch_related("items").order_by("-created_at")
    write_csv(transaction_rows(orders), response)
    return response


@staff_member_required
def export_summary_json(request):
    data = build_dashboard_data()
    transactions = []
    for order in Order.objects.select_related("customer", "payment").prefetch_related("items").order_by("-created_at"):
        payment = getattr(order, "payment", None)
        transactions.append({
            "order_number": order.order_number,
            "date": order.created_at.isoformat(),
            "customer": {
                "name": order.customer.full_name,
                "email": order.customer.email,
                "phone": order.customer.phone,
                "city": order.customer.city,
                "pincode": order.customer.pincode,
            },
            "status": order.get_status_display(),
            "bill": {
                "subtotal": str(order.subtotal),
                "discount": str(order.discount),
                "tax": str(order.tax),
                "delivery": str(order.delivery),
                "grand_total": str(order.grand_total),
            },
            "items": [
                {"product": item.product_name, "product_code": item.product_code, "quantity": item.quantity, "unit_price": str(item.unit_price), "line_total": str(item.line_total)}
                for item in order.items.all()
            ],
            "payment": {
                "method": payment.get_method_display() if payment else "",
                "status": payment.get_status_display() if payment else "",
                "reference": payment.reference if payment else "",
                "amount": str(payment.amount) if payment else "",
            },
        })
    payload = {
        "system": "VISTORA",
        "generated_at": datetime.now().astimezone().isoformat(),
        "sales": {
            "revenue": str(data["revenue"]),
            "orders": data["order_count"],
            "customers": data["customer_count"],
            "average_order_value": str(data["average_order"]),
        },
        "inventory": {
            key: (str(value) if isinstance(value, Decimal) else value)
            for key, value in data["inventory"].items()
        },
        "top_products": data["top_products"],
        "category_sales": data["category_sales"],
        "review_keywords": data["keywords"],
        "review_phrases": data["phrases"],
        "review_sentiment": data["sentiment"],
        "price_statistics": data["price_stats"],
        "price_position": data["price_position"],
        "daily_sales_trend": data["sales_trend"],
        "transactions": transactions,
    }
    response = JsonResponse(payload, json_dumps_params={"indent": 2})
    response["Content-Disposition"] = 'attachment; filename="vistora-insights.json"'
    return response


# ---------------------------------------------------------------- order queue (staff only)

@staff_member_required
def order_queue(request):
    queue = OrderQueue.from_database()
    in_progress = Order.objects.filter(status__in=["PROCESSING", "SHIPPED"]).select_related("customer", "payment").order_by("created_at", "id")
    return render(request, "store/order_queue.html", {
        "queue": list(queue),
        "queue_length": len(queue),
        "next_order": queue.peek(),
        "in_progress": in_progress,
    })


@staff_member_required
@require_POST
def order_process_next(request):
    order = process_next_order()
    if order:
        refresh_transaction_files()
        messages.success(request, f"Order {order.order_number} was taken from the front of the queue and is now being processed.")
    else:
        messages.info(request, "The queue is empty. There are no new orders to process.")
    return redirect("order_queue")


@staff_member_required
@require_POST
def order_advance(request, order_id):
    new_status = advance_order(order_id)
    if new_status:
        refresh_transaction_files()
        messages.success(request, f"Order status updated to {new_status.title()}.")
    else:
        messages.error(request, "That order cannot be moved to the next status.")
    return redirect("order_queue")


@staff_member_required
@require_POST
def order_cancel(request, order_id):
    if cancel_order(order_id):
        refresh_transaction_files()
        messages.success(request, "Order cancelled and its units were returned to stock.")
    else:
        messages.error(request, "Only orders that have not shipped can be cancelled.")
    return redirect("order_queue")


# ---------------------------------------------------------------- sales report (staff only)

@staff_member_required
def sales_report(request):
    form = ReportRangeForm(request.GET or None)
    report = None
    if not form.is_bound or form.is_valid():
        cleaned = form.cleaned_data if form.is_bound else {}
        report = build_sales_report(cleaned.get("start"), cleaned.get("end"))

    download = request.GET.get("download")
    if report and download in {"csv", "json"}:
        label = f"{report['start'] or 'start'}_to_{report['end'] or 'today'}"
        if download == "csv":
            response = HttpResponse(content_type="text/csv; charset=utf-8")
            response.write("\ufeff")
            write_csv(report["transactions"], response)
        else:
            response = HttpResponse(report_json(report), content_type="application/json; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="vistora-sales-{label}.{download}"'
        return response

    query = urlencode({key: value for key, value in request.GET.items() if key in {"start", "end"} and value})
    return render(request, "store/sales_report.html", {"form": form, "report": report, "query": query})


@staff_member_required
@require_POST
def sales_report_save(request):
    form = ReportRangeForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Please choose a valid date range before saving the report.")
        return redirect("sales_report")
    start, end = form.cleaned_data.get("start"), form.cleaned_data.get("end")
    try:
        csv_path, json_path = save_sales_report(build_sales_report(start, end))
    except OSError as exc:
        messages.error(request, f"The report files could not be saved: {exc}")
    else:
        messages.success(request, f"Saved {csv_path.name} and {json_path.name} in the reports/sales folder.")
    query = urlencode({key: value.isoformat() for key, value in (("start", start), ("end", end)) if value})
    return redirect(f"{reverse('sales_report')}?{query}" if query else "sales_report")
