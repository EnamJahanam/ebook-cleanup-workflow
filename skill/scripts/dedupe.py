"""Find duplicate and near-duplicate ebooks in an inventory (read-only, never deletes)."""
from __future__ import annotations

import argparse
import csv
import io
import re
import sys
from pathlib import Path

from common import announce, isbn13, load_json, save_json, save_text, sha256_file, text_key
from metadata import creators_agree, epub_authors, pdf_authors, split_creators
from preflight import library_path, require_record_path


def _norm(s: str) -> str:
    return text_key(re.sub(r"\.(pdf|epub|mobi|azw3)$", "", s or "", flags=re.I))


def _text_quality(it: dict) -> int:
    """Higher is better: penalize control, replacement and private-use characters."""
    t = it.get("first_text") or ""
    if not t:
        return 0
    bad = sum(1 for c in t if (ord(c) < 32 and c not in "\n\r\t")
              or c == "\ufffd" or 0xE000 <= ord(c) <= 0xF8FF)
    return max(0, len(t) // 4 - bad)


def _score(it: dict) -> tuple:
    return (_text_quality(it), it.get("pages") or 0, it.get("size") or 0)


def _find(parent: dict, x: int) -> int:
    while parent[x] != x:
        parent[x] = parent[parent[x]]
        x = parent[x]
    return x


def _digest(item: dict) -> str | None:
    value = item.get("sha256") or ""
    return value.lower() if re.fullmatch(r"[0-9a-fA-F]{64}", value) else None


def _detail(item: dict) -> dict:
    it = item["it"]
    return {"path": it["path"], "title": item["title"], "author": item["author"],
            "isbn": item["isbn"], "format": item["format"], "sha256": _digest(it),
            "pages": it.get("pages"), "size": it.get("size"), "text_quality": _text_quality(it)}


def find_duplicates(inventory: list[dict], manifest: list[dict] | None = None, *,
                    source: Path | None = None) -> dict:
    exact, legacy = {}, {}
    rehash_errors = []
    records = []
    for item in sorted(inventory, key=lambda row: row["path"]):
        if source is not None and not _digest(item):
            try:
                digest = sha256_file(library_path(Path(source), item["path"]))
                item = dict(item, sha256=digest)
            except (OSError, ValueError) as exc:
                rehash_errors.append({"path": item["path"], "reason": str(exc)})
        if digest := _digest(item):
            exact.setdefault(digest, []).append(item["path"])
        if item.get("md5"):
            legacy.setdefault(item["md5"], []).append(item)
        records.append(item)
    exact_groups = sorted(paths for paths in exact.values() if len(paths) > 1)
    legacy_candidates = [{"files": [it["path"] for it in group], "suggested_keep": None,
                          "reason": "Matching legacy MD5; calculate SHA-256 to confirm"}
                         for group in legacy.values() if len(group) > 1 and any(not _digest(it) for it in group)]

    curated = {m["src"].replace("\\", "/"): m for m in (manifest or []) if m.get("src")}
    items = []
    for it in records:
        path = it["path"].replace("\\", "/")
        m = curated.get(path, {})
        meta = it.get("meta") or {}
        epub = it.get("epub_meta") or {}
        title = (m.get("title") or meta.get("title") or epub.get("primary_title")
                 or next(iter(epub.get("title") or []), ""))
        title = title or Path(path).stem
        author = m.get("author") or meta.get("author") or ""
        if Path(path).suffix.lower() == ".epub":
            existing = epub.get("authors", epub.get("creator") or [])
            names = epub_authors(m, existing) or existing
            author = "; ".join(names)
        else:
            known = meta.get("authors") or []
            if "authors" in m or "author" in m:
                names = pdf_authors(m, meta)
            else:
                names = known if known and creators_agree(author, known) else None
            names = split_creators(author) if names is None else names
        isbn = isbn13(m.get("isbn") or meta.get("isbn"))
        items.append({"it": it, "key": _norm(title), "author_key": tuple(map(text_key, names)),
                      "title": title, "author": author, "isbn": isbn,
                      "format": (it.get("ext") or Path(path).suffix).casefold()})

    parent = {i: i for i in range(len(items))}
    by_key: dict[str, list[int]] = {}
    by_isbn: dict[str, list[int]] = {}
    members = {i: [i] for i in parent}
    component_isbns = {i: {item["isbn"]} - {None} for i, item in enumerate(items)}
    component_authors = {i: {item["author_key"]} - {()} for i, item in enumerate(items)}

    def merge(roots):
        root, *rest = sorted(roots)
        for other in rest:
            parent[other] = root
            members[root].extend(members.pop(other))
            component_isbns[root].update(component_isbns.pop(other))
            component_authors[root].update(component_authors.pop(other))

    for i, item in enumerate(items):
        if item["key"]:
            by_key.setdefault(item["key"], []).append(i)
        if item["isbn"]:
            by_isbn.setdefault(item["isbn"], []).append(i)
    for indices in by_isbn.values():
        merge(indices)
    conflicts = []
    for key, indices in by_key.items():
        roots = {_find(parent, i) for i in indices}
        if len(roots) < 2:
            continue
        isbns = set().union(*(component_isbns[root] for root in roots))
        authors = set().union(*(component_authors[root] for root in roots))
        conflicting = [field for field, values in (("isbn", isbns), ("author", authors)) if len(values) > 1]
        if conflicting:
            related = sorted({i for root in roots for i in members[root]})
            conflicts.append({"key": key, "files": [items[i]["it"]["path"] for i in related],
                              "matching_fields": ["title"], "conflicting_fields": conflicting,
                              "suggested_keep": None, "reason": f"Conflicting {' and '.join(conflicting)}",
                              "details": [_detail(items[i]) for i in related]})
        else:
            merge(roots)

    near = []
    for indices in members.values():
        seen, unique = set(), []
        for index in sorted(indices):
            item = items[index]
            identity = _digest(item["it"]) or item["it"]["path"]
            if identity not in seen:
                seen.add(identity)
                unique.append(item)
        if len(unique) < 2:
            continue
        matching, conflicting = [], []
        for field, key in (("title", "key"), ("author", "author_key"), ("isbn", "isbn")):
            values = {item[key] for item in unique if item[key]}
            if len(values) > 1:
                conflicting.append(field)
            elif sum(bool(item[key]) for item in unique) > 1:
                matching.append(field)
        pages = [item["it"]["pages"] for item in unique if item["it"].get("pages")]
        formats = {item["format"] for item in unique}
        relation = "same_work_different_formats" if len(formats) > 1 else "possible_redundant_copies"
        best = max(unique, key=lambda item: _score(item["it"]))
        reason = ("Same work candidate in different formats" if len(formats) > 1 else
                  "Preferred text layer, then page count, then file size")
        if conflicting:
            reason += f". Compare conflicting {', '.join(conflicting)} before choosing a keeper"
        if pages and max(pages) / min(pages) > 1.1:
            reason += f". Page counts differ ({min(pages)}–{max(pages)}); check edition or issue"
        near.append({
            "key": unique[0]["key"], "files": [item["it"]["path"] for item in unique],
            "suggested_keep": best["it"]["path"] if len(formats) == 1 else None,
            "relation": relation, "reason": reason,
            "matching_fields": matching, "conflicting_fields": conflicting,
            "details": [_detail(item) for item in unique],
        })
    near.sort(key=lambda g: g["files"])
    return {"exact_duplicates": exact_groups, "near_duplicates": near,
            "legacy_md5_candidates": legacy_candidates, "conflicts": conflicts, "rehash_errors": rehash_errors}


def write_review_csv(result: dict, path: Path) -> None:
    target = io.StringIO(newline="")
    writer = csv.writer(target, lineterminator="\n")
    writer.writerow(["group_type", "group", "file", "suggested_keep", "reason", "matches", "conflicts"])
    for i, group in enumerate(result["exact_duplicates"], 1):
        for path_in_group in group:
            writer.writerow(["exact", i, path_in_group, group[0], "Matching SHA-256", "sha256", ""])
    for group_type, field in (("near", "near_duplicates"), ("legacy", "legacy_md5_candidates"),
                              ("conflict", "conflicts")):
        for i, group in enumerate(result.get(field, []), 1):
            kind = "same_work" if group.get("relation") == "same_work_different_formats" else group_type
            for path_in_group in group["files"]:
                writer.writerow([kind, i, path_in_group, group["suggested_keep"], group["reason"],
                                 ", ".join(group.get("matching_fields", [])),
                                 ", ".join(group.get("conflicting_fields", []))])
    save_text(target.getvalue(), path)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("inventory", type=Path)
    ap.add_argument("--manifest", type=Path, default=None,
                    help="curated manifest: improves near-duplicate matching (titles, authors, ISBNs)")
    ap.add_argument("--source", type=Path, help="source root for rehashing entries without SHA-256")
    ap.add_argument("-o", "--output", type=Path, default=Path("dedupe_report.json"))
    ap.add_argument("--csv", type=Path, default=Path("dedupe_review.csv"))
    args = ap.parse_args(argv)
    try:
        output = require_record_path(args.output, args.source)
        review = require_record_path(args.csv, args.source)
        inputs = {path.resolve() for path in (args.inventory, args.manifest) if path is not None}
        if output.suffix.lower() != ".json" or review.suffix.lower() != ".csv" or inputs & {output, review}:
            raise ValueError("choose separate .json and .csv paths for the duplicate reports")
        if args.source and not args.source.is_dir():
            raise ValueError(f"source directory missing or inaccessible: {args.source}")
        manifest = load_json(args.manifest) if args.manifest else None
        result = find_duplicates(load_json(args.inventory), manifest, source=args.source)
        save_json(result, output)
        write_review_csv(result, review)
    except (KeyError, OSError, TypeError, ValueError) as exc:
        announce(f"FAIL: {exc}", stream=sys.stderr)
        return 2
    announce(f"{len(result['exact_duplicates'])} exact groups, {len(result['near_duplicates'])} possible matches, "
             f"{len(result['conflicts'])} conflicts -> {output}, {review}")
    return 1 if result["rehash_errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
