"""Show the proposed effects and record approval of an exact preview."""
from __future__ import annotations

import argparse
import html
import json
import shutil
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import quote

from comic_info import comic_archives, planned_tags
from common import COMIC_FORMATS, announce, isbn13, load_json, save_json, sha256_file
from metadata import (
    ISSN_MARKER, METADATA_FIELDS, keyword_changes, keyword_tokens, normalized, proposed_keywords, read_pdf_stores,
    split_creators, trial_write,
)
from preflight import library_path, checked_target, check_collisions, control_field, name_too_long, path_too_long
from archive_metadata import capture_mtime
from publish import stage_paths
from render_pages import render_record_path, source_key, validate_descriptors
from report_output import PREVIEW_PAGE, destination, receipt, run_inputs
from run_state import load_config, matches, plan_digest, prepare, recorded_tool, require_current, run_lock, source_paths
from title_check import check_row, epub_pages_text, is_checked, pdf_pages_text, readings, unproven


# The fields each format's writer puts in a cleaned copy. Any other value in a row is only a note.
WRITTEN_FIELDS = {
    ".pdf": {"title", "author", "publisher", "subject", "keywords", "isbn", "issn"},
    ".epub": {"title", "author", "publisher", "subject", "date", "isbn"},
    **dict.fromkeys((".mobi", ".azw3"), {"title", "author", "publisher", "subject", "keywords", "date", "isbn"}),
    **dict.fromkeys(COMIC_FORMATS, {"title", "author", "publisher"}),
}


def visual_evidence(directory, entries):
    root = library_path(directory, "pages")
    inventory = load_json(directory / "inventory.json")
    counted = {item["path"].replace("\\", "/") for item in inventory if item.get("pages")}
    records = []
    for row in sorted(entries, key=lambda item: item["src"]):
        if not row["src"].lower().endswith((".pdf", *COMIC_FORMATS)):
            continue
        path = render_record_path(root, row["src"])
        if not path.exists():
            continue
        if row["src"] not in counted:
            # Inventory could not read this PDF's or comic archive's pages, so no picture of it can be validated.
            # Ignoring it keeps one stray render from rejecting every other picture.
            continue
        record = load_json(path)
        if not isinstance(record, dict) or record.get("src") != row["src"]:
            raise ValueError(f"rendered source mismatch: {path}")
        records.append({k: record.get(k) for k in ("src", "source_sha256", "settings", "pages")})
    validate_descriptors(records, entries, inventory)
    for record in records:
        folder = render_record_path(root, record["src"]).parent
        record["pages"].sort(key=lambda page: page["page"])
        for page in record["pages"]:
            image = library_path(folder, page["file"])
            if not image.is_file() or sha256_file(image) != page["sha256"]:
                raise ValueError(f"rendered evidence changed: {image}")
            with image.open("rb") as stream:
                if stream.read(8) != b"\x89PNG\r\n\x1a\n":
                    raise ValueError(f"invalid rendered PNG: {image}")
    return records


def effects(row, current):
    """What the cleaned copy gets from the row, what else it holds, and which values are written nowhere.

    current is the result of trial_write, the ComicInfo tags of a comic archive, or None when nothing was read."""
    ext, clean = Path(row["src"]).suffix.lower(), row["action"] == "clean"
    proposed = {field: value for field in METADATA_FIELDS
                if (value := "; ".join(row.get(field) or []) if field == "issn" else row.get(field) or "").strip()}
    if "title" not in proposed and row.get("main_title"):       # an EPUB row may state only the title's parts
        proposed["title"] = ": ".join(part for part in (row["main_title"], row.get("subtitle")) if part)
    fields = WRITTEN_FIELDS[ext] if clean else set()
    written = {field: value for field, value in proposed.items() if field in fields}
    kept = {}
    if clean and ext in COMIC_FORMATS:
        written = planned_tags(row)                             # by tag, as the archive stores them
        kept = {name: value for name, value in (current or {}).items() if name not in written and value.strip()}
    elif clean:
        if "isbn" in written:
            written["isbn"] = isbn13(written["isbn"])
        if current:
            _compare(row, current["before"], current["after"], written, kept)
    return {"written": written, "kept": kept,
            "not_written": {field: value for field, value in proposed.items() if field not in fields}}


def _compare(row, before, after, written, kept):
    """Fill kept, and correct written, from the values a PDF or EPUB holds before and after the edit."""
    for main in (*after["title"][:1], "") if after.get("subtitle") and "title" in written else ():
        # A book may hold a subtitle and no main title. Its title then reads ": subtitle".
        if normalized(written["title"]) == normalized(f"{main}: {after['subtitle'][0]}"):
            written.update(title=main, subtitle=after["subtitle"][0])
            if not main:
                del written["title"]
            break
    stated = {field: [value] for field, value in written.items()}
    if "author" in written:
        stated["author"] += row.get("authors") or split_creators(written["author"])
    issns = {number.upper() for number in row.get("issn") or []}

    def only_issn(tag):
        """Whether a tag holds nothing but ISSN markers of the row, in any form. They are shown as issn."""
        return not ISSN_MARKER.sub(lambda match: "" if match[1].upper() in issns else match[0], tag).strip(" ,")

    for field in after:
        old, new, key = before[field], after[field], normalized
        if field == "keywords":
            old, new = ([tag for tag in tags if not only_issn(tag)] for tags in (old, new))
            stated[field] = keyword_tokens(written.pop(field, ""))

            def key(tag):                                       # merging treats tags that differ in case as one
                return normalized(tag).casefold()
        mine = {key(value) for value in stated.get(field, ())}
        if field == "keywords" and (tags := [tag for tag in new if key(tag) in mine]):
            written[field] = "; ".join(tags)
        if rest := [value for value in new if key(value) not in mine]:
            kept[field] = "; ".join(rest)
        if old and not new:
            written[field] = "(removed)"


def nameless(stated, row):
    """Whether the manifest states an author, such as " " or ";", that names nobody."""
    return bool(stated) and not split_creators(row.get("author") or "")


def title_check(source, row, kept_authors=()):
    """The title check of one row and its conflicts. No exception escapes, so one bad file is one conflict."""
    src = row["src"]
    if not is_checked(row):
        return None, []
    unreadable = "Cannot read {} for the title check: {}"
    try:
        read_text = readings(row)
    except ValueError as exc:
        return None, [str(exc)]
    except Exception as exc:
        return None, [unreadable.format(src, exc)]
    try:
        if src.lower().endswith(tuple(COMIC_FORMATS)):
            book_text = []          # a comic archive has no text layer: only the page readings count
        else:
            path = library_path(source, src)
            book_text = (pdf_pages_text(path) if src.lower().endswith(".pdf")
                         else epub_pages_text(path, row.get("epub_rootfile")))
        check = check_row(row, book_text, read_text, kept_authors)
        missing = unproven(check)
    except Exception as exc:
        return None, [unreadable.format(src, exc)]
    if missing and not str(row.get("title_reason") or "").strip():
        return check, [f"Title not proven: {src}: {', '.join(missing)}. Correct the row or record title_reason."]
    return check, []


def write_check(source, row):
    """The values of a cleaned PDF or EPUB before and after the write, or None, and why it cannot be written."""
    src = row["src"]
    if field := control_field(row):
        return None, [f"{src}: {field} holds a control character"]
    if not src.lower().endswith((".pdf", ".epub")):
        return None, []
    try:
        return trial_write(library_path(source, src), row), []
    except Exception as exc:
        return None, [f"Cannot write metadata: {src}: {str(exc).rstrip('.')}. "
                      "Correct the row, or use review or copy_only."]


def preview(directory, config, manifest):
    require_current(config)
    recorded_tool(config)
    payload = prepare(directory, config, manifest, require_sources=False)
    entries = payload["entries"]
    inventory = {item["path"].replace("\\", "/"): item
                 for item in load_json(directory / "inventory.json")}
    conflicts = []
    if config["schema_version"] == 2:
        try:
            payload["visual_evidence"] = visual_evidence(directory, entries)
        except (OSError, ValueError, RuntimeError) as exc:
            payload["visual_evidence"] = []
            conflicts.append(f"Visual evidence conflict: {exc}")
    if source_paths(config) != set(inventory):
        conflicts.append("source membership changed since inventory")
    source, output = Path(config["source"]), Path(config["output"])
    if output.is_dir() and any(output.iterdir()):
        conflicts.append("Output directory is not empty. Use a new directory or resume its existing run.")
    done = Path(config["done"]) if config["done"] else None
    # prepare turns an EPUB author without a name into a blank one, so read what the manifest states.
    stated_authors = {library_path(source, raw["src"]): raw.get("author") for raw in manifest}
    counts = Counter(row["action"] for row in entries)
    budgets = {}
    archive_paths = []
    title_checks = []
    diagnostics = []
    for row in entries:
        src = row["src"]
        item = inventory[src]
        check = current = None        # current: what a cleaned PDF or EPUB holds before and after the write
        if config["schema_version"] == 2:
            write_problems = []
            if row["action"] == "clean":
                current, write_problems = write_check(source, row)
            # An author the row leaves blank stays in the file, so it is checked too.
            kept_authors = [] if current is None or row.get("author") else current["after"]["author"]
            check, problems = title_check(source, row, kept_authors)
            conflicts.extend(problems + write_problems)
            if row["action"] == "clean" and nameless(stated_authors.get(library_path(source, src)), row):
                conflicts.append(f'{src}: author holds no name. Leave it empty, '
                                 'or use "remove": ["author"] for a PDF.')
            if check is not None:
                title_checks.append(check)
        if row["action"] != "hold" and not matches(library_path(source, src), row["source_sha256"]):
            conflicts.append(f"Source changed: {src}")
        archive = row["action"] == "clean" and config["archive_mode"] == "archive"
        for root, rel in ((output, row["dst"]), (done, src if archive else "")):
            if root is None or not rel:
                continue
            if root == output and any(name_too_long(part) for part in rel.split("/")):
                conflicts.append(f"{src}: output name is longer than this system allows")
                continue
            if root == output and any(path_too_long(path) for path in stage_paths(output / rel)):
                conflicts.append(f"{src}: output path is longer than this system allows. "
                                 "Use a shorter name or output folder.")
                continue
            try:
                dst = checked_target(root, rel, portable=root == output)
                if root == done:
                    archive_paths.append(dst)
                    capture_mtime(library_path(source, src))
            except (OSError, ValueError) as exc:
                conflicts.append(f"{src}: {exc}")
                continue
            if dst.exists():
                conflicts.append(f"Target exists: {dst}")
            parent = next(p for p in [root, *root.parents] if p.is_dir())
            volume = parent.anchor if parent.drive else parent.stat().st_dev
            budget = budgets.setdefault(volume, {"path": str(parent), "bytes": 0, "max_file": 0})
            size = item.get("size") or 0
            budget["bytes"] += size
            budget["max_file"] = max(size, budget["max_file"])
        proposed = {key: row[key] for key in ("title", "author", "authors", "author_warning", "isbn", "isbn_reason",
                                              "issn", "publisher", "date", "keywords", "keyword_mode", "subject")
                    if row.get(key)}
        # An empty subtitle is a recorded value, so show both components whenever the row has them.
        proposed.update({key: row[key] for key in ("main_title", "subtitle") if key in row})
        if row.get("title_reason"):
            proposed["title_reason"] = row["title_reason"]
        if (src.lower().endswith(".pdf") and "authors" not in row
                and any(mark in row.get("author", "") for mark in ";&")):
            proposed["author_warning"] = ("Separators will split this PDF author into several XMP creators. "
                                          "Record an authors array to keep or change the boundaries.")
        if row.get("keyword_mode") and row["action"] == "clean":
            try:
                info, xmp, _ = read_pdf_stores(library_path(source, src))
                proposed["keyword_changes"] = {
                    label: keyword_changes(store["keywords"], proposed_keywords(store["keywords"], row))
                    for label, store in (("Info", info), ("XMP", xmp))}
            except Exception as exc:
                conflicts.append(f"Cannot preview PDF keywords for {src}: {exc}")
        candidates = sorted({e["value"] for e in row.get("evidence") or []
                             if isinstance(e, dict) and e.get("kind") == "isbn" and e.get("value")})
        if src.lower().endswith(tuple(COMIC_FORMATS)):
            current = item.get("comic_info")
        try:
            shown = effects(row, current)
        except Exception as exc:                # one odd file is one conflict, not the end of the preview
            shown = None
            conflicts.append(f"Cannot show what is written: {src}: {exc}")
        diagnostics.append({"src": src, "dst": row["dst"], "action": row["action"], "type": row.get("type") or "",
                            "title_check": check,
                            "reason": row.get("reason", ""), "keeper_src": row.get("keeper_src"),
                            "before": (item.get("comic_info", {}) if src.lower().endswith(tuple(COMIC_FORMATS))
                                       else item.get("epub_meta") or item.get("meta", {})),
                            "proposed": proposed, "effects": shown,
                            "isbn_candidates": candidates, "accepted_isbn": row.get("isbn", ""),
                            "evidence": row.get("evidence", {}),
                            "original": str(done / src) if archive else str(source / src),
                            "source_sha256": row["source_sha256"]})
    if config["schema_version"] == 2:
        payload["title_checks"] = title_checks
        comics = comic_archives(entries, inventory)
        if comics:
            payload["comic_archives"] = comics
        pictured = {record["src"] for record in payload["visual_evidence"]}
        conflicts.extend(f"No page picture: {row['src']}. Render a page before approval." for row in entries
                         if is_checked(row) and row["src"].lower().endswith((".pdf", *COMIC_FORMATS))
                         and row["src"] not in pictured)
    try:
        check_collisions(archive_paths)
    except ValueError as exc:
        conflicts.append(str(exc))
    for budget in budgets.values():
        budget["estimated_bytes"] = budget["bytes"] + 2 * budget["max_file"]
        budget["available_bytes"] = shutil.disk_usage(budget["path"]).free
        if budget["available_bytes"] < budget["estimated_bytes"]:
            conflicts.append(f"Insufficient estimated space at {budget['path']}")
    return {"digest": plan_digest(payload), "payload": payload, "counts": dict(counts),
            "conflicts": conflicts, "space": list(budgets.values()), "rows": diagnostics}


def held_note(record):
    """The warning that held files stop an archive run, or an empty string."""
    held = record["counts"].get("hold", 0)
    if not held or record["payload"]["config"]["archive_mode"] != "archive":
        return ""
    return f"NOTE: {held} held file{'s block' if held > 1 else ' blocks'} archiving of every original."


def html_preview(record, run_dir=None):
    def escape(value):
        return html.escape(str(value), quote=True)

    def details(data):
        return escape(json.dumps(data, ensure_ascii=False, indent=2)) if data else ""

    def check_lines(check):
        # Every key added by the title check is read with .get, so a preview.json from before it still renders.
        results = {"book_text": "found in book text", "ai_reading": "found in AI page reading",
                   "uncertain": "uncertain", "not_found": "not found", "matches": "matches",
                   "differs": "differs"}
        lines = []
        for field in (check or {}).get("fields", []):
            result = results.get(field.get("status"), str(field.get("status")))
            if field.get("status") in ("book_text", "ai_reading", "uncertain"):
                result += f', page {field.get("page")}'
            if field.get("note"):
                result += f' ({field["note"]})'
            if field.get("line"):
                result += f': "{field["line"]}"'
            for side in ("above", "below"):
                if field.get(side):
                    result += f', line {side} "{field[side]}"'
            label = str(field.get("field", "")).replace("_", " ")
            line = '{} "{}": {}'.format(label, field.get("value", ""), result)
            lines.append(f"<li>{escape(line)}</li>")
        return f'<ul>{"".join(lines)}</ul>' if lines else ""

    def effect_lines(row):
        # A preview.json from before the effects were recorded has none.
        groups = row.get("effects")
        if groups is None:
            return ""
        unwritten = {"clean": "Not written, kept only as a note in this run:", "hold": "Not written:"}.get(
            row["action"], "Not written, the file is copied unchanged:")
        lines = []
        for group, label in (("written", "Written:"), ("kept", "Kept from the file:"), ("not_written", unwritten)):
            values = "".join(f"<br>{escape(field)}: {escape(value)}"
                             for field, value in (groups.get(group) or {}).items())
            if values:
                lines.append(f"<p>{label}{values}</p>")
        if row["action"] == "clean" and row["src"].lower().endswith((".mobi", ".azw3")):
            lines.append("<p>Kindle tags are not read before approval. "
                         "A field with no proposed value stays as it is in the file.</p>")
        return "".join(lines)

    html_rows = []
    rendered = {r["src"]: r["pages"] for r in record["payload"].get("visual_evidence", [])}
    comics = {c.get("src"): c for c in record["payload"].get("comic_archives", [])}
    for row in record["rows"]:
        evidence = row.get("evidence")
        reading = {}
        for entry in evidence if isinstance(evidence, list) else []:
            if (isinstance(entry, dict) and entry.get("source") == "rendered_page" and type(entry.get("page")) is int
                    and isinstance(entry.get("text"), str) and entry["text"].strip()):
                reading.setdefault(entry.get("page"), []).append(entry["text"])
        images = []
        for page in rendered.get(row["src"], []):
            href = escape("../pages/" + source_key(row["src"]) + "/" + quote(page["file"]))
            number = escape(page["page"])
            picture = f'<a href="{href}"><img src="{href}" alt="Page {number}" loading="lazy"></a>'
            for text in reading.get(page["page"], []):
                picture += f'<p>AI page reading, page {number}</p><pre>{escape(text)}</pre>'
            images.append(f'<div class="page">{picture}</div>')
        kind = f'<br>Type: {escape(row["type"])}' if row.get("type") else ""
        reason = row.get("proposed", {}).get("title_reason")
        reason = f'<p>title_reason: {escape(reason)}</p>' if reason else ""
        comic = comics.get(row["src"])
        if comic is not None:
            # Every comic key is read with .get, so a preview.json from before comic archives still renders.
            reason += f'<p>Pages: {escape(comic.get("pages"))}</p>'
            if comic.get("tags"):
                tags = "; ".join(f"{name}: {value}" for name, value in comic["tags"].items())
                reason += f'<p>ComicInfo tags: {escape(tags)}</p>'
            reason += "".join(f"<p>{escape(note)}</p>" for note in comic.get("notes", []))
        identifiers = ""
        if row["isbn_candidates"] or row["accepted_isbn"]:
            identifiers = (f'Candidate ISBNs {escape(", ".join(row["isbn_candidates"]) or "—")}<br>'
                           f'Accepted ISBN {escape(row["accepted_isbn"] or "—")}<br>')
        html_rows.append(
            f'<tr><td>{escape(row["src"])}<br>{"".join(images)}</td>'
            f'<td>{escape(row["action"])}{kind}<br>{escape(row["reason"])}'
            f'<br>{escape(row["keeper_src"] or "")}</td><td>{escape(row["dst"])}</td>'
            f'<td><pre>{details(row["before"])}</pre></td>'
            f'<td><pre>{details(row["proposed"])}</pre>{effect_lines(row)}'
            f'{check_lines(row.get("title_check"))}{reason}</td>'
            f'<td>{identifiers}<pre>{details(row["evidence"])}</pre></td><td>{escape(row["original"])}</td></tr>'
        )
    conflicts = "".join(f"<li>{escape(problem)}</li>" for problem in record["conflicts"])
    note = f"<p>{escape(held_note(record))}</p>" if held_note(record) else ""
    # Only the digest-bound configuration, so the roots shown are the roots approved.
    config = record["payload"]["config"]
    archive = (escape(config["done"]) if config["archive_mode"] == "archive" and config.get("done")
               else "inactive: sources stay in place")
    roots = (f'<dl><dt>Source root</dt><dd><code>{escape(config["source"])}</code></dd>'
             f'<dt>Output root</dt><dd><code>{escape(config["output"])}</code></dd>'
             f'<dt>Archive mode</dt><dd><code>{escape(config["archive_mode"])}</code></dd>'
             f'<dt>Archive root</dt><dd><code>{archive}</code></dd></dl>')
    return (
        '<!doctype html><html lang="en"><meta charset="utf-8"><title>Cleanup preview</title>'
        '<style>body{font:16px system-ui;margin:2rem;color:#182737}table{border-collapse:collapse}'
        'th,td{padding:.6rem;border:1px solid #b9c6d2;text-align:left;vertical-align:top}'
        'pre{white-space:pre-wrap}code{overflow-wrap:anywhere}img{display:block;max-width:9rem;height:auto}'
        '.page{margin-top:.5rem}</style><h1>Cleanup preview</h1>'
        f'<p>Plan <code>{escape(record["digest"])}</code></p>{roots}'
        f'<p>{escape(", ".join(f"{key} {count}" for key,count in record["counts"].items()))}</p>'
        f'{note}'
        f'<ul>{conflicts}</ul><details><summary>Space estimate</summary><pre>{details(record["space"])}</pre></details>'
        '<table><thead><tr><th>Source</th><th>Action</th><th>Output</th><th>Before</th><th>Proposed</th>'
        '<th>Evidence</th><th>Original after cleanup</th></tr></thead><tbody>'
        + "".join(html_rows) + '</tbody></table></html>'
    )


def preview_page(directory, config, replace_report=False):
    """Check reports/preview.html before preview.json is written."""
    target = directory.joinpath(*PREVIEW_PAGE)
    return destination(target, ".html", "preview", run_inputs(directory), directory=directory,
                       config=config, replace_report=replace_report,
                       hint=f"{target} was not written by this run's preview. Review it, then rename "
                            "it or rerun preview with --replace-report.")


def require_displayed_page(directory, config, displayed):
    """Approval needs the page published for exactly this preview.json, with its receipt."""
    page = preview_page(directory, config)
    _, owned = receipt(directory, page.target, config["run_id"], "preview", page.inputs)
    if (not owned or page.prior is None or page.prior[-1] != owned
            or page.target.read_bytes() != html_preview(displayed).encode("utf-8")):
        raise ValueError("reports/preview.html does not match preview.json. Run preview again "
                         "and review the page before approving.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--approve", metavar="DIGEST")
    parser.add_argument("--replace-report", action="store_true",
                        help="replace a reviewed reports/preview.html that this run did not write")
    args = parser.parse_args(argv)
    directory = args.run_dir.resolve()
    try:
        config = load_config(directory)
        with run_lock(directory):
            current = preview(directory, config, load_json(directory / "manifest.json"))
            if args.approve:
                displayed = load_json(directory / "preview.json")
                if current["digest"] != args.approve or displayed["digest"] != args.approve:
                    raise ValueError("preview changed. Display and approve the new digest.")
                if (directory / "approved.json").exists():
                    if load_json(directory / "approved.json")["digest"] == args.approve:
                        announce(f"Already approved {args.approve}")
                        return 0
                    raise ValueError("another plan is approved. Start a new run.")
                if current["conflicts"] or not current["rows"]:
                    raise ValueError("cannot approve an empty or conflicting preview")
                require_displayed_page(directory, config, displayed)
                save_json({"digest": args.approve, "payload": current["payload"]},
                          directory / "approved.json")
                announce(f"Approved {args.approve}")
                return 0
            page = preview_page(directory, config, args.replace_report)
            save_json(current, directory / "preview.json")
            page.publish(html_preview(current, directory))
        announce(f"Plan {current['digest']} · {len(current['rows'])} entries")
        if note := held_note(current):
            announce(note)
        for problem in current["conflicts"]:
            announce(f"FAIL: {problem}")
        return int(bool(current["conflicts"]))
    except (ValueError, OSError, KeyError, RuntimeError) as exc:
        announce(f"FAIL: {exc}", stream=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
