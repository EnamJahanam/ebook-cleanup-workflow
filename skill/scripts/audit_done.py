"""Second-pass audit: cross-check source, done and cleaned output folders for anything the first run missed."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from datetime import datetime, timezone
from archive_metadata import check_metadata
from reconcile import original_state
from verification_history import current_attempt, archive_proof
from run_state import require_current
from common import FORMATS, announce, iter_ebooks, load_json, save_json
from preflight import library_path
from report_output import json_destination, publish_locked
from run_state import (Events, approved_plan, load_config, matches, run_directory, run_formats, run_lock,
                       source_paths)
from verification_run import output_matches, report_index


def _ebooks_under(root: Path, exclude: tuple[Path, ...] = ()) -> set[str]:
    root = Path(root)
    if not root.exists():
        return set()
    excluded = [Path(e).resolve() for e in exclude]
    out = set()
    for p in root.rglob("*"):
        if not p.is_file() or p.suffix.lower() not in FORMATS:
            continue
        rp = p.resolve()
        if any(x == rp or x in rp.parents for x in excluded):
            continue
        out.add(p.relative_to(root).as_posix())
    return out


def _norm(p: str) -> str:
    return str(p).replace("\\", "/")


def audit(manifest: list[dict], verify_rows: list[dict], source_root: Path,
          done_root: Path, output_root: Path) -> dict:
    srcs = [_norm(e.get("src", "")) for e in manifest]
    dsts = [_norm(e.get("dst", "")) for e in manifest]
    ok = {_norm(r.get("src", "")): bool(r.get("ok")) for r in verify_rows}

    done_files = _ebooks_under(done_root)
    out_files = _ebooks_under(output_root)
    source_files = _ebooks_under(source_root, exclude=(done_root, output_root))

    result = {
        "missing_from_done": sorted(s for s in srcs if s not in done_files),
        "still_in_source": sorted(s for s in srcs if s in source_files),
        "outputs_missing": sorted(d for d in dsts if d not in out_files),
        "unverified": sorted(s for s in srcs if not ok.get(s, False)),
        "unprocessed_source": sorted(source_files - set(srcs)),
        "orphan_done": sorted(done_files - set(srcs)),
    }
    result["problems"] = [
        f"{key}: {len(result[key])}"
        for key in ("missing_from_done", "still_in_source", "outputs_missing",
                    "unverified", "unprocessed_source")
        if result[key]
    ]
    return result


def audit_run(directory, config, manifest, rows):
    require_current(config)
    payload, digest = approved_plan(directory, config, manifest)
    index = report_index(rows, payload, digest)
    source, output = Path(config["source"]), Path(config["output"])
    done = Path(config["done"]) if config["done"] else None
    with run_lock(directory):
        events = Events(directory, config["run_id"], digest)
        attempt = current_attempt(directory, events, rows)
        result = {key: [] for key in (
            "missing_from_done", "still_in_source", "outputs_missing", "unverified",
            "unprocessed_source", "orphan_done", "source_changed", "archive_changed",
            "output_changed", "unexpected_output", "held")
        }
        expected_output, expected_done = set(), set()
        present = source_paths(config)
        for name, row in index.items():
            src = library_path(source, name)
            fingerprint = row["source_sha256"]
            if row["dst"]:
                expected_output.add(row["dst"])
                dst = library_path(output, row["dst"], portable=True)
                if not dst.is_file():
                    result["outputs_missing"].append(row["dst"])
                elif not output_matches(row, events, output):
                    result["output_changed"].append(row["dst"])
            if not row["ok"]:
                held = row["action"] == "hold" and config["archive_mode"] == "retain"
                result["held" if held else "unverified"].append(name)
            state = original_state(row, config, events)
            if config["archive_mode"] == "archive" and row["action"] == "clean" and (
                    row["ok"] or events.get(name, "archive_intent")):
                expected_done.add(name)
                archived = library_path(done, name)
                archive_event = events.get(name, "archived")
                if not archived.is_file():
                    result["missing_from_done"].append(name)
                elif not archive_event or not matches(archived, fingerprint):
                    result["archive_changed"].append(name)
                else:
                    try:
                        archive_proof(directory, events, row, archive_event)
                        check_metadata(archived, archive_event["mtime_ns"])
                    except (OSError, ValueError):
                        result["archive_changed"].append(name)
                restored = events.get(name, "restored")
                if restored:
                    try:
                        if state != "restored":
                            raise ValueError("restored copy missing or changed")
                        check_metadata(src, archive_event["mtime_ns"])
                    except (OSError, ValueError):
                        result["source_changed"].append(name)
                elif src.exists() and not restored:
                    result["still_in_source"].append(name)
            elif state == "conflict" or (state == "held" and name not in present):
                # A held file with no fingerprint cannot be compared, but it must still be there.
                result["source_changed"].append(name)
        result["unprocessed_source"] = sorted(present - set(index))
        if output.is_dir():
            result["unexpected_output"] = sorted(
                {p.relative_to(output).as_posix() for p in iter_ebooks(output, formats=run_formats(config))}
                - expected_output
            )
        if done and done.is_dir():
            result["orphan_done"] = sorted(
                {p.relative_to(done).as_posix() for p in iter_ebooks(done, formats=run_formats(config))}
                - expected_done
            )
        result["problems"] = [f"{key}: {len(values)}" for key, values in result.items()
                              if values and key not in {"orphan_done", "held"}]
        now = datetime.now(timezone.utc).isoformat()
        last_pass = None
        if (directory / "audit.json").is_file():
            previous = load_json(directory / "audit.json")
            if previous.get("plan_sha256") == digest:
                last_pass = previous.get("last_passed_at")
        result.update(run_id=config["run_id"], plan_sha256=digest, audited_at=now,
                      last_passed_at=last_pass if result["problems"] else now,
                      event_sequence=events.sequence, attempt_id=attempt["attempt_id"],
                      verification_sha256=attempt["verification_sha256"])
        save_json(result, directory / "audit.json")
        return result


def finding_lines(result):
    return [f"{key}: {', '.join(value)}" for key, value in result.items()
            if isinstance(value, list) and value and key not in {"problems", "orphan_done"}]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("verify_report", type=Path)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--done", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--run-dir", type=Path)
    parser.add_argument("-o", "--report", type=Path)
    args = parser.parse_args(argv)
    try:
        directory = run_directory(args.run_dir, args.manifest)
        if not directory:
            raise ValueError("audit requires approved run evidence")
        config = load_config(directory, source=args.source, done=args.done, output=args.output)
        target = None
        if args.report and args.report.resolve() != directory / "audit.json":
            target = json_destination(args.report, "audit_done", (args.manifest, args.verify_report),
                                      directory=directory, config=config)
        if args.verify_report.resolve() != directory / "verify_report.json":
            raise ValueError("use the run's verify_report.json")
        result = audit_run(directory, config, load_json(args.manifest), load_json(args.verify_report))
        if target:
            publish_locked(target, json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
        for line in finding_lines(result):
            announce(line)
        announce("Audit failed" if result["problems"] else "Audit passed")
        return int(bool(result["problems"]))
    except (ValueError, OSError, KeyError, RuntimeError) as exc:
        announce(f"FAIL: {exc}", stream=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
