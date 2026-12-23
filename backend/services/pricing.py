"""Cost-plus pricing.

Like Yaballe, profit is added on top of the source cost. Unlike a flat "break-even %",
eBay fees are solved for exactly, so the target profit also holds on cheap items where
the fixed per-order fee dominates:

    price = (cost + target_profit + fixed_fee) / (1 - fee% - ad%)
"""
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal
from typing import Any

CENT = Decimal("0.01")


def _d(value: Any) -> Decimal:
    return Decimal(str(value))


def _fee_rate(prefs: dict[str, Any]) -> Decimal:
    return (_d(prefs["fee_percent"]) + _d(prefs["ad_percent"])) / 100


def target_profit(cost: Decimal, prefs: dict[str, Any]) -> Decimal:
    rule = prefs
    for tier in prefs["price_tiers"]:
        if _d(tier["min"]) <= cost < _d(tier["max"]):
            rule = tier
            break
    return cost * _d(rule["profit_percent"]) / 100 + _d(rule["profit_fixed"])


def sell_price(cost: Decimal, prefs: dict[str, Any]) -> Decimal:
    raw = (cost + target_profit(cost, prefs) + _d(prefs["fee_fixed"])) / (1 - _fee_rate(prefs))
    raw = raw.quantize(CENT, ROUND_CEILING)
    if prefs["price_ending"] is None:
        return raw
    ending = _d(prefs["price_ending"])
    price = raw.to_integral_value(ROUND_CEILING) - 1 + ending
    return price if price >= raw else price + 1


def net_profit(sale: Decimal, cost: Decimal, prefs: dict[str, Any]) -> Decimal:
    """Estimated profit. eBay also charges its fee on buyer sales tax, which is not included."""
    fees = sale * _fee_rate(prefs) + _d(prefs["fee_fixed"])
    return (sale - cost - fees).quantize(CENT, ROUND_HALF_UP)
