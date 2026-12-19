"""Install the managed subagents for OpenCode V2 as a single update."""
from __future__ import annotations

import argparse
from collections.abc import Callable
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from common import announce


AGENT_NAMES = ("pdf-auditor.md", "pdf-documenter.md", "pdf-reader.md")


class AgentRollbackError(OSError):
    """The previous agents could not all be restored.

    conflicts lists the agent paths left as found, such as an edit made during
    discovery. backups is the folder that still holds the original agents.
    """

    def __init__(self, message, conflicts=(), backups=None):
        super().__init__(message)
        self.conflicts, self.backups = list(conflicts), backups


@contextmanager
def file_lock(path: Path, what: str):
    """Hold an exclusive OS lock on a file that stays at a stable location.

    Uses the same msvcrt and fcntl pattern as run_state.run_lock, so no new
    dependency is added. The OS releases the lock when the process ends, so a
    crash never leaves a lock that blocks recovery. A directory at this path is
    a lock left by an earlier version and is never cleared here.
    """
    if path.is_dir():
        raise OSError(f"An earlier updater left a lock directory: {path}. Inspect its update.json, "
                      "reconcile the installation, then remove the directory.")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as stream:
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise OSError(f"An {what} is already in progress: {path}") from exc
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream, fcntl.LOCK_UN)


def agent_lock(target_dir: Path):
    """The agent lock sits beside the agent directory, never among the agents."""
    legacy = target_dir / ".pdf-cleanup-agents.lock"
    if legacy.is_dir():
        raise OSError(f"An earlier updater left a lock directory: {legacy}. Inspect its update.json, "
                      "reconcile the agents, then remove the directory.")
    return file_lock(target_dir.parent / f".{target_dir.name}.pdf-cleanup-agents.lock", "agent update")


def parse_major(version_output: str) -> int | None:
    match = re.search(r"\bv?(\d+)\.\d+", version_output or "")
    return int(match.group(1)) if match else None


def is_v2(version_output: str) -> bool:
    major = parse_major(version_output)
    return major is not None and major >= 2


def resolve_opencode(name: str) -> str:
    """Prefer the Windows executable shim over the PowerShell script."""
    if os.name == "nt":
        for suffix in (".cmd", ".exe"):
            executable = shutil.which(name + suffix)
            if executable:
                return executable
    return shutil.which(name) or name


@dataclass(frozen=True)
class _Agent:
    source: Path
    target: Path
    action: str
    incoming: bytes
    active: bytes | None

    def describe(self) -> str:
        return f"{self.action} {self.source.name} -> {self.target}"


def _digest(path: Path) -> bytes | None:
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise OSError(f"CONFLICT {path.name} is not a regular file: {path}")
    return sha256(path.read_bytes()).digest() if path.exists() else None


def _plan_agent(source: Path, target: Path, previous_source: Path | None) -> _Agent:
    incoming = _digest(source)
    if incoming is None:
        raise OSError(f"Missing managed agent file: {source}")
    active = _digest(target)
    if active is None:
        action = "INSTALL"
    elif active == incoming:
        action = "UNCHANGED"
    elif (previous_source and _digest(previous_source / source.name) == active
          and not target.samefile(previous_source / source.name)):
        action = "UPDATE"
    else:
        action = "CONFLICT"
    return _Agent(source, target, action, incoming, active)


def check_conflicts(log: list[str]) -> None:
    conflicts = [line for line in log if line.startswith("CONFLICT ")]
    if conflicts:
        raise OSError("Managed agents have local changes: " + " | ".join(conflicts))


def install_agents(agents_src: Path, target_dir: Path, version_output: str,
                   dry_run: bool = False, *, check: Callable[[], None] | None = None,
                   protect_existing: bool = True, previous_source: Path | None = None,
                   lock_held: bool = False, journal: Callable[..., None] | None = None) -> list[str]:
    """lock_held: the caller already holds agent_lock(target_dir).

    journal(step, state, **details) is called before and after each replacement
    and once the original agents are backed up, so an interrupted process can
    be reconciled.
    """
    if not is_v2(version_output):
        if check and not dry_run:
            check()
        return [f"SKIP: OpenCode V1 or unknown version ({version_output.strip()!r}) - "
                "agent files use the V2 markdown format"]
    agents_src, target_dir = Path(agents_src), Path(target_dir)
    if not protect_existing:
        raise ValueError("Use a pristine previous source to replace existing agents")
    if target_dir.is_symlink() or (target_dir.exists() and not target_dir.is_dir()):
        raise OSError(f"CONFLICT invalid agent directory: {target_dir}")
    if previous_source and (previous_source.is_symlink()
                            or previous_source.resolve() == target_dir.resolve()):
        raise OSError("Use a separate pristine previous agents directory")
    plan = [_plan_agent(agents_src / name, target_dir / name, previous_source) for name in AGENT_NAMES]
    log = [agent.describe() for agent in plan]
    if dry_run:
        return log
    check_conflicts(log)

    target_dir.mkdir(parents=True, exist_ok=True)
    with nullcontext() if lock_held else agent_lock(target_dir):
        _replace_agents(plan, target_dir, check, journal or (lambda *_, **__: None))
    return [f"OK {line}" for line in log]


def _replace_agents(plan: list[_Agent], target_dir: Path, check: Callable[[], None] | None,
                    journal: Callable[..., None]) -> None:
    stage = Path(tempfile.mkdtemp(prefix=".pdf-cleanup-agents-", dir=target_dir.parent))
    previous = stage / "previous"
    replaced = []
    keep_stage = False
    try:
        previous.mkdir()
        for agent in plan:
            if agent.action == "UNCHANGED":
                continue
            name = agent.source.name
            if agent.active is not None:
                shutil.copy2(agent.target, previous / name)
                if _digest(previous / name) != agent.active:
                    raise OSError(f"CONFLICT {name} changed during backup")
            shutil.copy2(agent.source, stage / name)
            if _digest(stage / name) != agent.incoming:
                raise OSError(f"CONFLICT {name} changed during staging")
        journal("agent_backups", "done", agent_backups=str(previous))

        for agent in plan:
            if _digest(agent.target) != agent.active:
                raise OSError(f"CONFLICT {agent.target.name} changed during installation")
            if agent.action != "UNCHANGED":
                journal(f"replace {agent.target.name}", "intent")
                os.replace(stage / agent.source.name, agent.target)
                replaced.append(agent)
                journal(f"replace {agent.target.name}", "done")
        for agent in plan:
            if _digest(agent.target) != agent.incoming:
                raise OSError(f"CONFLICT {agent.target.name} changed before discovery")
        if check:
            check()
            # The callback may run for a long time. Commit only the agents it saw.
            for agent in plan:
                if _digest(agent.target) != agent.incoming:
                    raise OSError(f"CONFLICT {agent.target} changed during discovery")
    except BaseException as failure:
        rollback_errors, conflicts = [], []
        for agent in reversed(replaced):
            destination = agent.target
            try:
                try:
                    current = _digest(destination)
                except OSError:
                    current = None  # Deleted or no longer a regular file.
                if current != agent.incoming:
                    conflicts.append(str(destination))
                    raise OSError(f"CONFLICT {destination} changed before rollback")
                backup = previous / destination.name
                if backup.exists():
                    os.replace(backup, destination)
                else:
                    destination.unlink()
            except OSError as exc:
                rollback_errors.append(str(exc))
        for agent in plan:
            if agent in replaced:
                continue
            try:
                changed = _digest(agent.target) != agent.active
            except OSError:
                changed = True
            if changed:
                conflicts.append(str(agent.target))
                rollback_errors.append(f"CONFLICT {agent.target} changed during installation")
        if rollback_errors:
            keep_stage = True
            raise AgentRollbackError(f"Agent rollback was incomplete after: {failure}. Backups are in "
                                     f"{previous}. " + " | ".join(rollback_errors), conflicts, previous)
        raise
    finally:
        if not keep_stage:
            shutil.rmtree(stage, ignore_errors=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", type=Path, required=True,
                        help="agents directory, e.g. .opencode/agents or ~/.config/opencode/agents")
    parser.add_argument("--opencode", default="opencode", help="opencode executable")
    parser.add_argument("--previous-source", type=Path, help="pristine prior release's agents directory")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        result = subprocess.run([resolve_opencode(args.opencode), "--version"],
                                capture_output=True, text=True, encoding="utf-8", errors="replace",
                                timeout=60, check=True)
        version_output = result.stdout
    except (OSError, subprocess.SubprocessError) as exc:
        version_output = f"unknown ({type(exc).__name__})"
    agents_src = Path(__file__).resolve().parent.parent / "agents"
    try:
        log = install_agents(agents_src, args.target, version_output, args.dry_run,
                             previous_source=args.previous_source)
        check_conflicts(log)
    except OSError as exc:
        announce(f"FAIL {exc}", stream=sys.stderr)
        return 1
    announce("\n".join(log))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
