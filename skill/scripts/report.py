"""Build the Markdown report and the shared report data model."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path

from common import announce, isbn13, load_json
from contextlib import nullcontext
from report_output import report_destination
from verification_history import current_attempt
from run_state import Events, approved_plan, load_config, run_lock
from verification_run import report_index


def fmt(value):
    if isinstance(value, (list, tuple)):
        return ", ".join(map(str, value)) or "—"
    return str(value) if value not in (None, "") else "—"


def markdown(value):
    return (fmt(value).replace("\\", "\\\\").replace("|", r"\|").replace("\r", "")
            .replace("\n", " ").replace("<", "&lt;").replace(">", "&gt;"))


def summarize(rows):
    totals = Counter()
    for row in rows:
        totals[row["outcome"]] += 1
        if row["outcome"] == "verified" and row["ok"]:
            before = row.get("observed_before", {}).get("isbn")
            after = row.get("observed_after", {}).get("isbn")
            if after and row.get("field_status", {}).get("isbn") == "confirmed":
                totals["isbn_added"] += int(not before)
                totals["isbn_changed"] += int(bool(before and after != before))
        if row.get("original_status") in {"archived", "restored"}:
            totals[row["original_status"]] += 1
    return totals


def inventory_metadata(item):
    fields = dict(item.get("meta") or {})
    fields.update(item.get("epub_meta") or {})
    if "authors" in fields:
        fields["author"] = fields["authors"]
    elif "creator" in fields and "author" not in fields:
        fields["author"] = fields["creator"]
    if fields.get("identifier") and "isbn" not in fields:
        ids = fields["identifier"]
        if isinstance(ids, str):
            ids = [ids]
        fields["isbn"] = next((isbn13(value.removeprefix("urn:isbn:"))
                               for value in ids if isbn13(value.removeprefix("urn:isbn:"))), None)
    return fields


def report_rows(manifest, inventory, evidence):
    inv = {item["path"].replace("\\", "/"): item for item in inventory}
    index = {}
    for row in evidence:
        index.setdefault(row.get("src", "").replace("\\", "/"), []).append(row)
    rows = []
    contexts = {(row.get("run_id"), row.get("plan_sha256")) for row in evidence}
    for entry in manifest:
        src = entry["src"].replace("\\", "/")
        candidates = index.get(src, [])
        dst = (entry.get("dst") or "").replace("\\", "/")
        planned = {key: entry[key] for key in
                   ("title", "author", "publisher", "date", "subject", "keywords", "isbn", "issn")
                   if entry.get(key)}
        if "authors" in entry:
            planned["author"] = entry["authors"]
        if "main_title" in entry:
            planned.update(main_title=entry["main_title"], subtitle=entry.get("subtitle", ""))
        row = {"src": src, "dst": dst, "outcome": "failed", "ok": False,
               "observed_before": inventory_metadata(inv.get(src, {})),
               "observed_after": {}, "field_status": {}, "proposed": planned,
               "reason": entry.get("reason", ""), "problems": ["missing or contradictory evidence"]}
        if len(contexts) == 1 and len(candidates) == 1:
            proof = candidates[0]
            if (proof.get("dst") or "").replace("\\", "/") == dst:
                if proof.get("outcome") and proof.get("plan_sha256"):
                    row.update(proof)
                    if row["ok"] and row["outcome"] in {"copied", "review", "duplicate"}:
                        observed = row["observed_before"] or inventory_metadata(inv.get(src, {}))
                        row["observed_before"] = observed
                        row["observed_after"] = row["observed_after"] or observed
                else:
                    row.update(outcome="historical" if proof.get("ok") else "failed",
                               problems=proof.get("problems") or ["historical record without field readback"])
        rows.append(row)
    order = {"failed": 0, "held": 1, "review": 2, "duplicate": 3,
             "copied": 4, "historical": 5, "verified": 6}
    return sorted(rows, key=lambda row: (order.get(row["outcome"], 0), row["src"]))


def hash_details(row):
    """Expected and observed file hashes of a failed check, for both report formats."""
    if row.get("ok") or row.get("outcome") == "held" or not row.get("plan_sha256"):
        return []
    if "observed_source_sha256" not in row and "observed_output_sha256" not in row:
        return ["observed hashes unavailable: not recorded by this verification"]
    details = []
    for side in ("source", "output"):
        expected, observed = row.get(f"{side}_sha256"), row.get(f"observed_{side}_sha256")
        if expected != observed:
            details.append(f"{side} expected {expected or 'none'}, observed {observed or 'unavailable'}")
    change = row.get("readback_change") or {}
    for side in ("source", "output"):
        key = f"observed_{side}_sha256"
        before, after = (change.get(when, {}).get(key) for when in ("before", "after"))
        if change and before != after:
            details.append(f"{side} changed during readback: {before or 'unavailable'} then "
                           f"{after or 'unavailable'}")
    return details + list(row.get("observation_errors") or [])


def problem_text(row):
    return (row["problems"] + hash_details(row)) or row["reason"]


def _title_parts(observed):
    if "full_title" not in observed:
        return observed.get("title")
    return json.dumps({"display": observed["full_title"], "main_title": observed["title"],
                       "subtitle": observed["subtitle"]}, ensure_ascii=False)


def metadata_diffs(row):
    before, after = row["observed_before"], row["observed_after"]
    for field in ("title", "author", "publisher", "date", "subject", "keywords", "isbn", "issn"):
        old, new, proposed = before.get(field), after.get(field), row["proposed"].get(field)
        if field == "title":
            # Keep the display and the EPUB main title and subtitle boundary side by side.
            old, new = (_title_parts(observed) for observed in (before, after))
            if "main_title" in row["proposed"]:
                proposed = _title_parts({"full_title": proposed, "title": row["proposed"]["main_title"],
                                         "subtitle": row["proposed"]["subtitle"]})
        if field == "author":
            # Quote each creator so ["Smith, John"] and ["Smith", "John"] read differently.
            old, new, proposed = (json.dumps(value, ensure_ascii=False) if isinstance(value, list) and value
                                  else value for value in (old, new, proposed))
        status = row["field_status"].get(field, "unknown")
        if old or new or proposed or status != "unknown":
            yield field, old, new, proposed, status


def build_report(manifest, inventory, verify_rows, audit=None):
    rows = report_rows(manifest, inventory, verify_rows)
    counts = summarize(rows)
    lines = ["# Ebook cleanup report", "", "## Summary", "",
             f"- {counts['verified']}/{len(rows)} outputs verified",
             f"- {counts['isbn_added']} ISBNs added and {counts['isbn_changed']} changed"]
    lines.extend(f"- {key.replace('_', ' ').capitalize()} {count}" for key, count in counts.items()
                 if key not in {"verified", "isbn_added", "isbn_changed"})
    lines += ["", "## Verification", "", "| Source | Output | Status | Original | Problem or reason |",
              "|---|---|---|---|---|"]
    for row in rows:
        values = [row["src"], row["dst"], row["outcome"], row.get("original_status"), problem_text(row)]
        lines.append("| " + " | ".join(map(markdown, values)) + " |")
    lines += ["", "## Renames", "", "| Original | Planned output |", "|---|---|"]
    lines.extend(f"| {markdown(row['src'])} | {markdown(row['dst'])} |" for row in rows)
    lines += ["", "## Metadata changes", "", "| File | Field | Before | After | Proposed | Status |",
              "|---|---|---|---|---|---|"]
    for row in rows:
        for change in metadata_diffs(row):
            lines.append("| " + " | ".join(map(markdown, (row["dst"] or row["src"], *change))) + " |")
    tags = list(keyword_diffs(rows))
    if tags:
        lines += ["", "## PDF keywords", "", "| File | Store | Preserved | Added | Removed |",
                  "|---|---|---|---|---|"]
        lines.extend("| " + " | ".join(map(markdown, row)) + " |" for row in tags)
    lines += ["", "## Audit", ""]
    if audit is None:
        lines.append("Current audit unavailable")
    elif audit.get("historical"):
        lines.append("Historical audit")
    elif audit.get("stale"):
        lines.append("Re-audit required")
    elif audit["problems"]:
        lines.append("Audit failed")
        for check, entries in audit.items():
            if check not in {"held", "orphan_done", "problems"} and isinstance(entries, list) and entries:
                lines.append(f"- {markdown(check.replace('_', ' '))} — {markdown(entries)}")
    else:
        lines.append("Audit passed")
    if audit:
        lines.append(audit_note(audit))
    return "\n".join(lines) + "\n"


def keyword_diffs(rows):
    for row in rows:
        for store, diff in row.get("keyword_changes", {}).items():
            yield (row["dst"], store, diff["preserved"], diff["added"], diff["removed"])


def audit_note(audit):
    message = f"Audited at {fmt(audit.get('audited_at'))}. Last successful audit {fmt(audit.get('last_passed_at'))}."
    if audit.get("stale"):
        message += " Run audit_done.py again before relying on this report."
    return message


def report_inputs(args, directory):
    manifest = load_json(args.manifest)
    inventory, verified = load_json(args.inventory), load_json(args.verify_report)
    audit_path = getattr(args, "audit", None)
    if directory:
        if args.inventory.resolve() != directory / "inventory.json":
            raise ValueError("use the run's inventory.json")
        if args.verify_report.resolve() != directory / "verify_report.json":
            raise ValueError("use the run's verify_report.json")
        if audit_path and audit_path.resolve() != directory / "audit.json":
            raise ValueError("use the run's audit.json")
        audit_path = directory / "audit.json"
    audit = load_json(audit_path) if audit_path and audit_path.is_file() else None
    if directory:
        config = load_config(directory)
        payload, digest = approved_plan(directory, config, manifest)
        events = Events(directory, config["run_id"], digest)
        if config["schema_version"] >= 2:
            attempt = current_attempt(directory, events, verified)
        index = report_index(verified, payload, digest)
        manifest = payload["entries"]
        for name, row in index.items():
            row["original_status"] = ("restored" if events.get(name, "restored") else "archived"
                                      if events.get(name, "archived") else "retained")
        if audit is not None:
            if audit.get("plan_sha256") != digest or audit.get("run_id") != config["run_id"]:
                raise ValueError("audit belongs to another run")
            if config["schema_version"] == 1:
                audit["historical"] = True
            elif (audit.get("attempt_id") != attempt["attempt_id"]
                  or audit.get("verification_sha256") != attempt["verification_sha256"]
                  or audit.get("event_sequence") != events.sequence):
                audit["stale"] = True
    elif audit is not None:
        audit["historical"] = True
    return manifest, inventory, verified, audit


def write_report(args, suffix, render):
    destination = report_destination(args, suffix)
    directory = destination.directory
    with run_lock(directory) if directory else nullcontext():
        destination.publish(render(*report_inputs(args, directory)))


def report_parser(description):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("inventory", type=Path)
    parser.add_argument("verify_report", type=Path)
    parser.add_argument("-o", "--output", type=Path, required=True)
    parser.add_argument("--replace-report", action="store_true", help="replace a reviewed existing report")
    return parser


def main(argv=None):
    args = report_parser(__doc__).parse_args(argv)
    try:
        write_report(args, ".md", build_report)
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        announce(f"FAIL: {exc}")
        return 1
    announce(f"report -> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
