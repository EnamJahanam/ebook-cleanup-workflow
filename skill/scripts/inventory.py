"""Inventory a folder of ebook files (read-only)."""
from __future__ import annotations

import argparse
from pathlib import Path

from common import iter_ebooks, md5_file, save_json
from metadata import read_epub_meta, read_pdf_meta


def inventory_dir(source: Path) -> list[dict]:
    source = Path(source)
    entries = []
    for p in iter_ebooks(source):
        rel = str(p.relative_to(source))
        entry = {
            "path": rel, "ext": p.suffix.lower(), "size": p.stat().st_size,
            "md5": md5_file(p), "pages": None, "meta": {}, "first_text": "",
            "epub_meta": {}, "error": "",
        }
        try:
            if p.suffix.lower() == ".pdf":
                info = read_pdf_meta(p)
                entry.update(pages=info["pages"], meta=info["meta"], first_text=info["first_text"])
            elif p.suffix.lower() == ".epub":
                entry["epub_meta"] = read_epub_meta(p)
        except Exception as exc:  # one bad file must not stop the batch
            entry["error"] = str(exc)
        entries.append(entry)
    return entries


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("source_dir", type=Path)
    ap.add_argument("-o", "--output", type=Path, required=True)
    args = ap.parse_args(argv)
    entries = inventory_dir(args.source_dir)
    save_json(entries, args.output)
    print(f"{len(entries)} files inventoried -> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
