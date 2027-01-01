"""Verify cleaned outputs against their originals and the manifest."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
import zipfile
from pathlib import Path

import pymupdf as fitz

from comic_archive import TAG_NAME, NotUsable, entry_hashes, open_archive
from comic_info import kept_part, planned_tags, read_tag
from common import COMIC_FORMATS, announce, isbn13, load_json, sha256_file
from epub_package import NS, EpubPackage
from metadata import (
    METADATA_FIELDS, _pdf_document, checked_authors, checked_title, epub_authors, has_exact_issn_markers,
    issn_markers, keywords_with_issn, keyword_changes, keyword_tokens, normalized, observe_epub,
    read_kindle_meta, read_pdf_stores, resolve_ebook_meta, split_creators,
)
from preflight import action_for, library_path, validate_batch

COPY_OUTCOMES = {"review": "review", "duplicate": "duplicate", "copy_only": "copied"}
KINDLE_EXTENSIONS = {".azw3", ".mobi"}
PDF_TILE_SIZE = 1024


def _record_field(result, field, checks, *, requested):
    mismatches = [label for label, matches in checks if not matches]
    if mismatches:
        result["field_status"][field] = "failed"
        result["problems"].extend(f"{name} {field} mismatch" for name in mismatches)
    elif requested:
        result["field_status"][field] = "confirmed"
    elif result["observed_before"].get(field):
        result["field_status"][field] = "preserved"


def _render_digest(page) -> str:
    rect = page.rect
    if not rect.is_valid or rect.is_empty:
        raise ValueError("page bounds cannot be rendered")
    display = page.get_displaylist(annots=True)
    digest = hashlib.sha256()
    for top in range(math.floor(rect.y0), math.ceil(rect.y1), PDF_TILE_SIZE):
        for left in range(math.floor(rect.x0), math.ceil(rect.x1), PDF_TILE_SIZE):
            clip = fitz.Rect(left, top, left + PDF_TILE_SIZE, top + PDF_TILE_SIZE) & rect
            tile = display.get_pixmap(colorspace=fitz.csRGB, alpha=False, clip=clip)
            digest.update(str(tile.irect).encode("ascii"))
            digest.update(tile.samples_mv)
    return digest.hexdigest()


def _text_digest(page) -> str:
    # MuPDF calls a Type 3 font without a name "Type3 (12 0 R)". Saving a PDF can change that object number.
    data = re.sub(r'"font": "Type3 \(\d+ 0 R\)"', '"font": "Type3"',
                  json.dumps(page.get_texttrace(), sort_keys=True, ensure_ascii=True))
    return hashlib.sha256(data.encode("ascii")).hexdigest()


def _alone(fingerprint, page) -> str:
    """Fingerprint a page without anything MuPDF cached from the other open PDF.

    MuPDF finds cached colours and fonts by object number and does not check which PDF the number belongs
    to. A page could take them from the other file, which reported changes that were not there and hid real
    ones. MuPDF fixed this after 1.28.7 (bugs 709849 and 709981), so no PyMuPDF up to 2.3 has the fix.
    """
    fitz.TOOLS.store_shrink(100)        # PyMuPDF's documented way to empty the cache
    return fingerprint(page)


def _compare_pdf_pages(src, dst, result):
    pages = []
    result["content_checks"]["pdf_pages"] = pages
    with _pdf_document(src) as original, _pdf_document(dst) as output:
        result["content_checks"]["page_counts"] = [original.page_count, output.page_count]
        if not original.page_count or original.page_count != output.page_count:
            result["problems"].append(f"page count mismatch: {original.page_count} -> {output.page_count}")
            return
        for number in range(original.page_count):
            before, after = original[number], output[number]
            page_evidence = {"page": number + 1}
            pages.append(page_evidence)
            if (tuple(before.rect), tuple(before.mediabox), tuple(before.cropbox), before.rotation) != (
                    tuple(after.rect), tuple(after.mediabox), tuple(after.cropbox), after.rotation):
                result["problems"].append(f"page {number + 1} geometry or rotation changed")
                continue
            page_evidence["geometry"] = "confirmed"
            for name, fingerprint in (("rendering", _render_digest), ("text layer", _text_digest)):
                first, second = _alone(fingerprint, before), _alone(fingerprint, after)
                page_evidence[name] = {"before_sha256": first, "after_sha256": second}
                if first != second:
                    result["problems"].append(f"page {number + 1} {name} changed")


def _pdf_isbns(info, xmp) -> list[str]:
    values = [info["isbn"], *xmp["dc:identifier"], *xmp["xmp:Identifier"]]
    return sorted({isbn for value in values if (isbn := isbn13(value))})


def _pdf_observed(info, xmp) -> dict:
    # Show XMP creator boundaries as stored; split the Info display only when XMP has none.
    authors = xmp["author"] or split_creators(info["author"])
    return {
        "title": info["title"] or xmp["title"], "author": authors, "publisher": xmp["publisher"],
        "subject": info["subject"] or xmp["subject"], "keywords": info["keywords"] or xmp["keywords"],
        "isbn": _pdf_isbns(info, xmp), "issn": sorted(set(issn_markers(info["keywords"]) +
                                                      issn_markers(xmp["keywords"]))),
        "info": info, "xmp": xmp,
    }


def _expected_keywords(original, entry):
    # Reconstruct the required order and membership from the source, independently of the writer.
    requested = entry.get("keywords") or ""
    mode = entry.get("keyword_mode")
    if mode == "merge":
        tokens = []
        seen = set()
        for tag in keyword_tokens(original) + keyword_tokens(requested):
            if tag.casefold() not in seen:
                tokens.append(tag)
                seen.add(tag.casefold())
        text = "; ".join(tokens)
    elif mode == "replace":
        text = requested
    elif "keyword_mode" not in entry:
        text = requested or original
    else:
        raise ValueError("invalid keyword_mode")
    return keywords_with_issn(text, entry.get("issn") or [])


def _verify_pdf(src, dst, entry, result):
    old_info, old_xmp, old_protection = read_pdf_stores(src)
    result["observed_before"] = _pdf_observed(old_info, old_xmp)
    info, xmp, protection = read_pdf_stores(dst)
    result["observed_after"] = _pdf_observed(info, xmp)
    issns = entry.get("issn") or []

    expected_info = _expected_keywords(old_info["keywords"], entry)
    expected_xmp = _expected_keywords(old_xmp["keywords"], entry)
    for field in ("title", "author", "subject", "keywords"):
        request = entry.get(field)
        if field == "author" and entry.get("remove"):
            request = True                      # an approved removal: nothing may be left in either store
            match, xmp_match = info[field] == "", xmp[field] == []
        elif field == "author" and entry.get("authors"):
            # Independent readback: the XMP array against the approved array, Info against its string.
            request = checked_authors(entry)
            match = normalized(info[field]) == normalized(entry.get("author") or "; ".join(request))
            xmp_match = [normalized(author) for author in xmp[field]] == [normalized(a) for a in request]
        elif field == "author" and request:
            expected = [normalized(author) for author in split_creators(request)]
            match = [normalized(author) for author in split_creators(info[field])] == expected
            xmp_match = [normalized(author) for author in xmp[field]] == expected
        elif field == "keywords":
            request = request or entry.get("keyword_mode") == "replace"
            match = normalized(info[field]) == normalized(expected_info)
            xmp_match = normalized(xmp[field]) == normalized(expected_xmp)
        elif request:
            match = normalized(info[field]) == normalized(request)
            xmp_match = normalized(xmp[field]) == normalized(request)
        else:
            match, xmp_match = info[field] == old_info[field], xmp[field] == old_xmp[field]
        _record_field(result, field, [("PDF Info", match), ("PDF XMP", xmp_match)], requested=request)

    publisher = entry.get("publisher")
    _record_field(result, "publisher", [("PDF XMP", [normalized(v) for v in xmp["publisher"]]
                                        == [normalized(publisher)] if publisher
                                        else xmp["publisher"] == old_xmp["publisher"])],
                  requested=publisher)
    isbn = isbn13(entry.get("isbn"))
    xmp_ids = xmp["dc:identifier"] + xmp["xmp:Identifier"]
    if entry.get("isbn"):
        checks = [
            ("PDF Info", isbn is not None and isbn13(info["isbn"]) == isbn),
            ("PDF XMP", isbn is not None and {value for item in xmp_ids if (value := isbn13(item))} == {isbn}),
        ]
    else:
        checks = [("PDF Info", info["isbn"] == old_info["isbn"]),
                  ("PDF XMP", xmp_ids == old_xmp["dc:identifier"] + old_xmp["xmp:Identifier"])]
    _record_field(result, "isbn", checks, requested=entry.get("isbn"))
    for key in ("dc:identifier", "xmp:Identifier"):
        if [v for v in xmp[key] if not isbn13(v)] != [v for v in old_xmp[key] if not isbn13(v)]:
            result["problems"].append(f"PDF XMP unrelated identifiers changed in {key}")
    checks = []
    result["keyword_changes"] = {}
    for name, store, old, expected in (("Info", info, old_info, expected_info), ("XMP", xmp, old_xmp, expected_xmp)):
        changes = keyword_changes(old["keywords"], store["keywords"])
        result["keyword_changes"][name] = changes
        matches = (has_exact_issn_markers(store["keywords"], issns)
                   and issn_markers(store["keywords"]) == issn_markers(expected))
        checks.append((f"PDF {name}", matches))
    marker_edits = any(c["issn_removed"] or c["issn_added"] for c in result["keyword_changes"].values())
    _record_field(result, "issn", checks, requested=issns or marker_edits)

    for label, old, current, fields in (
        ("PDF Info", old_info, info, ("creator_tool", "producer", "created", "modified")),
        ("PDF XMP", old_xmp, xmp, ("creator_tool", "producer", "created", "modified", "metadata_date", "date")),
    ):
        for field in fields:
            if old[field] != current[field]:
                result["problems"].append(f"{label} original {field} changed")
    if entry.get("date"):
        result["field_status"]["date"] = "unsupported"
    elif old_xmp["date"] or xmp["date"]:
        result["field_status"]["date"] = "preserved" if old_xmp["date"] == xmp["date"] else "failed"
    if old_protection != protection:
        result["problems"].append("PDF encryption changed")
    _compare_pdf_pages(src, dst, result)


def _epub_elements(elements):
    return [(el.tag, sorted(el.attrib.items()), "".join(el.itertext())) for el in elements]


def _epub_protected(package):
    authors = set(package.authors())
    refinements = [el for el in package.metadata.findall("opf:meta", NS)
                   if el.get("refines") or el.get("property") != "dcterms:modified"]
    return {
        "package identifier": _epub_elements(el for el in package.elements("identifier")
                                             if el.get("id") == package.unique_identifier),
        "unrelated identifiers": _epub_elements(el for el in package.elements("identifier")
                                               if not isbn13("".join(el.itertext()))),
        "language": _epub_elements(package.elements("language")),
        "non-author contributors": _epub_elements([
            *package.elements("contributor"), *(el for el in package.elements("creator") if el not in authors)
        ]),
        "metadata refinements": _epub_elements(refinements),
        "catalogued metadata element IDs":
            set((el.tag, el.get("id"), tuple(sorted(el.attrib.items()))) for el in package.metadata
                if el.get("id") and not (el.tag == f"{{{NS['dc']}}}identifier"
                                        and isbn13("".join(el.itertext())))),
    }


def _verify_epub(src, dst, entry, result):
    with zipfile.ZipFile(src) as old_zip, zipfile.ZipFile(dst) as new_zip:
        source = EpubPackage(old_zip, entry.get("epub_rootfile"))
        before = observe_epub(source)
        result["observed_before"] = before
        output = EpubPackage(new_zip, entry.get("epub_rootfile"))
        after = observe_epub(output)
        result["observed_after"] = after
        if source.name != output.name or source.root.attrib != output.root.attrib:
            result["problems"].append("EPUB declared package changed")
        for structure, signature in (("manifest", "manifest_signature"), ("spine", "spine_signature")):
            matches = getattr(source, signature) == getattr(output, signature)
            result["content_checks"][f"epub_{structure}"] = matches
            if not matches:
                result["problems"].append(f"EPUB {structure} changed")
        before_hashes, after_hashes = source.member_hashes(), output.member_hashes()
        result["content_checks"]["epub_members"] = len(before_hashes)
        for member in sorted(before_hashes.keys() | after_hashes.keys()):
            if before_hashes.get(member) != after_hashes.get(member):
                result["problems"].append(f"EPUB member changed or missing: {member}")
        if old_zip.comment != new_zip.comment:
            result["problems"].append("EPUB ZIP comment changed")
        before_protected, after_protected = _epub_protected(source), _epub_protected(output)
        for name, value in before_protected.items():
            if value != after_protected[name]:
                result["problems"].append(f"EPUB {name} changed")
        source_titles, output_titles = source.titles(), output.titles()
        unrelated_titles = lambda package, titles: _epub_elements(
            el for el in package.elements("title") if el not in titles)
        if unrelated_titles(source, source_titles) != unrelated_titles(output, output_titles):
            result["problems"].append("EPUB additional titles changed")
        if output.version.startswith("3.") and not any(
            el.get("property") == "dcterms:modified" and not el.get("refines")
            and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", el.text or "")
            for el in output.metadata.findall("opf:meta", NS)
        ):
            result["problems"].append("EPUB modification timestamp is missing or malformed")

    for field in ("title", "author", "publisher", "date", "subject", "isbn"):
        request = entry.get(field)
        if field == "title" and (parts := checked_title(entry)) is not None:
            # Each component against its approved value; a shifted boundary fails even with the same display.
            matches = (after["title"] == normalized(parts[0])
                       and after["subtitle"] == normalized(parts[1]))
        elif field == "title" and request and normalized(request) == before["full_title"]:
            matches = (after["title"], after["subtitle"]) == (before["title"], before["subtitle"])
        elif field == "title" and request:
            expected = normalized(request)
            if output_titles[1] is not None and ": " in expected:
                main, sub = expected.split(": ", 1)
                matches = (after["title"], after["subtitle"]) == (main, sub)
            else:
                matches = after["title"] == expected and after["subtitle"] == before["subtitle"]
        elif field == "title":
            matches = before["full_title"] == after["full_title"]
        elif field == "author":
            request = epub_authors(entry, before["author"])
            matches = after[field] == ([normalized(name) for name in request] or before["author"])
        elif field == "isbn" and request:
            matches = isbn13(request) in after[field]
        else:
            matches = after[field] == (normalized(request) if request else before[field])
        _record_field(result, field, [("EPUB OPF", matches)], requested=request)
    for field in ("keywords", "issn"):
        result["field_status"][field] = "unsupported" if entry.get(field) else "unknown"


def _kindle_date_matches(actual, request):
    if not re.fullmatch(r"\d{4}(?:-\d{2})?(?:-\d{2})?", request):
        return actual == request
    return (actual == request or (actual.startswith(request)
                                 and actual[len(request):len(request) + 1] in {"-", "T", " "}))


def _verify_kindle(src, dst, entry, ebook_meta, result):
    executable = resolve_ebook_meta(ebook_meta)
    if executable is None:
        raise ValueError("ebook-meta unavailable for Kindle readback")
    before = read_kindle_meta(src, executable)
    result["observed_before"] = before
    after = read_kindle_meta(dst, executable)
    result["observed_after"] = after
    result["content_checks"]["kindle_calibre_reopen"] = True
    for field in ("title", "author", "publisher", "date", "subject", "keywords", "isbn"):
        request = entry.get(field)
        if field == "author" and request:
            matches = after[field] == [normalized(name) for name in split_creators(request)]
        elif field == "isbn" and request:
            matches = isbn13(request) in after[field]
        elif field == "keywords":
            expected = {normalized(value) for value in re.split(r"[;,]", request) if normalized(value)} if request else set(before[field])
            matches = set(after[field]) == expected
        elif field == "date" and request:
            matches = _kindle_date_matches(after[field], normalized(request))
        else:
            matches = after[field] == (normalized(request) if request else before[field])
        _record_field(result, field, [("Calibre OPF", matches)], requested=request)
    result["field_status"]["issn"] = "unsupported" if entry.get("issn") else "unknown"


def _first_entry_difference(before, after) -> str | None:
    if before == after:
        return None
    before_names, after_names = [name for name, _ in before], [name for name, _ in after]
    before_set, after_set = set(before_names), set(after_names)
    for name in before_names:
        if name not in after_set:
            return f"comic entry missing: {name}"
    for name in after_names:
        if name not in before_set:
            return f"comic entry added: {name}"
    after_hashes = dict(after)
    for name, digest in before:
        if after_hashes[name] != digest:
            return f"comic entry changed: {name}"
    return "comic entries are in a different order"


def _comic_observed(fields) -> dict:
    return {"title": fields.get("Series", ""), "author": fields.get("Writer", ""),
            "publisher": fields.get("Publisher", ""), "comic_info": fields}


def _verify_comic(src, dst, entry, result):
    try:
        source = open_archive(src)
    except NotUsable as exc:
        result["problems"].append(f"comic source is not usable: {exc}")
        return
    with source:
        try:
            output = open_archive(dst)
        except NotUsable as exc:
            result["problems"].append(f"comic output is not usable: {exc}")
            return
        with output:
            if output.container != "zip":
                result["problems"].append("output is not a zip")
            else:
                with zipfile.ZipFile(dst) as archive:
                    if (name := archive.testzip()) is not None:
                        result["problems"].append(f"output zip failed its integrity test: {name}")
            before_hashes, after_hashes = entry_hashes(source), entry_hashes(output)
            if difference := _first_entry_difference(before_hashes, after_hashes):
                result["problems"].append(difference)
            result["content_checks"]["comic_entries"] = len(before_hashes)
            result["content_checks"]["comic_pages"] = [len(source.pages), len(output.pages)]
            old_tag = source.read(source.tag) if source.tag else None
            new_tag = output.read(output.tag) if output.tag else None
            if output.tag != TAG_NAME:
                result["problems"].append(f"output has no top-level {TAG_NAME}")
    before, _ = read_tag(old_tag)
    after, error = read_tag(new_tag)
    if error:
        result["problems"].append(f"output {TAG_NAME} cannot be read: {error}")
    result["observed_before"], result["observed_after"] = _comic_observed(before), _comic_observed(after)
    tags = planned_tags(entry)
    for field, names in (("title", ("Series", "Number", "Volume", "Year")), ("author", ("Writer",)),
                         ("publisher", ("Publisher",))):
        planned = [name for name in names if name in tags]
        matches = all(after.get(name, "") == tags[name] for name in planned)
        _record_field(result, field, [("ComicInfo", matches)], requested=bool(planned))
    for field in ("date", "subject", "keywords", "isbn", "issn"):
        result["field_status"][field] = "skipped"
    if kept_part(old_tag, tags) != kept_part(new_tag, tags):
        result["problems"].append(f"{TAG_NAME} fields this tool does not set changed")


def _stat_signature(path: Path) -> tuple:
    st = path.stat()
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def _result(action):
    return {
        "ok": False, "action": action, "outcome": "failed", "problems": [],
        "observed_before": {}, "observed_after": {}, "content_checks": {},
        "field_status": dict.fromkeys(METADATA_FIELDS, "unknown"),
        "source_sha256": None, "output_sha256": None,
    }


def verify_file(src: Path, dst: Path, entry: dict, ebook_meta: str | None = None) -> dict:
    """Reopen and check one output. Include the digests of the file identities checked."""
    action = action_for(entry)
    result = _result(action)
    if action == "hold":
        result["outcome"] = "held"
        result["problems"].append(entry.get("reason") or "source is held")
        return result
    src, dst = Path(src), Path(dst)
    try:
        for label, path in (("source", src), ("output", dst)):
            if not path.is_file() or path.is_symlink():
                raise ValueError(f"{label} missing or not an ordinary file")
        comic = action == "clean" and src.suffix.lower() in COMIC_FORMATS
        if (dst.suffix.lower() != ".cbz") if comic else (src.suffix.lower() != dst.suffix.lower()):
            raise ValueError("source and output ebook formats differ")
        source_stat, output_stat = _stat_signature(src), _stat_signature(dst)
        result["source_sha256"], result["output_sha256"] = sha256_file(src), sha256_file(dst)
        if entry.get("source_sha256") and entry["source_sha256"] != result["source_sha256"]:
            raise ValueError("source fingerprint changed")
        if src.suffix.lower() in KINDLE_EXTENSIONS and not output_stat[2]:
            raise ValueError("Kindle output is empty")
        if action in COPY_OUTCOMES:
            result["field_status"] = dict.fromkeys(METADATA_FIELDS, "skipped")
            same = result["source_sha256"] == result["output_sha256"]
            result["content_checks"]["byte_copy_sha256"] = same
            if not same:
                result["problems"].append("copy differs from the source")
        elif action == "clean":
            if src.suffix.lower() == ".pdf":
                _verify_pdf(src, dst, entry, result)
            elif src.suffix.lower() == ".epub":
                _verify_epub(src, dst, entry, result)
            elif src.suffix.lower() in KINDLE_EXTENSIONS:
                _verify_kindle(src, dst, entry, ebook_meta, result)
            elif comic:
                _verify_comic(src, dst, entry, result)
            else:
                raise ValueError("unsupported ebook format")
        else:
            raise ValueError(f"unknown action: {action!r}")
        if source_stat != _stat_signature(src) or output_stat != _stat_signature(dst):
            raise ValueError("source or output changed during verification")
    except Exception as exc:  # one unreadable book must not prevent reporting the others
        result["problems"].append(str(exc))
    if not result["problems"]:
        result["ok"] = True
        result["outcome"] = COPY_OUTCOMES.get(action, "verified")
    return result


def verify_manifest(manifest: list[dict], src_root: Path, out_root: Path,
                    ebook_meta: str | None = None) -> list[dict]:
    try:
        rows = validate_batch(manifest, src_root, out_root, require_sources=True)
        supported_kindle = resolve_ebook_meta(ebook_meta)
    except (OSError, ValueError, RuntimeError) as exc:
        results = []
        for raw in manifest if isinstance(manifest, list) and manifest else [{}]:
            row = raw if isinstance(raw, dict) else {}
            result = _result(action_for(row))
            result.update(src=row.get("src"), dst=row.get("dst"), problems=[str(exc)])
            results.append(result)
        return results
    results = []
    for row, original in zip(rows, manifest):
        try:
            src = library_path(Path(src_root), row["src"])
            dst = library_path(Path(out_root), row["dst"], portable=True) if row["dst"] else src
            if ("action" not in original and row["action"] == "clean" and supported_kindle is None
                    and src.suffix.lower() in KINDLE_EXTENSIONS):
                row = dict(row, action="copy_only")
            result = verify_file(src, dst, row, supported_kindle)
        except (OSError, ValueError, RuntimeError) as exc:
            result = _result(row["action"])
            result["problems"].append(str(exc))
        results.append(dict(result, src=row["src"], dst=row["dst"]))
    return results


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("manifest", type=Path)
    ap.add_argument("--source", type=Path)
    ap.add_argument("--output", type=Path)
    ap.add_argument("--run-dir", type=Path)
    ap.add_argument("--ebook-meta")
    ap.add_argument("-o", "--report", type=Path, default=None)
    args = ap.parse_args(argv)
    try:
        manifest = load_json(args.manifest)
        from report_output import json_destination, publish_locked
        from run_state import load_config, run_directory
        from verification_run import verify_run

        directory = run_directory(args.run_dir, args.manifest)
        target = None
        if directory:
            config = load_config(directory, source=args.source, output=args.output)
            if args.ebook_meta and resolve_ebook_meta(args.ebook_meta) != config.get("ebook_meta"):
                raise ValueError("Calibre path differs from the approved run")
            if args.report and args.report.resolve() != directory / "verify_report.json":
                target = json_destination(args.report, "verify", (args.manifest,), directory=directory,
                                          config=config)
            rows = verify_run(directory, config, manifest)
        else:
            if not args.source or not args.output:
                raise ValueError("--source and --output or --run-dir are required")
            validate_batch(manifest, args.source, args.output, require_sources=True)
            resolve_ebook_meta(args.ebook_meta)
            if args.report:
                target = json_destination(args.report, "verify", (args.manifest,),
                                          roots=(args.source, args.output))
            rows = verify_manifest(manifest, args.source, args.output, args.ebook_meta)
        if target:
            publish_locked(target, json.dumps(rows, indent=2, ensure_ascii=False, allow_nan=False))
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        announce(f"FAIL: {exc}", stream=sys.stderr)
        return 2
    held = [row for row in rows if row["outcome"] == "held"]
    bad = [row for row in rows if not row["ok"] and row["outcome"] != "held"]
    announce(f"{sum(r['outcome'] == 'verified' and r['ok'] for r in rows)}/{len(rows)} cleaned outputs verified" if rows else "No ebooks to verify")
    for row in held:
        announce(f"HELD {row['src']}: {'; '.join(row['problems'])}")
    for row in bad:
        announce(f"FAIL {row['dst'] or row['src']}: {'; '.join(row['problems'])}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
