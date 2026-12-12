"""Move source files that verified OK into a done folder (never deletes)."""
from __future__ import annotations

import argparse
import shutil
from pathlib import Path

from common import load_json, safe_join


def archive_done(manifest: list[dict], verify_rows: list[dict], src_root: Path,
                 done_root: Path, dry_run: bool = False) -> list[str]:
    ok = {r.get("src"): bool(r.get("ok")) for r in verify_rows}
    if not dry_run:
        Path(done_root).mkdir(parents=True, exist_ok=True)  # create the done folder if missing
    log = []
    for entry in manifest:
        src = entry.get("src", "")
        if not ok.get(src):
            log.append(f"SKIP {src}: not verified ok")
            continue
        try:
            src_path = safe_join(src_root, src)
            if not src_path.is_file():
                log.append(f"SKIP {src}: source missing")
                continue
            dst_path = safe_join(done_root, src)
            if dst_path.exists():
                log.append(f"SKIP {src}: already exists in done folder")
                continue
            if dry_run:
                log.append(f"MOVE {src} -> {dst_path}")
                continue
            dst_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src_path), str(dst_path))
            log.append(f"OK {src}")
        except Exception as exc:  # one bad entry must not stop the batch
            log.append(f"FAIL {src}: {exc}")
    return log


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("manifest", type=Path)
    ap.add_argument("verify_report", type=Path)
    ap.add_argument("--source", type=Path, required=True)
    ap.add_argument("--done", type=Path, required=True)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--log", type=Path, default=None)
    args = ap.parse_args(argv)
    log = archive_done(load_json(args.manifest), load_json(args.verify_report),
                       args.source, args.done, args.dry_run)
    text = "\n".join(log)
    print(text)
    if args.log:
        args.log.write_text(text, encoding="utf-8")
    return 1 if any(l.startswith("FAIL") for l in log) else 0


if __name__ == "__main__":
    raise SystemExit(main())
