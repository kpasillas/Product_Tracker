#!/usr/bin/env python3

import logging
import re
from time import sleep
from typing import Dict, List, Tuple

from selenium.webdriver.common.by import By
from selenium.common.exceptions import TimeoutException, WebDriverException

from sqlalchemy import MetaData, Table, text
from sqlalchemy.engine import Engine
from urllib3.exceptions import HTTPError

from selenium_utils import create_webdriver, create_wait, safe_get, random_delay

logger = logging.getLogger(__name__)


AMAZON_PRODUCT_URL_BASE = "https://amazon.com/dp/"
MAX_RETRIES = 3
RETRY_DELAY_SECONDS = 5

BOOK_FORMATS = ("Kindle", "Paperback", "Hardcover")  # in order of preference
OLD_FORMAT_SELECTOR = ".a-button.a-spacing-none.a-button-toggle.format"
SWATCH_SELECTOR = ".text-swatch-container"  # book formats since Dec 2026
BOX_SELECTOR = ".a-box-group"


def _preferred_book_price(prices: Dict[str, float]) -> float:
    return next((prices[f] for f in BOOK_FORMATS if f in prices), -1.0)


def _parse_swatch(text: str) -> Tuple[str, float]:
    """Split e.g. "Kindle\\n$7.25 with 55 percent savings\\n$7.25" into name and price."""
    # Hidden swatches come as raw text: spaces, not newlines, after the name
    title = re.split(r"\n|\s{2,}", text.strip())[0]
    # Kindle Unlimited titles lead with $0.00, which is not the price to buy
    prices = re.findall(r"\$([\d,]+\.\d{2})\s+to\s+buy", text) + re.findall(
        r"\$([\d,]+\.\d{2})", text
    )
    amounts = (float(price.replace(",", "")) for price in prices)
    return title, next((amount for amount in amounts if amount), -1.0)


def _extract_price_from_page(wait) -> float:
    """
    Extract the most relevant price from an Amazon product page.

    Preference order:
        Kindle > Paperback > Hardcover
    """
    # One wait for any known layout, rather than a full timeout per layout
    driver = wait.until(
        lambda d: d.find_elements(
            By.CSS_SELECTOR, f"{OLD_FORMAT_SELECTOR}, {SWATCH_SELECTOR}, {BOX_SELECTOR}"
        )
        and d
    )

    swatches = dict(
        # Not .text, which is "" for hidden swatches and would lose e.g. Kindle
        _parse_swatch(swatch.get_attribute("innerText"))
        for swatch in driver.find_elements(By.CSS_SELECTOR, SWATCH_SELECTOR)
    )
    # Non-books use swatches too, for size, color, etc.
    if any(book_format in swatches for book_format in BOOK_FORMATS):
        logger.info("Book formats: %s", swatches)
        return _preferred_book_price(swatches)

    toggles = driver.find_elements(By.CSS_SELECTOR, OLD_FORMAT_SELECTOR)

    if not toggles:  # "non-books" format
        price = -1.0

        for box_group in driver.find_elements(By.CSS_SELECTOR, BOX_SELECTOR):
            whole = box_group.find_elements(By.CLASS_NAME, "a-price-whole")
            fraction = box_group.find_elements(By.CLASS_NAME, "a-price-fraction")
            # Selenium's .text is "" for hidden elements: skip collapsed boxes
            if whole and fraction and whole[0].text:
                price = float(whole[0].text.replace(",", "") + "." + fraction[0].text)
                break

        return price

    else:  # older "books" format
        prices: Dict[str, float] = {}

        for toggle in toggles:
            title = toggle.find_element(By.CLASS_NAME, "slot-title").text

            price_text = toggle.find_element(By.CLASS_NAME, "slot-price").text

            try:
                prices[title] = float(price_text.split("$")[-1].replace(",", ""))
            except (TypeError, ValueError):
                prices[title] = -1.0  # price.price is NOT NULL

            extra_messages = toggle.find_elements(By.CLASS_NAME, "slot-extraMessage")
            if extra_messages and "$" in extra_messages[0].text:
                prices[title] = float(
                    extra_messages[0].text.split("$")[1].split()[0].replace(",", "")
                )

        return _preferred_book_price(prices)


def get_product_price(driver, url: str) -> float:
    """
    Retrieve a product price from an Amazon product page.

    Returns:
        float: price, or -1.0 after retry exhaustion
    Raises:
        WebDriverException, HTTPError: the browser crashed or stopped responding
    """
    wait = create_wait(driver)

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            safe_get(driver, url)
            random_delay()
            return _extract_price_from_page(wait)

        except TimeoutException:
            logger.warning(
                "Timeout loading %s (attempt %d/%d)",
                url,
                attempt,
                MAX_RETRIES,
            )

            if attempt < MAX_RETRIES:
                sleep(RETRY_DELAY_SECONDS)

        except (WebDriverException, HTTPError):
            raise

        except Exception:
            # One odd page must not cost the whole report
            logger.exception("Could not parse price for %s", url)
            return -1.0

    logger.error("Max retries exceeded for %s", url)
    return -1.0


def get_product_prices(product_ids: List[str]) -> Dict[str, float]:
    """
    Fetch all prices in one browser: Amazon stalls the first visit of each new one.
    """
    prices = {}
    driver = create_webdriver()

    try:
        for product_id in product_ids:
            prices[product_id] = -1.0

            for _ in range(2):  # a crash gets one more try, in a new browser
                try:
                    prices[product_id] = get_product_price(
                        driver, AMAZON_PRODUCT_URL_BASE + product_id
                    )
                    break
                except (WebDriverException, HTTPError):
                    logger.exception("Browser failed on %s, restarting it", product_id)
                    driver.quit()
                    driver = create_webdriver()
    finally:
        driver.quit()

    return prices


def update_amazon_product_price(engine: Engine, report_record: Dict) -> None:
    """
    Fetch prices for all Amazon products and store them in the database.
    """
    logger.info("Starting Amazon product price update")

    report_id = report_record.get("id")

    with engine.begin() as connection:
        result = connection.execute(
            text("SELECT id FROM product WHERE store = 'Amazon'")
        )
        product_ids = [row.id for row in result]

    if not product_ids:
        logger.warning("No Amazon products found — skipping price update")
        return

    price_rows = [
        {"report_id": report_id, "product_id": product_id, "price": price}
        for product_id, price in get_product_prices(product_ids).items()
    ]

    with engine.begin() as connection:
        connection.execute(
            Table("price", MetaData(), autoload_with=engine).insert(),
            price_rows,
        )

    logger.info("Amazon product price update complete")
