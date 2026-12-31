"""Archive originals only once their approved outputs have been verified."""
from __future__ import annotations

import argparse
import sys
from tempfile import mkdtemp
from pathlib import Path

from common import announce, load_json
from archive_metadata import capture_mtime, check_metadata
from preflight import library_path, checked_target, check_collisions
from reconcile import original_state
from report_output import log_destination, publish_locked
from run_state import require_current
from verification_history import archive_proof, current_attempt
from publish import discard_recorded_stage, publish_new, staged_copy, sync_directory
from run_state import Events, approved_plan, load_config, matches, run_directory, run_lock, source_paths
from verification_run import output_matches, report_index


def eligible(row, mode):
    return (mode == "archive" and row["action"] == "clean"
            and row["outcome"] == "verified" and row["ok"] is True and not row["problems"])


def archive_done(manifest, verify_rows, src_root, done_root, dry_run=False, *, directory=None):
    """Legacy callers may inspect a report. Mutation requires approved run evidence."""
    if directory is None:
        return ["FAIL: archive requires an approved run and fresh verification"] if not dry_run else [
            f"HELD {row.get('src', '')}: legacy report is ineligible" for row in manifest
        ]
    config = load_config(directory, source=src_root, done=done_root)
    return archive_run(directory, config, manifest, verify_rows, dry_run=dry_run)


def archive_run(directory, config, manifest, rows, *, dry_run=False):
    require_current(config)
    payload, digest = approved_plan(directory, config, manifest)
    index = report_index(rows, payload, digest)
    source, output = Path(config["source"]), Path(config["output"])
    mode = config["archive_mode"]
    done = Path(config["done"]) if config["done"] else None
    with run_lock(directory):
        events = Events(directory, config["run_id"], digest)
        attempt = current_attempt(directory, events, rows)
        extra = source_paths(config) - set(index)
        if extra:
            raise ValueError(f"new inputs appeared after inventory: {sorted(extra)}")
        operations = []
        for name, row in index.items():
            if row["action"] == "hold":
                if mode == "archive":
                    raise ValueError(f"{name} is on hold, so no original can be archived")
                if original_state(row, config, events) == "conflict":
                    raise ValueError(f"retained source changed: {name}")
                continue
            if not row["ok"] or row["problems"] or not output_matches(row, events, output):
                raise ValueError(f"current verification failed: {name}")
            src = library_path(source, name)
            fingerprint = row["source_sha256"]
            state = original_state(row, config, events)
            if not eligible(row, mode):
                if state != "retained":
                    raise ValueError(f"retained source changed: {name}")
                continue
            dst = checked_target(done, name)
            intent = events.get(name, "archive_intent")
            if state in {"archived", "restored"}:
                archive_proof(directory, events, row, intent)
                completed = events.get(name, "archived")
                if completed:
                    archive_proof(directory, events, row, completed)
                check_metadata(dst, intent["mtime_ns"])
                if state == "restored":
                    check_metadata(src, intent["mtime_ns"])
                retired = Path(intent["retirement"])
                if retired.exists() and (
                        retired.parent.parent != src.parent or
                        not retired.parent.name.startswith(".pdf-cleanup-retire-") or
                        retired.parent.is_symlink() or retired.resolve() != retired or
                        not matches(retired, fingerprint)):
                    raise ValueError(f"interrupted move requires manual recovery: {name}")
                if retired.exists():
                    check_metadata(retired, intent["mtime_ns"])
                operations.append((src, dst, row, state, intent["mtime_ns"]))
            elif state == "pending":
                operations.append((src, dst, row, state, capture_mtime(src)))
            else:
                raise ValueError(f"archive conflict for {name}. Inspect with recover.py status.")
        check_collisions([op[1] for op in operations])
        messages = []
        for src, dst, row, state, stamp in operations:
            name, fingerprint = row["src"], row["source_sha256"]
            if state == "restored":
                messages.append(f"RESTORED {name} (retained)")
                continue
            if not dry_run:
                discard_recorded_stage(events, name, "archive_stage", dst, (fingerprint,))
            if state == "archived":
                if not dry_run and not events.get(name, "archived"):
                    intent = events.get(name, "archive_intent")
                    retired = Path(intent["retirement"]) if intent.get("retirement") else None
                    if not matches(dst, fingerprint) or not output_matches(row, events, output):
                        raise ValueError(f"archive or output changed during recovery: {name}")
                    if retired and retired.exists():
                        if not matches(retired, fingerprint):
                            raise ValueError(f"retired original changed: {retired}")
                        check_metadata(dst, stamp)
                        check_metadata(retired, stamp)
                        retired.unlink()
                        retired.parent.rmdir()
                        sync_directory(src.parent)
                    events.add(name, "archived", source_sha256=fingerprint, mtime_ns=stamp,
                               attempt_id=intent["attempt_id"], verification_sha256=intent["verification_sha256"])
                messages.append(f"ARCHIVED {name} (already complete)")
                continue
            if not matches(src, fingerprint) or not output_matches(row, events, output):
                raise ValueError(f"source or output changed during archive: {name}")
            if dry_run:
                messages.append(f"MOVE {name} -> {dst}")
                continue
            def started(record):
                events.add(name, "archive_stage", **record)

            def closed(stage_id):
                events.add(name, "archive_stage_closed", stage_id=stage_id)

            check_metadata(src, stamp)
            proof = dict(source_sha256=fingerprint, mtime_ns=stamp, attempt_id=attempt["attempt_id"],
                         verification_sha256=attempt["verification_sha256"])
            with staged_copy(src, dst, opened=started, closed=closed, mtime_ns=stamp) as stage:
                staged = stage.path
                if not matches(staged, fingerprint):
                    raise ValueError(f"archive copy mismatch: {name}")
                retire_dir = Path(mkdtemp(prefix=".pdf-cleanup-retire-", dir=src.parent))
                retired = retire_dir / "original"
                events.add(name, "archive_intent", retirement=str(retired), **proof)
                if checked_target(done, name) != dst:
                    raise ValueError(f"archive path changed: {name}")
                publish_new(staged, dst)
                if not matches(dst, fingerprint) or not output_matches(row, events, output):
                    raise ValueError(f"archive or output changed: {name}")
                if library_path(source, name) != src or not matches(src, fingerprint):
                    raise ValueError(f"source changed. Both copies retained: {name}")
                # Move the directory entry to a private path before unlinking it.
                # A file swapped between the check and rename is preserved there.
                check_metadata(src, stamp)
                check_metadata(dst, stamp)
                src.rename(retired)
                sync_directory(src.parent)
                if not matches(retired, fingerprint) or not matches(dst, fingerprint):
                    raise ValueError(f"source or archive changed. Original retained at {retired}")
                check_metadata(dst, stamp)
                check_metadata(retired, stamp)
                retired.unlink()
                retire_dir.rmdir()
                sync_directory(src.parent)
                events.add(name, "archived", **proof)
                messages.append(f"ARCHIVED {name}")
        return messages


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("verify_report", type=Path)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--done", type=Path)
    parser.add_argument("--run-dir", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--log", type=Path)
    args = parser.parse_args(argv)
    try:
        directory = run_directory(args.run_dir, args.manifest)
        manifest = load_json(args.manifest)
        target = None
        if not directory:
            if args.log:
                target = log_destination(args.log, "archive_done", (args.manifest, args.verify_report),
                                         roots=(args.source, args.done))
            lines = archive_done(manifest, [], args.source, args.done, args.dry_run)
        else:
            config = load_config(directory, source=args.source, done=args.done)
            if args.log:
                target = log_destination(args.log, "archive_done", (args.manifest, args.verify_report),
                                         directory=directory, config=config)
            if args.verify_report.resolve() != directory / "verify_report.json":
                raise ValueError("use the run's verify_report.json")
            lines = archive_run(directory, config, manifest, load_json(args.verify_report),
                                dry_run=args.dry_run)
        message = "\n".join(lines) or "No originals eligible for archive"
        if target:
            publish_locked(target, message)
        announce(message)
        return int(any(line.startswith("FAIL") for line in lines))
    except (ValueError, OSError, RuntimeError, KeyError) as exc:
        announce(f"FAIL: {exc}", stream=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
