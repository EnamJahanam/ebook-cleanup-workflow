"""Journal an installation swap and reconcile it after a process ends mid-way.

An update saves its record (update.json) with the expected identities of the
prior and new skill trees and agents, then a pointer to that record next to
the skill lock, before its first rename. Recovery matches the real files against
those identities, so it is correct even when a rename finished but its journal
entry was never written. Nothing is ever deleted: a displaced candidate moves
into the update's history directory.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
from tempfile import mkdtemp

from package_skill import SKILL_SOURCE

sys.path.insert(0, str(SKILL_SOURCE / "scripts"))
from common import file_hashes, save_json
from install_agents import AGENT_NAMES, agent_lock, file_lock
from publish import sync_directory


def skill_lock(destination: Path):
    return file_lock(destination.parent / ".pdf-cleanup-update.lock", "installation update")


def pointer_path(destination: Path) -> Path:
    """Names the update whose transaction is still open for this skill."""
    return destination.parent / ".pdf-cleanup-update.json"


def open_transaction(destination: Path, record: dict, record_path: Path):
    save_json({"operation_id": record["operation_id"], "record": str(record_path)}, pointer_path(destination))


def close_transaction(destination: Path):
    pointer_path(destination).unlink(missing_ok=True)
    sync_directory(destination.parent)


def outstanding(destination: Path) -> dict | None:
    path = pointer_path(destination)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def snapshot(root: Path) -> dict:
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


def differences(expected: dict, actual: dict) -> list[str]:
    return sorted(name for name in expected.keys() | actual.keys() if expected.get(name) != actual.get(name))


def preserve(candidate: Path, folder: Path) -> Path:
    """Move a displaced candidate to a new folder outside OpenCode's discovery roots.

    A rename never copies, so if the folder is on another volume the candidate
    stays where it is, on its own volume. Never delete a candidate that OpenCode
    may have seen.
    """
    target = Path(mkdtemp(prefix="candidate-", dir=folder))
    try:
        candidate.rename(target / "pdf-cleanup")
        return target / "pdf-cleanup"
    except OSError:
        target.rmdir()
        return candidate


def agent_digest(path: Path) -> str | None:
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise OSError(f"not a regular file: {path}")
    return file_hashes(path, ("sha256",))["sha256"] if path.exists() else None


def _linked(path: Path) -> bool:
    return path.is_symlink() or (path.exists() and path.resolve() != path.absolute())


def _validate(record: dict, record_path: Path, destination: Path, agents: Path) -> list[str]:
    required = ("operation_id", "roots", "staging", "candidate", "backup", "expected", "agents")
    if any(key not in record for key in required):
        return [f"{record_path} predates the installation journal. Reconcile {destination} and "
                f"{agents} by hand against it."]
    roots = record["roots"]
    staging = Path(record["staging"])
    problems = []
    if roots.get("skill") != str(destination) or roots.get("agents") != str(agents):
        problems.append(f"{record_path} belongs to {roots.get('skill')} and {roots.get('agents')}, "
                        f"not {destination} and {agents}")
    if record_path.parent.parent != Path(roots.get("history", "")):
        problems.append(f"{record_path} is not in its recorded history directory {roots.get('history')}")
    if (staging.parent != destination.parent or not staging.name.startswith(".pdf-cleanup-update-")
            or Path(record["candidate"]) != staging / "candidate" or Path(record["backup"]) != staging / "previous"):
        problems.append(f"{record_path} names staging paths outside {destination.parent}")
    backups = record.get("agent_backups")
    if backups and (Path(backups).name != "previous" or Path(backups).parent.parent != agents.parent
                    or not Path(backups).parent.name.startswith(".pdf-cleanup-agents-")):
        problems.append(f"{record_path} names agent backups outside {agents.parent}")
    if not set(record["agents"]) <= set(AGENT_NAMES):
        problems.append(f"{record_path} names unmanaged agents")
    if problems:
        return problems
    for path in (destination, staging, Path(record["backup"]), Path(record["candidate"]), agents,
                 *([Path(backups)] if backups else [])):
        if _linked(path):
            problems.append(f"unsafe link: {path}")
    return problems


def _plan(record: dict, record_path: Path, destination: Path, agents: Path):
    """Actions that restore the prior complete set, or conflicts naming both paths."""
    actions, conflicts = [], []
    prior, candidate = record["expected"]["prior"], record["expected"]["candidate"]
    backup, staged = Path(record["backup"]), Path(record["candidate"])
    live = snapshot(destination) if destination.exists() else None

    def keep_candidate(source: Path):
        def run():
            kept = preserve(source, record_path.parent)
            if kept == source:
                raise OSError(f"cannot move {source} into {record_path.parent}")
            record.setdefault("recovered_candidates", []).append(str(kept))
        return run

    if staged.exists():
        actions.append((f"move unexposed candidate {staged} into {record_path.parent}", keep_candidate(staged)))
    if backup.exists():
        if snapshot(backup) != prior:
            conflicts.append(f"the prior skill changed while moved aside: {backup} (expected at {destination})")
        elif live is not None and live != candidate:
            conflicts.append(f"unexpected contents at {destination}; the prior skill is at {backup}")
        else:
            if live is not None:
                actions.append((f"move candidate {destination} to {staged}", lambda: destination.rename(staged)))
                actions.append((f"move {staged} into {record_path.parent}", keep_candidate(staged)))
            actions.append((f"restore {backup} to {destination}", lambda: backup.rename(destination)))
    elif prior is not None:
        if live != prior:
            conflicts.append(f"{destination} is not the prior skill and no backup is at {backup}")
    elif live is not None:
        if live != candidate:
            conflicts.append(f"unexpected contents at {destination}; there was no prior skill")
        else:
            actions.append((f"move candidate {destination} to {staged}", lambda: destination.rename(staged)))
            actions.append((f"move {staged} into {record_path.parent}", keep_candidate(staged)))

    backups = Path(record["agent_backups"]) if record.get("agent_backups") else None
    for name, expected in record["agents"].items():
        target = agents / name
        try:
            current = agent_digest(target)
        except OSError as exc:
            conflicts.append(f"agent {exc}")
            continue
        if current == expected["prior"]:
            continue
        if current != expected["incoming"]:
            conflicts.append(f"unexpected agent at {target}; original backup: {backups / name if backups else None}")
        elif expected["prior"] is None:
            actions.append((f"remove new agent {target}", target.unlink))
        elif backups and (backups / name).is_file() and agent_digest(backups / name) == expected["prior"]:
            actions.append((f"restore {backups / name} to {target}",
                            lambda source=backups / name, target=target: os.replace(source, target)))
        else:
            conflicts.append(f"no proven backup for {target} at {backups / name if backups else None}")
    return actions, conflicts


def _committed_conflicts(record: dict, destination: Path, agents: Path) -> list[str]:
    conflicts = []
    if (snapshot(destination) if destination.exists() else None) != record["expected"]["candidate"]:
        conflicts.append(f"committed skill changed: {destination}")
    for name, expected in record["agents"].items():
        if agent_digest(agents / name) != expected["incoming"]:
            conflicts.append(f"committed agent changed: {agents / name}")
    return conflicts


def recover_install(record: Path, destination: Path, agents: Path, *, execute: bool = False) -> dict:
    """Inspect an interrupted update and, with execute, finish reconciling it.

    An uncommitted update restores the prior complete set. A committed one keeps
    the new set. Repeating it after success changes nothing.
    """
    record_path, destination, agents = Path(record).resolve(), Path(destination).resolve(), Path(agents).resolve()
    result = {"record": str(record_path), "phase": None, "actions": [], "conflicts": [], "executed": False}
    try:
        # Reject a record for other roots before creating any lock file there.
        result["conflicts"] = _validate(json.loads(record_path.read_text(encoding="utf-8")),
                                        record_path, destination, agents)
        if result["conflicts"]:
            return result
        locks = (skill_lock(destination), agent_lock(agents))
        with locks[0], locks[1]:
            data = json.loads(record_path.read_text(encoding="utf-8"))
            journal = data.get("journal") or [{"step": data.get("status"), "state": ""}]
            result["phase"] = f"{journal[-1]['step']} {journal[-1]['state']}".strip()
            result["conflicts"] = _validate(data, record_path, destination, agents)
            if result["conflicts"]:
                return result
            pointer = outstanding(destination)
            if not pointer or pointer.get("operation_id") != data["operation_id"]:
                if pointer:
                    result["conflicts"].append(f"another update is outstanding: {pointer.get('record')}")
                else:
                    result["phase"] = f"resolved ({data.get('status')})"
                return result
            if data.get("status") == "active":
                result["conflicts"] = _committed_conflicts(data, destination, agents)
                actions = [("keep the committed update and close its transaction", lambda: None)]
            else:
                actions, result["conflicts"] = _plan(data, record_path, destination, agents)
            result["actions"] = [text for text, _ in actions]
            if result["conflicts"] or not execute:
                return result
            for _, action in actions:
                action()
            if data.get("status") != "active":
                restored = snapshot(destination) if destination.exists() else None
                if restored != data["expected"]["prior"] or any(
                        agent_digest(agents / name) != expected["prior"] for name, expected in data["agents"].items()):
                    raise OSError("the prior set did not verify after recovery")
                data["status"] = "recovered"
            data.setdefault("journal", []).append({"step": "recovery", "state": "done"})
            save_json(data, record_path)
            close_transaction(destination)
            staging = Path(data["staging"])
            if staging.exists() and not any(staging.iterdir()):
                staging.rmdir()
            result["executed"] = True
            return result
    except (OSError, ValueError, KeyError, TypeError) as exc:  # Unreadable or malformed record.
        result["conflicts"].append(f"{type(exc).__name__}: {exc}")
        return result
