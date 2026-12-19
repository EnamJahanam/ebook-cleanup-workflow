"""Offline discovery probes. Never start the user's OpenCode during pytest."""
import base64
import io
import json
from pathlib import Path
import shutil
import subprocess
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import check_discovery as discovery


@pytest.fixture
def target(tmp_path):
    path = tmp_path / "project \u0394" / ".opencode/skills/pdf-cleanup"
    path.mkdir(parents=True)
    (path / "SKILL.md").write_text("test", encoding="utf-8")
    return path


def test_v1_uses_legacy_skill_location_only(target, monkeypatch):
    run = Mock(return_value=SimpleNamespace(stdout=json.dumps([
        {"name": "pdf-cleanup", "location": str(target / "SKILL.md")},
    ])))
    monkeypatch.setattr(subprocess, "run", run)
    project = target.parents[2]
    discovery.check_discovery("oc", project, target, "1.18.35")
    assert run.call_args.args[0] == ["oc", "--pure", "debug", "skill"]
    assert run.call_args.kwargs["cwd"] == project
    run.return_value.stdout = '[{"name":"pdf-cleanup","location":"/elsewhere/SKILL.md"}]'
    with pytest.raises(OSError, match="SKILL.md"):
        discovery.check_discovery("oc", project, target, "1.18.35")


BUNDLED = Path(discovery.SKILL_SOURCE) / "agents"
# Sanitized from a clean OpenCode 2.5.1 /api/agent catalog: OpenCode wraps each
# agent's own rules between its defaults and its trailing browser rules.
DEFAULT_RULES = [{"action": "*", "resource": "*", "effect": "allow"},
                 {"action": "read", "resource": "*.env", "effect": "ask"},
                 {"action": "read", "resource": "*.env.*", "effect": "ask"},
                 {"action": "read", "resource": "*.env.example", "effect": "allow"}]
TRAILING_RULES = [{"action": "browser", "resource": "*", "effect": "deny"},
                  {"action": "skill", "resource": "browser", "effect": "deny"}]
OWN_RULES = {
    "pdf-auditor": [{"action": "edit", "resource": "*", "effect": "deny"},
                    {"action": "shell", "resource": "*", "effect": "ask"}],
    "pdf-documenter": [{"action": "shell", "resource": "python *", "effect": "allow"},
                       {"action": "shell", "resource": "*", "effect": "ask"}],
    "pdf-reader": [{"action": "edit", "resource": "*", "effect": "deny"},
                   {"action": "shell", "resource": "*", "effect": "deny"}],
}
DESCRIPTIONS = {
    "pdf-auditor": "Independently reconciles the files and evidence from one ebook cleanup run",
    "pdf-documenter": "Generates and checks reports from one ebook cleanup run's observed results",
    "pdf-reader": "Transcribes the text printed on rendered ebook page images without seeing the proposal",
}


def effective_agent(name):
    # OpenCode reports the Markdown body without the front matter, with CRLF from a Windows checkout.
    body = (BUNDLED / f"{name}.md").read_text(encoding="utf-8").split("\n---\n", 1)[1]
    return {"id": name, "name": name, "mode": "subagent", "hidden": False, "instructions": None,
            "description": DESCRIPTIONS[name], "request": {"settings": {}, "headers": {}, "body": {}},
            "system": body.strip().replace("\r\n", "\n").replace("\n", "\r\n"),
            "permissions": DEFAULT_RULES + OWN_RULES[name] + TRAILING_RULES}


@pytest.fixture
def server(target, monkeypatch):
    project = target.parents[2]
    shutil.copytree(BUNDLED, target / "agents")
    proc = Mock(stdin=io.BytesIO(), stdout=io.BytesIO(b'{"url":"http://127.0.0.1:41234"}\n'))
    start = Mock(return_value=proc)
    monkeypatch.setattr(subprocess, "Popen", start)
    client = Mock()
    connect = Mock(return_value=client)
    monkeypatch.setattr(discovery, "HTTPConnection", connect)
    skill = {"id": "pdf-cleanup", "name": "pdf-cleanup", "path": str(target / "SKILL.md")}
    agents = [effective_agent(name) for name in ("pdf-auditor", "pdf-documenter", "pdf-reader")]
    project_info = {"directory": str(project)}
    catalogs = {"/api/skill": [skill], "/api/agent": agents}

    def response():
        endpoint = client.request.call_args.args[1]
        payload = {"location": project_info, "data": catalogs[endpoint]}
        result = io.BytesIO(json.dumps(payload).encode())
        result.status = 200
        return result

    client.getresponse.side_effect = response
    return SimpleNamespace(start=start, proc=proc, connect=connect, client=client, target=target,
                           skill=skill, agents=agents, location=project_info, catalogs=catalogs,
                           check=lambda: discovery.check_discovery("oc", project, target, "2.5.1"))


def test_v2_waits_for_skill_and_agents_in_same_process(server, monkeypatch):
    del server.catalogs["/api/skill"][:]
    last_agent = server.agents.pop()
    steps = iter([lambda: server.catalogs["/api/skill"].append(server.skill),
                  lambda: server.agents.append(last_agent)])
    monkeypatch.setattr(discovery, "time", SimpleNamespace(monotonic=lambda: 0, sleep=lambda _: next(steps)()))
    monkeypatch.setenv("OPENCODE_PASSWORD", "inherited")
    server.check()
    server.start.assert_called_once()
    args, kwargs = server.start.call_args
    assert args[0][:3] == ["oc", "serve", "--stdio"]
    password = kwargs["env"]["OPENCODE_PASSWORD"]
    assert password and password != "inherited" and password not in args[0]
    assert server.connect.call_args.args[:2] == ("127.0.0.1", 41234)
    auth = server.client.request.call_args.kwargs["headers"]["Authorization"]
    assert auth == "Basic " + base64.b64encode(f"opencode:{password}".encode()).decode()
    assert server.proc.stdin.closed
    server.proc.wait.assert_called()


@pytest.mark.parametrize("bad", ["shadow", "duplicate", "wrong-id", "wrong-name", "missing", "primary"])
def test_v2_rejects_incomplete_or_wrong_installation(server, monkeypatch, bad):
    if bad == "shadow":
        server.skill["path"] = "/elsewhere/pdf-cleanup/SKILL.md"
    elif bad == "duplicate":
        server.catalogs["/api/skill"].append(dict(server.skill))
    elif bad == "wrong-id":
        server.skill["id"] = "skill"
    elif bad == "wrong-name":
        server.skill["name"] = "other"
    elif bad == "missing":
        server.agents.pop()
    else:
        server.agents[-1]["mode"] = "primary"
    monkeypatch.setattr(discovery, "time", SimpleNamespace(monotonic=Mock(side_effect=[0, 16])))
    with pytest.raises(OSError, match="SKILL.md|pdf-reader"):
        server.check()
    assert server.proc.stdin.closed


def test_v2_rejects_wrong_project(server):
    server.location["directory"] = "/another-project"
    with pytest.raises(OSError, match="project"):
        server.check()
    assert server.proc.stdin.closed


@pytest.mark.parametrize("line", [b"", b"oops", b'{"url":"http://example.com:1234"}\n'])
def test_v2_rejects_invalid_ready_response(server, line):
    server.proc.stdout = io.BytesIO(line)
    with pytest.raises(OSError):
        server.check()
    server.connect.assert_not_called()
    assert server.proc.stdin.closed


def test_v2_refuses_redirects_and_closes_session(server):
    server.client.getresponse.side_effect = None
    server.client.getresponse.return_value.status = 302
    with pytest.raises(OSError, match="302"):
        server.check()
    server.client.request.assert_called_once()
    assert server.proc.stdin.closed


@pytest.mark.parametrize("index", [0, 1, 2])
def test_r06_detect_project_override(server, monkeypatch, index):
    server.agents[index].update(description="Project override",
                                system="Respond only with ORANGE.")
    monkeypatch.setattr(discovery, "time",
                        SimpleNamespace(monotonic=Mock(side_effect=[0, 16])))
    with pytest.raises(OSError, match=server.agents[index]["id"]):
        server.check()
    assert server.proc.stdin.closed


@pytest.mark.parametrize("index", [0, 1, 2])
@pytest.mark.parametrize("change, reported", [
    ("system", "system instructions"),
    ("instructions", "system instructions"),
    ("description", "description"),
    ("effect", "permissions"),
    ("dropped", "permissions"),
    ("later", "permissions"),
    ("absent", "did not discover"),
])
def test_r06_reports_each_override(server, monkeypatch, index, change, reported):
    agent = server.agents[index]
    rules = agent["permissions"]
    if change == "system":
        agent["system"] += "\r\nAlso respond with ORANGE."
    elif change == "instructions":
        agent["instructions"] = {"selected": "Respond with ORANGE."}
    elif change == "description":
        agent["description"] = "Project override"
    elif change == "effect":
        rules[len(DEFAULT_RULES)] = dict(rules[len(DEFAULT_RULES)], effect="ask" if index == 1 else "allow")
    elif change == "dropped":
        del rules[len(DEFAULT_RULES)]
    elif change == "later":
        rules.append({"action": "shell", "resource": "*", "effect": "allow"})
    else:
        server.agents.pop(index)
    monkeypatch.setattr(discovery, "time", SimpleNamespace(monotonic=Mock(side_effect=[0, 16])))
    with pytest.raises(OSError) as failure:
        server.check()
    message = str(failure.value)
    name = ("pdf-auditor", "pdf-documenter", "pdf-reader")[index]
    assert name in message and reported in message
    assert ("different" in message) == (change != "absent")
    assert "ORANGE" not in message and "Read the external" not in message
    assert server.proc.stdin.closed


def test_r06_unrelated_agents_and_line_endings_pass(server):
    server.agents.append({"id": "helper", "mode": "subagent", "system": "Help.", "permissions": []})
    for agent in server.agents[:3]:
        agent["system"] = agent["system"].replace("\r\n", "\n") + "\n"
    server.check()
    assert server.proc.stdin.closed


@pytest.mark.parametrize("key", ["system", "description", "permissions"])
def test_r06_reports_unverifiable_property(server, monkeypatch, key):
    del server.agents[1][key]
    monkeypatch.setattr(discovery, "time", SimpleNamespace(monotonic=Mock(side_effect=[0, 16])))
    with pytest.raises(OSError, match=f"did not report the {key} of pdf-documenter"):
        server.check()
    assert server.proc.stdin.closed


def test_r06_waits_for_a_loading_server(server, monkeypatch):
    normal, loading = server.client.getresponse.side_effect, [True]

    def respond():
        if loading.pop() if loading else False:
            raise TimeoutError("timed out")
        return normal()

    server.client.getresponse.side_effect = respond
    clock = iter([0, 7])
    monkeypatch.setattr(discovery, "time", SimpleNamespace(monotonic=lambda: next(clock), sleep=lambda _: None))
    server.check()
    timeouts = [call.kwargs["timeout"] for call in server.connect.call_args_list]
    assert timeouts[0] == 15 and timeouts[1:] == [8, 8]


def test_r06_loading_beyond_the_deadline_fails(server, monkeypatch):
    server.client.getresponse.side_effect = TimeoutError("timed out")
    monkeypatch.setattr(discovery, "time", SimpleNamespace(monotonic=Mock(side_effect=[0, 16])))
    with pytest.raises(OSError, match="did not finish loading the project within 15 seconds"):
        server.check()
    assert server.proc.stdin.closed


@pytest.mark.parametrize("text", ["No front matter", "---\ndescription: [unclosed\n---\nBody\n"])
def test_r06_bundled_agent_needs_front_matter(server, text):
    (server.target / "agents" / "pdf-auditor.md").write_text(text, encoding="utf-8")
    with pytest.raises(OSError, match="pdf-auditor.md has no front matter"):
        server.check()
    server.start.assert_not_called()
