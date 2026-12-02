from django.urls import path
from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("products/", views.products, name="products"),
    path("product/<slug:slug>/", views.product_detail, name="product_detail"),
    path("cart/", views.cart, name="cart"),
    path("cart/add/<int:product_id>/", views.cart_add, name="cart_add"),
    path("cart/update/<int:product_id>/", views.cart_update, name="cart_update"),
    path("cart/remove/<int:product_id>/", views.cart_remove, name="cart_remove"),
    path("checkout/", views.checkout, name="checkout"),
    path("order/<int:order_id>/success/", views.order_success, name="order_success"),
    path("insights/", views.insights, name="insights"),
    path("price-compare/", views.price_compare, name="price_compare"),
    path("manage/orders/", views.order_queue, name="order_queue"),
    path("manage/orders/process-next/", views.order_process_next, name="order_process_next"),
    path("manage/orders/<int:order_id>/advance/", views.order_advance, name="order_advance"),
    path("manage/orders/<int:order_id>/cancel/", views.order_cancel, name="order_cancel"),
    path("reports/sales/", views.sales_report, name="sales_report"),
    path("reports/sales/save/", views.sales_report_save, name="sales_report_save"),
    path("reports/orders.csv", views.export_orders_csv, name="export_orders_csv"),
    path("reports/summary.json", views.export_summary_json, name="export_summary_json"),
]
