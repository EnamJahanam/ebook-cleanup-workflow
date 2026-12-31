"""Persist an approved run and its operation evidence."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from importlib.metadata import version
from uuid import uuid4
from pathlib import Path
from tempfile import TemporaryDirectory

from common import BOOK_FORMATS, FORMATS, iter_ebooks, load_json, save_json, sha256_file
from preflight import resolved_roots, validate_batch
from publish import publish_new

SCHEMA_VERSION = 2


def require_current(config):
    if config["schema_version"] != SCHEMA_VERSION:
        raise ValueError("Historical run. Use status or restore, or inventory and approve a new run.")


def plan_digest(payload):
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False,
                         allow_nan=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def initialize(directory, source, output, done, mode, ebook_meta=None):
    directory = Path(directory).resolve()
    source, output, done = resolved_roots(source, output, done, directory)
    if mode == "archive" and done is None:
        raise ValueError("archive mode requires an archive directory")
    config = {"schema_version": SCHEMA_VERSION, "run_id": uuid4().hex,
              "source": str(source), "output": str(output),
              "done": str(done) if done else None, "archive_mode": mode,
              "ebook_meta": ebook_meta, "formats": sorted(FORMATS),
              "ebook_meta_sha256": sha256_file(Path(ebook_meta)) if ebook_meta else None,
              "tool_versions": {"python": sys.version.split()[0],
                                **{name: version(name) for name in ("PyMuPDF", "pikepdf", "lxml")}}}
    directory.mkdir(parents=True, exist_ok=False)
    save_json(config, directory / "run.json")
    return config


def run_directory(explicit, manifest):
    if explicit:
        return Path(explicit).resolve()
    parent = Path(manifest).resolve().parent
    return parent if (parent / "run.json").is_file() else None


def load_config(directory, **overrides):
    config = load_json(directory / "run.json")
    if config.get("schema_version") not in (1, SCHEMA_VERSION) or not re.fullmatch(r"[a-f0-9]{32}", config.get("run_id", "")):
        raise ValueError("unrecognized run configuration")
    formats = config.get("formats", [])
    if not isinstance(formats, list) or not all(isinstance(value, str) and value in FORMATS for value in formats):
        raise ValueError("unrecognized run configuration")
    roots = resolved_roots(config["source"], config["output"], config["done"], directory)
    for recorded, resolved in zip((config["source"], config["output"], config["done"]), roots):
        if recorded and Path(recorded) != resolved:
            raise ValueError(f"saved library root now resolves elsewhere: {recorded}")
    if config.get("archive_mode") not in {"archive", "retain"}:
        raise ValueError("invalid archive mode")
    for key, value in overrides.items():
        if value is not None and str(Path(value).resolve()) != config[key]:
            raise ValueError(f"{key} does not match the run directory")
    return config


def prepare(directory, config, manifest, *, require_sources=True, check_writable=True, historical=False):
    # historical only rebuilds a payload an approval digest already binds; new decisions use the strict rules.
    rows = validate_batch(manifest, config["source"], config["output"],
                          require_sources=require_sources, done_root=config["done"],
                          check_writable=check_writable)
    inventory = load_json(directory / "inventory.json")
    items = {item["path"].replace("\\", "/"): item for item in inventory}
    if len(items) != len(inventory) or set(items) != {row["src"] for row in rows}:
        raise ValueError("manifest must account for each inventoried source exactly once")
    for row in rows:
        observed = items[row["src"]].get("sha256")
        if row.get("source_sha256") not in (None, "", observed):
            raise ValueError(f"source fingerprint disagrees with inventory: {row['src']}")
        if observed is not None and (not isinstance(observed, str) or not re.fullmatch(r"[a-f0-9]{64}", observed)):
            raise ValueError(f"invalid source fingerprint: {row['src']}")
        if not observed and row["action"] != "hold":
            raise ValueError(f"unreadable source must be held: {row['src']}")
        row["source_sha256"] = observed
        if config["schema_version"] >= 2:
            from proposal import prepare_row
            try:
                prepare_row(row, items[row["src"]], historical=historical)
            except ValueError as exc:
                raise ValueError(f"{row['src']}: {exc}") from exc
        if row["action"] == "clean" and Path(row["src"]).suffix.lower() in {".mobi", ".azw3"}:
            if config.get("ebook_meta") is None:
                row.update(action="copy_only", reason="Calibre unavailable at inventory")
    return {"config": config, "entries": sorted(rows, key=lambda row: row["src"])}


def approved_plan(directory, config, manifest):
    approval = load_json(directory / "approved.json")
    payload = prepare(directory, config, manifest, require_sources=False, check_writable=False,
                      historical=True)
    if config["schema_version"] >= 2:
        payload["visual_evidence"] = approval["payload"]["visual_evidence"]
        from render_pages import validate_descriptors
        validate_descriptors(payload["visual_evidence"], payload["entries"], load_json(directory / "inventory.json"))
        if not isinstance(payload["visual_evidence"], list):
            raise ValueError("invalid visual evidence")
        # A plan approved before the title check has no title_checks and still rebuilds to its digest.
        if "title_checks" in approval["payload"]:
            payload["title_checks"] = approval["payload"]["title_checks"]
        # Recomputed, not copied: a change in what will be written to a comic archive changes the plan.
        from comic_info import comic_archives
        items = {item["path"].replace("\\", "/"): item for item in load_json(directory / "inventory.json")}
        comics = comic_archives(payload["entries"], items)
        if comics:
            payload["comic_archives"] = comics
    if approval["digest"] != plan_digest(payload) or approval["payload"] != payload:
        raise ValueError("plan changed. Generate a fresh preview and record approval.")
    return payload, approval["digest"]


def claim_output(output, run_id, digest):
    """Give one approved run ownership of its dedicated output directory."""
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    marker = output / ".pdf-cleanup-owner"
    expected = {"run_id": run_id, "plan_sha256": digest}
    if not marker.exists():
        if any(output.iterdir()):
            raise ValueError("choose an empty dedicated output directory")
        with TemporaryDirectory(prefix=".pdf-cleanup-claim-", dir=output.parent) as folder:
            claim = Path(folder) / "owner.json"
            save_json(expected, claim)
            try:
                publish_new(claim, marker)
            except FileExistsError:
                pass
    if marker.is_symlink() or load_json(marker) != expected:
        raise ValueError("output directory is owned by a different cleanup")



def recorded_tool(config, explicit=None):
    from metadata import resolve_ebook_meta

    expected = config.get("ebook_meta")
    tool = resolve_ebook_meta(explicit or expected) if explicit or expected else None
    if tool != expected or (tool and sha256_file(Path(tool)) != config["ebook_meta_sha256"]):
        raise ValueError("Calibre differs from inventory. Start a new run.")
    return tool


def run_formats(config):
    # A run recorded before comic archives were listed has no formats key and lists books only.
    return frozenset(config["formats"]) if "formats" in config else BOOK_FORMATS


def source_paths(config):
    source = Path(config["source"])
    excluded = (Path(config["done"]),) if config["done"] else ()
    return {p.relative_to(source).as_posix() for p in iter_ebooks(source, excluded, run_formats(config))}


def matches(path, digest):
    return bool(digest and path.is_file() and not path.is_symlink() and sha256_file(path) == digest)


_locks = threading.local()


@contextmanager
def run_lock(directory):
    """Allow a single synchronous resume operation to call already locked steps."""
    key = (os.getpid(), Path(directory).resolve())
    if not hasattr(_locks, "owned"):
        _locks.owned = set()
    if key in _locks.owned:
        yield
        return
    with (directory / ".lock").open("a+b") as stream:
        stream.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        _locks.owned.add(key)
        try:
            yield
        finally:
            _locks.owned.remove(key)


def save_once(record, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".record-", dir=path.parent) as folder:
        staged = Path(folder) / "record.json"
        save_json(record, staged)
        publish_new(staged, path)


class Events:
    """Read immutable events and append only while the run lock is held."""

    def __init__(self, directory, run_id, digest):
        self.directory = directory / "events"
        self.run_id, self.digest = run_id, digest
        self.records = {}
        self.sequence = 0
        self.attempts = {}
        self.snapshots = {}
        # Ordered indexes kept apart from the hashed event dictionaries.
        self.publications = {}  # src -> [(sequence, published event), ...]
        self.attempt_sequence = {}  # attempt_id -> sequence of verification_completed
        if self.directory.is_symlink() or self.directory.resolve() != self.directory.absolute():
            raise ValueError("linked event directory")
        for path in sorted(self.directory.glob("*.json")):
            if path.is_symlink() or path.name != f"{self.sequence+1:012d}.json":
                raise ValueError("invalid or missing event sequence")
            event = load_json(path)
            if event["run_id"] != run_id or event["plan_sha256"] != digest:
                raise ValueError("run history belongs to a different approved plan")
            self._check(event)
            self.sequence = int(path.stem)
            self._index(event)

    def _check(self, event):
        """Refuse an event that contradicts the history. Changes nothing."""
        op, src = event["operation"], event["src"]
        if op == "verification_completed":
            attempt = event["attempt_id"]
            if src or not re.fullmatch("[0-9a-f]{32}", attempt) or attempt in self.attempts:
                raise ValueError("invalid or reused verification attempt")
        if op in {"archive_intent", "archived"} and "attempt_id" in event:
            proof = self.attempts.get(event["attempt_id"])
            if not proof or proof["verification_sha256"] != event.get("verification_sha256"):
                raise ValueError(f"archive refers to uncommitted verification: {src}")
        if op == "archived":
            intent = self.get(src, "archive_intent")
            if not intent or any(intent.get(field) != event.get(field) for field in
                                 ("source_sha256", "attempt_id", "verification_sha256", "mtime_ns")):
                raise ValueError(f"archive completion differs from intent: {src}")
        if op == "restored" and (not self.get(src, "archived") or not self.get(src, "restore_intent")):
            raise ValueError(f"restore completion lacks intent: {src}")

    def _index(self, event):
        op, src = event["operation"], event["src"]
        if op == "verification_completed":
            self.attempts[event["attempt_id"]] = event
            self.attempt_sequence[event["attempt_id"]] = self.sequence
        if op == "published":
            self.publications.setdefault(src, []).append((self.sequence, event))
        self.records[src, op] = event

    def get(self, source, operation):
        return self.records.get((source, operation))

    def publication(self, source, *, at=None, before=None):
        """Return (sequence, event) for the publication at a sequence, or the last one before it."""
        found = [(seq, event) for seq, event in self.publications.get(source, ())
                 if (at is None or seq == at) and (before is None or seq < before)]
        return found[-1] if found else (None, None)

    def add(self, source, operation, **data):
        event = dict(data, run_id=self.run_id, plan_sha256=self.digest, src=source,
                     operation=operation, timestamp=datetime.now(timezone.utc).isoformat())
        self._check(event)
        path = self.directory / f"{self.sequence + 1:012d}.json"
        try:
            save_once(event, path)
        except BaseException:
            # The run lock is held, so a file with this number is this event, saved before the interruption.
            if path.exists():
                self.sequence += 1
                self._index(event)
            raise
        self.sequence += 1
        self._index(event)
        return event
