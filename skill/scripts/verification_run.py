"""Bind independent file readback to an approved run and published outputs."""
from __future__ import annotations

import re
from pathlib import Path

from common import sha256_file
from verification_history import commit_attempt, archive_proof
from preflight import library_path
from run_state import Events, approved_plan, matches, recorded_tool, run_lock, source_paths, require_current


def verify_run(directory, config, manifest):
    from verify import verify_file

    require_current(config)
    payload, digest = approved_plan(directory, config, manifest)
    source, output = Path(config["source"]), Path(config["output"])
    tool = recorded_tool(config)
    rows = []
    with run_lock(directory):
        events = Events(directory, config["run_id"], digest)
        unexpected = source_paths(config) - {row["src"] for row in payload["entries"]}
        if unexpected:
            raise ValueError(f"new inputs appeared after inventory: {sorted(unexpected)}")
        for row in payload["entries"]:
            name = row["src"]
            src = library_path(source, name)
            dst = library_path(output, row["dst"], portable=True) if row["dst"] else None
            published = events.get(name, "published")
            archived = events.get(name, "archived") or events.get(name, "archive_intent")
            if archived and not src.exists():
                archive_proof(directory, events, row, archived)
                src = library_path(Path(config["done"]), name)
            expected_source = row["source_sha256"]
            expected_output = published["output_sha256"] if published else None
            checked = {"ok": False, "outcome": "failed", "problems": [],
                       "observed_before": {}, "observed_after": {}, "field_status": {}}
            # source_sha256 and output_sha256 stay the expected values; observed_* are what this check read.
            errors = []
            observed = {} if row["action"] == "hold" else observe(src, dst, errors)
            if row["action"] == "hold":
                checked.update(outcome="held", problems=[row.get("reason") or "Unresolved source"])
            elif not published or published["dst"] != row["dst"] or published["source_sha256"] != expected_source:
                checked["problems"].append("missing matching publication evidence")
            elif (observed["observed_source_sha256"], observed["observed_output_sha256"]) != (
                    expected_source, expected_output):
                checked["problems"].append("source or output fingerprint differs from publication")
            else:
                checked.update(verify_file(src, dst, row, tool))
                later = observe(src, dst, errors)
                if later != observed:
                    checked.update(ok=False, outcome="failed", problems=["file changed during verification"],
                                   readback_change={"before": observed, "after": later})
            result = dict(checked, run_id=config["run_id"], plan_sha256=digest, src=name,
                          dst=row["dst"], action=row["action"], source_sha256=expected_source,
                          output_sha256=expected_output, reason=row.get("reason", ""),
                          observed_source_sha256=observed.get("observed_source_sha256"),
                          observed_output_sha256=observed.get("observed_output_sha256"),
                          observation_errors=errors)
            if checked["ok"] and published:
                # Bind this check to the exact publication it read back.
                result["publication_sequence"] = events.publication(name)[0]
            rows.append(result)
        report_index(rows, payload, digest)
        commit_attempt(directory, events, rows)
    return rows


def _hash_of(label, path, errors):
    """The file's SHA-256, or None with a path-specific error when it cannot be read."""
    if path is None:
        return None
    try:
        if path.is_symlink() or not path.is_file():
            errors.append(f"{label} missing or not an ordinary file: {path}")
            return None
        return sha256_file(path)
    except OSError as exc:
        errors.append(f"{label} could not be read: {path}: {exc.strerror or exc}")
        return None


def observe(src, dst, errors):
    # Both sides are always read, so a changed source never hides a changed output.
    return {"observed_source_sha256": _hash_of("source", src, errors),
            "observed_output_sha256": _hash_of("output", dst, errors)}


def report_index(rows, payload, digest):
    expected = {row["src"]: row for row in payload["entries"]}
    config = payload["config"]
    if not isinstance(rows, list):
        raise ValueError("verification report must be an array")
    indexed = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("invalid verification row")
        name = row.get("src")
        planned = expected.get(name) if isinstance(name, str) else None
        if (not planned or name in indexed or row.get("plan_sha256") != digest
                or row.get("run_id") != config["run_id"] or type(row.get("ok")) is not bool
                or not isinstance(row.get("problems"), list)
                or any(row.get(key) != planned[key] for key in ("dst", "action", "source_sha256"))):
            raise ValueError(f"stale, duplicate or mismatched verification row: {name!r}")
        success = {"clean": "verified", "copy_only": "copied", "review": "review",
                   "duplicate": "duplicate"}
        action = planned["action"]
        expected_outcome = (success.get(action) if row["ok"] else
                            "held" if action == "hold" else "failed")
        if (not expected_outcome or row.get("outcome") != expected_outcome
                or bool(row["problems"]) == row["ok"]
                or any(not isinstance(p, str) or not p.strip() for p in row["problems"])
                or any(not isinstance(row.get(field), dict)
                       for field in ("observed_before", "observed_after", "field_status"))
                or (row["ok"] and not row.get("output_sha256"))
                # Rows written before R11 have no observations; newer ones must be well formed.
                or any(key in row and row[key] is not None
                       and not (isinstance(row[key], str) and re.fullmatch("[0-9a-f]{64}", row[key]))
                       for key in ("observed_source_sha256", "observed_output_sha256"))
                or ("observation_errors" in row and (not isinstance(row["observation_errors"], list) or any(
                    not isinstance(e, str) or not e.strip() for e in row["observation_errors"])))):
            raise ValueError(f"inconsistent verification result: {name}")
        indexed[name] = row
    if indexed.keys() != expected.keys():
        raise ValueError("verification report does not cover the approved manifest")
    return indexed


def output_matches(row, events, output):
    event = events.get(row["src"], "published")
    return (event and event["dst"] == row["dst"] and
            event["source_sha256"] == row["source_sha256"] and
            event["output_sha256"] == row.get("output_sha256") and
            matches(library_path(output, row["dst"], portable=True), event["output_sha256"]))
