from src.scraper import filter_items


def test_filter_by_keyword_and_price():
    items = [
        {"title": "Nice Bike", "url": "/p/1", "price": 100.0},
        {"title": "Cheap phone", "url": "/p/2", "price": 20.0},
        {"title": "Expensive laptop", "url": "/p/3", "price": 1200.0},
    ]

    filtered = filter_items(items, keywords=["bike", "phone"], min_price=10, max_price=200)
    assert len(filtered) == 2
    assert any(it["title"] == "Nice Bike" for it in filtered)
    assert any(it["title"] == "Cheap phone" for it in filtered)

    # test price filtering excludes too cheap
    filtered2 = filter_items(items, keywords=["phone"], min_price=30)
    assert len(filtered2) == 0
