"""Verify cleaned outputs against their originals and the manifest."""
from __future__ import annotations

import argparse
from pathlib import Path

import fitz

from common import isbn13, load_json, safe_join, save_json
from metadata import read_epub_meta


def _verify_pdf(src: Path, dst: Path, entry: dict) -> list[str]:
    problems = []
    try:
        a, b = fitz.open(src), fitz.open(dst)
        try:
            if a.page_count != b.page_count:
                problems.append(f"page count changed: {a.page_count} -> {b.page_count}")
            title = b.metadata.get("title") or ""
            if entry.get("title") and title != entry["title"]:
                problems.append(f"title mismatch: {title!r} != {entry['title']!r}")
            if entry.get("isbn"):
                isbn = isbn13(entry["isbn"])
                if isbn is None:
                    problems.append(f"invalid ISBN in manifest: {entry['isbn']!r}")
                elif isbn.encode() not in dst.read_bytes():
                    problems.append(f"isbn {isbn} not found in output")
        finally:
            a.close()
            b.close()
    except Exception as exc:
        problems.append(f"cannot open: {exc}")
    return problems


def _verify_epub(dst: Path, entry: dict) -> list[str]:
    problems = []
    try:
        m = read_epub_meta(dst)
        titles = m.get("title", [])
        if entry.get("title"):
            want = entry["title"].split(":")[0]
            if not any(want in t for t in titles):
                problems.append(f"title {entry['title']!r} not in OPF")
        if entry.get("isbn"):
            isbn = isbn13(entry["isbn"])
            if isbn is None:
                problems.append(f"invalid ISBN in manifest: {entry['isbn']!r}")
            elif not any(isbn in i for i in m.get("identifier", [])):
                problems.append("isbn not in OPF")
    except Exception as exc:
        problems.append(f"cannot open: {exc}")
    return problems


def verify_manifest(manifest: list[dict], src_root: Path, out_root: Path) -> list[dict]:
    rows = []
    for entry in manifest:
        problems = []
        try:
            src = safe_join(src_root, entry["src"])
            dst = safe_join(out_root, entry["dst"])
        except ValueError as exc:
            rows.append({"src": entry["src"], "dst": entry["dst"], "ok": False, "problems": [str(exc)]})
            continue
        if not dst.is_file():
            problems.append("output missing")
        elif dst.suffix.lower() == ".pdf":
            problems += _verify_pdf(src, dst, entry)
        elif dst.suffix.lower() == ".epub":
            problems += _verify_epub(dst, entry)
        # mobi/azw3: existence only - metadata read requires the external ebook-meta
        rows.append({"src": entry["src"], "dst": entry["dst"], "ok": not problems, "problems": problems})
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("manifest", type=Path)
    ap.add_argument("--source", type=Path, required=True)
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("-o", "--report", type=Path, default=None)
    args = ap.parse_args(argv)
    rows = verify_manifest(load_json(args.manifest), args.source, args.output)
    if args.report:
        save_json(rows, args.report)
    bad = [r for r in rows if not r["ok"]]
    print(f"{len(rows) - len(bad)}/{len(rows)} verified")
    for r in bad:
        print(f"FAIL {r['dst']}: {'; '.join(r['problems'])}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
