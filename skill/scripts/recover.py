"""Inspect, resume or restore a recorded cleanup."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from apply import apply_run
from archive_done import archive_run
from archive_metadata import capture_mtime, check_metadata
from common import announce, load_json
from preflight import library_path, checked_target
from reconcile import original_state
from run_state import require_current
from publish import discard_recorded_stage, publish_new, staged_copy
from run_state import Events, approved_plan, load_config, matches, run_lock, source_paths
from verification_run import verify_run
from verification_history import archive_proof, rebuild_report


def archive_state(expected, source, archived):
    if not expected:
        return "conflict"
    if archived == expected and source == expected:
        return "both_present"
    if archived == expected and source is None:
        return "archived"
    if source == expected and archived is None:
        return "pending"
    return "conflict"


def status(directory, config, manifest):
    payload, digest = approved_plan(directory, config, manifest)
    events = Events(directory, config["run_id"], digest)
    for extra in sorted(source_paths(config) - {r["src"] for r in payload["entries"]}):
        yield "conflict", f"unplanned source: {extra}"
    for row in payload["entries"]:
        src, dst = row["src"], row["dst"]
        state = original_state(row, config, events)
        output = library_path(Path(config["output"]), dst, portable=True) if dst else None
        intent = events.get(src, "archive_intent")
        if config["schema_version"] == 1 and intent and not events.get(src, "archived"):
            yield "conflict", (f"{src} legacy interruption. Inspect {config['source']}/{src}, "
                               f"{intent.get('retirement')} and {config['done']}/{src}. "
                               f"Expected SHA-256 {row['source_sha256']}")
            continue
        if state in {"conflict", "both_present", "held"}:
            yield state, src
            continue
        if state in {"archived", "restored", "restore_pending"} and config["schema_version"] >= 2:
            proof = events.get(src, "archived") or intent
            archive_proof(directory, events, row, proof)
            check_metadata(library_path(Path(config["done"]), src), proof["mtime_ns"])
            if state != "archived":
                check_metadata(library_path(Path(config["source"]), src), proof["mtime_ns"])
        published = events.get(src, "published")
        proof = published or events.get(src, "publish_intent")
        if not output:
            state = "held"
        elif not output.exists():
            state = "conflict" if published else "pending"
        elif not proof or not matches(output, proof["output_sha256"]):
            state = "conflict"
        elif state in {"retained", "pending"}:
            state = "published"
        yield state, src


def restore(directory, config, manifest, names=(), execute=False):
    payload, digest = approved_plan(directory, config, manifest)
    index = {row["src"]: row for row in payload["entries"]}
    with run_lock(directory):
        events = Events(directory, config["run_id"], digest)
        planned = list(names) or [name for name in index if events.get(name, "archived")]
        operations, messages = [], []
        for name in dict.fromkeys(planned):
            row = index.get(name)
            archived = events.get(name, "archived")
            if not row or row["action"] != "clean" or config["archive_mode"] != "archive" or not archived:
                raise ValueError(f"no recorded archive for {name}")
            origin = checked_target(Path(config["source"]), name)
            done = library_path(Path(config["done"]), name)
            fingerprint = row["source_sha256"]
            if not matches(done, fingerprint) or archived["source_sha256"] != fingerprint:
                raise ValueError(f"archived file changed: {name}")
            if config["schema_version"] == 1:
                stamp = capture_mtime(done)
            else:
                archive_proof(directory, events, row, archived)
                stamp = archived["mtime_ns"]
                check_metadata(done, stamp)
            if origin.exists():
                intent = events.get(name, "restore_intent")
                if intent and intent["source_sha256"] == fingerprint and matches(origin, fingerprint):
                    check_metadata(origin, stamp)
                    operations.append((name, origin, done, fingerprint, stamp, True))
                    continue
                raise ValueError(f"restore would replace an existing file: {name}")
            operations.append((name, origin, done, fingerprint, stamp, False))
        for name, origin, done, fingerprint, stamp, existing in operations:
            if existing:
                if execute:
                    if not matches(origin, fingerprint) or not matches(done, fingerprint):
                        raise ValueError(f"restore conflict: {name}")
                    discard_recorded_stage(events, name, "restore_stage", origin, (fingerprint,))
                    if not events.get(name, "restored"):
                        events.add(name, "restored", source_sha256=fingerprint)
                messages.append(f"RESTORED {name} (already complete)")
                continue
            if not execute:
                messages.append(f"WOULD RESTORE {name}")
                continue
            discard_recorded_stage(events, name, "restore_stage", origin, (fingerprint,))

            def started(record):
                events.add(name, "restore_stage", **record)

            def closed(stage_id):
                events.add(name, "restore_stage_closed", stage_id=stage_id)

            check_metadata(done, stamp)
            with staged_copy(done, origin, opened=started, closed=closed, mtime_ns=stamp) as stage:
                staged = stage.path
                if not matches(staged, fingerprint):
                    raise ValueError(f"archive changed during restore: {name}")
                events.add(name, "restore_intent", source_sha256=fingerprint)
                if checked_target(Path(config["source"]), name) != origin:
                    raise ValueError(f"restore path changed: {name}")
                check_metadata(done, stamp)
                if not matches(done, fingerprint):
                    raise ValueError(f"archive changed before restore: {name}")
                publish_new(staged, origin)
                check_metadata(origin, stamp)
                if not matches(origin, fingerprint) or not matches(done, fingerprint):
                    raise ValueError(f"restored or archived bytes changed: {name}")
                events.add(name, "restored", source_sha256=fingerprint)
            messages.append(f"RESTORED {name}")
        return messages


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("status", "resume", "restore", "rebuild-report"))
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--src", action="append", default=[])
    parser.add_argument("--execute", action="store_true", help="apply the restoration")
    args = parser.parse_args(argv)
    directory = args.run_dir.resolve()
    try:
        config = load_config(directory)
        manifest = load_json(directory / "manifest.json")
        if args.operation == "restore":
            messages = restore(directory, config, manifest, args.src, args.execute)
        elif args.operation == "status":
            messages = [f"{state.upper()} {name}" for state, name in status(directory, config, manifest)]
        elif args.operation == "rebuild-report":
            require_current(config)
            with run_lock(directory):
                _, digest = approved_plan(directory, config, manifest)
                rebuild_report(directory, Events(directory, config["run_id"], digest))
            messages = ["Restored the latest committed verification report"]
        else:
            require_current(config)
            with run_lock(directory):
                return resume(directory, config, manifest)
        announce("\n".join(messages) or "No files")
        return int(any(line.startswith(("CONFLICT", "BOTH_PRESENT")) for line in messages))
    except (ValueError, OSError, KeyError, RuntimeError, TypeError) as exc:
        announce(f"FAIL: {exc}", stream=sys.stderr)
        return 1


def resume(directory, config, manifest):
    states = list(status(directory, config, manifest))
    if any(state in {"both_present", "conflict"} for state, _ in states):
        raise ValueError("conflicting files retained. Inspect with recover.py status.")
    pending = [src for state, src in states if state in {"restore_pending", "restored"}]
    if pending:
        restore(directory, config, manifest, pending, execute=True)
    if pending or any(state in {"archived", "restored"} for state, _ in states):
        # An interrupted archive already has a complete independent verification report.
        messages = archive_run(directory, config, manifest, load_json(directory / "verify_report.json"))
    else:
        messages = apply_run(directory, config, manifest)
        if any(line.startswith("FAIL") for line in messages):
            announce("\n".join(messages))
            return 1
        rows = verify_run(directory, config, manifest)
        if any(not row["ok"] and row["outcome"] != "held" for row in rows):
            raise ValueError("verification failed. See verify_report.json")
        messages += archive_run(directory, config, manifest, rows)
    from audit_done import audit_run, finding_lines
    result = audit_run(directory, config, manifest, load_json(directory / "verify_report.json"))
    messages += finding_lines(result) + ["Audit failed" if result["problems"] else "Audit passed"]
    announce("\n".join(messages))
    return int(bool(result["problems"]))


if __name__ == "__main__":
    raise SystemExit(main())
