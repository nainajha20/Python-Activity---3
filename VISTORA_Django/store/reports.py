"""Sales reports and CSV / JSON transaction files."""
import csv
import json
from decimal import Decimal
from pathlib import Path

import pandas as pd
from django.conf import settings
from django.utils import timezone

from .models import Order
from .services import money
from .stats import sales_trend

SALES_STATUSES = ["PLACED", "PROCESSING", "SHIPPED", "DELIVERED"]

TRANSACTION_FIELDS = [
    "order_number", "date", "customer", "email", "city", "status", "items",
    "subtotal", "discount", "tax", "delivery", "grand_total",
    "payment_method", "payment_status", "payment_reference",
]


def transaction_rows(orders):
    """One flat dictionary per order. Used for the CSV download and the saved CSV / JSON files."""
    rows = []
    for order in orders:
        payment = getattr(order, "payment", None)
        rows.append({
            "order_number": order.order_number,
            "date": timezone.localtime(order.created_at).strftime("%Y-%m-%d %H:%M"),
            "customer": order.customer.full_name,
            "email": order.customer.email,
            "city": order.customer.city,
            "status": order.get_status_display(),
            "items": "; ".join(f"{item.product_name} x{item.quantity}" for item in order.items.all()),
            "subtotal": str(order.subtotal),
            "discount": str(order.discount),
            "tax": str(order.tax),
            "delivery": str(order.delivery),
            "grand_total": str(order.grand_total),
            "payment_method": payment.get_method_display() if payment else "",
            "payment_status": payment.get_status_display() if payment else "",
            "payment_reference": payment.reference if payment else "",
        })
    return rows


def write_csv(rows, file_object):
    writer = csv.DictWriter(file_object, fieldnames=TRANSACTION_FIELDS)
    writer.writeheader()
    writer.writerows(rows)


def _all_orders():
    return Order.objects.select_related("customer", "payment").prefetch_related("items").order_by("created_at", "id")


def write_transaction_files():
    """Write every order to REPORTS_DIR/transactions.csv and transactions.json."""
    directory = Path(settings.REPORTS_DIR)
    directory.mkdir(parents=True, exist_ok=True)
    rows = transaction_rows(_all_orders())
    csv_path = directory / "transactions.csv"
    json_path = directory / "transactions.json"
    with csv_path.open("w", newline="", encoding="utf-8-sig") as handle:
        write_csv(rows, handle)
    with json_path.open("w", encoding="utf-8") as handle:
        json.dump({"generated_at": timezone.now().isoformat(), "count": len(rows), "transactions": rows}, handle, indent=2, ensure_ascii=False)
    return csv_path, json_path


def refresh_transaction_files():
    """Same as write_transaction_files, but a file-system problem never breaks the web request."""
    try:
        return write_transaction_files()
    except OSError:
        return None


def sales_orders(start=None, end=None):
    orders = Order.objects.filter(status__in=SALES_STATUSES)
    if start:
        orders = orders.filter(created_at__date__gte=start)
    if end:
        orders = orders.filter(created_at__date__lte=end)
    return orders.select_related("customer", "payment").prefetch_related("items__product__category").order_by("created_at", "id")


def build_sales_report(start=None, end=None):
    """Sales summary for an optional date range (cancelled orders are excluded)."""
    orders = list(sales_orders(start, end))
    zero = Decimal("0.00")
    revenue = sum((o.grand_total for o in orders), zero)
    summary = {
        "orders": len(orders),
        "customers": len({o.customer_id for o in orders}),
        "units": sum(item.quantity for o in orders for item in o.items.all()),
        "subtotal": sum((o.subtotal for o in orders), zero),
        "discount": sum((o.discount for o in orders), zero),
        "tax": sum((o.tax for o in orders), zero),
        "delivery": sum((o.delivery for o in orders), zero),
        "revenue": revenue,
        "average_order": money(revenue / len(orders)) if orders else zero,
    }

    item_rows = []
    for order in orders:
        for item in order.items.all():
            item_rows.append({
                "product": item.product_name,
                "category": item.product.category.name if item.product else "Uncategorised",
                "units": item.quantity,
                "revenue": float(item.line_total),
            })
    by_product, by_category = [], []
    if item_rows:
        frame = pd.DataFrame(item_rows)
        for key, target in (("product", by_product), ("category", by_category)):
            grouped = frame.groupby(key, as_index=False).agg(units=("units", "sum"), revenue=("revenue", "sum"))
            grouped = grouped.sort_values(["revenue", "units"], ascending=False)
            for row in grouped.itertuples(index=False):
                target.append({key: getattr(row, key), "units": int(row.units), "revenue": round(float(row.revenue), 2)})

    by_payment = {}
    for order in orders:
        payment = getattr(order, "payment", None)
        label = payment.get_method_display() if payment else "Not recorded"
        entry = by_payment.setdefault(label, {"method": label, "orders": 0, "amount": zero})
        entry["orders"] += 1
        entry["amount"] += order.grand_total

    trend = sales_trend([
        {"date": timezone.localtime(o.created_at).date(), "revenue": float(o.grand_total)} for o in orders
    ])
    peak = max((row["revenue"] for row in trend), default=0)
    for row in trend:
        row["width"] = max(2, int(row["revenue"] / peak * 100)) if peak and row["revenue"] else 0

    return {
        "start": start,
        "end": end,
        "summary": summary,
        "trend": trend,
        "by_product": by_product,
        "by_category": by_category,
        "by_payment": list(by_payment.values()),
        "transactions": transaction_rows(orders),
    }


def report_json(report):
    """Serialise a report (Decimals and dates become text)."""
    return json.dumps(report, indent=2, default=str, ensure_ascii=False)


def save_sales_report(report):
    """Save a sales report as CSV and JSON in REPORTS_DIR/sales/. Returns (csv_path, json_path)."""
    directory = Path(settings.REPORTS_DIR) / "sales"
    directory.mkdir(parents=True, exist_ok=True)
    stamp = timezone.localtime().strftime("%Y%m%d-%H%M%S")
    name = f"sales-report_{report['start'] or 'start'}_to_{report['end'] or 'today'}_{stamp}"
    csv_path = directory / f"{name}.csv"
    json_path = directory / f"{name}.json"
    with csv_path.open("w", newline="", encoding="utf-8-sig") as handle:
        write_csv(report["transactions"], handle)
    json_path.write_text(report_json(report), encoding="utf-8")
    return csv_path, json_path
