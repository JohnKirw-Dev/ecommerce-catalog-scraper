"""Polite e-commerce catalog scraper for https://books.toscrape.com/.

Demonstrates pagination, rate limiting, retries, deduplication, and clean CSV
export for portfolio/client evaluation. Includes an offline --demo mode that
parses a built-in HTML fixture so the pipeline can be tested without network
access.
"""

from __future__ import annotations

import argparse
import csv
import logging
import re
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

BASE_URL = "https://books.toscrape.com/"
RATING_MAP = {"One": 1, "Two": 2, "Three": 3, "Four": 4, "Five": 5}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ProductRecord:
    title: str
    price_gbp: float
    rating_out_of_5: int
    in_stock: bool
    stock_note: str
    product_url: str
    image_url: str


DEMO_HTML = """
<!doctype html>
<html lang="en">
<body>
  <ol class="row">
    <li class="col-xs-6 col-sm-4 col-md-3 col-lg-3">
      <article class="product_pod">
        <div class="image_container">
          <a href="catalogue/a-light-in-the-attic_1000/index.html">
            <img src="media/cache/2c/da/2cdad67c44b002e7ead0cc35693c0e8b.jpg" alt="A Light in the Attic" class="thumbnail">
          </a>
        </div>
        <p class="star-rating Three"></p>
        <h3><a href="catalogue/a-light-in-the-attic_1000/index.html" title="A Light in the Attic">A Light in the Attic</a></h3>
        <div class="product_price">
          <p class="price_color">£51.77</p>
          <p class="instock availability"><i class="icon-ok"></i> In stock</p>
        </div>
      </article>
    </li>
    <li class="col-xs-6 col-sm-4 col-md-3 col-lg-3">
      <article class="product_pod">
        <div class="image_container">
          <a href="catalogue/tipping-the-velvet_999/index.html">
            <img src="media/cache/26/0c/260c6ae16bce31c8f8c95daddd9f4a1c.jpg" alt="Tipping the Velvet" class="thumbnail">
          </a>
        </div>
        <p class="star-rating One"></p>
        <h3><a href="catalogue/tipping-the-velvet_999/index.html" title="Tipping the Velvet">Tipping the Velvet</a></h3>
        <div class="product_price">
          <p class="price_color">£53.74</p>
          <p class="instock availability"><i class="icon-ok"></i> In stock</p>
        </div>
      </article>
    </li>
    <li class="col-xs-6 col-sm-4 col-md-3 col-lg-3">
      <article class="product_pod">
        <div class="image_container">
          <a href="catalogue/soumission_998/index.html">
            <img src="media/cache/3e/ef/3eef99c9d9adef34639f510662022830.jpg" alt="Soumission" class="thumbnail">
          </a>
        </div>
        <p class="star-rating One"></p>
        <h3><a href="catalogue/soumission_998/index.html" title="Soumission">Soumission</a></h3>
        <div class="product_price">
          <p class="price_color">£50.10</p>
          <p class="instock availability"><i class="icon-ok"></i> In stock</p>
        </div>
      </article>
    </li>
  </ol>
</body>
</html>
"""


def build_session() -> requests.Session:
    session = requests.Session()
    retries = Retry(
        total=3,
        backoff_factor=1.0,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET",),
    )
    adapter = HTTPAdapter(max_retries=retries)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update(
        {
            "User-Agent": (
                "PortfolioScraperDemo/1.0 (+https://books.toscrape.com/)"
            )
        }
    )
    return session


def parse_price(raw_price: str) -> float:
    match = re.search(r"(\d+(?:\.\d+)?)", raw_price)
    if not match:
        raise ValueError(f"Could not parse price from: {raw_price!r}")
    return float(match.group(1))


def parse_rating(card: BeautifulSoup) -> int:
    rating_el = card.select_one("p.star-rating")
    if not rating_el:
        return 0
    for cls in rating_el.get("class", []):
        if cls in RATING_MAP:
            return RATING_MAP[cls]
    return 0


def parse_catalog_page(html: str, page_url: str) -> tuple[list[ProductRecord], str | None]:
    soup = BeautifulSoup(html, "html.parser")
    records: list[ProductRecord] = []

    for card in soup.select("article.product_pod"):
        title_link = card.select_one("h3 a")
        price_el = card.select_one("p.price_color")
        avail_el = card.select_one("p.instock.availability")
        img_el = card.select_one("div.image_container img")

        if not title_link or not price_el:
            continue

        title = (title_link.get("title") or title_link.get_text(strip=True)).strip()
        product_url = urljoin(page_url, title_link.get("href", ""))
        image_url = urljoin(page_url, img_el.get("src", "")) if img_el else ""
        stock_note = avail_el.get_text(" ", strip=True) if avail_el else ""
        in_stock = "in stock" in stock_note.lower()

        records.append(
            ProductRecord(
                title=title,
                price_gbp=parse_price(price_el.get_text(strip=True)),
                rating_out_of_5=parse_rating(card),
                in_stock=in_stock,
                stock_note=stock_note,
                product_url=product_url,
                image_url=image_url,
            )
        )

    next_link = soup.select_one("li.next a")
    next_url = urljoin(page_url, next_link["href"]) if next_link and next_link.get("href") else None
    return records, next_url


def scrape_catalog(
    start_url: str,
    max_pages: int = 5,
    delay_seconds: float = 1.0,
) -> list[ProductRecord]:
    session = build_session()
    seen_urls: set[str] = set()
    all_records: list[ProductRecord] = []
    current_url: str | None = start_url
    page_num = 0

    while current_url and page_num < max_pages:
        page_num += 1
        logger.info("Fetching page %d: %s", page_num, current_url)
        resp = session.get(current_url, timeout=15)
        resp.raise_for_status()
        resp.encoding = "utf-8"

        records, next_url = parse_catalog_page(resp.text, current_url)
        for record in records:
            if record.product_url not in seen_urls:
                seen_urls.add(record.product_url)
                all_records.append(record)

        current_url = next_url
        if current_url and page_num < max_pages:
            time.sleep(delay_seconds)

    return all_records


def write_csv(records: Iterable[ProductRecord], output_path: Path) -> int:
    rows = [asdict(r) for r in records]
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "title",
        "price_gbp",
        "rating_out_of_5",
        "in_stock",
        "stock_note",
        "product_url",
        "image_url",
    ]
    with output_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    return len(rows)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Polite e-commerce catalog scraper with CSV export."
    )
    parser.add_argument(
        "--url",
        default=BASE_URL,
        help="Starting catalog URL (default: https://books.toscrape.com/)",
    )
    parser.add_argument(
        "--max-pages",
        type=int,
        default=5,
        help="Maximum number of paginated pages to fetch (default: 5)",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=1.0,
        help="Polite delay between requests in seconds (default: 1.0)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("books_catalog.csv"),
        help="Output CSV file path (default: books_catalog.csv)",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Run offline against built-in sample HTML fixture",
    )
    args = parser.parse_args()

    if args.demo:
        logger.info("Running in offline --demo mode against built-in HTML fixture.")
        records, _ = parse_catalog_page(DEMO_HTML, BASE_URL)
    else:
        records = scrape_catalog(
            start_url=args.url,
            max_pages=args.max_pages,
            delay_seconds=args.delay,
        )

    count = write_csv(records, args.output)
    logger.info("Wrote %d unique records to %s", count, args.output)


if __name__ == "__main__":
    main()