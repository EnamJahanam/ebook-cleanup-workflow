"""Inventory ebook files without changing them."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from comic_archive import open_archive
from comic_info import read_tag
from common import COMIC_FORMATS, announce, file_hashes, iter_ebooks, save_json
from metadata import read_epub_meta, read_pdf_meta, resolve_ebook_meta
from preflight import library_path, require_record_path, resolved_roots
from run_state import initialize


def inventory_dir(source: Path, excluded=()) -> list[dict]:
    source = Path(source).resolve()
    entries = []
    for path in iter_ebooks(source, excluded):
        rel = path.relative_to(source).as_posix()
        entry = {"path": rel, "ext": path.suffix.lower(), "size": None,
                 "sha256": None, "md5": None, "pages": None, "meta": {},
                 "first_text": "", "epub_meta": {}, "error": "",
                 "read_error": "", "metadata_error": ""}
        try:
            path = library_path(source, rel)
            if not path.is_file():
                raise OSError("not a regular file")
            entry.update(size=path.stat().st_size, **file_hashes(path))
        except (OSError, ValueError, RuntimeError) as exc:
            entry["error"] = entry["read_error"] = str(exc)
        else:
            try:
                if entry["ext"] == ".pdf":
                    entry.update(read_pdf_meta(path))
                elif entry["ext"] == ".epub":
                    entry["epub_meta"] = read_epub_meta(path)
                elif entry["ext"] in COMIC_FORMATS:
                    with open_archive(path) as archive:
                        tag = archive.read(archive.tag) if archive.tag else None
                        fields, tag_error = read_tag(tag)
                        entry.update(pages=len(archive.pages), container=archive.container,
                                     comic_info=fields, comic_info_error=tag_error)
            except Exception as exc:  # A readable but damaged file can be copied for review.
                entry["error"] = entry["metadata_error"] = str(exc)
        entries.append(entry)
    return entries


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("source_dir", type=Path)
    ap.add_argument("-o", "--output", type=Path)
    ap.add_argument("--run-dir", type=Path)
    ap.add_argument("--output-root", type=Path)
    ap.add_argument("--done", type=Path)
    ap.add_argument("--ebook-meta")
    ap.add_argument("--archive-mode", choices=("archive", "retain"), default="archive")
    args = ap.parse_args(argv)
    try:
        if args.run_dir:
            if not args.output_root:
                raise ValueError("--output-root is required with --run-dir")
            source, output, done = resolved_roots(args.source_dir, args.output_root,
                                                   args.done, args.run_dir)
            destination = args.run_dir / "inventory.json"
            if args.output and args.output.resolve() != destination.resolve():
                raise ValueError("run inventory must be written to inventory.json")
            if args.run_dir.exists():
                raise ValueError(f"the run folder already exists: {args.run_dir}. Give a new path. "
                                 "Inventory creates the folder.")
            if args.archive_mode == "archive" and not done:
                raise ValueError("archive mode requires an archive directory")
            ebook_meta = resolve_ebook_meta(args.ebook_meta)
            entries = inventory_dir(source, (done,) if done else ())
            initialize(args.run_dir, source, output, done, args.archive_mode, ebook_meta)
        else:
            if not args.output:
                raise ValueError("--output or --run-dir is required")
            destination = require_record_path(args.output, args.source_dir)
            entries = inventory_dir(args.source_dir)
        save_json(entries, destination)
    except (ValueError, OSError, RuntimeError) as exc:
        announce(f"FAIL: {exc}", stream=sys.stderr)
        return 2
    announce(f"{len(entries)} files inventoried -> {destination}" if entries else "No ebooks found")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
