"""Build a candidate rename/metadata manifest from an inventory (AI curates it after)."""
from __future__ import annotations

import argparse
import hashlib
import re
import sys
from pathlib import Path, PurePosixPath

from common import COMIC_FORMATS, announce, isbn13, issn8, load_json, save_json, text_key
from lookup_isbn import compare_record, edition_key
from metadata import creators_agree, split_creators
from preflight import DEVICE, destination_key, name_too_long
from scan_ids import context_kind, extract_ids

MONTHS = "January February March April May June July August September October November December".split()

NAME_FIX = {"chip": "CHIP", "digit": "Digit", "gamesmaster": "GamesMaster",
            "retro gamer": "Retro Gamer", "t3 magazine": "T3", "t3": "T3"}
MAGAZINE_NAMES = (*NAME_FIX, "computeractive", "micro mart", "raspi", "gadgets", "3d artist")
COUNTRIES = "MY|PH|SG|IN|UK|USA|AU"
ISSUE = re.compile(r"\b(?:issue|no\.)\s*#?\s*(\d+)\b", re.I)
ISSUE_DATE = re.compile(rf"\b({'|'.join(MONTHS)})\s+(?:\d{{1,2}},\s*)?((?:19|20)\d{{2}})\b", re.I)
ISSUE_COUNTRY = re.compile(rf"\b({COUNTRIES})\)$", re.I)

# Known exceptions that the generic rules cannot get right.
OVERRIDES = {
    "Gadgets Issue 12 - 2016  UK": "Gadgets - Issue 12 (2016, UK)",
    "PC How To Guide Vol 2 - 2016  UK": "PC How-To Guide - Volume 2 (2016, UK)",
    "The Ultimate App Guide Vol 2 - 2016  UK": "The Ultimate App Guide - Volume 2 (2016, UK)",
    "RasPi Issue 25 - 2016  UK": "RasPi - Issue 25 (2016, UK)",
}


def _fix_date(s: str) -> str:
    m = re.match(r"([A-Za-z]+)\s+(\d{1,2}),\s*(\d{4})\b", s)
    if m and m[1].capitalize() in MONTHS:
        return f"{int(m[2])} {m[1].capitalize()} {m[3]}{s[m.end():]}"
    return s


def _norm_base(base: str) -> str:
    base = re.sub(r"\b(\d+)(st|nd|rd|th) (?:ED|RE)\b", r"\1\2 Edition", base, flags=re.I)
    base = re.sub(r"\bVol (\d+)\b", r"Volume \1", base, flags=re.I)
    m = re.match(r"^(.*?)\s+Issue\s+(\d+)\s+-\s+(20\d{2})$", base, re.I)
    if m:
        base = f"{m.group(1)} - Issue {m.group(2)} ({m.group(3)})"
    else:
        m = re.match(r"^(.*?)\s+(\d+)\s+-\s+(20\d{2})$", base)
        if m and m.group(1).lower() not in ("computeractive", "micro mart"):
            base = f"{m.group(1)} - Issue {m.group(2)} ({m.group(3)})"
    m = re.match(r"^(.*?)\s+-\s+(.+)$", base)
    if m:
        base = f"{m.group(1)} - {_fix_date(m.group(2))}"
    for k, v in NAME_FIX.items():
        if re.match(rf"{re.escape(k)}\b", base, flags=re.I):
            base = v + base[len(k):]
            break
    base = re.sub(r"^(RasPi|Gadgets) Issue (\d+)", r"\1 - Issue \2", base)
    return " ".join(base.split())


def normalize_magazine(stem: str) -> str:
    if stem in OVERRIDES:
        return OVERRIDES[stem]
    stem = " ".join(stem.split())
    m = re.match(rf"^(.*?)\s+({COUNTRIES})$", stem, re.I)
    base, country = (m.group(1), m.group(2).upper()) if m else (stem, "")
    base = _norm_base(base)
    if country:
        base = base[:-1] + f", {country})" if base.endswith(")") else f"{base} ({country})"
    return base


def _portable_component(value: str) -> str:
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", value).strip().rstrip(" .") or "_"
    return f"_{value}" if DEVICE.fullmatch(value.split(".")[0].rstrip(" ")) else value


def _file_name(ext: str, *names: str) -> str:
    """A portable file name for the first of names that is short enough, or for the last one cut to fit."""
    for name in names:
        if not name_too_long(file := _portable_component(name) + ext):
            return file
    text = _portable_component(names[-1])
    end = min(len(text), 255)
    while name_too_long(text[:end] + ext):
        end -= 1
    # Cut at a word, unless that would throw away more than half of what fits.
    space = text.rfind(" ", 0, end + 1)
    return _portable_component(text[:space if space >= end / 2 else end].rstrip(" .-,;")) + ext


def _review_destination(source: PurePosixPath) -> str:
    return "_REVIEW/" + "/".join(_portable_component(part) for part in source.parts)


def _magazine_clue(value: str) -> bool:
    if ISSUE.search(value):
        return True
    key = text_key(value)
    known = any(key == name or key.startswith(f"{name} ") for name in MAGAZINE_NAMES)
    return bool(known and (ISSUE_DATE.search(value) or re.search(r"\d+\s*-\s*\d{4}\b", value)))


FULL_DATE = re.compile(rf"\b(?:(\d{{1,2}})(?:st|nd|rd|th)?\s+)?({'|'.join(MONTHS)})\s+"
                       rf"(?:(\d{{1,2}})(?:st|nd|rd|th)?,?\s+)?((?:19|20)\d{{2}})\b", re.I)
YEAR = re.compile(r"\b((?:19|20)\d{2})\b")
# What stands before an issue number, and a number or a price that can stand before a month without being its day.
# Across a line end, issue is a label only when it stands alone on its line, or the number or double number does.
ISSUE_LABEL = (r"(?:(?<![^\r\n])[ \t]*issues?(?:[ \t]*(?:number|no\.?))?(?:[ \t]*[:#])?[ \t]*[\r\n]\s*|"
               r"\bissues?(?:\s*(?:number|no\.?))?(?:\s*[:#])?"
               r"(?:[ \t]*|\s*(?=[\d,]{1,6}(?:[ \t]*[/&\u2010-\u2015-][ \t]*\d{1,5})?[ \t]*(?:[\r\n]|\Z))))")
NUMBER_LABEL = r"\b(?:number|no\.?)(?:\s*[:#])?\s*|#"
LABELLED = re.compile(rf"(?:{ISSUE_LABEL}|{NUMBER_LABEL}|\bvol(?:ume|\.)?\s*)(\d{{1,5}})\b"
                      r"(?:(?:\s*[/&]\s*|[\u2010-\u2015-])(\d{1,5})\b)?|[$\u00a3\u20ac]\s*\d+(?:[.,]\d+)?", re.I)
THOUSANDS = re.compile(rf"(?:{ISSUE_LABEL}|{NUMBER_LABEL})\d{{1,3}}(?:,\d{{3}})+\b", re.I)


def join_thousands(text: str) -> str:
    """Issue 1,412 as Issue 1412. Any other number, as in Top 1,000 Games, stays as it is."""
    return THOUSANDS.sub(lambda match: match[0].replace(",", ""), text)


def without_labelled(text: str) -> str:
    """The text without issue and volume numbers and prices, so that ISSUE 25 MAY 2016 gives no day.
    The second number goes too when it makes a double issue, 25/26."""
    return LABELLED.sub(lambda match: f" {match[2]} " if match[2] and int(match[2]) != int(match[1]) + 1 else " ", text)


ISSUE_FIELDS = ("masthead", "issue number", "year", "month", "day", "region")


def issue_fields(value: str) -> dict:
    """Parse one raw issue clue. A field the clue does not state is None."""
    value = join_thousands(value)
    name = normalize_magazine(value)
    number = ISSUE.search(value)
    date = FULL_DATE.search(without_labelled(value))
    year = date[4] if date else (YEAR.search(value) or [None, None])[1]
    region = ISSUE_COUNTRY.search(name)
    in_name = ISSUE.search(name)
    if ISSUE.match(value):
        masthead = ""
    else:
        masthead = name.split(" - ")[0] if " - " in name else name[:in_name.start()] if in_name else ""
    return {"masthead": text_key(masthead) or None,
            "issue number": int(number[1]) if number else None,
            "year": int(year) if year else None,
            "month": date[2].casefold() if date else None,
            "day": int(date[1] or date[3]) if date and (date[1] or date[3]) else None,
            "region": region[1].upper() if region else None}


def _issue_conflicts(clues: list[tuple[str, str]]) -> list[str]:
    # Missing fields never disagree; any two different stated values do.
    parsed = [issue_fields(value) for value, _ in clues]
    return [field for field in ISSUE_FIELDS
            if len({fields[field] for fields in parsed} - {None}) > 1]


def _add_identifiers(entry: dict, item: dict, ids: dict, lookups: dict) -> None:
    first_page = extract_ids(item.get("first_text", ""), page=item.get("first_text_page"),
                             with_evidence=True)
    findings = list(first_page["evidence"])
    if ids:
        if ids.get("source_sha256") == item.get("sha256") and item.get("sha256"):
            findings.extend(dict(record) for record in ids.get("evidence") or []
                            if record.get("source_sha256", item["sha256"]) == item["sha256"])
        else:
            entry["evidence"].append({"source": "page_scan", "status": "unconfirmed",
                                      "reason": ids.get("error") or "Page scan has no matching source digest"})
    unique = []
    seen = set()
    for finding in findings:
        key = tuple(finding.get(field) for field in ("kind", "value", "page", "line", "label", "printed"))
        if key not in seen:
            seen.add(key)
            unique.append(finding)
    for finding in unique:
        finding.update(source="document", source_sha256=item["sha256"], status="candidate",
                       context_kind=context_kind(finding.get("context", "")))
    entry["evidence"].extend(unique)
    isbns = sorted({value for row in unique if row.get("kind") == "isbn"
                    and (value := isbn13(row.get("value")))})
    issns = sorted({value for row in unique if row.get("kind") == "issn"
                    and (value := issn8(row.get("value")))})
    meta = item.get("meta") or {}
    editions = {edition_key(meta.get("title") or ""),
                edition_key(item.get("edition") or meta.get("edition") or "", explicit=True)}
    editions.update(edition_key(f.get("context", "")) for f in unique
                    if f.get("kind") == "isbn" and f["context_kind"] in ("imprint", "unknown"))
    editions.discard("")
    if len(editions) > 1 and isbns:
        entry["evidence"].append({"source": "document", "kind": "isbn", "status": "contradiction",
                                  "reason": "Conflicting edition evidence", "editions": sorted(editions)})
    expected = {"title": meta.get("title"), "author": meta.get("author"),
                "edition": next(iter(editions)) if len(editions) == 1 else ""}
    corroborated = set()
    for value in isbns:
        if record := lookups.get(value):
            if record.get("status") in {"contradiction", "no_match", "unavailable", "timeout"}:
                decision = record
            else:
                decision = compare_record(record, value, expected)
                if decision["status"] == "confirmed" and expected["title"] and expected["author"]:
                    corroborated.add(value)
            entry["evidence"].append(dict(decision, kind="isbn_lookup"))
    for kind, values in (("isbn", isbns), ("issn", issns)):
        if len(values) > 1:
            entry["evidence"].append({"source": "document", "kind": kind, "status": "contradiction",
                                      "reason": "Multiple valid printed identifiers", "values": values})
    if any(e.get("status") == "contradiction" for e in entry["evidence"]):
        return
    if len(isbns) == 1:
        for finding in unique:
            if finding.get("kind") != "isbn" or finding["context_kind"] not in ("imprint", "unknown"):
                continue
            if (finding["context_kind"] == "imprint" and finding.get("label")) or isbns[0] in corroborated:
                finding["status"] = "supported"
                entry["isbn"] = isbns[0]
    if len(issns) == 1 and any(f.get("kind") == "issn" and f["context_kind"] in ("imprint", "unknown")
                               for f in unique):
        entry["issn"] = issns


def _review_collisions(entries: list[dict]) -> None:
    groups = {}
    for entry in entries:
        if entry["action"] == "clean":
            groups.setdefault(destination_key(PurePosixPath(entry["dst"])), []).append(entry)
    for group in groups.values():
        if len(group) < 2:
            continue
        for entry in group:
            entry["evidence"].append({"source": "candidate_name", "value": entry["dst"],
                                      "status": "collision"})
            entry.update(action="review", dst=_review_destination(PurePosixPath(entry["src"])),
                         reason="Proposed filename collides after portable normalization")

    reviews = sorted((entry for entry in entries if entry["action"] == "review"),
                     key=lambda entry: (-len(PurePosixPath(entry["dst"]).parts), entry["src"]))
    occupied, folders = set(), set()
    for entry in reviews:
        candidate = original = PurePosixPath(entry["dst"])
        digest = hashlib.sha256(entry["src"].encode("utf-8")).hexdigest()[:12]
        attempt = 0
        while destination_key(candidate) in occupied or destination_key(candidate) in folders:
            attempt += 1
            suffix = f"{digest}-{attempt}" if attempt > 1 else digest
            candidate = original.with_stem(f"{original.stem} [{suffix}]")
        entry["dst"] = candidate.as_posix()
        occupied.add(destination_key(candidate))
        folders.update(destination_key(parent) for parent in candidate.parents)


def build_entries(inventory: list[dict], ids: dict | None = None, lookups: dict | None = None) -> list[dict]:
    ids = {path.replace("\\", "/"): data for path, data in (ids or {}).items()}
    lookups = {normalized: data for raw, data in (lookups or {}).items()
               if (normalized := isbn13(raw)) and isinstance(data, dict)}
    entries = []
    for item in inventory:
        path = PurePosixPath(item["path"].replace("\\", "/"))
        src, stem, ext = path.as_posix(), path.stem, item["ext"].lower()
        entry = {"src": src, "dst": "", "type": "unknown", "title": stem,
                 "author": "", "publisher": "", "date": "", "subject": "",
                 "keywords": "", "isbn": "", "issn": [], "source_sha256": item.get("sha256"),
                 "action": "review", "reason": "Insufficient evidence to classify this document",
                 "evidence": [{"source": "filename", "value": stem}]}
        entries.append(entry)
        if item.get("read_error") or not re.fullmatch(r"[0-9a-fA-F]{64}", item.get("sha256") or ""):
            entry.update(action="hold", reason=item.get("read_error") or "No reliable source SHA-256")
            continue
        entry["dst"] = _review_destination(path)
        if ext in COMIC_FORMATS:
            if error := item.get("metadata_error") or item.get("error"):
                entry["reason"] = f"Comic archive is not usable: {error}"
                continue
            entry.update(type="comic", action="clean", title=stem,
                         dst=f"Comics/{_file_name('.cbz', stem)}",
                         reason="Comic archive. Confirm the series, number and year from the cover.")
            if comic_info := item.get("comic_info"):
                entry["evidence"].append({"source": "comic_info", "fields": comic_info})
            continue
        if error := item.get("metadata_error") or item.get("error"):
            entry["reason"] = f"Unable to read document metadata: {error}"
            _add_identifiers(entry, item, ids.get(src, {}), lookups)        # the scan may have read its pages
            continue

        meta = item.get("meta") or {}
        epub = item.get("epub_meta") or {}
        title = (meta.get("title") or epub.get("primary_title")
                 or next(iter(epub.get("title") or []), "")).strip()
        author = (meta.get("author") or "; ".join(epub.get("authors", epub.get("creator") or []))).strip()
        subject = (meta.get("subject") or "").strip()
        if title or author or subject:
            entry["evidence"].append({"source": "embedded_metadata", "title": title,
                                      "author": author, "subject": subject})
        entry.update(title=title or stem, author=author)
        # Before the early exits below, so that a review row shows its printed identifiers too.
        _add_identifiers(entry, item, ids.get(src, {}), lookups)
        if error := meta.get("xmp_error"):
            entry["reason"] = f"Metadata cannot be written to this PDF: {error}"
            continue
        if ext == ".epub":
            entry["authors"] = epub.get("authors", epub.get("creator") or [])
            entry["author"] = "; ".join(entry["authors"])
            if epub.get("main_title") and entry["title"] == epub.get("primary_title"):
                # The joined title stays for display; the components keep the stored boundary.
                entry.update(main_title=epub["main_title"], subtitle=epub.get("subtitle") or "")
        elif creators := meta.get("authors"):
            if not creators_agree(author, creators):
                entry["evidence"].append({"source": "embedded_metadata", "kind": "creators",
                                          "status": "contradiction", "info_author": author,
                                          "xmp_authors": creators})
                entry["reason"] = "PDF Info and XMP name different creators"
                continue
            entry["authors"] = list(creators)
            entry["author"] = author = "; ".join(creators)
        if any(record.get("status") == "contradiction" for record in entry["evidence"]):
            entry.update(isbn="", issn=[], reason="Printed identifiers or edition evidence conflict")
            continue

        first_text = item.get("first_text") or ""
        cover_lines = [(line.strip(), "page_text") for line in first_text[:400].splitlines()]
        naming_clues = [(stem, "filename"), (title, "embedded_title"), *cover_lines]
        issue_clues = [(value, source) for value, source in naming_clues
                       if len(value) <= 120 and _magazine_clue(value)]
        serial_subject = bool(re.search(r"\b(?:magazine|periodical|journal)\b", subject, re.I))
        magazine = bool(entry["issn"] or issue_clues or serial_subject or _magazine_clue(subject))
        byline = title and re.search(r"(?:^|\n)\s*by\s+\w", first_text, re.I)
        book = bool(ext != ".pdf" or entry["isbn"] or (title and author and not magazine) or byline)
        if book and magazine:
            entry["reason"] = "Book and periodical signals both appear in the document"
        elif magazine and ext == ".pdf":
            for clue, clue_source in issue_clues:
                evidence = {"source": clue_source, "kind": "issue_pattern", "value": clue}
                if clue_source == "page_text":
                    evidence["page"] = item.get("first_text_page")
                entry["evidence"].append(evidence)
            if conflicts := _issue_conflicts(issue_clues):
                entry.update(type="magazine", reason=f"Conflicting {' and '.join(conflicts)} evidence")
                continue
            # With no conflicts, the clue stating the most fields names the issue. Ties keep source order.
            issue_clue = max(issue_clues, default=("", ""),
                             key=lambda clue: sum(v is not None for v in issue_fields(clue[0]).values()))[0]
            masthead = title and not ISSUE.match(title)
            if not issue_clue or (ISSUE.match(issue_clue) and not masthead):
                entry.update(type="magazine", reason="Periodical evidence found; issue name needs review")
                continue
            if ISSUE.match(issue_clue) and masthead:
                issue_clue = f"{title} - {issue_clue}"
            name = normalize_magazine(issue_clue)
            label = name.split(" - ")[0]
            entry.update(type="magazine", action="clean", title=name,
                         dst=f"Magazines/{_file_name(ext, name)}",
                         subject=f"{label} magazine issue", keywords=label, keyword_mode="merge",
                         reason="Issue details in the filename or document support a magazine")
        elif book:
            display_author = " & ".join(entry["authors"] if "authors" in entry else split_creators(author))
            by = f"{display_author} - " if display_author else ""
            main_title = entry.get("main_title") or entry["title"].partition(": ")[0] or entry["title"]
            name = _file_name(ext, by + entry["title"], by + main_title, main_title)
            entry.update(type="book", action="clean", dst=f"Books/{name}",
                         reason="Book format, embedded title and creator, or printed ISBN supports a book")
    _review_collisions(entries)
    return entries


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("inventory", type=Path)
    ap.add_argument("-o", "--output", type=Path, required=True)
    ap.add_argument("--ids", type=Path, help="scan_ids JSON with document evidence")
    ap.add_argument("--lookups", type=Path, help="lookup_isbn JSON with provider evidence")
    ap.add_argument("--replace", action="store_true", help="overwrite an existing manifest and lose its edits")
    args = ap.parse_args(argv)
    try:
        destination = args.output.resolve()
        if destination.suffix.lower() != ".json" or destination in {
            path.resolve() for path in (args.inventory, args.ids, args.lookups) if path is not None
        }:
            raise ValueError("choose a separate .json path for the manifest")
        if destination.exists() and not args.replace:
            raise ValueError(f"{destination} already exists and may hold curated rows. "
                             "Pass --replace to overwrite it.")
        entries = build_entries(load_json(args.inventory), load_json(args.ids) if args.ids else None,
                                load_json(args.lookups) if args.lookups else None)
        save_json(entries, destination)
    except (KeyError, OSError, TypeError, ValueError) as exc:
        announce(f"FAIL: {exc}", stream=sys.stderr)
        return 2
    announce(f"{len(entries)} manifest entries -> {destination} (ready for curation)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
