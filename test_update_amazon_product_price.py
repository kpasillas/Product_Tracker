#!/usr/bin/env python3
"""Self-check for Amazon price parsing. Run: python test_update_amazon_product_price.py"""

from unittest.mock import MagicMock, patch

from selenium.common.exceptions import TimeoutException

import update_amazon_product_price as amazon


def box(whole, fraction="00"):
    texts = {"a-price-whole": whole, "a-price-fraction": fraction}
    group = MagicMock()
    group.find_elements.side_effect = lambda _, name: (
        [] if whole is None else [MagicMock(text=texts[name])]
    )
    return group


def parse(*boxes):
    wait = MagicMock()
    wait.until.side_effect = [TimeoutException(), list(boxes)]  # no format toggles
    return amazon._extract_price_from_page(wait)


assert parse(box("849")) == 849.0
assert parse(box("1,299")) == 1299.0
assert parse(box("", ""), box("12", "99")) == 12.99  # hidden box, then the real one
assert parse(box("", "")) == -1.0
assert parse(box(None)) == -1.0

# An unexpected parse error costs one price, not the whole run
with (
    patch.object(amazon, "create_webdriver"),
    patch.object(amazon, "safe_get"),
    patch.object(amazon, "random_delay"),
    patch.object(amazon, "_extract_price_from_page", side_effect=ValueError("boom")),
    patch.object(amazon.logger, "exception"),
):
    assert amazon.get_product_price("x") == -1.0

print("all amazon price checks passed")
