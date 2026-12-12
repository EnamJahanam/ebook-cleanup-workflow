"""Install the skill's subagents into OpenCode (V2 only - the agent files use the V2 markdown format)."""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
from pathlib import Path


def parse_major(version_output: str) -> int | None:
    m = re.search(r"v?(\d+)\.\d+", version_output or "")
    return int(m.group(1)) if m else None


def is_v2(version_output: str) -> bool:
    major = parse_major(version_output)
    return major is not None and major >= 2


def resolve_opencode(name: str) -> str:
    """On Windows prefer the executable shim (.cmd/.exe) over the PowerShell script."""
    if os.name == "nt":
        for cand in (name + ".cmd", name + ".exe"):
            p = shutil.which(cand)
            if p:
                return p
    return shutil.which(name) or name


def install_agents(agents_src: Path, target_dir: Path, version_output: str,
                   dry_run: bool = False) -> list[str]:
    if not is_v2(version_output):
        return [f"SKIP: OpenCode V1 or unknown version ({version_output.strip()!r}) - "
                "agent files use the V2 markdown format"]
    agents_src = Path(agents_src)
    files = sorted(agents_src.glob("*.md"))
    if not files:
        return [f"SKIP: no agent files in {agents_src}"]
    log = []
    for f in files:
        dst = Path(target_dir) / f.name
        if dry_run:
            log.append(f"MOVE {f.name} -> {dst}")
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, dst)
        log.append(f"OK {f.name} -> {dst}")
    return log


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--target", type=Path, required=True,
                    help="agents directory, e.g. .opencode/agents or ~/.config/opencode/agents")
    ap.add_argument("--opencode", default="opencode", help="opencode executable")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    try:
        version_output = subprocess.run([resolve_opencode(args.opencode), "--version"],
                                        capture_output=True, text=True, timeout=60).stdout
    except Exception as exc:
        version_output = f"unknown ({exc})"
    agents_src = Path(__file__).resolve().parent.parent / "agents"
    log = install_agents(agents_src, args.target, version_output, args.dry_run)
    print("\n".join(log))
    return 0 if not any(line.startswith("FAIL") for line in log) else 1


if __name__ == "__main__":
    raise SystemExit(main())
