"""Check OpenCode discovery in the target project without installing anything."""
from __future__ import annotations

import argparse
import base64
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import secrets
import subprocess
import sys
from threading import Thread
import time

from package_skill import SKILL_SOURCE

sys.path.insert(0, str(SKILL_SOURCE / "scripts"))
from common import announce
from install_agents import AGENT_NAMES, is_v2, parse_major, resolve_opencode


def opencode_version(name: str) -> tuple[str, str]:
    executable = resolve_opencode(name)
    version = subprocess.run([executable, "--version"], capture_output=True, text=True,
                             encoding="utf-8", errors="replace", check=True, timeout=60).stdout.strip()
    return executable, version


def _ready_port(stdout) -> int:
    ready = Queue()

    def drain():
        with stdout:
            ready.put(stdout.readline(4096))
            while stdout.read(65536):
                pass

    Thread(target=drain, daemon=True).start()
    try:
        message = json.loads(ready.get(timeout=15))
    except Empty as exc:
        raise OSError("OpenCode did not start within 15 seconds") from exc
    except ValueError as exc:
        raise OSError("OpenCode did not report a valid server URL") from exc
    url = message.get("url") if isinstance(message, dict) else None
    match = re.fullmatch(r"http://127\.0\.0\.1:([0-9]{1,5})/?", url) if isinstance(url, str) else None
    if not match or not 0 < int(match[1]) <= 65535:
        raise OSError("Expected a local OpenCode server on 127.0.0.1")
    return int(match[1])


@contextmanager
def _standalone(executable: str, project: Path):
    # Match the V2 CLI's private server lease. Closing stdin releases the server.
    password = secrets.token_urlsafe(32)
    command = [executable, "serve", "--stdio", "--hostname", "127.0.0.1", "--port", "0"]
    proc = subprocess.Popen(command, cwd=project, env=dict(os.environ, OPENCODE_PASSWORD=password),
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        port = _ready_port(proc.stdout)
        auth = base64.b64encode(f"opencode:{password}".encode()).decode()
        yield port, {"Authorization": "Basic " + auth}
    finally:
        proc.stdin.close()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def _catalog(port: int, headers: dict, project: Path, endpoint: str) -> list[dict]:
    # Connect directly, without proxies or redirects. Never log skill or agent bodies.
    client = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        client.request("GET", endpoint, headers=headers)
        response = client.getresponse()
        if response.status != 200:
            raise OSError(f"OpenCode {endpoint} returned HTTP {response.status}")
        payload = json.load(response)
    except HTTPException as exc:
        raise OSError(f"OpenCode {endpoint} request failed") from exc
    finally:
        client.close()
    location = payload.get("location") if isinstance(payload, dict) else None
    directory = location.get("directory") if isinstance(location, dict) else None
    if not _same_path(directory, project):
        raise OSError(f"OpenCode {endpoint} did not report the expected project {project}")
    data = payload.get("data")
    if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
        raise OSError(f"Invalid OpenCode {endpoint} catalog")
    return data


def _same_path(value, expected: Path) -> bool:
    return isinstance(value, str) and Path(value).is_absolute() and Path(value).resolve() == expected


def _check_v2(executable: str, project: Path, expected: Path) -> None:
    # A fresh location can return empty catalogs even after the server reports ready.
    # Retrying a one-shot --standalone command would restart activation every time.
    with _standalone(executable, project) as (port, headers):
        deadline = time.monotonic() + 15
        while True:
            skills = _catalog(port, headers, project, "/api/skill")
            matches = [s for s in skills if s.get("id") == "pdf-cleanup"]
            if len(matches) != 1:
                failure = f"Expected one pdf-cleanup skill at {expected}, found {len(matches)}"
                if any(_same_path(s.get("path"), expected) and s.get("id") != "pdf-cleanup" for s in skills):
                    failure = f"Wrong skill ID for {expected}. Use a directory named pdf-cleanup."
            elif not _same_path(matches[0].get("path"), expected):
                failure = f"Expected pdf-cleanup at {expected}, found {matches[0].get('path')!r}"
            elif matches[0].get("name") != "pdf-cleanup":
                failure = f"Expected the skill name pdf-cleanup in {expected}"
            else:
                agents = _catalog(port, headers, project, "/api/agent")
                for filename in AGENT_NAMES:
                    name = Path(filename).stem
                    modes = [a.get("mode") for a in agents if a.get("id") == name]
                    if modes != ["subagent"]:
                        failure = f"OpenCode did not discover the bundled subagent {name}"
                        break
                else:
                    return
            if time.monotonic() >= deadline:
                raise OSError(failure)
            time.sleep(0.25)


def check_discovery(executable: str, project: Path, destination: Path, version_output: str) -> None:
    project = project.resolve(strict=True)
    expected = (destination / "SKILL.md").resolve(strict=True)
    if is_v2(version_output):
        return _check_v2(executable, project, expected)
    if parse_major(version_output) != 1:
        raise OSError("Could not determine the OpenCode version")
    result = subprocess.run([executable, "--pure", "debug", "skill"], cwd=project, capture_output=True,
                            text=True, encoding="utf-8", errors="replace", check=True, timeout=60)
    skills = json.loads(result.stdout)
    if isinstance(skills, list) and any(
        isinstance(s, dict) and s.get("name") == "pdf-cleanup" and _same_path(s.get("location"), expected)
        for s in skills
    ):
        return
    raise OSError(f"OpenCode did not discover the installed skill at {expected}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skill", type=Path, required=True, help="Expected installed skill directory")
    parser.add_argument("--project", type=Path, default=Path.cwd())
    parser.add_argument("--opencode", default="opencode")
    args = parser.parse_args(argv)
    try:
        executable, version = opencode_version(args.opencode)
        check_discovery(executable, args.project, args.skill, version)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        announce(f"Discovery failed: {exc}", stream=sys.stderr)
        return 1
    announce(f"{version} discovered pdf-cleanup at {(args.skill / 'SKILL.md').resolve()}")
    if is_v2(version):
        announce("Verified subagents: " + ", ".join(Path(name).stem for name in AGENT_NAMES))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
