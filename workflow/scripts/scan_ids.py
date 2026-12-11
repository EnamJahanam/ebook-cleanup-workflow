"""Extract ISSN/ISBN identifiers from document text (read-only)."""
from __future__ import annotations

import argparse
import re
from pathlib import Path

import fitz

from common import isbn13, load_json, save_json

ISSN_RE = re.compile(r"ISSN[^0-9]{0,12}(\d{4}-\d{3}[\dXx])", re.I)
ISBN_CAND_RE = re.compile(r"(?:97[89][-\s]?)?\d{1,5}[-\s]?\d{2,7}[-\s]?\d{2,7}[-\s]?[\dXx]")


def extract_ids(text: str) -> dict:
    issn = sorted({m.upper() for m in ISSN_RE.findall(text or "")})
    isbn = set()
    for m in ISBN_CAND_RE.finditer(text or ""):
        norm = isbn13(m.group(0))
        if norm:
            isbn.add(norm)
    return {"issn": issn, "isbn": sorted(isbn)}


def scan_pdf(path: Path, max_pages: int = 40) -> dict:
    found = {"issn": set(), "isbn": set()}
    doc = fitz.open(path)
    try:
        for i in range(min(doc.page_count, max_pages)):
            ids = extract_ids(doc[i].get_text() or "")
            found["issn"].update(ids["issn"])
            found["isbn"].update(ids["isbn"])
    finally:
        doc.close()
    return {"issn": sorted(found["issn"]), "isbn": sorted(found["isbn"])}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("inventory", type=Path)
    ap.add_argument("-o", "--output", type=Path, required=True)
    ap.add_argument("--source", type=Path, default=Path("."), help="directory the inventory paths are relative to")
    ap.add_argument("--max-pages", type=int, default=40)
    args = ap.parse_args(argv)
    results = {}
    for it in load_json(args.inventory):
        if it["ext"] != ".pdf":
            continue
        try:
            results[it["path"]] = scan_pdf(args.source / it["path"], args.max_pages)
        except Exception as exc:
            results[it["path"]] = {"error": str(exc)}
    save_json(results, args.output)
    print(f"{len(results)} pdfs scanned -> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
