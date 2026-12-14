from copy import deepcopy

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
               "isbn_10": ["0486248984"], "key": "/books/OL123M",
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
    assert r["status"] == "confirmed"
    assert r["url"].endswith("/books/OL123M")


def test_confirmed_cache_used_and_compared_against_new_evidence():
    cache = {}
    lookup_isbn("9780486248981", fetch=lambda _: GOOGLE, cache=cache)
    def fetch(url):
        pytest.fail("network must not be used on a confirmed cache hit")

    assert lookup_isbn("0486248984", fetch=fetch, cache=cache)["cached"]
    result = lookup_isbn("0486248984", fetch=fetch, cache=cache, expected={"author": "Another Author"})
    assert result["status"] == "contradiction"
    assert result["checks"]["authors"] == "contradiction"


def test_legacy_cache_requires_provider_evidence():
    calls = []
    cache = {"9780486248981": {"title": "Cached", "authors": ["X"], "source": "cache"}}

    def fetch(url):
        calls.append(url)
        raise TimeoutError()

    result = lookup_isbn("9780486248981", fetch=fetch, cache=cache)
    assert len(calls) == 2
    assert result["title"] == "Cached" and result["status"] == "unconfirmed"
    assert [attempt["status"] for attempt in result["attempts"]] == ["unconfirmed", "timeout", "timeout"]


def test_provider_requires_equivalent_identifier():
    data = deepcopy(GOOGLE)
    identifiers = data["items"][0]["volumeInfo"]["industryIdentifiers"]
    identifiers.clear()
    assert parse_googlebooks(data, "9780486248981")["status"] == "unconfirmed"
    identifiers.append({"type": "ISBN_10", "identifier": "0-486-24898-4"})
    assert parse_googlebooks(data, "9780486248981")["status"] == "confirmed"


@pytest.mark.parametrize("field, expected", [("author", "Somebody Else"), ("edition", "3rd Edition"),
                                            ("title", "A Different Book")])
def test_provider_conflict_stays_visible(field, expected):
    data = deepcopy(GOOGLE)
    data["items"][0]["volumeInfo"]["edition"] = "Second Edition"
    result = lookup_isbn("9780486248981", fetch=lambda _: data, expected={field: expected})
    assert result["status"] == "contradiction"
    assert result["identifiers"] == ["9780486248981"]
    assert result["source"] == "googlebooks" and result["url"].startswith("https://")


def test_provider_normalizes_title_authors_and_edition():
    data = deepcopy(GOOGLE)
    data["items"][0]["volumeInfo"]["edition"] = "Second Edition"
    result = lookup_isbn("9780486248981", fetch=lambda _: data,
                         expected={"title": "CASTLES, 2nd ed.", "author": "SIDNEY TOY"})
    assert result["checks"] == {"title": "matched", "authors": "matched", "edition": "matched"}


def test_timeout_and_no_match_remain_distinct():
    def timeout(url):
        raise TimeoutError()

    assert lookup_isbn("9780486248981", fetch=timeout)["status"] == "timeout"
    assert lookup_isbn("9780486248981", fetch=lambda _: {})["status"] == "no_match"


def test_invalid_isbn_returns_none():
    def fetch(url):
        raise AssertionError("no lookup for an invalid ISBN")

    assert lookup_isbn("not-an-isbn", fetch=fetch) is None


def test_matching_provider_title_alone_cannot_corroborate_a_document():
    record = parse_googlebooks(GOOGLE, "0486248984", expected={"title": "Castles"})
    assert record["status"] == "unconfirmed"
