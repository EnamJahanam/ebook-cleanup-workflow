"""Offline discovery probes. Never start the user's OpenCode during pytest."""
import base64
import io
import json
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


@pytest.fixture
def server(target, monkeypatch):
    project = target.parents[2]
    proc = Mock(stdin=io.BytesIO(), stdout=io.BytesIO(b'{"url":"http://127.0.0.1:41234"}\n'))
    start = Mock(return_value=proc)
    monkeypatch.setattr(subprocess, "Popen", start)
    client = Mock()
    connect = Mock(return_value=client)
    monkeypatch.setattr(discovery, "HTTPConnection", connect)
    skill = {"id": "pdf-cleanup", "name": "pdf-cleanup", "path": str(target / "SKILL.md")}
    agents = [{"id": name, "mode": "subagent"} for name in ("pdf-auditor", "pdf-documenter")]
    project_info = {"directory": str(project)}
    catalogs = {"/api/skill": [skill], "/api/agent": agents}

    def response():
        endpoint = client.request.call_args.args[1]
        payload = {"location": project_info, "data": catalogs[endpoint]}
        result = io.BytesIO(json.dumps(payload).encode())
        result.status = 200
        return result

    client.getresponse.side_effect = response
    return SimpleNamespace(start=start, proc=proc, connect=connect, client=client,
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
    with pytest.raises(OSError, match="SKILL.md|pdf-documenter"):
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
