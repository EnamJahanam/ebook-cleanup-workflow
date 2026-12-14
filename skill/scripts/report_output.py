"""Validate report destinations and publish only reviewed or owned replacements."""
from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from common import load_json, save_json, sha256_file
from preflight import check_components, checked_target, require_record_path
from publish import publish_new, sync_directory
from run_state import load_config, run_directory


def checked_report_path(path, suffix, inputs, roots):
    path = Path(path)
    if path.suffix.lower() != suffix or any(":" in p for p in path.parts if p != path.anchor):
        raise ValueError(f"expected a {suffix} report path")
    check_components(path)
    target = require_record_path(path, *roots)
    if target.suffix.lower() != suffix:
        raise ValueError(f"expected a {suffix} report path")
    for source in inputs:
        if target == source.resolve() or (target.exists() and source.exists() and target.samefile(source)):
            raise ValueError(f"report would replace input evidence: {source}")
    return target


def file_identity(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    return info.st_dev, info.st_ino, sha256_file(path)


def receipt(directory, target, run_id, inputs):
    name = os.path.normcase(target.name)
    key = hashlib.sha256(os.fsencode(name)).hexdigest()
    path = checked_target(directory, f"report_history/{key}.json")
    if not path.exists():
        return path, None
    record = load_json(path)
    if (not isinstance(record, dict) or record.get("name") != name
            or record.get("run_id") != run_id or set(record) != {"name", "run_id", "sha256"}
            or any(source.exists() and path.samefile(source) for source in inputs)):
        raise ValueError(f"unexpected report ownership record: {path}")
    return path, record["sha256"]


@dataclass(frozen=True)
class ReportDestination:
    target: Path
    directory: Path | None
    run_id: str | None
    inputs: tuple[Path, ...]
    roots: tuple
    prior: tuple | None
    replace_report: bool

    def publish(self, text):
        """Call under the run lock for bound reports. Standalone reports have no owner."""
        target = self.target
        check_components(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".pdf-cleanup-", dir=target.parent) as folder:
            staged = Path(folder) / "report"
            with staged.open("x", encoding="utf-8") as stream:
                stream.write(text)
                stream.flush()
                os.fsync(stream.fileno())
            digest = sha256_file(staged)
            if self.directory:
                record, owned = receipt(self.directory, target, self.run_id, self.inputs)
                if self.prior and not self.replace_report and self.prior[-1] != owned:
                    raise ValueError(f"report ownership changed: {target}")
            current = checked_report_path(target, target.suffix.lower(), self.inputs, self.roots)
            if current != target or file_identity(current) != self.prior:
                raise ValueError(f"report destination changed: {target}")
            if self.prior is None:
                publish_new(staged, target)
            else:
                staged.replace(target)
                sync_directory(target.parent)
            if self.directory:
                save_json({"run_id": self.run_id, "name": os.path.normcase(target.name),
                           "sha256": digest}, record)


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
    roots, run_id = (), None
    if directory:
        config = load_config(directory)
        roots = config["source"], config["output"], config["done"]
        run_id = config["run_id"]
        if not getattr(args, "audit", None) and (directory / "audit.json").exists():
            inputs += (directory / "audit.json",)
    target = checked_report_path(args.output, suffix, inputs, roots)
    if directory and target.parent != directory / "reports":
        raise ValueError("write run reports inside the run's reports directory")
    owned_digest = receipt(directory, target, run_id, inputs)[1] if directory else None
    prior = file_identity(target)
    if prior and not args.replace_report and prior[-1] != owned_digest:
        raise ValueError(f"review {target} and use --replace-report to replace it")
    return ReportDestination(target, directory, run_id, inputs, roots, prior, args.replace_report)
