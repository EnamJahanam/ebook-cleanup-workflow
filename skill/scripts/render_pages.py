"""Render PDF pages to PNG so a vision-enabled AI can read image-only documents."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

import pymupdf as fitz

from common import announce, load_json, save_json, sha256_file
from preflight import library_path

BAD_RATIO = 0.05
MIN_TEXT = 20
DEFAULT_SCAN_LIMIT = 40
MAX_PIXELS = 24_000_000


def parse_page_spec(spec: str, max_page: int | None = None) -> list[int]:
    """'1-3,7' -> [1, 2, 3, 7] (1-based, order preserved)."""
    if not spec or not spec.strip():
        return []
    pages = []
    for part in spec.split(","):
        match = re.fullmatch(r"\s*([0-9]+)(?:\s*-\s*([0-9]+))?\s*", part)
        if not match:
            raise ValueError(f"invalid page range: {part!r}")
        start, end = int(match[1]), int(match[2] or match[1])
        if start < 1 or start > end or (max_page is not None and end > max_page):
            raise ValueError(f"page range is outside the document or reversed: {part!r}")
        pages.extend(range(start, end + 1))
    return pages


def text_badness(text: str) -> float:
    """Share of characters that indicate a broken text layer (controls, PUA, U+FFFD)."""
    if not text:
        return 1.0
    bad = sum(1 for c in text
              if (ord(c) < 32 and c not in "\n\r\t") or c == "\ufffd" or 0xE000 <= ord(c) <= 0xF8FF)
    return bad / len(text)


def pages_needing_attention(doc, threshold: float = BAD_RATIO, limit: int | None = None,
                            scan_limit: int | None = None) -> list[int]:
    """1-based page numbers with no usable text layer."""
    if (limit is not None and limit < 1) or (scan_limit is not None and scan_limit < 1):
        raise ValueError("page and scan limits must be positive")
    pages = []
    scan_count = doc.page_count if scan_limit is None else min(doc.page_count, scan_limit)
    for i in range(scan_count):
        t = doc[i].get_text() or ""
        if len(t.strip()) < MIN_TEXT or text_badness(t) > threshold:
            pages.append(i + 1)
            if len(pages) == limit:
                break
    return pages


def source_key(source_path: str) -> str:
    return hashlib.sha256(source_path.replace("\\", "/").encode("utf-8")).hexdigest()


def render_record_path(out_dir: Path, source_path: str) -> Path:
    return library_path(Path(out_dir), f"{source_key(source_path)}/render.json")


def _settings(dpi, version):
    return {"dpi": dpi, "colorspace": "RGB", "alpha": False, "annotations": True, "pymupdf": version}


def _cache_key(source_hash, settings):
    return hashlib.sha256(json.dumps([source_hash, settings], sort_keys=True).encode()).hexdigest()


def validate_descriptors(descriptors, entries, inventory):
    """Check the frozen visual evidence without reading the disposable render cache."""
    rows = {row["src"]: row for row in entries}
    counts = {item["path"].replace("\\", "/"): item.get("pages") for item in inventory}
    if not isinstance(descriptors, list):
        raise ValueError("invalid visual evidence list")
    rendered = {}
    for record in descriptors:
        if not isinstance(record, dict) or set(record) != {"src", "source_sha256", "settings", "pages"}:
            raise ValueError("invalid rendered evidence record")
        src, digest, settings = record["src"], record["source_sha256"], record["settings"]
        if (not isinstance(src, str) or src not in rows or not src.lower().endswith(".pdf")
                or not digest or digest != rows[src]["source_sha256"] or src in rendered):
            raise ValueError(f"invalid or duplicate rendered source: {src}")
        if (not isinstance(settings, dict) or type(settings.get("dpi")) is not int or settings["dpi"] < 1
                or not isinstance(settings.get("pymupdf"), str) or not settings["pymupdf"].strip()
                or settings.get("alpha") is not False or settings.get("annotations") is not True
                or settings != _settings(settings["dpi"], settings["pymupdf"])):
            raise ValueError(f"invalid render settings: {src}")
        key = _cache_key(digest, settings)
        if not isinstance(record["pages"], list) or not record["pages"]:
            raise ValueError(f"no rendered pages: {src}")
        numbers = rendered[src] = set()
        for page in record["pages"]:
            if not isinstance(page, dict) or set(page) != {"page", "file", "sha256"}:
                raise ValueError(f"invalid rendered page record: {src}")
            n = page["page"]
            if (type(n) is not int or not 1 <= n <= (counts.get(src) or 0) or n in numbers
                    or page["file"] != f"{key}/{Path(src).stem} - page {n:03d}.png"
                    or not isinstance(page["sha256"], str) or not re.fullmatch("[0-9a-f]{64}", page["sha256"])):
                raise ValueError(f"invalid or duplicate rendered page: {src}")
            numbers.add(n)
    for src, row in rows.items():
        for citation in row.get("evidence") or []:
            if isinstance(citation, dict) and citation.get("source") == "rendered_page":
                page = citation.get("page")
                if type(page) is not int or page not in rendered.get(src, ()):
                    raise ValueError(f"missing cited rendered page {page}: {src}")


def _file_signature(path: Path) -> tuple[int, int, int, int]:
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def _save_preview(page, path: Path, dpi: int) -> None:
    dimensions = page.rect
    if (math.ceil(dimensions.width * dpi / 72) + 1) * (math.ceil(dimensions.height * dpi / 72) + 1) > MAX_PIXELS:
        raise ValueError(f"page {page.number + 1} exceeds the preview pixel limit at {dpi} DPI")
    pix = page.get_pixmap(dpi=dpi, colorspace=fitz.csRGB, alpha=False, annots=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, prefix=".render-", suffix=".png", delete=False) as stream:
        temporary = Path(stream.name)
    try:
        pix.save(temporary)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def render_pages(src: Path, pages: list[int] | str | None, out_dir: Path,
                 dpi: int = 150, auto: bool = False, limit: int = 10, *,
                 scan_limit: int = DEFAULT_SCAN_LIMIT, source_path: str | None = None) -> list[Path]:
    src = Path(src).resolve()
    if any(type(value) is not int or value < 1 for value in (dpi, limit, scan_limit)):
        raise ValueError("DPI, page limit and scan limit must be positive integers")
    if auto and pages:
        raise ValueError("choose automatic selection or explicit pages")
    source_path = (source_path or src.as_posix()).replace("\\", "/")
    record_path = render_record_path(out_dir, source_path)
    signature = _file_signature(src)
    source_hash = sha256_file(src)
    settings = _settings(dpi, fitz.VersionBind)
    cache_key = _cache_key(source_hash, settings)

    prior = {}
    try:
        previous = load_json(record_path)
        if isinstance(previous, dict) and previous.get("src") == source_path and (
            previous.get("settings") == settings and previous.get("source_sha256") == source_hash
        ):
            prior = {item["file"]: item["sha256"] for item in previous.get("pages", [])}
    except (KeyError, OSError, TypeError, ValueError):
        pass

    with fitz.open(src) as doc:
        if doc.needs_pass:
            raise ValueError("PDF is password protected")
        if isinstance(pages, str):
            pages = parse_page_spec(pages, doc.page_count)
        inspected = 0
        automatic = not pages
        if automatic:
            selected = pages_needing_attention(doc, limit=limit, scan_limit=scan_limit)
            inspected = selected[-1] if len(selected) == limit else min(doc.page_count, scan_limit)
            pages = selected or ([1] if doc.page_count else [])
        if any(type(page) is not int or not 1 <= page <= doc.page_count for page in pages):
            raise ValueError(f"page numbers must be between 1 and {doc.page_count}")
        written = []
        rendered = []
        for number in dict.fromkeys(pages):
            relative = f"{cache_key}/{src.stem} - page {number:03d}.png"
            path = library_path(record_path.parent, relative)
            if relative in prior and path.is_file() and sha256_file(path) == prior[relative]:
                digest = prior[relative]
            else:
                _save_preview(doc[number - 1], path, dpi)
                digest = sha256_file(path)
            written.append(path)
            rendered.append({"page": number, "file": relative, "sha256": digest})
        truncated = automatic and inspected < doc.page_count
    if _file_signature(src) != signature:
        raise OSError("PDF changed during rendering")
    save_json({"src": source_path, "source_sha256": source_hash, "settings": settings,
               "pages_inspected": inspected, "truncated": truncated,
               "scan_limit": scan_limit if automatic else None, "pages": rendered}, record_path)
    return written


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("pdf", type=Path)
    ap.add_argument("-o", "--output", type=Path, required=True)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--pages", default="", help="1-based page spec, e.g. 1-5,9")
    mode.add_argument("--auto", action="store_true", help="look for pages without a usable text layer")
    ap.add_argument("--limit", type=int, default=10, help="max pages rendered with --auto (default 10)")
    ap.add_argument("--scan-limit", type=int, default=DEFAULT_SCAN_LIMIT,
                    help=f"max pages inspected with --auto (default {DEFAULT_SCAN_LIMIT})")
    ap.add_argument("--dpi", type=int, default=150)
    ap.add_argument("--source-path", help="source-relative path used to link the image in the run preview")
    args = ap.parse_args(argv)
    try:
        written = render_pages(args.pdf, args.pages, args.output, args.dpi, args.auto, args.limit,
                               scan_limit=args.scan_limit, source_path=args.source_path)
    except (OSError, OverflowError, RuntimeError, ValueError) as exc:
        announce(f"FAIL: {exc}", stream=sys.stderr)
        return 2
    if written:
        announce("\n".join(str(p) for p in written))
    announce(f"{len(written)} pages rendered -> {args.output}")
    return 0 if written else 1


if __name__ == "__main__":
    raise SystemExit(main())
