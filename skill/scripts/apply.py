"""Execute a manifest into an output folder: copy, rename, write metadata on the copies."""
from __future__ import annotations

import argparse
import shutil
from pathlib import Path

from common import load_json, safe_join
from metadata import write_epub_meta, write_kindle_meta, write_pdf_meta


def apply_manifest(manifest: list[dict], src_root: Path, out_root: Path,
                   ebook_meta: str | None, dry_run: bool = False) -> list[str]:
    log = []
    src_r, out_r = Path(src_root).resolve(), Path(out_root).resolve()
    if out_r == src_r or src_r in out_r.parents:
        return [f"FAIL (config): output root {out_root} is inside source root {src_root}"]
    seen: set[str] = set()
    for entry in manifest:
        try:
            dst_key = str(entry.get("dst", "")).lower()  # Windows paths are case-insensitive
            src_path = safe_join(src_root, entry["src"])
            dst_path = safe_join(out_root, entry["dst"])
            if not src_path.is_file():
                log.append(f"FAIL {entry['src']}: source missing")
                continue
            if dst_key in seen:
                log.append(f"FAIL {entry['src']}: duplicate destination {entry['dst']}")
                continue
            if dry_run:
                seen.add(dst_key)
                log.append(f"OK {entry['dst']} (dry run)")
                continue
            dst_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_path, dst_path)
            try:
                suffix = dst_path.suffix.lower()
                if suffix == ".pdf":
                    write_pdf_meta(dst_path, entry)
                elif suffix == ".epub":
                    write_epub_meta(dst_path, entry)
                elif suffix in (".mobi", ".azw3"):
                    if not write_kindle_meta(dst_path, entry, ebook_meta):
                        log.append(f"SKIP {entry['dst']}: kindle metadata (ebook-meta unavailable)")
            except Exception:
                dst_path.unlink(missing_ok=True)  # never leave a half-tagged output
                raise
            seen.add(dst_key)
            log.append(f"OK {entry['dst']}")
        except Exception as exc:  # one bad entry must not stop the batch
            log.append(f"FAIL {entry['src']}: {exc}")
    return log


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("manifest", type=Path)
    ap.add_argument("--source", type=Path, required=True)
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--ebook-meta", default=None, help="path to Calibre ebook-meta executable")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--log", type=Path, default=None)
    args = ap.parse_args(argv)
    log = apply_manifest(load_json(args.manifest), args.source, args.output,
                         args.ebook_meta, args.dry_run)
    text = "\n".join(log)
    print(text)
    if args.log:
        args.log.write_text(text, encoding="utf-8")
    return 1 if any(l.startswith("FAIL") for l in log) else 0


if __name__ == "__main__":
    raise SystemExit(main())
