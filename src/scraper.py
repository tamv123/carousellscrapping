#!/usr/bin/env python3
"""Carousel scraping starter with keyword and price-range filters.

Usage examples:
  python src/scraper.py --keywords bike phone --min-price 10 --max-price 200 --pages 2
  python src/scraper.py --url https://www.carousell.sg/search/products/?query=bike

Notes: Adjust selectors in parse_listings for the target site if results are incomplete.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.parse
from typing import Dict, List, Optional

import requests
from bs4 import BeautifulSoup


def fetch(url: str, sleep: float = 0.5) -> str:
    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; carousell-scraper/0.1; +https://example.com)"
    }
    r = requests.get(url, headers=headers, timeout=15)
    r.raise_for_status()
    time.sleep(sleep)
    return r.text


def extract_price(text: Optional[str]) -> Optional[float]:
    if not text:
        return None
    # find numbers like 1,234 or 1234 or 12.34
    m = re.search(r"([0-9\.,]+)", text.replace('\u00A0', ' '))
    if not m:
        return None
    num = m.group(1).replace(',', '').strip()
    try:
        return float(num)
    except ValueError:
        return None


def parse_listings(html: str) -> List[Dict[str, Optional[str]]]:
    soup = BeautifulSoup(html, "lxml")
    results: List[Dict[str, Optional[str]]] = []

    # Try several common listing container selectors
    selectors = ["article", "div.listing", "div.card", "li.product", "div.product", "div.item", "div[class*='listing']"]
    seen = set()

    for sel in selectors:
        for el in soup.select(sel):
            a = el.find("a", href=True)
            title = None
            url = None
            if a:
                title = a.get_text(strip=True)
                url = urllib.parse.urljoin("https://www.carousell.sg", a["href"]) if a.get('href') else None
            else:
                title = el.get_text(strip=True)[:200]

            # price selectors
            price_el = el.select_one(".price, .listing-price, .amount, [class*='price']")
            price_text = price_el.get_text(strip=True) if price_el else None
            price = extract_price(price_text)

            key = (title, url, price)
            if key in seen:
                continue
            seen.add(key)
            results.append({"title": title or None, "url": url, "price": price})

    # fallback: anchors
    if not results:
        for a in soup.select("a[href]"):
            text = a.get_text(strip=True)
            if text and len(text) > 3:
                url = urllib.parse.urljoin("https://www.carousell.sg", a["href"])
                results.append({"title": text, "url": url, "price": None})

    return results


def filter_items(items: List[Dict[str, Optional[str]]], keywords: Optional[List[str]] = None, min_price: Optional[float] = None, max_price: Optional[float] = None) -> List[Dict[str, Optional[str]]]:
    if keywords:
        kws = [k.lower() for k in keywords if k]
    else:
        kws = []

    out: List[Dict[str, Optional[str]]] = []
    for it in items:
        title = (it.get("title") or "").lower()
        price = it.get("price")

        if kws:
            if not any(k in title for k in kws):
                continue

        if min_price is not None and (price is None or price < min_price):
            continue
        if max_price is not None and (price is None or price > max_price):
            continue

        out.append(it)
    return out


def build_search_url(keyword: str, page: int = 1) -> str:
    # Carousell search URL pattern (works for sg site): /search/products/?query=...&page=...
    q = urllib.parse.quote_plus(keyword)
    if page <= 1:
        return f"https://sg.carousell.com/search/products/?query={q}"
    return f"https://sg.carousell.com/search/products/?query={q}&page={page}"


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Carousel scraping starter with keyword and price filters")
    p.add_argument("--url", help="Starting URL (if provided, keywords are ignored)")
    p.add_argument("--keywords", nargs="*", help="Keywords to search for (space-separated) or use --url")
    p.add_argument("--min-price", type=float, help="Minimum price filter")
    p.add_argument("--max-price", type=float, help="Maximum price filter")
    p.add_argument("--pages", type=int, default=1, help="Number of pages to fetch per keyword")
    p.add_argument("--output", help="Write JSON output to file")
    args = p.parse_args(argv)

    results: List[Dict[str, Optional[str]]] = []

    try:
        if args.url:
            html = fetch(args.url)
            items = parse_listings(html)
            results.extend(items)
        elif args.keywords:
            for kw in args.keywords:
                for page in range(1, max(1, args.pages) + 1):
                    url = build_search_url(kw, page)
                    print(f"Fetching: {url}", file=sys.stderr)
                    html = fetch(url)
                    items = parse_listings(html)
                    results.extend(items)
        else:
            p.error("Either --url or --keywords must be provided")
    except requests.RequestException as e:
        print(f"Network error: {e}", file=sys.stderr)
        return 2

    filtered = filter_items(results, args.keywords, args.min_price, args.max_price)

    # dedupe by url+title
    seen = set()
    uniq: List[Dict[str, Optional[str]]] = []
    for it in filtered:
        key = (it.get("title"), it.get("url"))
        if key in seen:
            continue
        seen.add(key)
        uniq.append(it)

    print(json.dumps(uniq, indent=2, ensure_ascii=False))

    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            json.dump(uniq, f, indent=2, ensure_ascii=False)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
