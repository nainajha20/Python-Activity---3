import ipaddress
import json
import re
import socket
from decimal import Decimal, ROUND_HALF_UP
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

from .text_analysis import review_keywords, review_phrases, sentiment_summary  # noqa: F401  (re-exported)

DISCOUNT_THRESHOLD = Decimal("5000.00")
DISCOUNT_RATE = Decimal("0.05")
TAX_RATE = Decimal("0.05")
DELIVERY_FEE = Decimal("60.00")
FREE_DELIVERY_THRESHOLD = Decimal("3000.00")


def money(value):
    return Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def calculate_bill(items):
    """items is an iterable of dictionaries with unit_price and quantity."""
    subtotal = money(sum((Decimal(str(row["unit_price"])) * int(row["quantity"]) for row in items), Decimal("0")))
    discount = money(subtotal * DISCOUNT_RATE) if subtotal >= DISCOUNT_THRESHOLD else Decimal("0.00")
    taxable = subtotal - discount
    tax = money(taxable * TAX_RATE)
    delivery = Decimal("0.00") if subtotal >= FREE_DELIVERY_THRESHOLD else DELIVERY_FEE
    total = money(taxable + tax + delivery)
    return {
        "subtotal": subtotal,
        "discount": discount,
        "taxable": taxable,
        "tax": tax,
        "delivery": delivery,
        "grand_total": total,
    }


def _assert_public_http_url(url):
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Enter a complete public http or https webpage URL.")
    host = parsed.hostname.lower().rstrip(".")
    if host in {"localhost", "localhost.localdomain"} or host.endswith(".local"):
        raise ValueError("Local and private network addresses are not allowed.")
    try:
        addresses = socket.getaddrinfo(host, None)
    except OSError as exc:
        raise ValueError("The website address could not be resolved.") from exc
    for entry in addresses:
        ip = ipaddress.ip_address(entry[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            raise ValueError("Only publicly reachable websites can be checked.")


def _find_jsonld_product(data):
    if isinstance(data, list):
        for item in data:
            found = _find_jsonld_product(item)
            if found:
                return found
    if isinstance(data, dict):
        item_type = data.get("@type", "")
        type_values = item_type if isinstance(item_type, list) else [item_type]
        if any(str(value).rstrip("/").split("/")[-1] == "Product" for value in type_values):
            return data
        for value in data.values():
            found = _find_jsonld_product(value)
            if found:
                return found
    return None


def scrape_product_page(url):
    """Extract public product metadata; never bypass login, CAPTCHA or access controls."""
    _assert_public_http_url(url)
    response = requests.get(
        url,
        headers={"User-Agent": "VISTORA-ProductInfo-Demo/1.0 (public product metadata lookup)"},
        timeout=(4, 10),
        allow_redirects=True,
    )
    response.raise_for_status()
    if len(response.content) > 3_000_000:
        raise ValueError("The webpage is too large to inspect safely.")
    _assert_public_http_url(response.url)
    soup = BeautifulSoup(response.text, "html.parser")
    title = ""
    description = ""
    price = None
    currency = "INR"

    for attrs in ({"property": "og:title"}, {"name": "twitter:title"}, {"itemprop": "name"}):
        tag = soup.find("meta", attrs=attrs)
        if tag and tag.get("content"):
            title = tag["content"].strip()
            break
    if not title and soup.title:
        title = soup.title.get_text(" ", strip=True)

    for attrs in ({"property": "og:description"}, {"name": "description"}, {"name": "twitter:description"}):
        tag = soup.find("meta", attrs=attrs)
        if tag and tag.get("content"):
            description = tag["content"].strip()
            break

    for attrs in ({"property": "product:price:amount"}, {"property": "og:price:amount"}, {"itemprop": "price"}, {"name": "price"}):
        tag = soup.find("meta", attrs=attrs) or soup.find(attrs={"itemprop": "price"})
        if tag:
            candidate = tag.get("content") or tag.get("value") or tag.get_text(" ", strip=True)
            if candidate:
                match = re.search(r"\d[\d,]*(?:\.\d{1,2})?", str(candidate))
                if match:
                    price = Decimal(match.group().replace(",", ""))
                    break
    currency_tag = soup.find("meta", attrs={"property": "product:price:currency"}) or soup.find("meta", attrs={"itemprop": "priceCurrency"})
    if currency_tag:
        currency = currency_tag.get("content") or currency

    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        try:
            data = json.loads(script.string or script.get_text())
        except (json.JSONDecodeError, TypeError):
            continue
        product = _find_jsonld_product(data)
        if product:
            description = description or str(product.get("description", ""))[:500]
            title = title or str(product.get("name", ""))
            offers = product.get("offers", {})
            if isinstance(offers, list):
                offers = offers[0] if offers else {}
            if isinstance(offers, dict):
                raw_price = offers.get("price") or offers.get("lowPrice")
                if price is None and raw_price:
                    match = re.search(r"\d[\d,]*(?:\.\d{1,2})?", str(raw_price))
                    if match:
                        price = Decimal(match.group().replace(",", ""))
                currency = offers.get("priceCurrency") or currency
            break

    if not title:
        title = "Product page"
    return {
        "title": title[:180],
        "description": description[:500],
        "price": money(price) if price is not None else None,
        "currency": str(currency)[:8],
        "url": response.url,
    }
