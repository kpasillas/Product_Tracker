#!/usr/bin/env python3
"""Self-check for wishlist refreshes. Run: python test_update_amazon_product_list.py"""

from unittest.mock import patch

from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

import update_amazon_product_list as amazon


def refresh(before, *scrapes):
    """Refresh a database holding `before`; return the ids kept and scrapes used."""
    engine = create_engine("sqlite://", poolclass=StaticPool)
    with engine.begin() as c:
        c.execute(text("CREATE TABLE product (id TEXT PRIMARY KEY, name TEXT, store TEXT)"))
        c.execute(text("INSERT INTO product VALUES ('ps', 'game', 'PlayStation')"))
        for i in before:
            c.execute(text("INSERT INTO product VALUES (:i, 'x', 'Amazon')"), {"i": i})

    results = [[{"id": i, "name": i, "store": "Amazon"} for i in ids] for ids in scrapes]
    with (
        patch.object(amazon, "_scrape_wishlists", side_effect=results) as scrape,
        patch.object(amazon.logger, "warning"),
    ):
        amazon.update_amazon_product_list(engine)

    with engine.connect() as c:
        ids = {r.id for r in c.execute(text("SELECT id FROM product"))}
    assert "ps" in ids  # other stores are untouched
    return "".join(sorted(ids - {"ps"})), scrape.call_count


assert refresh("abc", "abcd") == ("abcd", 1)  # full load: no second look
assert refresh("abc", "ab", "abc") == ("abc", 2)  # partial load recovers
assert refresh("abc", "ab", "bc") == ("abc", 2)  # two partial loads add up
assert refresh("abc", "ab", "ab", "ab") == ("ab", 3)  # real removal is accepted
assert refresh("abc", "", "", "") == ("abc", 3)  # nothing loaded: keep the old list
assert refresh("", "aab") == ("ab", 1)  # item on both wishlists is stored once

print("all wishlist checks passed")
