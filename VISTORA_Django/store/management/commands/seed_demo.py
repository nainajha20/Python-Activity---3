import random
from datetime import timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.utils import timezone
from django.utils.text import slugify

from store.models import Category, CompetitorPrice, Customer, Order, OrderItem, Payment, Product, Review
from store.reports import refresh_transaction_files
from store.services import calculate_bill

DEMO_CUSTOMERS = [
    ("Aarav Mehta", "aarav.demo@example.com", "9876501234", "12 Park Street", "Mumbai", "400001"),
    ("Diya Nair", "diya.demo@example.com", "9123456780", "45 MG Road", "Bengaluru", "560001"),
    ("Kabir Singh", "kabir.demo@example.com", "9988776655", "8 Civil Lines", "Delhi", "110001"),
    ("Meera Iyer", "meera.demo@example.com", "9012345678", "22 Anna Salai", "Chennai", "600002"),
    ("Rohit Das", "rohit.demo@example.com", "8765432109", "5 Salt Lake", "Kolkata", "700091"),
    ("Sneha Patil", "sneha.demo@example.com", "7890123456", "31 FC Road", "Pune", "411004"),
]


class Command(BaseCommand):
    help = "Create VISTORA's starter categories, products, reviews, sample price comparisons and demo orders."

    def add_arguments(self, parser):
        parser.add_argument(
            "--create-admin", action="store_true",
            help="Also create a demo staff login (admin / admin12345). For local demos only.",
        )

    def seed_orders(self, products):
        """Create about 20 sample orders over the last 30 days. Skipped if demo orders already exist."""
        if Order.objects.filter(order_number__startswith="VST-DEMO-").exists():
            return 0
        rng = random.Random(2026)
        customers = [
            Customer.objects.get_or_create(email=email, phone=phone, defaults={
                "full_name": name, "address": address, "city": city, "pincode": pincode,
            })[0]
            for name, email, phone, address, city, pincode in DEMO_CUSTOMERS
        ]
        stock = {product.pk: product.stock for product in products.values()}
        catalogue = list(products.values())
        count = 0
        for number in range(1, 21):
            days_ago = rng.randint(0, 29)
            when = timezone.now() - timedelta(days=days_ago, hours=rng.randint(0, 10), minutes=rng.randint(0, 59))
            cancelled = number == 8
            if days_ago >= 12:
                status = "DELIVERED"
            elif days_ago >= 6:
                status = "SHIPPED"
            elif days_ago >= 4:
                status = "PROCESSING"
            else:
                status = "PLACED"
            if cancelled:
                status = "CANCELLED"

            chosen = []
            for product in rng.sample(catalogue, rng.randint(1, 3)):
                quantity = min(rng.randint(1, 2), stock[product.pk])
                if quantity:
                    chosen.append((product, quantity))
            if not chosen:
                continue

            bill = calculate_bill([{"unit_price": product.price, "quantity": quantity} for product, quantity in chosen])
            order = Order.objects.create(
                order_number=f"VST-DEMO-{number:04d}", customer=rng.choice(customers), status=status,
                subtotal=bill["subtotal"], discount=bill["discount"], tax=bill["tax"],
                delivery=bill["delivery"], grand_total=bill["grand_total"],
            )
            Order.objects.filter(pk=order.pk).update(created_at=when, updated_at=when)
            for product, quantity in chosen:
                OrderItem.objects.create(
                    order=order, product=product, product_name=product.name, product_code=product.sku,
                    quantity=quantity, unit_price=product.price, line_total=product.price * quantity,
                )
                if not cancelled:
                    stock[product.pk] -= quantity
            method = rng.choice(["COD", "UPI_DEMO", "CARD_DEMO"])
            Payment.objects.create(
                order=order, method=method, status="PENDING" if method == "COD" else "SIMULATED",
                amount=bill["grand_total"], reference=f"VSTPAY-DEMO{number:04d}",
            )
            count += 1
        for product in catalogue:
            Product.objects.filter(pk=product.pk).update(stock=stock[product.pk])
        return count

    def handle(self, *args, **options):
        category_data = [
            ("Electronics", "electronics", "Everyday tech, audio and smart devices", "✳"),
            ("Fashion", "fashion", "Useful essentials with a clean design", "◇"),
            ("Home & Living", "home-living", "Thoughtful pieces for your space", "▤"),
            ("Beauty", "beauty", "Simple everyday care", "✦"),
        ]
        categories = {}
        for name, slug, description, symbol in category_data:
            categories[slug], _ = Category.objects.update_or_create(
                slug=slug,
                defaults={"name": name, "description": description, "symbol": symbol},
            )

        product_data = [
            {"sku": "VST-AUD-001", "name": "Studio Wireless Headphones", "slug": "studio-wireless-headphones", "brand": "Northline", "category": "electronics", "short_description": "Immersive sound, soft over-ear cushions and a clean matte finish.", "description": "Designed for focused listening at home, work or on the move. These wireless over-ear headphones feature cushioned ear cups, intuitive controls and a fold-flat profile for easy storage.", "price": "3499.00", "mrp": "4999.00", "stock": 18, "image": "images/headphones.jpg", "featured": True},
            {"sku": "VST-WAT-002", "name": "Aura Smart Watch", "slug": "aura-smart-watch", "brand": "Aurelia", "category": "electronics", "short_description": "A minimal smart watch for daily movement and notifications.", "description": "A sleek everyday smartwatch with a bright touch display, adjustable soft strap and activity-focused features. A balanced choice for workdays and weekends.", "price": "4299.00", "mrp": "5999.00", "stock": 14, "image": "images/smartwatch.jpg", "featured": True},
            {"sku": "VST-SNK-003", "name": "Everyday Court Sneakers", "slug": "everyday-court-sneakers", "brand": "Forme", "category": "fashion", "short_description": "A versatile low-top sneaker with a crisp white finish.", "description": "An easy-to-style court sneaker with a cushioned insole, classic lace-up fit and durable outsole. Pair it with casual and smart-casual looks.", "price": "2199.00", "mrp": "2999.00", "stock": 22, "image": "images/sneakers.jpg", "featured": True},
            {"sku": "VST-CAM-004", "name": "Mira Mirrorless Camera", "slug": "mira-mirrorless-camera", "brand": "Mira Labs", "category": "electronics", "short_description": "A compact camera concept for creative everyday photography.", "description": "A compact mirrorless camera body with a tactile grip and versatile lens mount. Its clean, considered design makes it a useful centrepiece for a creator's kit.", "price": "28999.00", "mrp": "32999.00", "stock": 5, "image": "images/camera.jpg", "featured": True},
            {"sku": "VST-HOM-005", "name": "Moss Ceramic Mug Set", "slug": "moss-ceramic-mug-set", "brand": "Sunday Form", "category": "home-living", "short_description": "A deep green ceramic mug with a warm, tactile finish.", "description": "A simple ceramic mug set made for slow mornings and desk-side coffee. The rich green glaze and understated silhouette sit comfortably in a modern kitchen.", "price": "799.00", "mrp": "1199.00", "stock": 30, "image": "images/mug-journal.jpg", "featured": False},
            {"sku": "VST-BTY-006", "name": "Amber Glow Face Serum", "slug": "amber-glow-face-serum", "brand": "Botanica", "category": "beauty", "short_description": "An amber glass dropper bottle for a simple skincare routine.", "description": "A lightweight facial serum concept presented in an amber glass bottle with a dropper. Check the product label and ingredients before use; imagery is illustrative.", "price": "1299.00", "mrp": "1599.00", "stock": 16, "image": "images/serum.jpg", "featured": False},
            {"sku": "VST-AUD-007", "name": "Pulse Portable Speaker", "slug": "pulse-portable-speaker", "brand": "Northline", "category": "electronics", "short_description": "A compact charcoal speaker for music around your space.", "description": "A portable Bluetooth speaker concept with a textured charcoal finish, simple controls and a compact shape suited to a shelf, desk or weekend bag.", "price": "1899.00", "mrp": "2499.00", "stock": 12, "image": "images/speaker.jpg", "featured": False},
            {"sku": "VST-FAS-008", "name": "Mila Everyday Crossbody Bag", "slug": "mila-everyday-crossbody-bag", "brand": "Forme", "category": "fashion", "short_description": "A structured tan crossbody bag with subtle gold hardware.", "description": "A structured everyday crossbody bag with a flap closure, adjustable strap and warm tan finish. Sized for essentials without feeling bulky.", "price": "2599.00", "mrp": "3499.00", "stock": 9, "image": "images/handbag.jpg", "featured": False},
        ]
        products = {}
        created_count = 0
        for item in product_data:
            defaults = dict(item)
            defaults["category"] = categories[item["category"]]
            defaults["price"] = Decimal(item["price"])
            defaults["mrp"] = Decimal(item["mrp"])
            sku = defaults.pop("sku")
            product, created = Product.objects.get_or_create(sku=sku, defaults=defaults)
            products[sku] = product
            created_count += int(created)

        review_data = [
            ("VST-AUD-001", "Nisha", 5, "Comfortable for long sessions", "The ear cushions feel comfortable and the sound is clear. Great for work and music."),
            ("VST-AUD-001", "Rohan", 4, "Good everyday headphones", "Battery life is good and pairing is simple. Comfortable fit."),
            ("VST-WAT-002", "Aditi", 5, "Clean design", "Love the minimal design and bright screen. Easy to wear every day."),
            ("VST-SNK-003", "Maya", 4, "Easy to style", "Very versatile and comfortable for daily use. The fit feels secure."),
            ("VST-CAM-004", "Dev", 5, "Great camera feel", "Solid grip and compact body. A nice option for creative photography."),
            ("VST-HOM-005", "Ira", 5, "Lovely finish", "The ceramic finish feels premium and the mug is a good size."),
            ("VST-BTY-006", "Sana", 4, "Simple packaging", "The amber bottle looks elegant. Check ingredients for your own skincare needs."),
            ("VST-AUD-007", "Kabir", 4, "Compact speaker", "Good size for a desk and the textured finish looks neat."),
            ("VST-FAS-008", "Tara", 5, "Useful everyday bag", "The bag has a clean shape and fits daily essentials comfortably."),
            ("VST-AUD-001", "Vikram", 5, "Excellent sound quality", "Sound quality is excellent and the battery life lasts all week. Very comfortable fit."),
            ("VST-AUD-001", "Priya", 3, "Decent but average", "Decent sound quality but the case feels cheap. Battery life is okay."),
            ("VST-WAT-002", "Arjun", 4, "Good battery life", "Battery life is good and the screen is bright. The strap is comfortable."),
            ("VST-SNK-003", "Zoya", 5, "Comfortable all day", "Comfortable fit and easy to style. Great everyday sneakers."),
            ("VST-AUD-007", "Neil", 2, "Disappointing bass", "Bass is weak and the build feels flimsy. Not worth the price."),
            ("VST-HOM-005", "Anita", 4, "Lovely mug", "Lovely ceramic finish and a good size. Gift packaging was nice too."),
            ("VST-FAS-008", "Rhea", 4, "Sturdy and stylish", "Sturdy strap, stylish design and a comfortable fit for daily use."),
        ]
        review_count = 0
        for sku, name, rating, title, body in review_data:
            _, created = Review.objects.get_or_create(
                product=products[sku], customer_name=name, title=title,
                defaults={"rating": rating, "body": body},
            )
            review_count += int(created)

        sample_rows = 0
        sample_prices = [
            ("VST-AUD-001", "Sample Store A", "3299.00"), ("VST-AUD-001", "Sample Store B", "3699.00"),
            ("VST-WAT-002", "Sample Store A", "4499.00"), ("VST-WAT-002", "Sample Store B", "4199.00"),
            ("VST-SNK-003", "Sample Store A", "2299.00"), ("VST-SNK-003", "Sample Store B", "2099.00"),
            ("VST-CAM-004", "Sample Store A", "27999.00"), ("VST-CAM-004", "Sample Store B", "29499.00"),
            ("VST-HOM-005", "Sample Store A", "849.00"), ("VST-HOM-005", "Sample Store B", "749.00"),
            ("VST-BTY-006", "Sample Store A", "1349.00"), ("VST-BTY-006", "Sample Store B", "1249.00"),
            ("VST-AUD-007", "Sample Store A", "1799.00"), ("VST-AUD-007", "Sample Store B", "1949.00"),
            ("VST-FAS-008", "Sample Store A", "2499.00"), ("VST-FAS-008", "Sample Store B", "2699.00"),
        ]
        for sku, source, price in sample_prices:
            _, created = CompetitorPrice.objects.get_or_create(
                product=products[sku], source_name=source, source_type="SAMPLE",
                defaults={"price": Decimal(price), "currency": "INR", "source_url": "", "extracted_name": "Illustrative sample price"},
            )
            sample_rows += int(created)

        order_count = self.seed_orders(products)
        refresh_transaction_files()

        self.stdout.write(self.style.SUCCESS(
            f"VISTORA demo data ready: {len(categories)} categories, {created_count} new products, "
            f"{review_count} new reviews, {sample_rows} sample price comparisons and {order_count} demo orders."
        ))

        if options["create_admin"]:
            from django.contrib.auth import get_user_model
            user_model = get_user_model()
            if user_model.objects.filter(username="admin").exists():
                self.stdout.write("Demo admin already exists; nothing changed.")
            else:
                user_model.objects.create_superuser("admin", "admin@example.com", "admin12345")
                self.stdout.write(self.style.WARNING(
                    "Created demo staff login: username 'admin', password 'admin12345'. "
                    "For local demos only - change or delete it before sharing the project."
                ))
