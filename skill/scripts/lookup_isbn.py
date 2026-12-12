"""Look up ISBNs in Google Books / Open Library with a local cache (never writes files)."""
from __future__ import annotations

import argparse
import json
import urllib.request
from pathlib import Path

from common import isbn13, load_json, save_json

OPENLIBRARY = "https://openlibrary.org/isbn/{isbn}.json"
OPENLIBRARY_AUTHOR = "https://openlibrary.org{key}.json"
GOOGLEBOOKS = "https://www.googleapis.com/books/v1/volumes?q=isbn:{isbn}"


def _http_get_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=20) as r:  # noqa: S310 - fixed https hosts
        return json.loads(r.read().decode("utf-8"))


def parse_googlebooks(data: dict, isbn: str) -> dict | None:
    for item in data.get("items") or []:
        v = item.get("volumeInfo") or {}
        ids = [i.get("identifier", "") for i in v.get("industryIdentifiers") or []]
        if ids and isbn not in [i.replace("-", "") for i in ids]:
            continue
        title = v.get("title", "")
        if v.get("subtitle"):
            title = f"{title}: {v['subtitle']}"
        return {"title": title, "authors": v.get("authors") or [],
                "publisher": v.get("publisher", ""), "date": v.get("publishedDate", ""),
                "source": "googlebooks"}
    return None


def parse_openlibrary(edition: dict, author_names: list[str] | None = None) -> dict:
    return {"title": edition.get("title", ""), "authors": author_names or [],
            "publisher": ", ".join(edition.get("publishers") or []),
            "date": edition.get("publish_date", ""), "source": "openlibrary"}


def lookup_isbn(value: str, fetch=_http_get_json, cache: dict | None = None) -> dict | None:
    isbn = isbn13(value)
    if isbn is None:
        return None
    if cache is not None and isbn in cache:
        return cache[isbn]
    result = None
    try:
        result = parse_googlebooks(fetch(GOOGLEBOOKS.format(isbn=isbn)), isbn)
    except Exception:
        result = None
    if not result or not result.get("title"):
        try:
            edition = fetch(OPENLIBRARY.format(isbn=isbn))
            names = []
            for a in (edition.get("authors") or [])[:3]:
                try:
                    names.append(fetch(OPENLIBRARY_AUTHOR.format(key=a.get("key", ""))).get("name", ""))
                except Exception:
                    pass
            result = parse_openlibrary(edition, [n for n in names if n])
        except Exception:
            result = None
    if cache is not None and result:
        cache[isbn] = result
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("isbns", nargs="+")
    ap.add_argument("-o", "--output", type=Path, default=Path("lookups.json"))
    ap.add_argument("--cache", type=Path, default=None)
    args = ap.parse_args(argv)
    cache = load_json(args.cache) if args.cache and args.cache.exists() else {}
    results = {}
    for raw in args.isbns:
        r = lookup_isbn(raw, cache=cache)
        results[raw] = r
        print(f"{raw}: {r['title'] if r else 'NOT FOUND'}")
    save_json(results, args.output)
    if args.cache:
        save_json(cache, args.cache)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
