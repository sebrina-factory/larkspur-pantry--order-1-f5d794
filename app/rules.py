"""Deterministic helpers for this product, built stage by stage by the coding agent from the mold.

Each helper is a pure function registered in HELPERS with a one-line doc. The runtime model calls them
for every calculation instead of doing arithmetic itself. A helper is registered only after it passed
the examiner's checks (which the builder never sees). This file starts empty on purpose.
"""

from __future__ import annotations

from typing import Any, Callable

HELPERS: dict[str, dict[str, Any]] = {}


def helper(doc: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    def wrap(fn: Callable[..., Any]) -> Callable[..., Any]:
        HELPERS[fn.__name__] = {"fn": fn, "doc": doc}
        return fn
    return wrap

import datetime  # noqa: E402,F401
import math  # noqa: E402,F401


# --- stage: check_cutoff_thursday_box ---
@helper("Return True if request is made before Tuesday 18:00 for a Thursday delivery.")
def check_cutoff_thursday_box(request_day: str, request_hour: int) -> bool:
    days_order = {"Monday": 1, "Tuesday": 2, "Wednesday": 3, "Thursday": 4, "Friday": 5, "Saturday": 6, "Sunday": 7}
    req_day_num = days_order.get(request_day, 0)
    cutoff_day_num = days_order["Tuesday"]

    if req_day_num < cutoff_day_num:
        return True
    elif req_day_num == cutoff_day_num:
        return request_hour < 18
    else:
        return False


# --- stage: check_cutoff_saturday_box ---
@helper("Return True if request is made before Thursday 18:00 for a Saturday delivery.")
def check_cutoff_saturday_box(request_day: str, request_hour: int) -> bool:
    days_order = {
        "Monday": 1,
        "Tuesday": 2,
        "Wednesday": 3,
        "Thursday": 4,
        "Friday": 5,
        "Saturday": 6,
        "Sunday": 7,
    }
    req_day_num = days_order.get(request_day, 8)
    cutoff_day_num = days_order["Thursday"]

    if req_day_num < cutoff_day_num:
        return True
    if req_day_num == cutoff_day_num:
        return request_hour < 18
    return False


# --- stage: allow_meal_swap ---
@helper("Return False if the new meal contains any allergen declared on the subscription.")
def allow_meal_swap(declared_allergens: list, meal_allergens: list) -> bool:
    return not any(allergen in declared_allergens for allergen in meal_allergens)


# --- stage: calculate_missing_item_refund ---
@helper("Calculate total card refund for missing items at meal price.")
def calculate_missing_item_refund(meal_price_cents: int, quantity: int) -> int:
    if quantity < 0 or meal_price_cents < 0:
        raise ValueError("Price and quantity must be non-negative")
    return meal_price_cents * quantity


# --- stage: is_office_customer ---
@helper("Return True if customer ID starts with office-.")
def is_office_customer(customer_id: str) -> bool:
    return customer_id.startswith("office-")
