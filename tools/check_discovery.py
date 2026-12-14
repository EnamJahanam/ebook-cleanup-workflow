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

import yaml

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


def _catalog(port: int, headers: dict, project: Path, endpoint: str, timeout: float) -> list[dict]:
    # Connect directly, without proxies or redirects. Never log skill or agent bodies.
    client = HTTPConnection("127.0.0.1", port, timeout=timeout)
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


def _lines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def bundled_agents(skill_dir: Path) -> dict[str, dict]:
    """The behaviour each agent bundled in <skill>/agents must have once OpenCode selects it."""
    expected = {}
    for filename in AGENT_NAMES:
        text = _lines((skill_dir / "agents" / filename).read_text(encoding="utf-8"))
        match = re.fullmatch(r"---\n(.*?)\n---\n(.*)", text, re.S)
        try:
            meta = yaml.safe_load(match[1]) if match else None
        except yaml.YAMLError:
            meta = None
        if not isinstance(meta, dict):
            raise OSError(f"The bundled agent {skill_dir / 'agents' / filename} has no front matter")
        expected[Path(filename).stem] = {"description": str(meta.get("description", "")).strip(),
                                         "system": match[2].strip(),
                                         "permissions": meta.get("permissions") or []}
    return expected


def _overridden(agent: dict, expected: dict) -> list[str]:
    # OpenCode wraps an agent's own rules between its defaults and later rules. Rules are
    # ordered, so the bundled rules must appear together and nothing after them may
    # address the same action. Never include agent bodies in messages.
    for key, kind in (("system", str), ("description", str), ("permissions", list)):
        if not isinstance(agent.get(key), kind):
            raise OSError(f"OpenCode did not report the {key} of {agent.get('id')}, "
                          "so its behaviour could not be verified")
    differs = []
    if _lines(agent["system"]).strip() != expected["system"] or agent.get("instructions") is not None:
        differs.append("system instructions")
    if agent["description"].strip() != expected["description"]:
        differs.append("description")
    rules, own = agent["permissions"], expected["permissions"]
    starts = [i for i in range(len(rules) - len(own) + 1) if rules[i:i + len(own)] == own]
    actions = {rule.get("action") for rule in own} | {"*"}
    if not starts or any(isinstance(rule, dict) and rule.get("action") in actions
                         for rule in rules[starts[-1] + len(own):]):
        differs.append("permissions")
    return differs


def _check_v2(executable: str, project: Path, expected: Path) -> None:
    # A fresh location can return empty catalogs even after the server reports ready.
    # Retrying a one-shot --standalone command would restart activation every time.
    agents_expected = bundled_agents(expected.parent)
    with _standalone(executable, project) as (port, headers):
        deadline = time.monotonic() + 15
        remaining = 15.0
        while True:
            try:
                failure = _v2_failure(port, headers, project, expected, agents_expected, remaining)
            except TimeoutError:
                # The private server answers its first request only after it loads the project.
                failure = "OpenCode did not finish loading the project within 15 seconds"
            if failure is None:
                return
            now = time.monotonic()
            if now >= deadline:
                raise OSError(failure)
            remaining = deadline - now
            time.sleep(0.25)


def _v2_failure(port, headers, project, expected, agents_expected, timeout) -> str | None:
    skills = _catalog(port, headers, project, "/api/skill", timeout)
    matches = [s for s in skills if s.get("id") == "pdf-cleanup"]
    if len(matches) != 1:
        if any(_same_path(s.get("path"), expected) and s.get("id") != "pdf-cleanup" for s in skills):
            return f"Wrong skill ID for {expected}. Use a directory named pdf-cleanup."
        return f"Expected one pdf-cleanup skill at {expected}, found {len(matches)}"
    if not _same_path(matches[0].get("path"), expected):
        return f"Expected pdf-cleanup at {expected}, found {matches[0].get('path')!r}"
    if matches[0].get("name") != "pdf-cleanup":
        return f"Expected the skill name pdf-cleanup in {expected}"
    agents = _catalog(port, headers, project, "/api/agent", timeout)
    for name, bundled in agents_expected.items():
        found = [a for a in agents if a.get("id") == name]
        if not found:
            return f"OpenCode did not discover the bundled subagent {name}"
        if [a.get("mode") for a in found] != ["subagent"]:
            return f"OpenCode reported {name} {len(found)} times or not as a subagent"
        differs = _overridden(found[0], bundled)
        if differs:
            return (f"OpenCode selected a different {name} agent: its {', '.join(differs)} differ from "
                    f"{expected.parent / 'agents' / (name + '.md')}. A project or global agent with the "
                    "same name overrides the bundled one. Rename or remove it, then check again.")
    return None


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
