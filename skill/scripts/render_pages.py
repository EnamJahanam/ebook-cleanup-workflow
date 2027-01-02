"""Render PDF and comic archive pages to PNG so a vision-enabled AI can read image-only documents."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import os
import re
import sys
from contextlib import contextmanager
from pathlib import Path

import PIL
import pymupdf as fitz
from PIL import Image

from comic_archive import open_archive
from common import COMIC_FORMATS, announce, edge_positions, load_json, save_json, sha256_file
from preflight import library_path
from publish import temp_path

BAD_RATIO = 0.05
MIN_TEXT = 20
DEFAULT_SCAN_LIMIT = 40
MAX_PIXELS = 24_000_000
MAX_PAGE_BYTES = 200_000_000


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


def _comic_settings(max_pixels, version):
    return {"image": "page", "max_pixels": max_pixels, "colorspace": "RGB", "alpha": False, "pillow": version}


def _is_comic(src: str) -> bool:
    return src.lower().endswith(tuple(COMIC_FORMATS))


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
        comic = isinstance(src, str) and _is_comic(src)
        if (not isinstance(src, str) or src not in rows or not (src.lower().endswith(".pdf") or comic)
                or not digest or digest != rows[src]["source_sha256"] or src in rendered):
            raise ValueError(f"invalid or duplicate rendered source: {src}")
        if comic:
            invalid = (not isinstance(settings, dict) or type(settings.get("max_pixels")) is not int
                       or settings["max_pixels"] < 1
                       or not isinstance(settings.get("pillow"), str) or not settings["pillow"].strip()
                       or settings.get("alpha") is not False
                       or settings != _comic_settings(settings["max_pixels"], settings["pillow"]))
        else:
            invalid = (not isinstance(settings, dict) or type(settings.get("dpi")) is not int or settings["dpi"] < 1
                       or not isinstance(settings.get("pymupdf"), str) or not settings["pymupdf"].strip()
                       or settings.get("alpha") is not False or settings.get("annotations") is not True
                       or settings != _settings(settings["dpi"], settings["pymupdf"]))
        if invalid:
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


PNG_HEADER = b"\x89PNG\r\n\x1a\n"


def _intact(path: Path, digest: str) -> bool:
    if not path.is_file():
        return False
    with path.open("rb") as stream:
        if stream.read(8) != PNG_HEADER:
            return False
    return sha256_file(path) == digest


@contextmanager
def _record_lock(record_path: Path):
    """Wait for other renders of the same source, so each request merges into the latest record.

    Same msvcrt and fcntl pattern as run_state.run_lock, blocking instead of failing at once.
    The OS releases the lock when the process ends."""
    record_path.parent.mkdir(parents=True, exist_ok=True)
    with (record_path.parent / ".render.lock").open("a+b") as stream:
        stream.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX)
        try:
            yield
        finally:
            if os.name == "nt":
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


def _prior_pages(record_path, source_path, source_hash, settings, cache_key, stem, page_count):
    """Pages of the existing record that a new request may keep, by page number.

    A record for another source revision or other settings is replaced, never merged."""
    if not record_path.exists():
        return {}
    damaged = f"damaged render record {record_path}. Delete it to render this source again."
    try:
        previous = load_json(record_path)
    except ValueError as exc:
        raise ValueError(damaged) from exc
    if (not isinstance(previous, dict) or previous.get("src") != source_path
            or not isinstance(previous.get("pages"), list)):
        raise ValueError(damaged)
    if previous.get("source_sha256") != source_hash or previous.get("settings") != settings:
        return {}
    pages = {}
    for item in previous["pages"]:
        n = item.get("page") if isinstance(item, dict) else None
        if (not isinstance(item, dict) or set(item) != {"page", "file", "sha256"} or type(n) is not int
                or not 1 <= n <= page_count or n in pages
                or item["file"] != f"{cache_key}/{stem} - page {n:03d}.png"
                or not isinstance(item["sha256"], str) or not re.fullmatch("[0-9a-f]{64}", item["sha256"])):
            raise ValueError(damaged)
        pages[n] = item
    return pages


def _file_signature(path: Path) -> tuple[int, int, int, int]:
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def _save_preview(page, path: Path, dpi: int) -> None:
    """The page at the DPI asked for, or at the highest lower one that keeps it within MAX_PIXELS."""
    dimensions = page.rect
    fit = next((n for n in range(dpi, 0, -1) if (math.ceil(dimensions.width * n / 72) + 1)
                * (math.ceil(dimensions.height * n / 72) + 1) <= MAX_PIXELS), None)
    if fit is None:
        raise ValueError(f"page {page.number + 1} exceeds the preview pixel limit at any DPI")
    if fit < dpi:
        announce(f"{path}: drawn at {fit} DPI, {dpi} DPI is over the picture limit")
    pix = page.get_pixmap(dpi=fit, colorspace=fitz.csRGB, alpha=False, annots=True)
    _write_png(pix.save, path)


def _write_png(save, path: Path) -> None:
    """Write through a temporary file in the same folder, so a picture is never left half written."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = temp_path(path.parent, ".render-", ".png")
    try:
        save(temporary)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _save_comic_page(archive, number: int, path: Path) -> None:
    """The page picture itself, decoded by Pillow, as RGB and scaled down to at most MAX_PIXELS."""
    name = archive.pages[number - 1]
    if archive.size(name) > MAX_PAGE_BYTES:
        raise ValueError(f"page {number} is larger than {MAX_PAGE_BYTES} bytes")
    try:
        with Image.open(io.BytesIO(archive.read(name))) as image:
            width, height = image.size
            page = image.convert("RGB")
        if width * height > MAX_PIXELS:
            scale = math.sqrt(MAX_PIXELS / (width * height))
            page = page.resize((max(1, math.floor(width * scale)), max(1, math.floor(height * scale))))
    except Exception as exc:
        raise ValueError(f"page {number} cannot be decoded: {exc}") from exc
    _write_png(lambda temporary: page.save(temporary, "PNG"), path)


def render_pages(src: Path, pages: list[int] | str | None, out_dir: Path,
                 dpi: int = 150, auto: bool = False, limit: int = 10, *,
                 scan_limit: int = DEFAULT_SCAN_LIMIT, source_path: str | None = None) -> list[Path]:
    src = Path(src).resolve()
    if any(type(value) is not int or value < 1 for value in (dpi, limit, scan_limit)):
        raise ValueError("DPI, page limit and scan limit must be positive integers")
    if auto and pages:
        raise ValueError("choose automatic selection or explicit pages")
    comic = _is_comic(src.name)
    if comic and auto:
        raise ValueError("--auto is for PDFs")
    source_path = (source_path or src.as_posix()).replace("\\", "/")
    record_path = render_record_path(out_dir, source_path)
    signature = _file_signature(src)
    source_hash = sha256_file(src)
    settings = _comic_settings(MAX_PIXELS, PIL.__version__) if comic else _settings(dpi, fitz.VersionBind)
    cache_key = _cache_key(source_hash, settings)

    with _record_lock(record_path), (open_archive(src) if comic else fitz.open(src)) as doc:
        if comic:
            page_count = len(doc.pages)
            save = lambda number, path: _save_comic_page(doc, number, path)
        else:
            if doc.needs_pass:
                raise ValueError("PDF is password protected")
            page_count = doc.page_count
            save = lambda number, path: _save_preview(doc[number - 1], path, dpi)
        prior = _prior_pages(record_path, source_path, source_hash, settings, cache_key, src.stem, page_count)
        if isinstance(pages, str):
            pages = parse_page_spec(pages, page_count)
        inspected = 0
        automatic = not pages and not comic
        if automatic:
            selected = pages_needing_attention(doc, limit=limit, scan_limit=scan_limit)
            inspected = selected[-1] if len(selected) == limit else min(page_count, scan_limit)
            pages = selected or ([1] if page_count else [])
        elif not pages:
            pages = [1]          # a comic archive: its cover
        if any(type(page) is not int or not 1 <= page <= page_count for page in pages):
            raise ValueError(f"page numbers must be between 1 and {page_count}")
        written = []
        for number in dict.fromkeys(pages):
            relative = f"{cache_key}/{src.stem} - page {number:03d}.png"
            path = library_path(record_path.parent, relative)
            if number in prior and _intact(path, prior[number]["sha256"]):
                digest = prior[number]["sha256"]
            else:
                # A requested page is rendered again when missing or damaged: deliberate regeneration.
                save(number, path)
                digest = sha256_file(path)
            written.append(path)
            prior[number] = {"page": number, "file": relative, "sha256": digest}
        for number, item in prior.items():
            path = library_path(record_path.parent, item["file"])
            if path not in written and not _intact(path, item["sha256"]):
                raise ValueError(f"rendered page {number} changed or is missing: {path}. "
                                 f"Request page {number} again to render it afresh.")
        truncated = automatic and inspected < page_count
        if _file_signature(src) != signature or sha256_file(src) != source_hash:
            raise OSError("comic archive changed during rendering" if comic else "PDF changed during rendering")
        # pages accumulates every compatible request; pages_inspected, truncated and scan_limit
        # describe only this request.
        save_json({"src": source_path, "source_sha256": source_hash, "settings": settings,
                   "pages_inspected": inspected, "truncated": truncated,
                   "scan_limit": scan_limit if automatic else None,
                   "pages": [prior[n] for n in sorted(prior)]}, record_path)
    return written


def render_inventory(inventory: list[dict], source: Path, out_dir: Path,
                     dpi: int = 150) -> tuple[list[Path], list[str]]:
    """Render page 1 of every inventoried PDF, and the cover and last three pages of every comic archive,
    that could be read, one failure not stopping the rest.

    The batch keeps the default 150 DPI on purpose: a later request for more pages of the same
    book merges into this record only when the DPI is the same."""
    written, failures = [], []
    for item in inventory:
        comic = item["ext"] in COMIC_FORMATS
        if (item["ext"] != ".pdf" and not comic) or item.get("read_error"):
            continue
        rel = item["path"].replace("\\", "/")
        if item.get("metadata_error") or not item.get("pages"):
            # Its page count is unknown, so preview would reject the picture and with it every other one.
            failures.append(f"FAIL {rel}: inventory could not read this {'comic archive' if comic else 'PDF'}")
            continue
        try:
            path = library_path(Path(source), rel)
            if item.get("sha256") and sha256_file(path) != item["sha256"].lower():
                raise ValueError("changed since inventory")
            pages = edge_positions(item["pages"], 1, 3) if comic else [1]
            written.extend(render_pages(path, pages, out_dir, dpi, source_path=rel))
        except Exception as exc:  # PyMuPDF errors derive from Exception, not RuntimeError.
            failures.append(f"FAIL {rel}: {exc}")
    return written, failures


def _render_batch(args) -> int:
    try:
        inventory = load_json(args.inventory)
        if not isinstance(inventory, list) or not all(isinstance(item, dict) for item in inventory):
            raise ValueError("inventory must be a list of file entries")
        written, failures = render_inventory(inventory, args.source, args.output, args.dpi)
    except (KeyError, OSError, OverflowError, RuntimeError, TypeError, ValueError) as exc:
        announce(f"FAIL: {exc}", stream=sys.stderr)
        return 2
    if written:
        announce("\n".join(str(p) for p in written))
    if failures:
        announce("\n".join(failures), stream=sys.stderr)
    announce(f"{len(written)} pages rendered, {len(failures)} files failed -> {args.output}")
    return 1 if failures else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("pdf", type=Path, nargs="?", help="a PDF or a comic archive (.cbz, .cbr)")
    ap.add_argument("-o", "--output", type=Path, required=True)
    ap.add_argument("--inventory", type=Path,
                    help="render page 1 of every PDF, and the cover and last three pages of every "
                         "comic archive, in this inventory.json instead of one file")
    ap.add_argument("--source", type=Path, help="directory the inventory paths are relative to")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--pages", default="", help="1-based page spec, e.g. 1-5,9")
    mode.add_argument("--auto", action="store_true", help="look for pages without a usable text layer")
    ap.add_argument("--limit", type=int, default=10, help="max pages rendered with --auto (default 10)")
    ap.add_argument("--scan-limit", type=int, default=DEFAULT_SCAN_LIMIT,
                    help=f"max pages inspected with --auto (default {DEFAULT_SCAN_LIMIT})")
    ap.add_argument("--dpi", type=int, default=150)
    ap.add_argument("--source-path", help="source-relative path used to link the image in the run preview")
    args = ap.parse_args(argv)
    usage = None
    if (args.pdf is None) == (args.inventory is None):
        usage = "give either a PDF or --inventory, not both"
    elif args.inventory is not None:
        if args.pages or args.auto or args.source_path is not None:
            usage = "--pages, --auto and --source-path cannot be used with --inventory"
        elif args.source is None:
            usage = "--source is required with --inventory"
    elif args.source is not None:
        usage = "--source is only used with --inventory"
    if usage:
        announce(f"FAIL: {usage}", stream=sys.stderr)
        return 2
    if args.inventory is not None:
        return _render_batch(args)
    try:
        written = render_pages(args.pdf, args.pages, args.output, args.dpi, args.auto, args.limit,
                               scan_limit=args.scan_limit, source_path=args.source_path)
    except Exception as exc:  # PyMuPDF errors derive from Exception, not RuntimeError.
        announce(f"FAIL: {exc}", stream=sys.stderr)
        return 2
    if written:
        announce("\n".join(str(p) for p in written))
    announce(f"{len(written)} pages rendered -> {args.output}")
    return 0 if written else 1


if __name__ == "__main__":
    raise SystemExit(main())
