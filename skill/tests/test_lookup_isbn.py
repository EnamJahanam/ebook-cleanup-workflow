import contextlib
import io
import sys
from copy import deepcopy

import pytest

from lookup_isbn import compare_title, lookup_isbn, parse_googlebooks, parse_openlibrary, search_title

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


def test_a_provider_that_lists_only_some_of_the_authors_does_not_contradict_them():
    def found(*printed):
        return lookup_isbn("9780486248981", fetch=lambda _: GOOGLE, expected={"title": "Castles", "authors": printed})
    partial = found("Sidney Toy", "Ann Lee")
    assert partial["checks"] == {"title": "matched", "authors": "unconfirmed"}
    assert partial["status"] == "unconfirmed" and partial["reason"] == "Provider lacks some authors"
    assert found("Sidney Toy")["status"] == "confirmed"
    assert found("Ann Lee", "Bob Ray")["status"] == "contradiction"
    nameless = {"items": [{"volumeInfo": {**GOOGLE["items"][0]["volumeInfo"], "authors": []}}]}
    assert parse_googlebooks(nameless, "9780486248981", {"title": "Castles", "authors": ["Ann Lee"]})["reason"] == (
        "Provider lacks authors")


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


def call(target, *args, expect=0):
    """Run the main() of the module that defines target; return its stderr when the exit code matches."""
    main = sys.modules[target.__module__].main
    stderr = io.StringIO()
    with contextlib.redirect_stderr(stderr):
        try:
            code = main([str(arg) for arg in args])
        except SystemExit as exc:
            code = exc.code
    assert code == expect, stderr.getvalue()
    if expect == 2:
        assert stderr.getvalue().startswith("FAIL:"), stderr.getvalue()
    return stderr.getvalue() or True


OL = {"docs": [{"key": "/works/OL1W", "title": "Dune", "author_name": ["Frank Herbert"]}]}
GB = {"items": [{"id": "g1", "volumeInfo": {"title": "Dune", "authors": ["Brian Herbert"]}}]}


def fetcher(google, openlibrary, seen=None):
    def fetch(url):
        if seen is not None:
            seen.append(url)
        answer = google if "googleapis" in url else openlibrary
        if isinstance(answer, Exception):
            raise answer
        return answer
    return fetch


def test_title_and_authors_must_both_agree():
    record = {"title": "Dune: A Novel", "main_title": "Dune", "authors": ["Frank Herbert"]}
    assert compare_title(record, "Dune", ["Frank Herbert"]) == "confirmed"
    assert compare_title(record, "Dune", ["Brian Herbert"]) == "contradiction"
    assert compare_title(record, "Emma", ["Frank Herbert"]) == "no_match"


def test_a_search_record_with_only_some_of_the_authors_is_unconfirmed():
    printed = ["Sidney Toy", "Ann Lee"]
    for listed, status in ((["Sidney Toy"], "unconfirmed"), (["Bob Ray"], "contradiction"), ([], "no_match")):
        assert compare_title({"title": "Castles", "authors": listed}, "Castles", printed) == status
    result = search_title("Castles", printed, fetcher(GOOGLE, {"docs": []}))
    assert result["status"] == "unconfirmed"
    assert result["matched_title"].startswith("Castles") and result["matched_authors"] == ["Sidney Toy"]
    # A record without authors says nothing, so it may not hide one that names somebody else.
    docs = [{"key": "/works/OL1W", "title": "Castles"},
            {"key": "/works/OL2W", "title": "Castles", "author_name": ["Bob Ray"]}]
    assert search_title("Castles", printed, fetcher({"items": []}, {"docs": docs}))["status"] == "contradiction"


def test_a_confirmed_record_wins_over_a_contradiction():
    seen = []
    result = search_title("Dune", ["Frank Herbert"], fetcher(GB, OL, seen))
    assert (result["kind"], result["status"], result["source"]) == ("title_lookup", "confirmed", "openlibrary")
    assert result["url"] == "https://openlibrary.org/works/OL1W" and len(result["attempts"]) == 2
    assert "maxResults=5" in seen[0] and "limit=5" in seen[1] and "Dune" in seen[1]


def test_other_books_in_the_results_are_no_match():
    other = {"docs": [{"key": "/works/OL2W", "title": "Emma", "author_name": ["Jane Austen"]}]}
    assert search_title("Dune", ["Frank Herbert"], fetcher({"items": []}, other))["status"] == "no_match"


def test_provider_failure_is_reported_not_raised():
    assert search_title("Dune", ["Frank Herbert"], fetcher(TimeoutError(), OSError("down")))["status"] == "timeout"


def test_search_needs_a_title_and_an_author(tmp_path):
    assert call(lookup_isbn, "--search", "--title", "Dune", "-o", tmp_path / "o.json", expect=2)
    assert call(lookup_isbn, "--search", "9780486248981", "--title", "Dune", "--author", "X",
                "-o", tmp_path / "o.json", expect=2)
    assert call(lookup_isbn, "-o", tmp_path / "o.json", expect=2)
