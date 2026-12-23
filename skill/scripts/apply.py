"""Stage and validate outputs before publishing any cleaned file."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from comic_archive import open_archive, write_cbz
from comic_info import planned_tags, write_tag
from common import COMIC_FORMATS, announce, load_json, sha256_file
from metadata import _sibling_temp, resolve_ebook_meta, write_epub_meta, write_kindle_meta, write_pdf_meta
from preflight import checked_target, library_path, validate_batch
from publish import discard_recorded_stage, publish_new, staged_copy
from report_output import log_destination, publish_locked
from run_state import (Events, approved_plan, claim_output, load_config, matches, prepare, recorded_tool, run_directory,
                       run_lock, source_paths, require_current)


def _write_comic(source_path, staged, row):
    """Replace the staged copy with a zip of the original's entries and the approved tags."""
    temp = _sibling_temp(staged)
    try:
        with open_archive(source_path) as archive:
            old = archive.read(archive.tag) if archive.tag else None
            write_cbz(archive, temp, write_tag(old, planned_tags(row)))
        os.replace(temp, staged)
    finally:
        temp.unlink(missing_ok=True)


def apply_manifest(manifest, src_root, out_root, ebook_meta, dry_run=False, *, events=None,
                   done_root=None):
    source, output = Path(src_root).resolve(), Path(out_root).resolve()
    log = []
    try:
        rows = validate_batch(manifest, source, output, require_sources=events is None,
                              done_root=done_root)
        tool = resolve_ebook_meta(ebook_meta)
        operations = []
        for row in rows:
            path = library_path(source, row["src"])
            action = row["action"]
            prior = events.get(row["src"], "publish_intent") if events else None
            if action == "hold":
                operations.append((row, path, None, False))
                continue
            dst = library_path(output, row["dst"], portable=True)
            exists = dst.exists()
            if exists and not (prior and prior["dst"] == row["dst"] and
                               matches(dst, prior["output_sha256"])):
                raise ValueError(f"output already exists without matching run evidence: {dst}")
            if not exists and events and (
                    (events.get(row["src"], "archive_intent") and not events.get(row["src"], "archived"))
                    or (events.get(row["src"], "restore_intent") and not events.get(row["src"], "restored"))):
                raise ValueError(f"an archive or restore of {row['src']} is unresolved. "
                                 "Run recover.py status and resume it before publishing again.")
            expected = row.get("source_sha256")
            archived = events.get(row["src"], "archived") if events else None
            if archived and done_root and not path.exists() and exists:
                path = library_path(Path(done_root), row["src"])
            if expected and not matches(path, expected):
                raise ValueError(f"source fingerprint changed: {row['src']}")
            if not path.is_file():
                raise ValueError(f"source missing: {row['src']}")
            if action == "clean" and path.suffix.lower() in (".mobi", ".azw3") and tool is None:
                if events:
                    raise ValueError(f"Kindle tool unavailable for approved clean action: {row['src']}")
                row["action"] = "copy_only"
            operations.append((row, path, dst, exists))
    except (ValueError, OSError, RuntimeError) as exc:
        return [f"FAIL: {exc}"]
    from verify import verify_file

    for row, source_path, dst, existing in operations:
        src = row["src"]
        if dst is None:
            if events and not dry_run:
                events.add(src, "held", reason=row.get("reason", "Unreadable or unresolved source"))
            log.append(f"HELD {src}")
            continue
        if dry_run:
            log.append(f"OK {row['dst']} (dry run)")
            continue
        try:
            if events:
                intent = events.get(src, "publish_intent")
                discard_recorded_stage(events, src, "apply_stage", dst,
                                       (row.get("source_sha256"), intent and intent["output_sha256"]))
            if existing:
                if not events.get(src, "published"):
                    proof = events.get(src, "publish_intent")
                    events.add(src, "published", dst=row["dst"], source_sha256=proof["source_sha256"],
                               output_sha256=proof["output_sha256"])
                log.append(f"OK {row['dst']} (already published)")
                continue
            original_hash = row.get("source_sha256") or sha256_file(source_path)
            def started(record):
                if events:
                    events.add(src, "apply_stage", **record)

            def closed(stage_id):
                if events:
                    events.add(src, "apply_stage_closed", stage_id=stage_id)

            with staged_copy(source_path, dst, opened=started, closed=closed) as stage:
                staged = stage.path
                if sha256_file(staged) != original_hash:
                    raise ValueError("source changed during copy")
                if row["action"] == "clean":
                    if source_path.suffix.lower() in COMIC_FORMATS:
                        _write_comic(source_path, staged, row)
                    elif staged.suffix.lower() == ".pdf":
                        write_pdf_meta(staged, row)
                    elif staged.suffix.lower() == ".epub":
                        write_epub_meta(staged, row)
                    elif not write_kindle_meta(staged, row, tool):
                        raise ValueError("Kindle metadata tool went away")
                    # Tagging may replace the staged file. Register the final one.
                    stage.register()
                result = verify_file(source_path, staged, row, tool)
                if not result["ok"]:
                    raise ValueError("; ".join(result["problems"]))
                if not matches(source_path, original_hash):
                    raise ValueError("source changed during processing")
                final_hash = sha256_file(staged)
                if result["output_sha256"] != final_hash:
                    raise ValueError("staged output changed after verification")
                evidence = {"dst": row["dst"], "source_sha256": original_hash, "output_sha256": final_hash}
                if events:
                    events.add(src, "publish_intent", **evidence)
                if checked_target(output, row["dst"], portable=True) != dst:
                    raise ValueError("output path changed during processing")
                publish_new(staged, dst)
                if not matches(dst, final_hash):
                    raise ValueError("published file changed")
                if events:
                    events.add(src, "published", **evidence)
            status = {"review": "REVIEW", "duplicate": "DUPLICATE", "copy_only": "COPIED"}.get(row["action"], "OK")
            log.append(f"{status} {row['dst']}")
        except Exception as exc:
            if events:
                events.add(src, "apply_failed", dst=row["dst"], error=str(exc))
            log.append(f"FAIL {src}: {exc}")
    return log


def apply_run(directory, config, manifest, ebook_meta=None, dry_run=False):
    require_current(config)
    if dry_run:
        payload = prepare(directory, config, manifest)
        return apply_manifest(payload["entries"], config["source"], config["output"],
                              recorded_tool(config, ebook_meta), True, done_root=config["done"])
    payload, digest = approved_plan(directory, config, manifest)
    tool = recorded_tool(config, ebook_meta)
    with run_lock(directory):
        events = Events(directory, config["run_id"], digest)
        if config["schema_version"] >= 2:
            # An approval made under the earlier ISBN rule may not publish an unsupported ISBN.
            from proposal import isbn_decision_problem
            for row in payload["entries"]:
                if not events.get(row["src"], "published") and isbn_decision_problem(row):
                    raise ValueError(f"{row['src']}: ISBN {row['isbn']} has no supporting evidence or "
                                     "isbn_reason. Nothing was published. Start a new run whose manifest "
                                     "records isbn_reason or leaves isbn blank, then preview and approve it.")
        if not any(events.get(row["src"], "published") for row in payload["entries"]):
            from preview import visual_evidence
            if visual_evidence(directory, payload["entries"]) != payload["visual_evidence"]:
                raise ValueError("visual evidence changed after approval")
        planned = {row["src"] for row in payload["entries"]}
        observed = source_paths(config)
        if observed - planned:
            raise ValueError("new inputs appeared after inventory")
        for row in payload["entries"]:
            src = row["src"]
            if row["action"] != "hold" and src not in observed:
                archived = events.get(src, "archived")
                if not archived or not config["done"]:
                    raise ValueError(f"source missing: {src}")
            if row["action"] != "hold" and src in observed and not matches(
                    library_path(Path(config["source"]), src), row["source_sha256"]):
                raise ValueError(f"source fingerprint changed: {src}")
        if any(row["dst"] for row in payload["entries"]):
            claim_output(config["output"], config["run_id"], digest)
        return apply_manifest(payload["entries"], config["source"], config["output"], tool,
                              events=events, done_root=config["done"])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("manifest", type=Path)
    ap.add_argument("--source", type=Path)
    ap.add_argument("--output", type=Path)
    ap.add_argument("--run-dir", type=Path)
    ap.add_argument("--ebook-meta")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--log", type=Path)
    args = ap.parse_args(argv)
    try:
        directory = run_directory(args.run_dir, args.manifest)
        rows = load_json(args.manifest)
        target = None
        if directory:
            config = load_config(directory, source=args.source, output=args.output)
            if args.log:
                target = log_destination(args.log, "apply", (args.manifest,), directory=directory,
                                         config=config)
            log = apply_run(directory, config, rows, args.ebook_meta, args.dry_run)
        else:
            if not args.dry_run or not args.source or not args.output:
                raise ValueError("mutating apply requires an approved --run-dir. See preview.py --help.")
            if args.log:
                target = log_destination(args.log, "apply", (args.manifest,),
                                         roots=(args.source, args.output))
            log = apply_manifest(rows, args.source, args.output, args.ebook_meta, True)
        message = "\n".join(log) if log else "No ebooks to apply"
        if target:
            publish_locked(target, message)
        announce(message)
        return 1 if any(line.startswith(("FAIL", "HELD")) for line in log) else 0
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        announce(f"FAIL: {exc}", stream=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
