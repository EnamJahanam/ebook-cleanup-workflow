"""Render PDF pages to PNG so a vision-enabled AI can read image-only documents."""
from __future__ import annotations

import argparse
from pathlib import Path

import fitz

from common import safe_join

BAD_RATIO = 0.05
MIN_TEXT = 20


def parse_page_spec(spec: str) -> list[int]:
    """'1-3,7' -> [1, 2, 3, 7] (1-based, order preserved)."""
    pages = []
    for part in (spec or "").split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            pages.extend(range(int(a), int(b) + 1))
        else:
            pages.append(int(part))
    return pages


def text_badness(text: str) -> float:
    """Share of characters that indicate a broken text layer (controls, PUA, U+FFFD)."""
    if not text:
        return 1.0
    bad = sum(1 for c in text
              if (ord(c) < 32 and c not in "\n\r\t") or c == "\ufffd" or 0xE000 <= ord(c) <= 0xF8FF)
    return bad / len(text)


def pages_needing_attention(doc, threshold: float = BAD_RATIO) -> list[int]:
    """1-based page numbers with no usable text layer."""
    pages = []
    for i in range(doc.page_count):
        t = doc[i].get_text() or ""
        if len(t.strip()) < MIN_TEXT or text_badness(t) > threshold:
            pages.append(i + 1)
    return pages


def render_pages(src: Path, pages: list[int] | None, out_dir: Path,
                 dpi: int = 150, auto: bool = False, limit: int = 10) -> list[Path]:
    src = Path(src)
    doc = fitz.open(src)
    try:
        if auto or not pages:
            # identification only: a handful of pages (cover/title/imprint), never the whole document
            pages = pages_needing_attention(doc)[:limit] or [1]
        written = []
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        for n in pages:
            if 1 <= n <= doc.page_count:
                pix = doc[n - 1].get_pixmap(dpi=dpi)
                p = out_dir / f"{src.stem} - page {n:03d}.png"
                pix.save(p)
                written.append(p)
        return written
    finally:
        doc.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("pdf", type=Path)
    ap.add_argument("-o", "--output", type=Path, required=True)
    ap.add_argument("--pages", default="", help="1-based page spec, e.g. 1-5,9")
    ap.add_argument("--auto", action="store_true", help="only pages without a usable text layer")
    ap.add_argument("--limit", type=int, default=10, help="max pages rendered with --auto (default 10)")
    ap.add_argument("--dpi", type=int, default=150)
    args = ap.parse_args(argv)
    pages = None if args.auto else parse_page_spec(args.pages)
    written = render_pages(args.pdf, pages, args.output, args.dpi, args.auto, args.limit)
    print("\n".join(str(p) for p in written))
    print(f"{len(written)} pages rendered -> {args.output}")
    return 0 if written else 1


if __name__ == "__main__":
    raise SystemExit(main())
