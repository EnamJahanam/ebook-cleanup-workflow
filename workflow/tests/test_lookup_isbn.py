import pytest

from lookup_isbn import lookup_isbn, parse_googlebooks, parse_openlibrary

GOOGLE = {"items": [{"volumeInfo": {
    "title": "Castles",
    "subtitle": "Their Construction and History",
    "authors": ["Sidney Toy"],
    "publisher": "Dover Publications",
    "publishedDate": "1985",
    "industryIdentifiers": [{"type": "ISBN_13", "identifier": "9780486248981"}],
}}]}

OPENLIBRARY = {"title": "Castles : their construction and history",
               "publishers": ["Dover"], "publish_date": "1985",
               "authors": [{"key": "/authors/OL123A"}]}
AUTHOR = {"name": "Sidney Toy"}


def test_parse_googlebooks():
    r = parse_googlebooks(GOOGLE, "9780486248981")
    assert r["title"] == "Castles: Their Construction and History"
    assert r["authors"] == ["Sidney Toy"]
    assert r["publisher"] == "Dover Publications"
    assert r["source"] == "googlebooks"


def test_parse_openlibrary_with_author_names():
    r = parse_openlibrary(OPENLIBRARY, ["Sidney Toy"])
    assert r["title"].startswith("Castles")
    assert r["authors"] == ["Sidney Toy"]
    assert r["publisher"] == "Dover"


def test_lookup_prefers_google():
    calls = []

    def fetch(url):
        calls.append(url)
        return GOOGLE

    r = lookup_isbn("978-0-486-24898-1", fetch=fetch)
    assert r["source"] == "googlebooks"
    assert len(calls) == 1


def test_lookup_falls_back_to_openlibrary():
    def fetch(url):
        if "googleapis" in url:
            raise RuntimeError("blocked")
        if url.endswith("/authors/OL123A.json"):
            return AUTHOR
        return OPENLIBRARY

    r = lookup_isbn("9780486248981", fetch=fetch)
    assert r["source"] == "openlibrary"
    assert r["authors"] == ["Sidney Toy"]


def test_cache_used_without_network():
    cache = {"9780486248981": {"title": "Cached", "authors": ["X"], "source": "cache"}}

    def fetch(url):
        raise AssertionError("network must not be used on a cache hit")

    assert lookup_isbn("9780486248981", fetch=fetch, cache=cache)["title"] == "Cached"


def test_invalid_isbn_returns_none():
    def fetch(url):
        raise AssertionError("no lookup for an invalid ISBN")

    assert lookup_isbn("not-an-isbn", fetch=fetch) is None
