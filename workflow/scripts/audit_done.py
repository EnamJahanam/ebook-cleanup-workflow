"""Second-pass audit: cross-check source, done and cleaned output folders for anything the first run missed."""
from __future__ import annotations

import argparse
from pathlib import Path

from common import FORMATS, load_json, save_json


def _ebooks_under(root: Path, exclude: tuple[Path, ...] = ()) -> set[str]:
    root = Path(root)
    if not root.exists():
        return set()
    excluded = [Path(e).resolve() for e in exclude]
    out = set()
    for p in root.rglob("*"):
        if not p.is_file() or p.suffix.lower() not in FORMATS:
            continue
        rp = p.resolve()
        if any(x == rp or x in rp.parents for x in excluded):
            continue
        out.add(p.relative_to(root).as_posix())
    return out


def _norm(p: str) -> str:
    return str(p).replace("\\", "/")


def audit(manifest: list[dict], verify_rows: list[dict], source_root: Path,
          done_root: Path, output_root: Path) -> dict:
    srcs = [_norm(e.get("src", "")) for e in manifest]
    dsts = [_norm(e.get("dst", "")) for e in manifest]
    ok = {_norm(r.get("src", "")): bool(r.get("ok")) for r in verify_rows}

    done_files = _ebooks_under(done_root)
    out_files = _ebooks_under(output_root)
    source_files = _ebooks_under(source_root, exclude=(done_root, output_root))

    result = {
        "missing_from_done": sorted(s for s in srcs if s not in done_files),
        "still_in_source": sorted(s for s in srcs if s in source_files),
        "outputs_missing": sorted(d for d in dsts if d not in out_files),
        "unverified": sorted(s for s in srcs if not ok.get(s, False)),
        "unprocessed_source": sorted(source_files - set(srcs)),
        "orphan_done": sorted(done_files - set(srcs)),
    }
    result["problems"] = [
        f"{key}: {len(result[key])}"
        for key in ("missing_from_done", "still_in_source", "outputs_missing",
                    "unverified", "unprocessed_source")
        if result[key]
    ]
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("manifest", type=Path)
    ap.add_argument("verify_report", type=Path)
    ap.add_argument("--source", type=Path, required=True)
    ap.add_argument("--done", type=Path, required=True)
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("-o", "--report", type=Path, default=None)
    args = ap.parse_args(argv)
    result = audit(load_json(args.manifest), load_json(args.verify_report),
                   args.source, args.done, args.output)
    if args.report:
        save_json(result, args.report)
    if result["problems"]:
        print("AUDIT FAILED: " + "; ".join(result["problems"]))
        for key in ("missing_from_done", "still_in_source", "outputs_missing",
                    "unverified", "unprocessed_source"):
            for name in result[key][:10]:
                print(f"  {key}: {name}")
        return 1
    print(f"audit ok: {len(load_json(args.manifest))} entries accounted for"
          + (f" ({len(result['orphan_done'])} orphan done files - informational)" if result["orphan_done"] else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
