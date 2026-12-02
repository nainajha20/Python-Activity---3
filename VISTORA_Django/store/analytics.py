from decimal import Decimal
import numpy as np
import pandas as pd
from django.utils import timezone
from .models import CompetitorPrice, Order, OrderItem, Product, Review
from .queueing import OrderQueue
from .stats import price_position, price_statistics, sales_trend, stock_statistics
from .text_analysis import review_keywords, review_phrases, sentiment_summary


def competitor_price_position(products):
    """Compare each product's price with the latest saved price from other stores (Pandas)."""
    products = list(products)
    our_prices = {p.name: p.price for p in products}
    rows = [
        {"product": c.product.name, "source": c.source_name, "price": float(c.price), "captured_at": c.captured_at}
        for c in CompetitorPrice.objects.filter(price__isnull=False, currency="INR", product__in=products).select_related("product")
    ]
    return price_position(our_prices, rows)


def build_dashboard_data():
    products = list(Product.objects.filter(active=True).select_related("category"))
    orders = Order.objects.exclude(status="CANCELLED").select_related("customer")
    items = list(OrderItem.objects.filter(order__status__in=["PLACED", "PROCESSING", "SHIPPED", "DELIVERED"]).select_related("product", "order", "order__customer"))

    stock_info = stock_statistics([p.stock for p in products])
    low_stock = [p for p in products if p.stock <= 5]
    inventory = {
        "products": len(products),
        "units": stock_info["units"],
        "low_stock": len(low_stock),
        "average_stock": stock_info["mean"],
        "median_stock": stock_info["median"],
        "stock_std": stock_info["std"],
        "stock_value": sum((p.price * p.stock for p in products), Decimal("0.00")),
    }
    price_stats = price_statistics([p.price for p in products], [p.name for p in products])

    order_values = list(orders.values_list("grand_total", flat=True))
    revenue_array = np.array([float(value) for value in order_values], dtype=float)
    revenue = float(np.sum(revenue_array)) if revenue_array.size else 0.0
    average_order = float(np.mean(revenue_array)) if revenue_array.size else 0.0

    if items:
        frame = pd.DataFrame([
            {
                "product": row.product_name,
                "category": row.product.category.name if row.product else "Uncategorised",
                "quantity": row.quantity,
                "revenue": float(row.line_total),
                "customer_id": row.order.customer_id,
                "customer": row.order.customer.full_name,
                "city": row.order.customer.city,
            }
            for row in items
        ])
        top_products = frame.groupby("product", as_index=False).agg(units=("quantity", "sum"), revenue=("revenue", "sum")).sort_values(["units", "revenue"], ascending=False).head(5).to_dict("records")
        category_sales = frame.groupby("category", as_index=False).agg(units=("quantity", "sum"), revenue=("revenue", "sum")).sort_values("revenue", ascending=False).to_dict("records")
        city_sales = frame.groupby("city", as_index=False).agg(units=("quantity", "sum"), revenue=("revenue", "sum")).sort_values("revenue", ascending=False).head(5).to_dict("records")
        customer_spend = frame.groupby(["customer_id", "customer"], as_index=False).agg(spend=("revenue", "sum"), items=("quantity", "sum")).sort_values("spend", ascending=False).head(5).to_dict("records")
    else:
        top_products, category_sales, city_sales, customer_spend = [], [], [], []

    reviews = Review.objects.select_related("product")
    review_texts = [f"{title}. {body}" for title, body in reviews.values_list("title", "body")]
    keywords = review_keywords(review_texts)
    phrases = review_phrases(review_texts)
    sentiment = sentiment_summary(review_texts)
    max_keyword = max([count for _, count in keywords], default=1)

    trend = sales_trend([
        {"date": timezone.localtime(created).date(), "revenue": float(total)}
        for created, total in orders.values_list("created_at", "grand_total")
    ])
    recent_trend = trend[-14:]
    peak = max((row["revenue"] for row in recent_trend), default=0)
    for row in recent_trend:
        row["width"] = max(2, int(row["revenue"] / peak * 100)) if peak and row["revenue"] else 0

    position = competitor_price_position(products)

    waiting_queue = OrderQueue.from_database()

    return {
        "revenue": Decimal(str(round(revenue, 2))),
        "average_order": Decimal(str(round(average_order, 2))),
        "order_count": orders.count(),
        "customer_count": orders.values("customer_id").distinct().count(),
        "inventory": inventory,
        "low_stock_products": low_stock,
        "top_products": top_products,
        "category_sales": category_sales,
        "city_sales": city_sales,
        "customer_spend": customer_spend,
        "keywords": [{"word": word, "count": count, "width": max(12, int(count / max_keyword * 100))} for word, count in keywords],
        "phrases": [{"phrase": phrase, "count": count} for phrase, count in phrases],
        "sentiment": sentiment,
        "price_stats": price_stats,
        "price_position": position,
        "sales_trend": recent_trend,
        "review_count": reviews.count(),
        "recent_orders": orders.order_by("-created_at")[:8],
        "pending_order_queue": list(waiting_queue)[:8],
        "queue_length": len(waiting_queue),
        "sales_order_count": len(order_values),
    }
