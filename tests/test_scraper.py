from src.scraper import parse_listings_html

SAMPLE_HTML = '''
<html>
  <body>
    <article>
      <a href="/p/1">Nice bike</a>
      <span class="price">$100</span>
    </article>
    <article>
      <a href="/p/2">Old phone</a>
      <span class="price">$20</span>
    </article>
  </body>
</html>
'''


def test_parse_listings_finds_items():
    items = parse_listings_html(SAMPLE_HTML)
    assert len(items) == 2
    assert items[0]['title'] == 'Nice bike'
    assert items[0]['url'] == 'https://www.carousell.sg/p/1'
    assert items[0]['price'] == 100.0
