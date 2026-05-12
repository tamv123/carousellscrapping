#!/usr/bin/env python3
"""Starter scraper for Carousel listings (baseline parser and CLI).
"""
import argparse
import requests
from bs4 import BeautifulSoup
from typing import List, Dict, Optional


def fetch(url: str) -> str:
    r = requests.get(url, timeout=10)
    r.raise_for_status()
    return r.text


def parse_listings(html: str) -> List[Dict[str, Optional[str]]]:
    """Parse listing items from HTML and return list of dicts with keys: title, url, price.

    This is a best-effort generic parser that looks for common listing containers.
    Adjust selectors for the target site for better results.
    """
    soup = BeautifulSoup(html, 'lxml')
    results: List[Dict[str, Optional[str]]] = []

    selectors = ["article", "div.listing", "div.card", "li.product", "div.product", "div.item"]
    for sel in selectors:
        for el in soup.select(sel):
            a = el.find('a', href=True)
            title = a.get_text(strip=True) if a else el.get_text(strip=True)[:120]
            url = a['href'] if a else None
            price_el = el.select_one('.price, .listing-price, .amount')
            price = price_el.get_text(strip=True) if price_el else None
            results.append({"title": title or None, "url": url, "price": price})

    # fallback: look for prominent anchors
    if not results:
        for a in soup.select('a[href]'):
            text = a.get_text(strip=True)
            if text and len(text) > 3:
                results.append({"title": text, "url": a['href'], "price": None})

    return results


def main():
    p = argparse.ArgumentParser(description='Carousel scraping starter')
    p.add_argument('--url', required=False, default='https://example.com', help='Listing page URL')
    args = p.parse_args()

    html = fetch(args.url)
    items = parse_listings(html)
    for it in items:
        print(it)


if __name__ == '__main__':
    main()
