"""Committed verification attempts. The event is authoritative, the CLI file is a projection."""
from datetime import datetime, timezone
from uuid import uuid4

from common import load_json, save_json
from preflight import library_path
from run_state import plan_digest, save_once


def commit_attempt(directory, events, rows):
    attempt = uuid4().hex
    record = {"attempt_id": attempt, "run_id": events.run_id, "plan_sha256": events.digest,
              "checked_at": datetime.now(timezone.utc).isoformat(), "rows": rows}
    save_once(record, library_path(directory, f"verifications/{attempt}.json"))
    events.add("", "verification_completed", attempt_id=attempt,
               verification_sha256=plan_digest(record))
    save_json(rows, directory / "verify_report.json")


def snapshot(directory, events, reference):
    """Check both the durable attempt and the event that committed its hash."""
    attempt = reference.get("attempt_id") if reference else None
    event = events.attempts.get(attempt)
    if not event or event["verification_sha256"] != reference.get("verification_sha256"):
        raise ValueError("missing or inconsistent verification evidence")
    if attempt not in events.snapshots:
        record = load_json(library_path(directory, f"verifications/{attempt}.json"))
        if (record["attempt_id"] != attempt or record["run_id"] != events.run_id
                or record["plan_sha256"] != events.digest
                or plan_digest(record) != event["verification_sha256"]):
            raise ValueError("damaged verification attempt")
        events.snapshots[attempt] = {row["src"]: row for row in record["rows"]}
    return events.snapshots[attempt]


def current_attempt(directory, events, rows):
    ref = events.get("", "verification_completed")
    expected = list(snapshot(directory, events, ref).values())
    canonical = library_path(directory, "verify_report.json")
    if not canonical.is_file() or plan_digest(load_json(canonical)) != plan_digest(expected):
        raise ValueError(f'Verification view is stale. Run recover.py rebuild-report --run-dir "{directory}"')
    if plan_digest(rows) != plan_digest(expected):
        raise ValueError("verification differs from the committed attempt")
    return ref


def rebuild_report(directory, events):
    rows = list(snapshot(directory, events, events.get("", "verification_completed")).values())
    target = library_path(directory, "verify_report.json")
    if target.exists():
        # Preserve any edits, including malformed JSON, before refreshing the view.
        backup = library_path(directory, f"verifications/previous-{uuid4().hex}.json")
        with backup.open("xb") as stream:
            stream.write(target.read_bytes())
    save_json(rows, target)


def archived_publication(events, name, proof, attempt_id):
    """The publication that the archive's own verification read back.

    New rows name it by sequence. Older schema 2 rows mean the last publication
    before that verification. Never search further back for a better match.
    """
    checked_at = events.attempt_sequence.get(attempt_id)
    if checked_at is None:
        return None
    if "publication_sequence" in proof:
        at = proof["publication_sequence"]
        if type(at) is not int or at >= checked_at:
            return None
        return events.publication(name, at=at)[1]
    return events.publication(name, before=checked_at)[1]


def archive_proof(directory, events, planned, event):
    """Prove an archive against the publication its verification read back.

    A later failed check or a later publication cannot revoke a prior archive's
    provenance. Current output health is checked separately against the newest
    publication.
    """
    name = planned["src"]
    proof = snapshot(directory, events, event).get(name)
    published = archived_publication(events, name, proof, event.get("attempt_id")) if proof else None
    if (not proof or not published or proof["action"] != "clean"
            or proof.get("run_id") != events.run_id or proof.get("plan_sha256") != events.digest
            or proof["outcome"] != "verified" or proof["ok"] is not True or proof["problems"]
            or proof["dst"] != planned["dst"] or published["dst"] != planned["dst"]
            or proof["output_sha256"] != published["output_sha256"]
            or published["source_sha256"] != planned["source_sha256"]
            or proof["source_sha256"] != planned["source_sha256"]
            or event["source_sha256"] != planned["source_sha256"]):
        raise ValueError(f"unproven archive: {name}")
