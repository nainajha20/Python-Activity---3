import atexit
import csv
import json
import shutil
import tempfile
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .analytics import build_dashboard_data
from .forms import CheckoutForm
from .models import (
    Category, CompetitorPrice, Customer, Order, OrderItem, Payment, Product, Review,
    phone_validator, pincode_validator, sku_validator,
)
from .queueing import OrderQueue, advance_order, cancel_order, process_next_order
from .reports import build_sales_report, write_transaction_files
from .services import _assert_public_http_url, calculate_bill, review_keywords, scrape_product_page
from .stats import price_position, price_statistics, sales_trend, stock_statistics
from .text_analysis import review_phrases, sentiment_score, sentiment_summary

# Tests write their CSV / JSON files to a throw-away folder, never to the project's reports/ folder.
TEST_REPORTS_DIR = tempfile.mkdtemp(prefix="vistora-test-reports-")
atexit.register(shutil.rmtree, TEST_REPORTS_DIR, ignore_errors=True)


def make_product(sku="VST-TST-001", name="Test Headphones", price="1000.00", stock=5):
    category, _ = Category.objects.get_or_create(name="Electronics", slug="electronics", defaults={"description": "Tech"})
    price = Decimal(price)
    return Product.objects.create(
        category=category, name=name, slug=sku.lower(), brand="VISTORA", sku=sku,
        short_description="Test product", description="A product used by the test suite.",
        price=price, mrp=price + Decimal("200.00"), stock=stock, image="images/headphones.jpg", featured=True,
    )


def make_order(product, quantity=1, status="PLACED", days_ago=0, customer=None):
    customer = customer or Customer.objects.get_or_create(
        email="buyer@example.com", phone="9876543210",
        defaults={"full_name": "Buyer One", "address": "1 Test Road", "city": "Bengaluru", "pincode": "560001"},
    )[0]
    bill = calculate_bill([{"unit_price": product.price, "quantity": quantity}])
    order = Order.objects.create(
        order_number=f"VST-T-{uuid.uuid4().hex[:8].upper()}", customer=customer, status=status,
        subtotal=bill["subtotal"], discount=bill["discount"], tax=bill["tax"],
        delivery=bill["delivery"], grand_total=bill["grand_total"],
    )
    when = timezone.now() - timedelta(days=days_ago)
    Order.objects.filter(pk=order.pk).update(created_at=when)
    OrderItem.objects.create(
        order=order, product=product, product_name=product.name, product_code=product.sku,
        quantity=quantity, unit_price=product.price, line_total=product.price * quantity,
    )
    Payment.objects.create(
        order=order, method="COD", status="PENDING", amount=bill["grand_total"],
        reference=f"VSTPAY-T{uuid.uuid4().hex[:10].upper()}",
    )
    order.refresh_from_db()
    return order


def make_staff(client):
    user = get_user_model().objects.create_user("staff", password="not-a-real-pass-1", is_staff=True)
    client.force_login(user)
    return user


CHECKOUT_DATA = {
    "full_name": "Test Customer", "email": "test@example.com", "phone": "9876543210",
    "address": "10 Test Road", "city": "Bengaluru", "pincode": "560001", "payment_method": "COD",
}


# ------------------------------------------------------------------ billing and text analysis

class PricingTests(SimpleTestCase):
    def test_discount_tax_and_delivery_are_calculated(self):
        bill = calculate_bill([{"unit_price": Decimal("5000.00"), "quantity": 1}])
        self.assertEqual(bill["discount"], Decimal("250.00"))
        self.assertEqual(bill["tax"], Decimal("237.50"))
        self.assertEqual(bill["delivery"], Decimal("0.00"))
        self.assertEqual(bill["grand_total"], Decimal("4987.50"))

    def test_delivery_fee_applies_below_free_delivery_threshold(self):
        bill = calculate_bill([{"unit_price": Decimal("1000.00"), "quantity": 1}])
        self.assertEqual(bill["delivery"], Decimal("60.00"))

    def test_threshold_boundaries(self):
        just_below_discount = calculate_bill([{"unit_price": Decimal("4999.99"), "quantity": 1}])
        self.assertEqual(just_below_discount["discount"], Decimal("0.00"))
        just_below_free = calculate_bill([{"unit_price": Decimal("2999.99"), "quantity": 1}])
        self.assertEqual(just_below_free["delivery"], Decimal("60.00"))
        exactly_free = calculate_bill([{"unit_price": Decimal("3000.00"), "quantity": 1}])
        self.assertEqual(exactly_free["delivery"], Decimal("0.00"))

    def test_quantities_are_multiplied(self):
        bill = calculate_bill([{"unit_price": Decimal("1000.00"), "quantity": 3}])
        self.assertEqual(bill["subtotal"], Decimal("3000.00"))


class TextAnalysisTests(SimpleTestCase):
    def test_review_keyword_extraction_ignores_common_words(self):
        result = review_keywords(["The sound is clear and the battery is good", "Clear sound and comfortable fit"])
        words = [word for word, _ in result]
        self.assertIn("clear", words)
        self.assertIn("sound", words)
        self.assertNotIn("the", words)

    def test_opinion_words_are_kept_as_keywords(self):
        words = [word for word, _ in review_keywords(["Good quality", "Great quality"])]
        self.assertIn("good", words)
        self.assertIn("great", words)

    def test_phrases_need_two_mentions_and_do_not_cross_sentences(self):
        texts = ["Battery life is good. Sound quality is clear.", "Battery life lasts. Quality sound."]
        phrases = dict(review_phrases(texts))
        self.assertEqual(phrases.get("battery life"), 2)
        self.assertNotIn("sound quality", phrases)  # only one mention

    def test_sentiment_handles_negation(self):
        self.assertGreater(sentiment_score("Really good and comfortable"), 0)
        self.assertLess(sentiment_score("Not good at all"), 0)
        self.assertEqual(sentiment_score("It arrived on Tuesday"), 0)

    def test_sentiment_summary_counts(self):
        summary = sentiment_summary(["great product", "terrible and broken", "arrived today"])
        self.assertEqual((summary["positive"], summary["negative"], summary["neutral"]), (1, 1, 1))
        self.assertEqual(summary["total"], 3)
        self.assertEqual(sentiment_summary([])["total"], 0)


class StatsTests(SimpleTestCase):
    def test_price_statistics_finds_outlier(self):
        result = price_statistics([799, 1299, 1899, 2199, 2599, 3499, 4299, 28999], list("ABCDEFGH"))
        self.assertEqual(result["count"], 8)
        self.assertEqual(result["min"], 799.0)
        self.assertEqual(result["outliers"], ["H"])
        self.assertEqual(price_statistics([])["count"], 0)

    def test_stock_statistics(self):
        result = stock_statistics([10, 20, 30])
        self.assertEqual(result["units"], 60)
        self.assertEqual(result["mean"], 20.0)
        self.assertEqual(result["median"], 20.0)
        self.assertEqual(stock_statistics([])["units"], 0)

    def test_sales_trend_fills_empty_days(self):
        rows = [
            {"date": date(2026, 11, 1), "revenue": 1000.0},
            {"date": date(2026, 11, 1), "revenue": 500.0},
            {"date": date(2026, 11, 4), "revenue": 300.0},
        ]
        trend = sales_trend(rows)
        self.assertEqual([row["date"] for row in trend], ["2026-11-01", "2026-11-02", "2026-11-03", "2026-11-04"])
        self.assertEqual(trend[0]["revenue"], 1500.0)
        self.assertEqual(trend[0]["orders"], 2)
        self.assertEqual(trend[1]["orders"], 0)
        self.assertEqual(sales_trend([]), [])

    def test_price_position_uses_latest_price_per_store(self):
        rows = [
            {"product": "A", "source": "S1", "price": 3300, "captured_at": datetime(2026, 1, 1)},
            {"product": "A", "source": "S1", "price": 3000, "captured_at": datetime(2026, 2, 1)},
            {"product": "B", "source": "S1", "price": 100, "captured_at": datetime(2026, 1, 1)},
            {"product": "C", "source": "S1", "price": 100, "captured_at": datetime(2026, 1, 1)},
        ]
        result = {row["product"]: row for row in price_position({"A": 3499, "B": 99, "C": 104}, rows)}
        self.assertEqual(result["A"]["cheapest_price"], 3000.0)
        self.assertEqual(result["A"]["verdict"], "Higher")
        self.assertEqual(result["B"]["verdict"], "Lowest price")
        self.assertEqual(result["C"]["verdict"], "Competitive")


class ValidationTests(SimpleTestCase):
    def test_indian_mobile_numbers(self):
        phone_validator("9876543210")
        for bad in ("1234567890", "98765", "98765432101", "98765abcde"):
            with self.assertRaises(ValidationError):
                phone_validator(bad)

    def test_pin_codes(self):
        pincode_validator("560001")
        for bad in ("056001", "56001", "5600011", "56000a"):
            with self.assertRaises(ValidationError):
                pincode_validator(bad)

    def test_product_codes(self):
        sku_validator("VST-AUD-001")
        for bad in ("vst-aud-001", "AB", "VST AUD 001", "-VST-001"):
            with self.assertRaises(ValidationError):
                sku_validator(bad)

    def test_checkout_form_rejects_bad_phone_and_pin(self):
        form = CheckoutForm({**CHECKOUT_DATA, "phone": "12345", "pincode": "0123"})
        self.assertFalse(form.is_valid())
        self.assertIn("phone", form.errors)
        self.assertIn("pincode", form.errors)
        self.assertTrue(CheckoutForm(CHECKOUT_DATA).is_valid())


# ------------------------------------------------------------------ web page extraction (mocked network)

PRODUCT_HTML = """<html><head><title>Fallback title</title>
<meta property="og:title" content="Test Phone X">
<meta property="og:description" content="A very good phone.">
<meta property="product:price:amount" content="1,299.50">
<meta property="product:price:currency" content="INR"></head><body></body></html>"""

JSONLD_HTML = """<html><head><title>Page</title><script type="application/ld+json">
{"@context":"https://schema.org","@type":"Product","name":"Linked Data Lamp","description":"A lamp.",
 "offers":{"@type":"Offer","price":"999","priceCurrency":"INR"}}</script></head></html>"""


def fake_response(html, url="https://shop.example/product"):
    return mock.Mock(content=html.encode("utf-8"), text=html, url=url, raise_for_status=lambda: None)


class ScraperTests(SimpleTestCase):
    def test_extracts_name_price_and_description_from_meta_tags(self):
        with mock.patch("store.services._assert_public_http_url"), \
                mock.patch("store.services.requests.get", return_value=fake_response(PRODUCT_HTML)):
            result = scrape_product_page("https://shop.example/product")
        self.assertEqual(result["title"], "Test Phone X")
        self.assertEqual(result["price"], Decimal("1299.50"))
        self.assertEqual(result["currency"], "INR")
        self.assertEqual(result["description"], "A very good phone.")

    def test_extracts_from_json_ld(self):
        with mock.patch("store.services._assert_public_http_url"), \
                mock.patch("store.services.requests.get", return_value=fake_response(JSONLD_HTML)):
            result = scrape_product_page("https://shop.example/lamp")
        self.assertEqual(result["title"], "Page")  # <title> is used before JSON-LD name
        self.assertEqual(result["price"], Decimal("999.00"))

    def test_page_without_price_returns_none(self):
        with mock.patch("store.services._assert_public_http_url"), \
                mock.patch("store.services.requests.get", return_value=fake_response("<html><title>No price</title></html>")):
            self.assertIsNone(scrape_product_page("https://shop.example/x")["price"])

    def test_private_and_non_http_addresses_are_refused(self):
        for bad in ("http://localhost/x", "http://127.0.0.1/x", "ftp://example.com/x", "not a url"):
            with self.assertRaises(ValueError):
                _assert_public_http_url(bad)


# ------------------------------------------------------------------ order queue

class OrderQueueUnitTests(SimpleTestCase):
    def test_first_in_first_out(self):
        queue = OrderQueue(["first", "second"])
        queue.enqueue("third")
        self.assertEqual(queue.peek(), "first")
        self.assertEqual([queue.dequeue(), queue.dequeue(), queue.dequeue()], ["first", "second", "third"])
        self.assertTrue(queue.is_empty())
        with self.assertRaises(IndexError):
            queue.dequeue()


@override_settings(REPORTS_DIR=TEST_REPORTS_DIR)
class OrderQueueDatabaseTests(TestCase):
    def setUp(self):
        self.product = make_product()

    def test_queue_is_loaded_oldest_first(self):
        newest = make_order(self.product, days_ago=1)
        oldest = make_order(self.product, days_ago=5)
        middle = make_order(self.product, days_ago=3)
        make_order(self.product, status="SHIPPED", days_ago=9)  # not waiting
        queue = OrderQueue.from_database()
        self.assertEqual([o.pk for o in queue], [oldest.pk, middle.pk, newest.pk])

    def test_process_next_takes_the_oldest_order(self):
        newest = make_order(self.product, days_ago=1)
        oldest = make_order(self.product, days_ago=5)
        first = process_next_order()
        self.assertEqual(first.pk, oldest.pk)
        oldest.refresh_from_db()
        self.assertEqual(oldest.status, "PROCESSING")
        self.assertEqual(process_next_order().pk, newest.pk)
        self.assertIsNone(process_next_order())

    def test_advance_status_and_cancel_restocks(self):
        order = make_order(self.product, quantity=2, status="PROCESSING")
        self.assertEqual(advance_order(order.pk), "SHIPPED")
        self.assertEqual(advance_order(order.pk), "DELIVERED")
        self.assertIsNone(advance_order(order.pk))
        placed = make_order(self.product, quantity=2)
        self.assertIsNone(advance_order(placed.pk))  # waiting orders must go through the queue

        self.assertFalse(cancel_order(order.pk))  # delivered orders cannot be cancelled
        self.assertTrue(cancel_order(placed.pk))
        placed.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual(placed.status, "CANCELLED")
        self.assertEqual(self.product.stock, 7)


# ------------------------------------------------------------------ storefront flow

@override_settings(REPORTS_DIR=TEST_REPORTS_DIR)
class StoreFlowTests(TestCase):
    def setUp(self):
        self.product = make_product()

    def test_home_and_catalogue_load(self):
        self.assertEqual(self.client.get(reverse("home")).status_code, 200)
        response = self.client.get(reverse("products"), {"q": "Headphones"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Test Headphones")

    def test_product_code_filter_validates_format(self):
        self.assertContains(self.client.get(reverse("products"), {"code": "bad code"}), "Enter a valid product code")

    def test_add_to_cart_and_update(self):
        response = self.client.post(reverse("cart_add", args=[self.product.id]), {"quantity": "2"})
        self.assertEqual(response.status_code, 302)
        response = self.client.get(reverse("cart"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Test Headphones")
        self.assertContains(response, "₹2000.00")

    def test_cart_cannot_exceed_stock(self):
        self.client.post(reverse("cart_add", args=[self.product.id]), {"quantity": "20"})
        self.assertEqual(self.client.session["cart"][str(self.product.id)], 5)

    def test_checkout_saves_order_payment_and_reduces_stock(self):
        self.client.post(reverse("cart_add", args=[self.product.id]), {"quantity": "2"})
        response = self.client.post(reverse("checkout"), CHECKOUT_DATA)
        self.assertEqual(response.status_code, 302)
        order = Order.objects.get()
        self.assertEqual(order.items.count(), 1)
        self.assertEqual(order.payment.method, "COD")
        self.assertEqual(order.payment.status, "PENDING")
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 3)
        self.assertEqual(order.grand_total, Decimal("2160.00"))

    def test_checkout_displays_upi_qr_for_the_final_amount(self):
        self.client.post(reverse("cart_add", args=[self.product.id]), {"quantity": 1})
        response = self.client.get(reverse("checkout"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Demo UPI QR")
        self.assertContains(response, "your-upi-id@provider")
        self.assertContains(response, "data:image/png;base64,")

    def test_checkout_with_invalid_phone_creates_no_order(self):
        self.client.post(reverse("cart_add", args=[self.product.id]), {"quantity": "1"})
        response = self.client.post(reverse("checkout"), {**CHECKOUT_DATA, "phone": "12345"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Order.objects.count(), 0)

    def test_checkout_writes_transaction_files(self):
        self.client.post(reverse("cart_add", args=[self.product.id]), {"quantity": "1"})
        self.client.post(reverse("checkout"), CHECKOUT_DATA)
        data = json.loads((Path(TEST_REPORTS_DIR) / "transactions.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(data["count"], 1)
        with (Path(TEST_REPORTS_DIR) / "transactions.csv").open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertTrue(any(row["customer"] == "Test Customer" for row in rows))

    def test_order_confirmation_is_private_to_the_buyer(self):
        self.client.post(reverse("cart_add", args=[self.product.id]), {"quantity": "1"})
        self.client.post(reverse("checkout"), CHECKOUT_DATA)
        order = Order.objects.get()
        url = reverse("order_success", args=[order.id])
        self.assertEqual(self.client.get(url).status_code, 200)       # the buyer
        self.assertEqual(Client().get(url).status_code, 404)           # a stranger
        staff_client = Client()
        make_staff(staff_client)
        self.assertEqual(staff_client.get(url).status_code, 200)       # staff

    def test_price_comparison_page_loads(self):
        response = self.client.get(reverse("price_compare"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Check another store")
        self.assertContains(response, "How VISTORA compares")

    def test_manual_price_fallback_when_page_cannot_be_read(self):
        with mock.patch("store.views.scrape_product_page", side_effect=ValueError("blocked")):
            response = self.client.post(reverse("price_compare"), {
                "product": self.product.id, "source_name": "Shop X",
                "page_url": "https://shop.example/p", "manual_price": "950",
            })
        self.assertEqual(response.status_code, 302)
        saved = CompetitorPrice.objects.get()
        self.assertEqual(saved.source_type, "MANUAL")
        self.assertEqual(saved.price, Decimal("950.00"))

    def test_scraped_price_is_saved(self):
        scraped = {"title": "Test Phone X", "description": "A phone.", "price": Decimal("899.00"), "currency": "INR", "url": "https://shop.example/p"}
        with mock.patch("store.views.scrape_product_page", return_value=scraped):
            self.client.post(reverse("price_compare"), {
                "product": self.product.id, "source_name": "Shop X", "page_url": "https://shop.example/p",
            })
        self.assertEqual(CompetitorPrice.objects.get().source_type, "SCRAPED")


# ------------------------------------------------------------------ analytics, reports and access control

@override_settings(REPORTS_DIR=TEST_REPORTS_DIR)
class AnalyticsAndReportTests(TestCase):
    def setUp(self):
        self.phone = make_product("VST-PHN-001", "Phone", "6000.00", stock=10)
        self.cable = make_product("VST-CBL-002", "Cable", "300.00", stock=50)
        self.old_order = make_order(self.phone, quantity=1, status="DELIVERED", days_ago=10)
        self.recent_order = make_order(self.cable, quantity=2, status="PLACED", days_ago=1)
        self.cancelled = make_order(self.cable, quantity=1, status="CANCELLED", days_ago=1)
        Review.objects.create(product=self.phone, customer_name="A", rating=5, title="Great phone", body="Battery life is excellent.")
        Review.objects.create(product=self.phone, customer_name="B", rating=2, title="Poor", body="Battery life is bad and it feels flimsy.")
        CompetitorPrice.objects.create(product=self.phone, source_name="Other", price=Decimal("5500.00"), source_type="MANUAL")

    def test_dashboard_data(self):
        data = build_dashboard_data()
        self.assertEqual(data["order_count"], 2)  # cancelled order excluded
        self.assertEqual(data["inventory"]["products"], 2)
        self.assertEqual(data["price_stats"]["count"], 2)
        self.assertEqual(data["top_products"][0]["product"], "Cable")
        self.assertEqual(data["sentiment"]["total"], 2)
        self.assertEqual(data["sentiment"]["positive"], 1)
        self.assertEqual(data["sentiment"]["negative"], 1)
        self.assertIn("battery life", [row["phrase"] for row in data["phrases"]])
        self.assertEqual(data["price_position"][0]["verdict"], "Higher")
        self.assertTrue(data["sales_trend"])
        self.assertEqual(data["queue_length"], 1)

    def test_sales_report_totals_and_date_range(self):
        report = build_sales_report()
        self.assertEqual(report["summary"]["orders"], 2)
        expected = self.old_order.grand_total + self.recent_order.grand_total
        self.assertEqual(report["summary"]["revenue"], expected)
        self.assertEqual(report["summary"]["units"], 3)
        recent_only = build_sales_report(start=timezone.localdate() - timedelta(days=3))
        self.assertEqual(recent_only["summary"]["orders"], 1)
        self.assertEqual(recent_only["by_product"][0]["product"], "Cable")
        empty = build_sales_report(start=timezone.localdate() + timedelta(days=1))
        self.assertEqual(empty["summary"]["orders"], 0)
        self.assertEqual(empty["summary"]["average_order"], Decimal("0.00"))

    def test_transaction_files_are_written(self):
        csv_path, json_path = write_transaction_files()
        self.assertTrue(csv_path.exists() and json_path.exists())
        self.assertEqual(json.loads(json_path.read_text(encoding="utf-8"))["count"], 3)  # includes the cancelled order

    def test_staff_can_open_reports_and_download(self):
        make_staff(self.client)
        for name in ("insights", "sales_report", "order_queue"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
        self.assertContains(self.client.get(reverse("insights")), "Price statistics")
        csv_response = self.client.get(reverse("sales_report"), {"download": "csv"})
        self.assertIn("text/csv", csv_response["Content-Type"])
        self.assertIn("order_number", csv_response.content.decode("utf-8-sig"))
        json_response = self.client.get(reverse("sales_report"), {"download": "json"})
        self.assertEqual(json.loads(json_response.content)["summary"]["orders"], 2)
        self.assertEqual(self.client.get(reverse("export_orders_csv")).status_code, 200)
        self.assertEqual(self.client.get(reverse("export_summary_json")).status_code, 200)

    def test_invalid_date_range_is_rejected(self):
        make_staff(self.client)
        response = self.client.get(reverse("sales_report"), {"start": "2026-12-01", "end": "2026-11-01"})
        self.assertContains(response, "date must be on or before")

    def test_staff_can_save_report_files(self):
        make_staff(self.client)
        response = self.client.post(reverse("sales_report_save"), {})
        self.assertEqual(response.status_code, 302)
        saved = list((Path(TEST_REPORTS_DIR) / "sales").glob("sales-report_*.csv"))
        self.assertTrue(saved)
        self.assertTrue(saved[0].with_suffix(".json").exists())

    def test_staff_can_process_the_queue_from_the_web_page(self):
        make_staff(self.client)
        self.client.post(reverse("order_process_next"))
        self.recent_order.refresh_from_db()
        self.assertEqual(self.recent_order.status, "PROCESSING")

    def test_private_pages_need_a_staff_login(self):
        urls = [
            reverse("insights"), reverse("sales_report"), reverse("order_queue"),
            reverse("export_orders_csv"), reverse("export_summary_json"),
        ]
        shopper = get_user_model().objects.create_user("shopper", password="not-a-real-pass-2")
        for logged_in in (False, True):
            client = Client()
            if logged_in:
                client.force_login(shopper)  # a normal customer account is not enough
            for url in urls:
                response = client.get(url)
                self.assertEqual(response.status_code, 302, url)
                self.assertIn("/admin/login/", response["Location"])
            response = client.post(reverse("order_process_next"))
            self.assertEqual(response.status_code, 302)
        self.recent_order.refresh_from_db()
        self.assertEqual(self.recent_order.status, "PLACED")
