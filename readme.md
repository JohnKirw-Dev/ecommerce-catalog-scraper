# E-Commerce Catalog Scraper (Portfolio Sample)

A clean, polite Python scraper built with `requests` and `BeautifulSoup4` that extracts structured product listings from paginated catalog pages into a deduplicated UTF-8 CSV.

Designed around [`books.toscrape.com`](https://books.toscrape.com/)—a public scraping sandbox—so clients can run and verify the script immediately.

## Features

- **Automatic pagination:** Follows `li.next a` links up to `--max-pages`.
- **Polite crawling:** Configurable `--delay` between requests (default `1.0s`) and exponential-backoff retries on `429` / `5xx` responses.
- **Clean schema & deduplication:** Normalizes prices, star ratings, stock status, and absolute URLs, deduplicating by `product_url`.
- **Offline `--demo` mode:** Parses a built-in HTML fixture to verify the extraction and CSV pipeline without network access.

## Installation

Requires Python 3.10+.

```bash
pip install requests beautifulsoup4
```

## Usage

Run against the live sandbox site (first 5 pages):

```bash
python book_catalog_scraper.py --max-pages 5 --delay 1.0 --output books_catalog.csv
```

Verify the parser offline using the built-in HTML fixture:

```bash
python book_catalog_scraper.py --demo --output sample_books.csv
```

## Output Schema

| Column | Type | Description |
| :--- | :--- | :--- |
| `title` | string | Full product title |
| `price_gbp` | float | Normalized numeric price in GBP |
| `rating_out_of_5` | integer | Star rating converted from CSS class (`1`–`5`) |
| `in_stock` | boolean | Availability flag (`True` / `False`) |
| `stock_note` | string | Raw availability text |
| `product_url` | string | Absolute product detail URL |
| `image_url` | string | Absolute thumbnail image URL |
