from django.contrib import admin
from .models import Category, CompetitorPrice, Customer, Order, OrderItem, Payment, Product, Review

admin.site.site_header = "VISTORA Store Management"
admin.site.site_title = "VISTORA Admin"
admin.site.index_title = "Manage your store"


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "slug")
    prepopulated_fields = {"slug": ("name",)}
    search_fields = ("name",)


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("name", "sku", "category", "price", "stock", "featured", "active")
    list_filter = ("category", "featured", "active")
    search_fields = ("name", "sku", "brand")
    prepopulated_fields = {"slug": ("name",)}
    list_editable = ("price", "stock", "featured", "active")


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    readonly_fields = ("product", "product_name", "product_code", "quantity", "unit_price", "line_total")


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ("order_number", "customer", "status", "grand_total", "created_at")
    list_filter = ("status", "created_at")
    search_fields = ("order_number", "customer__full_name", "customer__email")
    readonly_fields = ("order_number", "customer", "subtotal", "discount", "tax", "delivery", "grand_total", "created_at")
    inlines = (OrderItemInline,)


@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    list_display = ("full_name", "email", "phone", "city", "created_at")
    search_fields = ("full_name", "email", "phone", "city")


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ("reference", "order", "method", "status", "amount", "created_at")
    list_filter = ("method", "status")
    search_fields = ("reference", "order__order_number")


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = ("product", "customer_name", "rating", "created_at")
    list_filter = ("rating", "created_at")
    search_fields = ("product__name", "customer_name", "body")


@admin.register(CompetitorPrice)
class CompetitorPriceAdmin(admin.ModelAdmin):
    list_display = ("product", "source_name", "price", "currency", "source_type", "captured_at")
    list_filter = ("source_type", "currency")
    search_fields = ("product__name", "source_name", "extracted_name")
