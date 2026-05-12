#!/usr/bin/env python3
"""Carousel scraping starter with keyword and price-range filters.
Enhanced to parse embedded JSON used by Carousell to extract listings reliably.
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


HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/115.0 Safari/537.36"
}


def fetch(url: str, sleep: float = 0.5) -> str:
    r = requests.get(url, headers=HEADERS, timeout=15)
    r.raise_for_status()
    time.sleep(sleep)
    return r.text


def extract_embedded_json(html: str, marker: str = '"Listing"') -> Optional[dict]:
    """Find large JSON blob in <script> blocks that contains marker (e.g. '"Listing"') and return parsed object."""
    scripts = re.findall(r'<script[^>]*>(.*?)</script>', html, flags=re.S | re.I)
    for sc in scripts:
        if marker not in sc:
            continue
        jstart = sc.find('{')
        if jstart == -1:
            continue
        jtxt = sc[jstart:]
        for end in range(len(jtxt), 1000, -1):
            try:
                obj = json.loads(jtxt[:end])
                return obj
            except Exception:
                continue
    return None


def parse_listings_from_json(obj: dict) -> List[Dict[str, Optional[str]]]:
    """Extract listings from Carousell app-state JSON structure. Handles multiple possible locations."""
    out: List[Dict[str, Optional[str]]] = []

    # 1) SearchListing.listingCards (observed on search pages)
    sl = obj.get('SearchListing') or obj.get('searchListing')
    if isinstance(sl, dict):
        cards = sl.get('listingCards')
        if isinstance(cards, list):
            for c in cards:
                title = c.get('title') or None
                price_text = c.get('price') or c.get('price_text') or None
                price = None
                if price_text:
                    m = re.search(r"([0-9\.,]+)", price_text)
                    if m:
                        try:
                            price = float(m.group(1).replace(',', ''))
                        except Exception:
                            price = None
                url = None
                lid = c.get('listingID') or c.get('id') or None
                if lid:
                    url = urllib.parse.urljoin('https://www.carousell.sg', f"/p/{lid}")
                out.append({'title': title, 'url': url, 'price': price})
            if out:
                return out

    # 2) Listing.listingsMap (fallback)
    listing = obj.get('Listing') or obj.get('listing')
    if isinstance(listing, dict):
        listings_map = listing.get('listingsMap')
        if isinstance(listings_map, dict):
            for key, val in listings_map.items():
                if not isinstance(val, dict):
                    continue
                title = val.get('title') or None
                price = None
                if 'price' in val and val.get('price'):
                    try:
                        price = float(val.get('price'))
                    except Exception:
                        try:
                            price = float(re.sub(r"[^0-9.]", "", str(val.get('price'))))
                        except Exception:
                            price = None
                elif 'price_formatted' in val:
                    m = re.search(r"([0-9\.,]+)", val.get('price_formatted') or '')
                    if m:
                        price = float(m.group(1).replace(',', ''))
                url = None
                if 'slug' in val and isinstance(val.get('slug'), str):
                    url = urllib.parse.urljoin('https://www.carousell.sg', f"/p/{val.get('slug')}")
                elif 'id' in val:
                    url = urllib.parse.urljoin('https://www.carousell.sg', f"/p/{val.get('id')}")
                out.append({'title': title, 'url': url, 'price': price})
            if out:
                return out

    return out


def parse_listings(html: str) -> List[Dict[str, Optional[str]]]:
    obj = extract_embedded_json(html)
    if obj:
        items = parse_listings_from_json(obj)
        if items:
            return items

    soup = BeautifulSoup(html, 'lxml')
    results: List[Dict[str, Optional[str]]] = []

    selectors = ["article", "div.listing", "div.card", "li.product", "div.product", "div.item", "div[class*='listing']"]
    seen = set()

    for sel in selectors:
        for el in soup.select(sel):
            a = el.find('a', href=True)
            title = None
            url = None
            if a:
                title = a.get_text(strip=True)
                url = urllib.parse.urljoin('https://www.carousell.sg', a['href']) if a.get('href') else None
            else:
                title = el.get_text(strip=True)[:200]

            price_el = el.select_one('.price, .listing-price, .amount, [class*="price"]')
            price_text = price_el.get_text(strip=True) if price_el else None
            price = None
            if price_text:
                m = re.search(r"([0-9\.,]+)", price_text.replace('\u00A0', ' '))
                if m:
                    try:
                        price = float(m.group(1).replace(',', ''))
                    except Exception:
                        price = None

            key = (title, url, price)
            if key in seen:
                continue
            seen.add(key)
            results.append({"title": title or None, "url": url, "price": price})

    if not results:
        for a in soup.select('a[href]'):
            text = a.get_text(strip=True)
            if text and len(text) > 3:
                url = urllib.parse.urljoin('https://www.carousell.sg', a['href'])
                results.append({"title": text, "url": url, "price": None})

    return results


def filter_items(items: List[Dict[str, Optional[str]]], keywords: Optional[List[str]] = None, min_price: Optional[float] = None, max_price: Optional[float] = None) -> List[Dict[str, Optional[str]]]:
    if keywords:
        kws = [k.lower() for k in keywords if k]
    else:
        kws = []

    out: List[Dict[str, Optional[str]]] = []
    for it in items:
        title = (it.get('title') or '')
        title_l = title.lower() if title else ''
        price = it.get('price')

        if kws:
            if not any(k in title_l for k in kws):
                continue

        if min_price is not None and (price is None or price < min_price):
            continue
        if max_price is not None and (price is None or price > max_price):
            continue

        out.append(it)
    return out


def build_search_url(keyword: str, page: int = 1) -> str:
    q = urllib.parse.quote_plus(keyword)
    if page <= 1:
        return f"https://sg.carousell.com/search/products/?query={q}"
    return f"https://sg.carousell.com/search/products/?query={q}&page={page}"


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description='Carousel scraping starter with keyword and price filters')
    p.add_argument('--url', help='Starting URL (if provided, keywords are ignored)')
    p.add_argument('--keywords', nargs='*', help='Keywords to search for (space-separated) or use --url')
    p.add_argument('--min-price', type=float, help='Minimum price filter')
    p.add_argument('--max-price', type=float, help='Maximum price filter')
    p.add_argument('--pages', type=int, default=1, help='Number of pages to fetch per keyword')
    p.add_argument('--output', help='Write JSON output to file')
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
                    print(f"Found {len(items)} items for keyword {kw} page {page}", file=sys.stderr)
                    results.extend(items)
        else:
            p.error('Either --url or --keywords must be provided')
    except requests.RequestException as e:
        print(f"Network error: {e}", file=sys.stderr)
        return 2

    # When results were collected by doing per-keyword searches we don't need to re-filter by keywords here.
    if args.keywords:
        filtered = filter_items(results, None, args.min_price, args.max_price)
    else:
        filtered = filter_items(results, args.keywords, args.min_price, args.max_price)

    # dedupe by url+title
    seen = set()
    uniq: List[Dict[str, Optional[str]]] = []
    for it in filtered:
        key = (it.get('title'), it.get('url'))
        if key in seen:
            continue
        seen.add(key)
        uniq.append(it)

    print(json.dumps(uniq, indent=2, ensure_ascii=False))

    if args.output:
        with open(args.output, 'w', encoding='utf-8') as f:
            json.dump(uniq, f, indent=2, ensure_ascii=False)

    return 0


if __name__ == '__main__':
    raise SystemExit(main())
