"""Find duplicate and near-duplicate ebooks in an inventory (read-only, never deletes)."""
from __future__ import annotations

import argparse
import csv
import re
from pathlib import Path

from common import load_json, save_json


def _norm(s: str) -> str:
    s = (s or "").lower()
    s = re.sub(r"\.(pdf|epub|mobi|azw3)$", "", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    s = re.sub(r"\b(the|a|an)\b", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _title_key(it: dict) -> str:
    title = ((it.get("meta") or {}).get("title") or "").strip()
    if len(title) < 3:  # junk metadata like "Final" - fall back to the filename
        title = Path(it["path"]).stem
    return _norm(title)


def _text_quality(it: dict) -> int:
    """Higher is better: penalize control, replacement and private-use characters."""
    t = it.get("first_text") or ""
    if not t:
        return 0
    bad = sum(1 for c in t if ord(c) < 32 or c == "\ufffd" or 0xE000 <= ord(c) <= 0xF8FF)
    return max(0, len(t) // 4 - bad)


def _score(it: dict) -> tuple:
    return (_text_quality(it), it.get("pages") or 0, it.get("size") or 0)


def find_duplicates(inventory: list[dict]) -> dict:
    exact: dict[str, list[str]] = {}
    for it in inventory:
        if it.get("md5"):
            exact.setdefault(it["md5"], []).append(it["path"])
    exact_groups = sorted(sorted(v) for v in exact.values() if len(v) > 1)

    by_key: dict[str, list[dict]] = {}
    for it in inventory:
        by_key.setdefault(_title_key(it), []).append(it)

    near = []
    for key, group in sorted(by_key.items()):
        if len(group) < 2 or len({it.get("md5") for it in group}) < 2:
            continue
        pages = [it.get("pages") for it in group if it.get("pages")]
        ratio = (max(pages) / min(pages)) if pages else 1.0
        best = max(group, key=_score)
        reason = "best text layer, then page count, then size"
        if ratio > 1.1:
            reason += f" - WARNING: page counts differ ({min(pages)}-{max(pages)}), probably different editions/issues"
        near.append({
            "key": key,
            "files": [it["path"] for it in group],
            "suggested_keep": best["path"],
            "reason": reason,
            "details": [{"path": it["path"], "pages": it.get("pages"), "size": it.get("size"),
                         "text_quality": _text_quality(it)} for it in group],
        })
    return {"exact_duplicates": exact_groups, "near_duplicates": near}


def write_review_csv(result: dict, path: Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["group_type", "group", "file", "suggested_keep", "reason"])
        for i, g in enumerate(result["exact_duplicates"], 1):
            for p in g:
                w.writerow(["exact", i, p, g[0], "identical bytes"])
        for i, g in enumerate(result["near_duplicates"], 1):
            for p in g["files"]:
                w.writerow(["near", i, p, g["suggested_keep"], g["reason"]])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("inventory", type=Path)
    ap.add_argument("-o", "--output", type=Path, default=Path("dedupe_report.json"))
    ap.add_argument("--csv", type=Path, default=Path("dedupe_review.csv"))
    args = ap.parse_args(argv)
    result = find_duplicates(load_json(args.inventory))
    save_json(result, args.output)
    write_review_csv(result, args.csv)
    print(f"{len(result['exact_duplicates'])} exact groups, "
          f"{len(result['near_duplicates'])} near-duplicate groups -> {args.output}, {args.csv}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
