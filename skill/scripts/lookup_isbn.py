"""Compare ISBN records from Google Books and Open Library with document evidence."""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from common import announce, isbn13, load_json, save_json, text_key

OPENLIBRARY = "https://openlibrary.org/isbn/{isbn}.json"
OPENLIBRARY_AUTHOR = "https://openlibrary.org{key}.json"
GOOGLEBOOKS = "https://www.googleapis.com/books/v1/volumes?q=isbn:{isbn}"
_NUMBER_WORDS = {word: str(i) for i, word in enumerate(
    "first second third fourth fifth sixth seventh eighth ninth tenth".split(), 1)}
_EDITION_RE = re.compile(
    rf"\b(\d+(?:st|nd|rd|th)?|{'|'.join(_NUMBER_WORDS)}|"
    r"special|revised|expanded|anniversary|international)\s+(?:edition|ed)\b", re.I,
)


def _http_get_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=20) as r:  # noqa: S310 - fixed https hosts
        return json.loads(r.read().decode("utf-8"))


def _normalized_ids(values) -> list[str]:
    return sorted({value for raw in values if (value := isbn13(raw))})


def edition_key(value: str, *, explicit: bool = False) -> str:
    normalized = text_key(value)
    match = _EDITION_RE.search(normalized)
    if match:
        normalized = match[1]
    elif not explicit:
        return ""
    return _NUMBER_WORDS.get(normalized, re.sub(r"^(\d+)(?:st|nd|rd|th)$", r"\1", normalized))


def _author_keys(authors) -> set[str]:
    if isinstance(authors, str):
        authors = re.split(r"\s+(?:and|&)\s+|\s*;\s*", authors, flags=re.I)
    return {key for author in (authors or []) if (key := text_key(author))}


def compare_record(record: dict, isbn: str, expected: dict | None = None) -> dict:
    """Evaluate the returned ID and compare any supplied title, authors and edition."""
    isbn = isbn13(isbn)
    found = _normalized_ids(record.get("identifiers") or [])
    decision = dict(record, isbn=isbn, identifiers=found, checks={})
    if not found:
        return dict(decision, status="unconfirmed", reason="Provider returned no valid ISBN")
    if isbn not in found:
        return dict(decision, status="no_match", reason="Provider returned a different ISBN")

    expected = expected or {}
    expected_title = expected.get("title") or ""
    observed_title = record.get("title") or ""
    expected_edition = expected.get("edition") or ""
    observed_edition = record.get("edition") or ""
    expected_title_key = text_key(_EDITION_RE.sub("", expected_title))
    observed_title_keys = {text_key(_EDITION_RE.sub("", title)) for title in (
        observed_title, record.get("main_title") or observed_title.partition(":")[0],
    )} - {""}
    expected_authors = _author_keys(expected.get("authors") or expected.get("author"))
    observed_authors = _author_keys(record.get("authors"))
    expected_edition_key = (edition_key(expected_edition, explicit=True)
                            or edition_key(expected_title))
    observed_edition_key = (edition_key(observed_edition, explicit=True)
                            or edition_key(observed_title))
    checks = decision["checks"]
    for field, supplied, observed, agrees in (
        ("title", expected_title_key, observed_title_keys, expected_title_key in observed_title_keys),
        ("authors", expected_authors, observed_authors, expected_authors == observed_authors),
        ("edition", expected_edition_key, observed_edition_key,
         expected_edition_key == observed_edition_key),
    ):
        if supplied:
            # A catalogue often lists only the first author. That leaves the others open and contradicts none.
            partial = field == "authors" and observed < supplied
            checks[field] = "matched" if agrees else (
                "contradiction" if observed and not partial else "unconfirmed")
    conflicting = [field for field, outcome in checks.items() if outcome == "contradiction"]
    if conflicting:
        return dict(decision, status="contradiction",
                    reason=f"Curated evidence conflicts with provider {', '.join(conflicting)}")
    missing = ["some authors" if field == "authors" and observed_authors else field
               for field, outcome in checks.items() if outcome == "unconfirmed"]
    if missing or not observed_title_keys:
        return dict(decision, status="unconfirmed",
                    reason=f"Provider lacks {' and '.join(missing or ['a title'])}")
    if any(expected.values()) and not (expected_title_key and expected_authors):
        return dict(decision, status="unconfirmed", reason="Document title and creator required for corroboration")
    reason = "Provider ISBN and curated evidence agree" if checks else "Provider ISBN matches the query"
    return dict(decision, status="confirmed", reason=reason)


def _google_records(data: dict) -> list[dict]:
    records = []
    for item in data.get("items") or []:
        volume = item.get("volumeInfo") or {}
        ids = [identifier.get("identifier") for identifier in volume.get("industryIdentifiers") or []
               if identifier.get("type") in {"ISBN_10", "ISBN_13"}]
        main_title = volume.get("title") or ""
        subtitle = volume.get("subtitle")
        title = f"{main_title}: {subtitle}" if main_title and subtitle else main_title
        record_id = item.get("id")
        url = (f"https://books.google.com/books?id={urllib.parse.quote(record_id, safe='')}"
               if record_id else volume.get("infoLink"))
        records.append({"title": title, "main_title": main_title, "authors": volume.get("authors") or [],
                        "publisher": volume.get("publisher", ""), "date": volume.get("publishedDate", ""),
                        "edition": volume.get("edition", ""), "source": "googlebooks", "url": url,
                        "identifiers": _normalized_ids(ids)})
    return records


def parse_googlebooks(data: dict, isbn: str, expected: dict | None = None) -> dict | None:
    isbn = isbn13(isbn)
    if isbn is None:
        return None
    records = [compare_record(record, isbn, expected) for record in _google_records(data)]
    if not records:
        return None
    priority = {"no_match": 0, "unconfirmed": 1, "confirmed": 2, "contradiction": 3}
    result = max(records, key=lambda record: priority[record["status"]])
    result["url"] = result.get("url") or GOOGLEBOOKS.format(isbn=isbn)
    return result


def parse_openlibrary(edition: dict, author_names: list[str] | None = None) -> dict:
    title = edition.get("title") or ""
    subtitle = edition.get("subtitle")
    key = edition.get("key", "")
    return {"title": f"{title}: {subtitle}" if title and subtitle else title,
            "main_title": title, "authors": author_names or [],
            "publisher": ", ".join(edition.get("publishers") or []),
            "date": edition.get("publish_date", ""), "edition": edition.get("edition_name", ""),
            "source": "openlibrary",
            "url": f"https://openlibrary.org{key}" if re.fullmatch(r"/books/OL\d+M", key) else None,
            "identifiers": _normalized_ids([*(edition.get("isbn_10") or []),
                                           *(edition.get("isbn_13") or [])])}


def _failure(source: str, isbn: str, url: str, exc: Exception) -> dict:
    if isinstance(exc, urllib.error.HTTPError) and exc.code == 404:
        status, reason = "no_match", "Provider returned no record"
    elif isinstance(exc, TimeoutError) or isinstance(getattr(exc, "reason", None), TimeoutError):
        status, reason = "timeout", "Provider request timed out"
    else:
        status, reason = "unavailable", f"Provider request failed: {exc}"
    return {"source": source, "isbn": isbn, "url": url, "status": status, "reason": reason}


def lookup_isbn(value: str, fetch=_http_get_json, cache: dict | None = None, *,
                expected: dict | None = None) -> dict | None:
    isbn = isbn13(value)
    if isbn is None:
        return None
    cached = cache.get(isbn) if cache is not None else None
    attempts = []
    if isinstance(cached, dict):
        checked = compare_record(cached, isbn, expected)
        if isbn in checked["identifiers"] and checked["status"] != "unconfirmed":
            return dict(checked, cached=True)
        attempts.append(dict(checked, cached=True))

    google_url = GOOGLEBOOKS.format(isbn=isbn)
    try:
        google = parse_googlebooks(fetch(google_url), isbn, expected)
        google = google or {"source": "googlebooks", "status": "no_match", "isbn": isbn,
                            "url": google_url, "reason": "Provider returned no record"}
    except Exception as exc:
        google = _failure("googlebooks", isbn, google_url, exc)
    attempts.append(google)
    if google["status"] not in {"confirmed", "contradiction"}:
        edition_url = OPENLIBRARY.format(isbn=isbn)
        try:
            edition = fetch(edition_url)
            names = []
            for author in edition.get("authors") or []:
                key = author.get("key", "")
                if not re.fullmatch(r"/authors/OL\d+A", key):
                    continue
                try:
                    names.append(fetch(OPENLIBRARY_AUTHOR.format(key=key)).get("name", ""))
                except Exception:
                    continue
            record = parse_openlibrary(edition, [name for name in names if name])
            record["url"] = record["url"] or edition_url
            if record["title"] or record["identifiers"]:
                attempts.append(compare_record(record, isbn, expected))
            else:
                attempts.append({"source": "openlibrary", "status": "no_match", "isbn": isbn,
                                 "url": edition_url, "reason": "Provider returned no record"})
        except Exception as exc:
            attempts.append(_failure("openlibrary", isbn, edition_url, exc))
    priority = {"unavailable": 0, "no_match": 1, "timeout": 2,
                "unconfirmed": 3, "confirmed": 4, "contradiction": 5}
    result = max(attempts, key=lambda attempt: priority[attempt["status"]])
    if cache is not None and result["status"] == "confirmed":
        cache[isbn] = result
    return dict(result, attempts=attempts)


GOOGLEBOOKS_SEARCH = "https://www.googleapis.com/books/v1/volumes?"
OPENLIBRARY_SEARCH = "https://openlibrary.org/search.json?"
_TITLE_PRIORITY = {"unavailable": 0, "timeout": 1, "no_match": 2, "contradiction": 3, "unconfirmed": 4, "confirmed": 5}


def compare_title(record: dict, title: str, authors: list[str]) -> str:
    """Return confirmed, unconfirmed, contradiction or no_match for one catalogue record."""
    wanted = {text_key(title), text_key(title.partition(": ")[0])} - {""}
    found = {text_key(record.get("title") or ""), text_key(record.get("main_title") or "")} - {""}
    printed, listed = _author_keys(authors), _author_keys(record.get("authors"))
    if not wanted & found or not listed:
        return "no_match"
    return "confirmed" if listed == printed else "unconfirmed" if listed < printed else "contradiction"


def _openlibrary_records(data: dict) -> list[dict]:
    records = []
    for doc in data.get("docs") or []:
        main_title = doc.get("title") or ""
        subtitle = doc.get("subtitle")
        key = doc.get("key") or ""
        if re.fullmatch(r"OL\d+W", key):
            key = f"/works/{key}"
        records.append({"title": f"{main_title}: {subtitle}" if main_title and subtitle else main_title,
                        "main_title": main_title, "authors": doc.get("author_name") or [],
                        "source": "openlibrary",
                        "url": (f"https://openlibrary.org{key}"
                                if re.fullmatch(r"/(?:works|books)/OL\d+[WM]", key) else None)})
    return records


def search_title(title: str, authors: list[str], fetch=_http_get_json) -> dict:
    """Search Google Books, then Open Library, for a record agreeing on title and authors."""
    first = (authors or [""])[0]
    google_url = GOOGLEBOOKS_SEARCH + urllib.parse.urlencode({
        "q": f'intitle:"{title.replace(chr(34), "")}" inauthor:"{first.replace(chr(34), "")}"',
        "maxResults": 5})
    openlibrary_url = OPENLIBRARY_SEARCH + urllib.parse.urlencode({
        "title": title, "author": first, "fields": "key,title,subtitle,author_name", "limit": 5})
    attempts, best = [], None
    for source, url, parse in (("googlebooks", google_url, _google_records),
                               ("openlibrary", openlibrary_url, _openlibrary_records)):
        if best is not None and best["status"] == "confirmed":
            break
        try:
            records = parse(fetch(url))
        except Exception as exc:
            failure = _failure(source, "", url, exc)
            candidates = [{"source": source, "url": url, "status": failure["status"],
                           "reason": failure["reason"]}]
        else:
            candidates = [dict(record, status=compare_title(record, title, authors),
                               url=record.get("url") or url) for record in records]
            candidates = candidates or [{"source": source, "url": url, "status": "no_match",
                                         "reason": "Provider returned no record"}]
        provider_best = max(candidates, key=lambda candidate: _TITLE_PRIORITY[candidate["status"]])
        attempts.append({"source": source, "url": url, "status": provider_best["status"]})
        if best is None or _TITLE_PRIORITY[provider_best["status"]] > _TITLE_PRIORITY[best["status"]]:
            best = provider_best
    matched = best["status"] in {"confirmed", "unconfirmed", "contradiction"}
    return {"kind": "title_lookup", "status": best["status"], "title": title, "authors": list(authors),
            "source": best["source"], "url": best["url"],
            "matched_title": best.get("title") if matched else None,
            "matched_authors": list(best.get("authors") or []) if matched else None,
            "attempts": attempts}


def _search_main(args) -> int:
    """Run one title search and save its result object."""
    output = args.output.resolve()
    if output.suffix.lower() != ".json":
        raise ValueError("choose a .json path for the search result")
    result = search_title(args.title, args.author)
    save_json(result, output)
    announce(f"{args.title}: {result['status']} - {result['matched_title'] or result['source']}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("isbns", nargs="*")
    ap.add_argument("--search", action="store_true",
                    help="search the catalogues by --title and --author instead of looking up ISBNs")
    ap.add_argument("-o", "--output", type=Path, default=Path("lookups.json"))
    ap.add_argument("--cache", type=Path, default=None)
    ap.add_argument("--title", help="curated title printed on the document")
    ap.add_argument("--author", action="append", help="curated author, repeat for multiple authors")
    ap.add_argument("--edition", help="curated edition printed on the document")
    args = ap.parse_args(argv)
    try:
        if args.search:
            if args.isbns:
                raise ValueError("--search takes no ISBN")
            if not (args.title and args.title.strip()) or not [a for a in args.author or [] if a.strip()]:
                raise ValueError("--search needs --title and at least one --author")
            if args.cache or args.edition:
                raise ValueError("--search takes no --cache or --edition")
            return _search_main(args)
        if not args.isbns:
            raise ValueError("give at least one ISBN, or use --search")
        output = args.output.resolve()
        cache_path = args.cache.resolve() if args.cache else None
        if (output.suffix.lower() != ".json" or cache_path == output
                or (cache_path and cache_path.suffix.lower() != ".json")):
            raise ValueError("choose separate .json paths for lookup results and cache")
        cache = load_json(cache_path) if cache_path and cache_path.exists() else {}
        if not isinstance(cache, dict):
            raise ValueError("lookup cache must be an object")
        results = {}
        for raw in args.isbns:
            result = lookup_isbn(raw, cache=cache, expected={"title": args.title, "authors": args.author,
                                                            "edition": args.edition})
            results[raw] = result
            detail = f"{result['status']} - {result.get('title') or result['reason']}" if result else "INVALID ISBN"
            announce(f"{raw}: {detail}")
        save_json(results, output)
        if cache_path:
            save_json(cache, cache_path)
    except (KeyError, OSError, TypeError, ValueError) as exc:
        announce(f"FAIL: {exc}", stream=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
