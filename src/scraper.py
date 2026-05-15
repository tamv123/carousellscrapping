#!/usr/bin/env python3
"""Carousell scraper tuned to extract title, description, price from embedded JSON listingCards.
Supports --url with pagination and saves per-page HTML/JSON.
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

# Condition ranking: lower index = better condition
CONDITION_RANK = {
    "brand new": 0,
    "like new": 1,
    "lightly used": 2,
    "well used": 3,
    "used": 4,
    "heavily used": 5,
}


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
        if marker not in sc and 'SearchListing' not in sc:
            continue
        jstart = sc.find('{')
        if jstart == -1:
            continue
        jtxt = sc[jstart:]
        for end in range(len(jtxt), 200, -1):
            try:
                obj = json.loads(jtxt[:end])
                return obj
            except Exception:
                continue
    return None


def extract_description_from_card(card: dict) -> str:
    parts = []
    for area in ('aboveFold','belowFold'):
        for part in card.get(area, []) if isinstance(card.get(area, []), list) else []:
            if not isinstance(part, dict):
                continue
            comp = part.get('component','')
            if comp.startswith('header') and part.get('stringContent'):
                parts.append(part.get('stringContent'))
            if comp == 'paragraph' and part.get('stringContent'):
                parts.append(part.get('stringContent'))
    return '\n'.join(parts).strip()


def extract_condition(card: dict) -> Optional[str]:
    """Extract item condition from belowFold paragraphs."""
    for part in card.get('belowFold', []):
        if not isinstance(part, dict) or part.get('component') != 'paragraph':
            continue
        text = (part.get('stringContent') or '').strip()
        if text.lower() in CONDITION_RANK:
            return text
    return None


def has_buyer_protection(card: dict) -> bool:
    """Check if the listing has Buyer Protection (Buy button enabled)."""
    for tag in card.get('tags', []):
        if isinstance(tag, dict) and tag.get('content') == 'Buyer Protection':
            return True
    return False


def parse_listings_from_json(obj: dict) -> List[Dict[str, Optional[str]]]:
    out: List[Dict[str, Optional[str]]] = []
    sl = obj.get('SearchListing') or obj.get('searchListing')
    if isinstance(sl, dict):
        cards = sl.get('listingCards') or []
        for c in cards:
            title = c.get('title') or ''
            price_text = c.get('price') or c.get('price_text') or ''
            price = None
            if price_text:
                m = re.search(r"([0-9\.,]+)", str(price_text))
                if m:
                    try:
                        price = float(m.group(1).replace(',', ''))
                    except Exception:
                        price = None
            lid = c.get('listingID') or c.get('id') or None
            url = None
            if lid:
                url = urllib.parse.urljoin('https://www.carousell.sg', f"/p/{lid}")
            desc = extract_description_from_card(c)
            condition = extract_condition(c)
            buy_enabled = has_buyer_protection(c)
            out.append({
                'title': title,
                'description': desc,
                'url': url,
                'price': price,
                'condition': condition,
                'buyer_protection': buy_enabled,
            })
        if out:
            return out
    # fallback to Listing.listingsMap
    listing = obj.get('Listing') or obj.get('listing')
    if isinstance(listing, dict):
        listings_map = listing.get('listingsMap') or {}
        for key,val in listings_map.items():
            if not isinstance(val, dict):
                continue
            title = val.get('title') or ''
            desc = val.get('description') or ''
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
            out.append({'title': title, 'description': desc, 'url': url, 'price': price})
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
            title = a.get_text(strip=True) if a else el.get_text(strip=True)[:200]
            url = urllib.parse.urljoin('https://www.carousell.sg', a['href']) if a and a.get('href') else None
            price_el = el.select_one('.price, .listing-price, .amount, [class*="price"]')
            price = None
            if price_el:
                m = re.search(r"([0-9\.,]+)", price_el.get_text(strip=True).replace('\u00A0',' '))
                if m:
                    try:
                        price = float(m.group(1).replace(',', ''))
                    except Exception:
                        price = None
            desc = ''
            p_el = el.select_one('.description, .desc, p')
            if p_el:
                desc = p_el.get_text(strip=True)
            key = (title, url, price)
            if key in seen:
                continue
            seen.add(key)
            results.append({'title': title, 'description': desc, 'url': url, 'price': price})
    return results


def filter_items(
    items: List[Dict[str, Optional[str]]],
    keywords: Optional[List[str]] = None,
    min_price: Optional[float] = None,
    max_price: Optional[float] = None,
    max_condition: Optional[str] = None,
    category_keywords: Optional[List[str]] = None,
) -> List[Dict[str, Optional[str]]]:
    kws = [k.lower() for k in keywords] if keywords else []
    cat_kws = [k.lower() for k in category_keywords] if category_keywords else []
    max_cond_rank = CONDITION_RANK.get((max_condition or '').lower(), None)
    out = []
    for it in items:
        txt = ((it.get('title') or '') + ' ' + (it.get('description') or '')).lower()
        price = it.get('price')
        if kws:
            if not all(k in txt for k in kws):
                continue
        if min_price is not None and (price is None or price < min_price):
            continue
        if max_price is not None and (price is None or price > max_price):
            continue
        # Condition filter: only keep items at or better than max_condition
        if max_cond_rank is not None:
            cond = (it.get('condition') or '').lower()
            item_rank = CONDITION_RANK.get(cond)
            if item_rank is None or item_rank > max_cond_rank:
                continue
        # Category keyword filter: at least one category keyword must appear
        if cat_kws:
            if not any(ck in txt for ck in cat_kws):
                continue
        out.append(it)
    return out


def build_search_url(keyword: str, page: int = 1) -> str:
    q = urllib.parse.quote(keyword)
    base = f"https://www.carousell.sg/search/{q}?addRecent=true&canChangeKeyword=true&includeSuggestions=true&t-search_query_source=direct_search"
    if page <= 1:
        return base
    return f"{base}&page={page}"


def append_page_to_url(url: str, page: int) -> str:
    if page <= 1:
        return url
    parsed = urllib.parse.urlparse(url)
    qs = urllib.parse.parse_qs(parsed.query)
    qs['page'] = [str(page)]
    new_q = urllib.parse.urlencode(qs, doseq=True)
    new = urllib.parse.urlunparse((parsed.scheme, parsed.netloc, parsed.path, parsed.params, new_q, parsed.fragment))
    return new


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
    p.add_argument('--condition', default=None,
                   choices=['brand new', 'like new', 'lightly used', 'well used', 'used', 'heavily used'],
                   help='Maximum acceptable condition (e.g. "lightly used" keeps Brand new, Like new, Lightly used)')
    p.add_argument('--category', nargs='*', default=None,
                   help='Category keywords to filter (e.g. "road" for road bikes); matches if any appear in title/description')
    args = p.parse_args(argv)

    if args.url and args.keywords:
        print('Provide either --url or --keywords, not both', file=sys.stderr)
        return 1
    if not args.url and not args.keywords:
        p.error('Either --url or --keywords must be provided')

    query = ' '.join(args.keywords).strip() if args.keywords else None
    if query:
        query_slug = slugify(query)
    else:
        parsed = urllib.parse.urlparse(args.url)
        query_slug = slugify(parsed.netloc + parsed.path)

    collected: List[Dict[str, Optional[str]]] = []

    for page in range(1, max(1, args.pages) + 1):
        if args.url:
            url = append_page_to_url(args.url, page)
        else:
            url = build_search_url(query, page)
        print(f'Fetching: {url}', file=sys.stderr)
        try:
            html = fetch(url)
        except Exception as e:
            print(f'Network error fetching {url}: {e}', file=sys.stderr)
            break
        out_path_html = os.path.join(OUT_DIR, query_slug, f'page_{page}.html')
        save_text(out_path_html, html)
        obj = extract_embedded_json(html)
        if obj is not None:
            out_path_json = os.path.join(OUT_DIR, query_slug, f'page_{page}.json')
            save_text(out_path_json, json.dumps(obj, indent=2, ensure_ascii=False))
            items = parse_listings_from_json(obj)
            if not items:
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

    # apply keyword filter if provided
    kws = args.keywords if args.keywords else None
    filtered = filter_items(uniq, kws, args.min_price, args.max_price,
                            max_condition=args.condition,
                            category_keywords=args.category)

    if args.output:
        with open(args.output, 'w', encoding='utf-8') as f:
            json.dump(filtered, f, indent=2, ensure_ascii=False)
        print(f'Wrote {len(filtered)} results to {args.output}', file=sys.stderr)

    # Print formatted summary to stderr
    if filtered:
        print(f'\n{"="*90}', file=sys.stderr)
        print(f'  {"#":>3}  {"Title":<50} {"Price":>8}  {"Condition":<14} {"Buy"}', file=sys.stderr)
        print(f'{"="*90}', file=sys.stderr)
        for i, it in enumerate(filtered, 1):
            title = (it.get('title') or '')[:50]
            price = f"S${it['price']:.2f}" if it.get('price') is not None else 'N/A'
            cond = it.get('condition') or 'Unknown'
            buy_flag = '🛒 YES' if it.get('buyer_protection') else '  ---'
            print(f'  {i:>3}  {title:<50} {price:>8}  {cond:<14} {buy_flag}', file=sys.stderr)
        print(f'{"="*90}', file=sys.stderr)
        print(f'  Total: {len(filtered)} results', file=sys.stderr)
    else:
        print('No results matched the filters.', file=sys.stderr)

    print(json.dumps(filtered, indent=2, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
