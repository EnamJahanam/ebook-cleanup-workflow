"""Build a before/after change report for a manifest run."""
from __future__ import annotations

import argparse
from pathlib import Path

from common import load_json


def _fmt(v) -> str:
    if v is None or v == "" or v == [] or v == ():
        return "-"
    if isinstance(v, (list, tuple)):
        v = "; ".join(str(x) for x in v if x)
        return v or "-"
    return str(v)


def build_report(manifest: list[dict], inventory: list[dict], verify_rows: list[dict]) -> str:
    inv = {it["path"]: it for it in inventory}
    ver = {r["dst"]: r for r in verify_rows}
    lines = ["# Ebook cleanup report", ""]

    verified = sum(1 for r in verify_rows if r["ok"])
    with_isbn = sum(1 for e in manifest if e.get("isbn"))
    lines += ["## Summary", "",
              f"- {len(manifest)} files processed into the output folder",
              f"- {with_isbn} files carry an ISBN after processing",
              f"- {verified}/{len(verify_rows)} outputs verified", ""]

    lines += ["## Renames", "", "| Original | Cleaned |", "|---|---|"]
    for e in manifest:
        lines.append(f"| {e['src']} | {e['dst']} |")
    lines.append("")

    lines += ["## Metadata changes", "", "| File | Field | Before | After |", "|---|---|---|---|"]
    for e in manifest:
        before = (inv.get(e["src"]) or {}).get("meta") or {}
        for field in ("title", "author", "publisher", "date", "isbn"):
            b, a = _fmt(before.get(field)), _fmt(e.get(field))
            if b != a:
                lines.append(f"| {Path(e['dst']).name} | {field} | {b} | {a} |")
    lines.append("")

    lines += ["## Verification", "", "| Output | Status | Problems |", "|---|---|---|"]
    for e in manifest:
        r = ver.get(e["dst"], {"ok": False, "problems": ["not verified"]})
        status = "verified" if r["ok"] else "FAILED"
        lines.append(f"| {e['dst']} | {status} | {_fmt(r.get('problems'))} |")
    lines.append("")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("manifest", type=Path)
    ap.add_argument("inventory", type=Path)
    ap.add_argument("verify_report", type=Path)
    ap.add_argument("-o", "--output", type=Path, required=True)
    args = ap.parse_args(argv)
    md = build_report(load_json(args.manifest), load_json(args.inventory), load_json(args.verify_report))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(md, encoding="utf-8")
    print(f"report -> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
