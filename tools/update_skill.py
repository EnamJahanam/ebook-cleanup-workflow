"""Safely activate a packaged skill and preserve the prior release and history."""
from __future__ import annotations

import argparse
from collections.abc import Callable
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory, mkdtemp

from check_discovery import check_discovery, opencode_version
from package_skill import SKILL_SOURCE, package_files, package_skill
from qualify_release import verify_release

sys.path.insert(0, str(SKILL_SOURCE / "scripts"))
from common import announce, file_hashes, save_json
from install_agents import (AGENT_NAMES, AgentRollbackError, check_conflicts, install_agents,
                            is_v2, parse_major)


LEGACY_DIRS = ("work", "reports")


def _overlap(left: Path, right: Path) -> bool:
    return left.is_relative_to(right) or right.is_relative_to(left)


def _same_file_bytes(left: Path, right: Path) -> bool:
    return left.is_file() and right.is_file() and file_hashes(left, ("sha256",)) == file_hashes(right, ("sha256",))


def _tree_identity(root: Path) -> dict:
    identity = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if path.is_symlink() or path.resolve() != path.absolute():
            raise OSError(f"Legacy history contains a link: {path}")
        if path.is_file():
            identity[relative] = file_hashes(path, ("sha256",))["sha256"]
        elif path.is_dir():
            identity[relative] = None
        else:
            raise OSError(f"Unsupported legacy history entry: {path}")
    return identity


def _snapshot(root: Path) -> dict:
    """Relative path -> [kind, detail] for every entry, without following links.

    Regular files carry their SHA-256 and links their target. Any other reparse
    point or special file stops the update rather than being guessed at.
    """
    entries = {}

    def walk(folder: Path):
        with os.scandir(folder) as listing:
            for entry in sorted(listing, key=lambda item: item.name):
                path = Path(entry.path)
                relative = path.relative_to(root).as_posix()
                info = entry.stat(follow_symlinks=False)
                if entry.is_symlink() or getattr(info, "st_file_attributes", 0) & 1024:
                    try:
                        entries[relative] = ["link", os.readlink(path)]
                    except OSError as exc:
                        raise OSError(f"Unsupported reparse point in the skill: {path}") from exc
                elif entry.is_dir(follow_symlinks=False):
                    entries[relative] = ["dir", None]
                    walk(path)
                elif entry.is_file(follow_symlinks=False):
                    entries[relative] = ["file", file_hashes(path, ("sha256",))["sha256"]]
                else:
                    raise OSError(f"Unsupported entry in the skill: {path}")

    if root.exists():
        walk(root)
    return entries


def _differences(expected: dict, actual: dict) -> list[str]:
    return sorted(name for name in expected.keys() | actual.keys() if expected.get(name) != actual.get(name))


def _preserve(candidate: Path, recovery: Path) -> Path:
    """Move a displaced candidate outside OpenCode's discovery roots.

    A rename never copies, so a failure leaves the original directory in place on
    its own volume. Never delete a candidate that OpenCode may have seen.
    """
    try:
        candidate.rename(recovery)
        return recovery
    except OSError:
        return candidate


def _copy_legacy(destination: Path, history: Path) -> list[str]:
    migrated = []
    for name in LEGACY_DIRS:
        source = destination / name
        if source.is_symlink() or source.resolve() != source.absolute():
            raise OSError(f"Legacy history directory is linked: {source}")
        if not source.exists():
            continue
        if not source.is_dir():
            raise OSError(f"Expected a legacy history directory at {source}")
        before = _tree_identity(source)
        copied = history / name
        shutil.copytree(source, copied)
        if _tree_identity(copied) != before or _tree_identity(source) != before:
            raise OSError(f"Legacy files changed during copy: {source}")
        migrated.append(str(copied))
    return migrated


def _build_activation(verified: Path, previous: Path | None, destination: Path,
                      stage: Path) -> list[str]:
    candidate_files = set(package_files(verified))
    previous_files = set(package_files(previous, require_complete=False)) if previous else set()
    changed = []
    for relative in sorted(candidate_files | previous_files):
        active = destination / relative
        incoming = verified / relative
        if active.is_symlink() or active.resolve() != active.absolute():
            raise OSError(f"Managed skill path is linked: {active}")
        if _same_file_bytes(active, incoming):
            continue
        if active.exists() or (relative in previous_files and destination.exists()):
            if relative not in previous_files or not _same_file_bytes(active, previous / relative):
                raise OSError(f"Managed skill has local changes: {active}")
        changed.append(relative)

    if destination.exists():
        def ignore_legacy(folder: str, names: list[str]) -> list[str]:
            return list(set(names).intersection(LEGACY_DIRS)) if Path(folder) == destination else []

        shutil.copytree(destination, stage, symlinks=True, ignore=ignore_legacy)
    else:
        stage.mkdir()
    for relative in changed:
        staged = stage / relative
        if relative in candidate_files:
            staged.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(verified / relative, staged)
        else:
            staged.unlink()
    return [str(relative) for relative in changed]


def update_skill(candidate: Path, destination: Path, agents: Path, history: Path, *,
                 revision: str, previous: Path | None, previous_revision: str | None,
                 version_output: str, discover: Callable[[], None],
                 verify: Callable[[Path, Path], None] = verify_release) -> Path:
    candidate = candidate.resolve()
    if destination.is_symlink() or agents.is_symlink():
        raise OSError("Choose regular skill and agent locations for a copied installation")
    destination, agents, history = destination.resolve(), agents.resolve(), history.resolve()
    previous = previous.resolve() if previous else None
    roots = [path for path in (candidate, destination, agents, history, previous) if path]
    for index, root in enumerate(roots):
        if any(_overlap(root, other) for other in roots[index + 1:]):
            raise OSError("Candidate, prior release, installation, agent and history paths must be separate")
    if destination.name != "pdf-cleanup":
        raise OSError("Use pdf-cleanup as the installed skill directory name")
    if destination.exists() and (not destination.is_dir() or not previous or not previous_revision):
        raise OSError("An existing installation needs --previous and --previous-revision from its known release")
    if previous and not (previous / "SKILL.md").is_file():
        raise OSError(f"Prior release is missing SKILL.md: {previous}")
    if parse_major(version_output) is None:
        raise OSError("Could not determine the OpenCode version")

    with TemporaryDirectory(prefix="pdf-cleanup-qualify-") as directory:
        working = Path(directory)
        verified = package_skill(working, candidate)
        verify(verified, working)
        check_conflicts(install_agents(verified / "agents", agents, version_output, dry_run=True,
                                       previous_source=previous / "agents" if previous else None))
        destination.parent.mkdir(parents=True, exist_ok=True)
        lock = destination.parent / ".pdf-cleanup-update.lock"
        try:
            lock.mkdir()
        except FileExistsError as exc:
            raise OSError(f"An installation update is already in progress: {lock}") from exc
        try:
            return _activate(verified, destination, agents, history, revision, previous,
                             previous_revision, version_output, discover)
        finally:
            lock.rmdir()


def _activate(verified: Path, destination: Path, agents: Path, history: Path,
              revision: str, previous: Path | None, previous_revision: str | None,
              version_output: str, discover: Callable[[], None]) -> Path:
    staging = Path(mkdtemp(prefix=".pdf-cleanup-update-", dir=destination.parent))
    stage, backup = staging / "candidate", staging / "previous"
    exposed = False
    try:
        prior = _snapshot(destination) if destination.exists() else None
        changes = _build_activation(verified, previous, destination, stage)
        expected = _snapshot(stage)
        history.mkdir(parents=True, exist_ok=True)
        record_path = Path(mkdtemp(prefix="pdf-cleanup-update-", dir=history)) / "update.json"
        record = {
            "status": "staged",
            "revision": revision,
            "previous_revision": previous_revision,
            "opencode_version": version_output.strip(),
            "skill": str(destination),
            "previous_skill": str(backup) if destination.exists() else None,
            "skill_changes": changes,
            "managed_agents": [str(agents / name) for name in AGENT_NAMES] if is_v2(version_output) else [],
            "migrated_history": _copy_legacy(destination, record_path.parent),
        }
        save_json(record, record_path)

        managed = [agents / name for name in AGENT_NAMES] if is_v2(version_output) else []

        def confirm_activation() -> None:
            discover()
            # Commit only what discovery saw: the staged tree and both managed agents.
            changed = _differences(expected, _snapshot(destination))
            if changed:
                raise OSError(f"CONFLICT the installed skill changed during discovery: {changed}")
            for agent in managed:
                if not _same_file_bytes(agent, destination / "agents" / agent.name):
                    raise OSError(f"CONFLICT {agent} changed during discovery")
            record["status"] = "active"
            save_json(record, record_path)

        installed = False
        try:
            if destination.exists():
                if _snapshot(destination) != prior:
                    raise OSError(f"CONFLICT {destination} changed while the update was staged")
                destination.rename(backup)
                if _snapshot(backup) != prior:
                    raise OSError(f"CONFLICT {destination} changed while it was moved aside")
            stage.rename(destination)
            installed = exposed = True
            install_agents(destination / "agents", agents, version_output,
                           protect_existing=True, previous_source=previous / "agents" if previous else None,
                           check=confirm_activation)
        except BaseException as failure:
            record["error"] = str(failure)
            if isinstance(failure, AgentRollbackError):
                record["agent_conflicts"] = failure.conflicts
                record["agent_backups"] = str(failure.backups) if failure.backups else None
            edited = []
            try:
                if installed:
                    try:
                        edited = _differences(expected, _snapshot(destination))
                    except OSError as exc:
                        edited = [f"unreadable: {exc}"]
                    destination.rename(stage)
                    kept = _preserve(stage, record_path.parent / "candidate")
                    record["preserved_candidate"] = str(kept)
                    record["candidate_changes"] = edited
                if backup.exists():
                    backup.rename(destination)
            except OSError as rollback:
                record["status"] = "rollback_incomplete"
                record["rollback_error"] = str(rollback)
                save_json(record, record_path)
                raise OSError(f"Skill rollback failed: {rollback}. See {record_path}") from failure
            record["status"] = ("rollback_incomplete" if isinstance(failure, AgentRollbackError)
                                else "rolled_back_preserved_edits" if edited else "rolled_back")
            save_json(record, record_path)
            raise
        return record_path
    finally:
        if not exposed and not backup.exists():
            shutil.rmtree(staging, ignore_errors=True)  # Only our own unexposed copy.
        elif staging.exists() and not any(staging.iterdir()):
            staging.rmdir()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--skill", type=Path, required=True)
    parser.add_argument("--agents", type=Path, required=True)
    parser.add_argument("--history", type=Path, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--previous-revision")
    parser.add_argument("--project", type=Path, default=Path.cwd())
    parser.add_argument("--opencode", default="opencode")
    args = parser.parse_args(argv)
    try:
        executable, version_output = opencode_version(args.opencode)
        record = update_skill(args.candidate, args.skill, args.agents, args.history,
                              revision=args.revision, previous=args.previous,
                              previous_revision=args.previous_revision, version_output=version_output,
                              discover=lambda: check_discovery(executable, args.project,
                                                               args.skill.resolve(), version_output))
    except (OSError, ValueError, ImportError, subprocess.SubprocessError) as exc:
        announce(f"Installation update failed: {exc}", stream=sys.stderr)
        return 1
    announce(f"Installation record: {record}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
