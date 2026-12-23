from decimal import Decimal as D

import pytest

from api.aliexpress.client import parse_product_id, sign
from models import DEFAULT_SETTINGS
from services import content, pricing


@pytest.mark.parametrize("cost", ["0.50", "3", "10", "25", "199.99"])
def test_price_always_reaches_target_profit(cost):
    cost = D(cost)
    price = pricing.sell_price(cost, DEFAULT_SETTINGS)
    assert str(price).endswith(".99")
    assert pricing.net_profit(price, cost, DEFAULT_SETTINGS) >= pricing.target_profit(cost, DEFAULT_SETTINGS) - D("0.01")


def test_price_without_rounding_and_with_tiers():
    prefs = {**DEFAULT_SETTINGS, "price_ending": None, "fee_percent": 10, "fee_fixed": 0, "profit_fixed": 0,
             "price_tiers": [{"min": 0, "max": 10, "profit_percent": 80, "profit_fixed": 0}]}
    assert pricing.sell_price(D(9), prefs) == D("18.00")
    assert pricing.sell_price(D(10), prefs) == D("14.45")


@pytest.mark.parametrize("text,expected", [
    ("https://www.aliexpress.com/item/1005001234567890.html?spm=1", "1005001234567890"),
    ("https://vi.aliexpress.com/item/1005001234567890.html", "1005001234567890"),
    ("https://www.aliexpress.us/item/3256801234567890.html", "3256801234567890"),
    ("https://www.aliexpress.com/item/Cat-Brush/32801234567.html", "32801234567"),
    ("1005001234567890", "1005001234567890"),
    ("https://a.aliexpress.com/_mABC", None), ("https://example.com/item/1005001234567890.html", None), ("hello", None),
])
def test_parse_product_id(text, expected):
    assert parse_product_id(text) == expected


def test_title_cleaning():
    title = content.clean_title("2026 New Hot Sale Cat Brush™ Cat Brush Free Shipping | Pet Grooming " + "Comb " * 30)
    assert title == "Cat Brush Pet Grooming Comb"
    assert len(content.clean_title("word" + " ".join(f"abc{i}" for i in range(99)))) <= 80


def test_vero_matches_whole_words_only():
    assert content.vero_scan("Case for iPhone 15", []) == ["iPhone"]
    assert content.vero_scan("Pineapple slicer", []) == []
    assert content.vero_scan("Acme-Co lamp", ["acme-co"]) == ["acme-co"]


def test_signature_is_order_independent():
    assert sign({"b": "2", "a": "1"}, "s") == sign({"a": "1", "b": "2"}, "s")
    assert sign({"a": "1"}, "s", "/auth") != sign({"a": "1"}, "s")
