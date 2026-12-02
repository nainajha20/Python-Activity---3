import re
from decimal import Decimal
from django.core.validators import MinValueValidator, MaxValueValidator, RegexValidator
from django.db import models
from django.utils.text import slugify

sku_validator = RegexValidator(
    regex=r"^[A-Z0-9][A-Z0-9-]{3,19}$",
    message="Use 4–20 uppercase letters, numbers or hyphens for the product code.",
)
phone_validator = RegexValidator(
    regex=r"^[6-9][0-9]{9}$",
    message="Enter a valid 10-digit Indian mobile number.",
)
pincode_validator = RegexValidator(
    regex=r"^[1-9][0-9]{5}$",
    message="Enter a valid 6-digit PIN code.",
)


class Category(models.Model):
    name = models.CharField(max_length=80, unique=True)
    slug = models.SlugField(max_length=90, unique=True)
    description = models.CharField(max_length=240, blank=True)
    symbol = models.CharField(max_length=8, default="◇")

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "categories"

    def __str__(self):
        return self.name


class Product(models.Model):
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="products")
    name = models.CharField(max_length=140)
    slug = models.SlugField(max_length=160, unique=True)
    brand = models.CharField(max_length=80, blank=True)
    sku = models.CharField(max_length=20, unique=True, validators=[sku_validator])
    short_description = models.CharField(max_length=220)
    description = models.TextField()
    price = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    mrp = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    stock = models.PositiveIntegerField(default=0)
    image = models.CharField(max_length=255, default="images/placeholder.svg")
    featured = models.BooleanField(default=False)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-featured", "name"]
        indexes = [models.Index(fields=["sku"], name="store_produc_sku_8c6c11_idx"), models.Index(fields=["active", "category"], name="store_produc_active_74478f_idx")]

    def __str__(self):
        return f"{self.name} ({self.sku})"

    @property
    def discount_percent(self):
        if self.mrp and self.mrp > self.price:
            return int(((self.mrp - self.price) / self.mrp) * 100)
        return 0

    @property
    def in_stock(self):
        return self.stock > 0


class Customer(models.Model):
    full_name = models.CharField(max_length=120)
    email = models.EmailField(db_index=True)
    phone = models.CharField(max_length=10, validators=[phone_validator])
    address = models.TextField()
    city = models.CharField(max_length=80)
    pincode = models.CharField(max_length=6, validators=[pincode_validator])
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["full_name"]

    def __str__(self):
        return f"{self.full_name} · {self.phone}"


class Order(models.Model):
    STATUS_CHOICES = [
        ("PLACED", "Placed"),
        ("PROCESSING", "Processing"),
        ("SHIPPED", "Shipped"),
        ("DELIVERED", "Delivered"),
        ("CANCELLED", "Cancelled"),
    ]
    order_number = models.CharField(max_length=28, unique=True)
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="orders")
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="PLACED")
    subtotal = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    discount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    tax = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    delivery = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    grand_total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["status", "created_at"], name="store_order_status_99fa7c_idx")]

    def __str__(self):
        return self.order_number


class OrderItem(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey(Product, on_delete=models.SET_NULL, null=True, blank=True, related_name="order_items")
    product_name = models.CharField(max_length=140)
    product_code = models.CharField(max_length=20)
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)
    line_total = models.DecimalField(max_digits=12, decimal_places=2)

    def __str__(self):
        return f"{self.product_name} × {self.quantity}"


class Payment(models.Model):
    METHOD_CHOICES = [
        ("COD", "Cash on delivery"),
        ("UPI_DEMO", "UPI (demo)"),
        ("CARD_DEMO", "Card (demo)"),
    ]
    STATUS_CHOICES = [
        ("PENDING", "Pending collection"),
        ("SIMULATED", "Simulated (not charged)"),
    ]
    order = models.OneToOneField(Order, on_delete=models.CASCADE, related_name="payment")
    method = models.CharField(max_length=16, choices=METHOD_CHOICES)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    reference = models.CharField(max_length=36, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.reference} · {self.get_status_display()}"


class Review(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="reviews")
    customer_name = models.CharField(max_length=80)
    rating = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(5)])
    title = models.CharField(max_length=120)
    body = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.product.name} · {self.rating}/5"


class CompetitorPrice(models.Model):
    SOURCE_TYPES = [("SCRAPED", "Extracted from webpage"), ("MANUAL", "Entered manually"), ("SAMPLE", "Sample comparison")]
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="competitor_prices")
    source_name = models.CharField(max_length=100)
    source_url = models.URLField(max_length=600, blank=True)
    extracted_name = models.CharField(max_length=180, blank=True)
    price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    currency = models.CharField(max_length=8, default="INR")
    description = models.CharField(max_length=500, blank=True)
    source_type = models.CharField(max_length=12, choices=SOURCE_TYPES, default="SCRAPED")
    captured_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-captured_at"]

    def __str__(self):
        return f"{self.product.name} · {self.source_name}"
