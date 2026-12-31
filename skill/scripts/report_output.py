"""Validate output destinations and publish only fresh or owned replacements.

Reports, the preview page, logs and alternate verification or audit output all
use the same checks: suffix, linked components on the lexical path, library
roots, aliases of input evidence and membership in another run.
"""
from __future__ import annotations

import hashlib
import os
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from common import load_json, save_json, sha256_file
from preflight import check_components, checked_target, require_record_path
from publish import publish_new, sync_directory
from run_state import load_config, run_directory, run_lock

PREVIEW_PAGE = ("reports", "preview.html")
REPORT_PRODUCER = "report"  # Receipts written before producers were recorded belong to reports.


def run_inputs(directory, *extra):
    """Every record at the run root, plus any explicitly named inputs."""
    return tuple(extra) + (tuple(sorted(directory.glob("*.json"))) if directory else ())


def checked_record_path(path, suffix, inputs, roots, directory=None):
    lexical = Path(os.path.abspath(path))
    if lexical.suffix.lower() != suffix or any(":" in p for p in lexical.parts if p != lexical.anchor):
        raise ValueError(f"expected a {suffix} path: {path}")
    check_components(lexical)
    target = require_record_path(lexical, *roots)
    if target.suffix.lower() != suffix:
        raise ValueError(f"expected a {suffix} path: {path}")
    for source in inputs:
        source = Path(source)
        if target == source.resolve() or (target.exists() and source.exists() and target.samefile(source)):
            raise ValueError(f"output would replace input evidence: {source}")
    for parent in target.parents:
        if (parent / "run.json").is_file() and parent != directory:
            raise ValueError(f"path belongs to another run: {parent}")
    return target


def file_identity(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    return info.st_dev, info.st_ino, sha256_file(path)


def _key(text):
    return hashlib.sha256(os.fsencode(text)).hexdigest()


def receipt_name(directory, target):
    return "/".join(os.path.normcase(part) for part in target.relative_to(directory).parts)


def receipt_path(directory, target):
    return checked_target(directory, f"report_history/{_key(receipt_name(directory, target))}.json")


def receipt(directory, target, run_id, producer, inputs):
    """Return the receipt path for target and the digest it vouches for, if owned by producer."""
    name = receipt_name(directory, target)
    path = receipt_path(directory, target)
    legacy = os.path.normcase(target.name)
    if not path.exists() and target.parent == directory / "reports":
        # Receipts from earlier versions were keyed by file name inside reports/.
        older = checked_target(directory, f"report_history/{_key(legacy)}.json")
        if older.exists():
            path, name = older, legacy
    if not path.exists():
        return path, None
    record = load_json(path)
    if (not isinstance(record, dict) or record.get("name") != name
            or record.get("run_id") != run_id
            or set(record) - {"producer"} != {"name", "run_id", "sha256"}
            or any(Path(source).exists() and path.samefile(source) for source in inputs)):
        raise ValueError(f"unexpected report ownership record: {path}")
    if record.get("producer", REPORT_PRODUCER) != producer:
        return path, None
    return path, record["sha256"]


@dataclass(frozen=True)
class Destination:
    target: Path
    lexical: Path
    directory: Path | None
    run_id: str | None
    producer: str
    inputs: tuple
    roots: tuple
    prior: tuple | None
    replace_report: bool

    @property
    def owned_location(self):
        return self.directory is not None and self.directory in self.target.parents

    def publish(self, text):
        """Call under the run lock for bound destinations."""
        target = self.target
        target.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".pdf-cleanup-", dir=target.parent) as folder:
            staged = Path(folder) / "report"
            with staged.open("x", encoding="utf-8", newline="") as stream:
                stream.write(text)
                stream.flush()
                os.fsync(stream.fileno())
            digest = sha256_file(staged)
            if self.owned_location:
                owned = receipt(self.directory, target, self.run_id, self.producer, self.inputs)[1]
                if self.prior and not self.replace_report and self.prior[-1] != owned:
                    raise ValueError(f"report ownership changed: {target}")
            current = checked_record_path(self.lexical, target.suffix.lower(), self.inputs, self.roots,
                                          self.directory)
            if current != target or file_identity(current) != self.prior:
                raise ValueError(f"report destination changed: {target}")
            if self.prior is None:
                publish_new(staged, target)
            else:
                staged.replace(target)
                sync_directory(target.parent)
            if self.owned_location:
                save_json({"run_id": self.run_id, "name": receipt_name(self.directory, target),
                           "sha256": digest, "producer": self.producer},
                          receipt_path(self.directory, target))
        return digest


def destination(path, suffix, producer, inputs, *, directory=None, config=None, roots=(),
                allowed=("reports",), external=True, replace_report=False, hint=None):
    """Check a destination before any mutation.

    Inside the run, only the folders in allowed are writable ("" is the run
    root). An existing file is replaced only when this run's producer owns it
    or replace_report is set. Outside the run, only a fresh path is accepted.
    """
    run_id = None
    if directory is not None:
        config = config or load_config(directory)
        roots, run_id = (config["source"], config["output"], config["done"]), config["run_id"]
    target = checked_record_path(path, suffix, inputs, roots, directory)
    inside = directory is not None and directory in target.parents
    if directory is not None and not inside and not external:
        raise ValueError("write run reports inside the run's reports directory")
    if inside:
        if target.parent not in {directory.joinpath(folder) for folder in allowed}:
            raise ValueError(f"path is reserved for run evidence: {target}")
        if (target == directory.joinpath(*PREVIEW_PAGE)) != (producer == "preview"):
            raise ValueError(f"{target} is reserved for the preview page")
    owned = receipt(directory, target, run_id, producer, inputs)[1] if inside else None
    prior = file_identity(target)
    if prior and not replace_report and prior[-1] != owned:
        raise ValueError(hint or f"{target} already exists and this command does not own it. "
                                 "Choose a new path.")
    return Destination(target, Path(os.path.abspath(path)), directory, run_id, producer,
                       tuple(inputs), tuple(roots), prior, replace_report)


def log_destination(path, producer, inputs, *, directory=None, config=None, roots=()):
    """A .log file at the run root or under reports/, or a fresh path outside every run."""
    return destination(path, ".log", producer, run_inputs(directory, *inputs), directory=directory,
                       config=config, roots=roots, allowed=("", "reports"))


def json_destination(path, producer, inputs, *, directory=None, config=None, roots=()):
    """Alternate verification or audit output: .json under reports/ or a fresh outside path."""
    return destination(path, ".json", producer, run_inputs(directory, *inputs), directory=directory,
                       config=config, roots=roots)


def publish_locked(target, text):
    with run_lock(target.directory) if target.directory else nullcontext():
        target.publish(text)


def report_destination(args, suffix):
    inputs = (args.manifest, args.inventory, args.verify_report)
    if getattr(args, "audit", None):
        inputs += (args.audit,)
    directories = {run_directory(None, path) for path in inputs} - {None}
    directories.update(path.parent.resolve() for path in inputs
                       if (path.parent / "run.json").is_file())
    if args.verify_report.resolve().parent.name == "verifications":
        owner = run_directory(None, args.verify_report.resolve().parent)
        if owner:
            directories.add(owner)
    if len(directories) > 1:
        raise ValueError("report inputs belong to different runs")
    directory = next(iter(directories), None)
    if directory and not getattr(args, "audit", None) and (directory / "audit.json").exists():
        inputs += (directory / "audit.json",)
    target = Path(os.path.abspath(args.output))
    return destination(args.output, suffix, REPORT_PRODUCER, run_inputs(directory, *inputs),
                       directory=directory, external=False, replace_report=args.replace_report,
                       hint=f"review {target} and use --replace-report to replace it")
