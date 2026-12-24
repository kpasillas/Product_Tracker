#!/usr/bin/env python3
"""Self-check for Amazon price parsing. Run: python test_update_amazon_product_price.py"""

from unittest.mock import MagicMock, patch

import update_amazon_product_price as amazon


def box(whole, fraction="00"):
    texts = {"a-price-whole": whole, "a-price-fraction": fraction}
    group = MagicMock()
    group.find_elements.side_effect = lambda _, name: (
        [] if whole is None else [MagicMock(text=texts[name])]
    )
    return group


def parse(*boxes, swatches=()):
    found = {
        amazon.BOX_SELECTOR: list(boxes),
        amazon.SWATCH_SELECTOR: [
            MagicMock(**{"get_attribute.return_value": text}) for text in swatches
        ],
    }
    driver = MagicMock()
    driver.find_elements.side_effect = lambda _, css: found.get(css, [])
    wait = MagicMock()
    wait.until.return_value = driver
    return amazon._extract_price_from_page(wait)


assert parse(box("849")) == 849.0
assert parse(box("1,299")) == 1299.0
assert parse(box("", ""), box("12", "99")) == 12.99  # hidden box, then the real one
assert parse(box("", "")) == -1.0
assert parse(box(None)) == -1.0

# Book formats, as served for 0812933788 on 2026-12-23
KINDLE = "Kindle\n$11.99 with 40 percent savings\n$11.99\nAvailable instantly"
OTHERS = [
    "Audiobook\n$0.99\n$0.99\n\nwith membership",
    "Hardcover\n$6.60\n$6.60\nUsed",
    "Paperback\n$20.00\n$20.00",
]
UNPRICED = "   Mass Market Paperback              See available options       "
assert parse(swatches=[*OTHERS, KINDLE, UNPRICED]) == 11.99
assert parse(box("", ""), swatches=OTHERS) == 20.0
HIDDEN_KINDLE = "   Kindle          $11.99 with 40 percent savings $11.99   Available instantly"
assert parse(swatches=[*OTHERS, HIDDEN_KINDLE]) == 11.99
assert parse(swatches=["Hardcover\n$1,250.00\n$1,250.00"]) == 1250.0
assert parse(swatches=["Kindle\n$0.00\nor $7.25 to buy"]) == 7.25
assert parse(swatches=["  Kindle    $0.00   or $8.99   \n  to buy  "]) == 8.99  # hidden
assert parse(swatches=["Kindle\n$0.00\nKindle Unlimited\n$8.99"]) == 8.99
assert parse(swatches=["Kindle\n$0.00\nKindle Unlimited", *OTHERS]) == -1.0
assert parse(swatches=["Kindle\nSee available options", *OTHERS]) == -1.0
# Size swatches on a non-book must not be mistaken for formats
assert parse(box("349", "99"), swatches=["9 Wide\n$310.00", "10\n$349.99"]) == 349.99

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
