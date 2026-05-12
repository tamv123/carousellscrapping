#!/usr/bin/env python3
"""Carousell scraper

Flow:
1) Enter keywords into Carousell search (keywords joined with spaces) and hit Enter (simulate by building search URL).
2) Fetch the search results page, save HTML and embedded JSON to disk per page.
3) Parse the embedded JSON (preferred) to extract listings (title, url, price).
4) After collecting pages, filter by price range and deduplicate.

When multiple pages requested, repeat steps 2-3 for each page and aggregate results.
"""
from __future__ import annotations

import argparse
import json
import os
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

OUT_DIR = "outputs"


def slugify(s: str) -> str:
    s = s.strip().lower()
    s = re.sub(r"\s+", "_", s)
    s = re.sub(r"[^0-9a-zA-Z_\-\.]+", "", s)
    return s[:120]


def fetch(url: str, sleep: float = 0.5) -> str:
    r = requests.get(url, headers=HEADERS, timeout=15)
    r.raise_for_status()
    time.sleep(sleep)
    return r.text


def extract_embedded_json(html: str, marker: str = '"Listing"') -> Optional[dict]:
    scripts = re.findall(r'<script[^>]*>(.*?)</script>', html, flags=re.S | re.I)
    for sc in scripts:
        if marker not in sc:
            continue
        jstart = sc.find('{')
        if jstart == -1:
            continue
        jtxt = sc[jstart:]
        # try progressively smaller slices to account for trailing JS
        for end in range(len(jtxt), 200, -1):
            try:
                obj = json.loads(jtxt[:end])
                return obj
            except Exception:
                continue
    return None


def parse_listings_from_json(obj: dict) -> List[Dict[str, Optional[str]]]:
    out: List[Dict[str, Optional[str]]] = []
    # Preferred: SearchListing.listingCards
    sl = obj.get('SearchListing') or obj.get('searchListing')
    if isinstance(sl, dict):
        cards = sl.get('listingCards')
        if isinstance(cards, list):
            for c in cards:
                title = c.get('title') or None
                price_text = c.get('price') or c.get('price_text') or None
                price = None
                if price_text:
                    m = re.search(r"([0-9\.,]+)", str(price_text))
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
    # Fallback: Listing.listingsMap
    listing = obj.get('Listing') or obj.get('listing')
    if isinstance(listing, dict):
        listings_map = listing.get('listingsMap')
        if isinstance(listings_map, dict):
            for key, val in listings_map.items():
                if not isinstance(val, dict):
                    continue
                title = val.get('title') or None
                price = None
                if val.get('price'):
                    try:
                        price = float(val.get('price'))
                    except Exception:
                        try:
                            price = float(re.sub(r"[^0-9.]", "", str(val.get('price'))))
                        except Exception:
                            price = None
                elif val.get('price_formatted'):
                    m = re.search(r"([0-9\.,]+)", str(val.get('price_formatted')))
                    if m:
                        price = float(m.group(1).replace(',', ''))
                url = None
                if val.get('slug'):
                    url = urllib.parse.urljoin('https://www.carousell.sg', f"/p/{val.get('slug')}")
                elif val.get('id'):
                    url = urllib.parse.urljoin('https://www.carousell.sg', f"/p/{val.get('id')}")
                out.append({'title': title, 'url': url, 'price': price})
            if out:
                return out
    return out


def parse_listings_html(html: str) -> List[Dict[str, Optional[str]]]:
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
    return results


def filter_items(items: List[Dict[str, Optional[str]]], min_price: Optional[float] = None, max_price: Optional[float] = None) -> List[Dict[str, Optional[str]]]:
    out = []
    for it in items:
        price = it.get('price')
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


def save_text(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument('--url', help='Starting URL (if provided, will fetch directly)')
    p.add_argument('--keywords', nargs='*', help='Keywords to enter in search bar (joined with spaces)')
    p.add_argument('--min-price', type=float, help='Minimum price filter')
    p.add_argument('--max-price', type=float, help='Maximum price filter')
    p.add_argument('--pages', type=int, default=1, help='Number of pages to fetch')
    p.add_argument('--output', help='Write JSON output to file')
    args = p.parse_args(argv)

    if args.url and args.keywords:
        print('Provide either --url or --keywords, not both', file=sys.stderr)
        return 1

    if not args.url and not args.keywords:
        p.error('Either --url or --keywords must be provided')

    # treat keywords as a single search phrase (simulate typing in search bar + Enter)
    query = ' '.join(args.keywords).strip() if args.keywords else None
    if query:
        query_slug = slugify(query)
    else:
        # if url supplied, use hostname as slug
        parsed = urllib.parse.urlparse(args.url)
        query_slug = slugify(parsed.netloc + parsed.path)

    collected: List[Dict[str, Optional[str]]] = []

    # iterate pages
    for page in range(1, max(1, args.pages) + 1):
        if args.url:
            url = args.url
        else:
            url = build_search_url(query, page)
        print(f'Fetching: {url}', file=sys.stderr)
        try:
            html = fetch(url)
        except Exception as e:
            print(f'Network error fetching {url}: {e}', file=sys.stderr)
            break
        # save html
        out_path_html = os.path.join(OUT_DIR, query_slug, f'page_{page}.html')
        save_text(out_path_html, html)
        # extract embedded json
        obj = extract_embedded_json(html)
        if obj is not None:
            # save json pretty
            out_path_json = os.path.join(OUT_DIR, query_slug, f'page_{page}.json')
            save_text(out_path_json, json.dumps(obj, indent=2, ensure_ascii=False))
            items = parse_listings_from_json(obj)
            if not items:
                # fallback to html parse
                items = parse_listings_html(html)
        else:
            items = parse_listings_html(html)
        print(f'Parsed {len(items)} items from page {page}', file=sys.stderr)
        collected.extend(items)

    # dedupe by url+title
    seen = set(); uniq = []
    for it in collected:
        key = (it.get('title'), it.get('url'))
        if key in seen:
            continue
        seen.add(key); uniq.append(it)

    # apply price filters
    filtered = filter_items(uniq, args.min_price, args.max_price)

    # output
    out_data = filtered
    if args.output:
        with open(args.output, 'w', encoding='utf-8') as f:
            json.dump(out_data, f, indent=2, ensure_ascii=False)
        print(f'Wrote {len(out_data)} results to {args.output}', file=sys.stderr)

    print(json.dumps(out_data, indent=2, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
