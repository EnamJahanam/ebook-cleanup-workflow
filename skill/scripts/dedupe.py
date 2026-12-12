"""Find duplicate and near-duplicate ebooks in an inventory (read-only, never deletes)."""
from __future__ import annotations

import argparse
import csv
import re
from pathlib import Path

from common import isbn13, load_json, save_json


def _norm(s: str) -> str:
    s = (s or "").lower()
    s = re.sub(r"\.(pdf|epub|mobi|azw3)$", "", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    s = re.sub(r"\b(the|a|an)\b", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _text_quality(it: dict) -> int:
    """Higher is better: penalize control, replacement and private-use characters."""
    t = it.get("first_text") or ""
    if not t:
        return 0
    bad = sum(1 for c in t if ord(c) < 32 or c == "\ufffd" or 0xE000 <= ord(c) <= 0xF8FF)
    return max(0, len(t) // 4 - bad)


def _score(it: dict) -> tuple:
    return (_text_quality(it), it.get("pages") or 0, it.get("size") or 0)


def _find(parent: dict, x: int) -> int:
    while parent[x] != x:
        parent[x] = parent[parent[x]]
        x = parent[x]
    return x


def _union(parent: dict, a: int, b: int) -> None:
    ra, rb = _find(parent, a), _find(parent, b)
    if ra != rb:
        parent[rb] = ra


def find_duplicates(inventory: list[dict], manifest: list[dict] | None = None) -> dict:
    exact: dict[str, list[str]] = {}
    for it in inventory:
        if it.get("md5"):
            exact.setdefault(it["md5"], []).append(it["path"])
    exact_groups = sorted(sorted(v) for v in exact.values() if len(v) > 1)

    curated = {m["src"]: m for m in (manifest or []) if m.get("src")}
    items = []
    for it in inventory:
        m = curated.get(it["path"], {})
        title = m.get("title") or ((it.get("meta") or {}).get("title") or "")
        author = m.get("author") or ""
        key = _norm(f"{title} {author}") if len(title) >= 3 else _norm(Path(it["path"]).stem)
        items.append({"it": it, "key": key, "isbn": isbn13(m.get("isbn"))})

    parent = {i: i for i in range(len(items))}
    by_key: dict[str, list[int]] = {}
    by_isbn: dict[str, list[int]] = {}
    for i, item in enumerate(items):
        if item["key"]:
            by_key.setdefault(item["key"], []).append(i)
        if item["isbn"]:
            by_isbn.setdefault(item["isbn"], []).append(i)
    for idxs in list(by_key.values()) + list(by_isbn.values()):
        for j in idxs[1:]:
            _union(parent, idxs[0], j)

    groups: dict[int, list[dict]] = {}
    for i in range(len(items)):
        groups.setdefault(_find(parent, i), []).append(items[i]["it"])

    near = []
    for members in groups.values():
        # one representative per md5: exact duplicates are already in their own list
        seen_md5, unique = set(), []
        for it in members:
            if it.get("md5") not in seen_md5:
                seen_md5.add(it.get("md5"))
                unique.append(it)
        if len(unique) < 2:
            continue
        pages = [it.get("pages") for it in unique if it.get("pages")]
        ratio = (max(pages) / min(pages)) if pages else 1.0
        best = max(unique, key=_score)
        reason = "best text layer, then page count, then size"
        if ratio > 1.1:
            reason += f" - WARNING: page counts differ ({min(pages)}-{max(pages)}), probably different editions/issues"
        near.append({
            "key": _norm(Path(unique[0]["path"]).stem),
            "files": sorted(it["path"] for it in unique),
            "suggested_keep": best["path"],
            "reason": reason,
            "details": [{"path": it["path"], "pages": it.get("pages"), "size": it.get("size"),
                         "text_quality": _text_quality(it)} for it in unique],
        })
    near.sort(key=lambda g: g["files"])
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
    ap.add_argument("--manifest", type=Path, default=None,
                    help="curated manifest: improves near-duplicate matching (titles, authors, ISBNs)")
    ap.add_argument("-o", "--output", type=Path, default=Path("dedupe_report.json"))
    ap.add_argument("--csv", type=Path, default=Path("dedupe_review.csv"))
    args = ap.parse_args(argv)
    manifest = load_json(args.manifest) if args.manifest else None
    result = find_duplicates(load_json(args.inventory), manifest)
    save_json(result, args.output)
    write_review_csv(result, args.csv)
    print(f"{len(result['exact_duplicates'])} exact groups, "
          f"{len(result['near_duplicates'])} near-duplicate groups -> {args.output}, {args.csv}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
