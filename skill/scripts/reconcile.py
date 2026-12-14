"""Read-only decisions shared by archive, recovery and audit."""
from pathlib import Path

from preflight import library_path
from run_state import matches


def original_state(row, config, events):
    name, expected = row["src"], row["source_sha256"]
    src = library_path(Path(config["source"]), name)
    if not expected:
        return "held" if row["action"] == "hold" else "conflict"
    source_ok = matches(src, expected)
    if config["archive_mode"] != "archive" or row["action"] != "clean":
        return "retained" if source_ok else "conflict"
    done = library_path(Path(config["done"]), name)
    intent = events.get(name, "archive_intent")
    completed = events.get(name, "archived")
    restored = events.get(name, "restored")
    if not done.exists():
        if completed or restored or not source_ok:
            return "conflict"
        return "pending"
    if (not intent or intent["source_sha256"] != expected or not matches(done, expected)
            or (completed and completed["source_sha256"] != expected)):
        return "conflict"
    if restored:
        if not completed or not source_ok or restored["source_sha256"] != expected:
            return "conflict"
        return "restored"
    if not src.exists():
        return "archived"
    if source_ok:
        if completed and events.get(name, "restore_intent"):
            return "restore_pending"
        return "both_present"
    return "conflict"
