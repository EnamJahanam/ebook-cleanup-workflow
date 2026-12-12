from install_agents import install_agents, is_v2, parse_major


def make_agents(tmp_path):
    src = tmp_path / "agents"
    src.mkdir()
    (src / "pdf-auditor.md").write_text("---\nmode: subagent\n---\naudit")
    (src / "pdf-documenter.md").write_text("---\nmode: subagent\n---\ndocument")
    return src


def test_parse_major():
    assert parse_major("opencode v2.4.5") == 2
    assert parse_major("opencode v1.18.0") == 1
    assert parse_major("garbage") is None


def test_is_v2():
    assert is_v2("opencode v2.4.5")
    assert not is_v2("opencode v1.18.0")
    assert not is_v2("garbage")


def test_install_on_v2(tmp_path):
    src = make_agents(tmp_path)
    target = tmp_path / "target"
    log = install_agents(src, target, "opencode v2.4.5")
    assert (target / "pdf-auditor.md").exists()
    assert (target / "pdf-documenter.md").exists()
    assert all(l.startswith("OK ") for l in log)


def test_skip_on_v1(tmp_path):
    src = make_agents(tmp_path)
    target = tmp_path / "target"
    log = install_agents(src, target, "opencode v1.18.0")
    assert not target.exists()
    assert log[0].startswith("SKIP")


def test_dry_run_copies_nothing(tmp_path):
    src = make_agents(tmp_path)
    target = tmp_path / "target"
    log = install_agents(src, target, "opencode v2.4.5", dry_run=True)
    assert not target.exists()
    assert all(l.startswith("MOVE ") for l in log)


def test_resolve_prefers_cmd_shim_on_windows(monkeypatch):
    import install_agents

    monkeypatch.setattr(install_agents.shutil, "which",
                        lambda n: f"C:/npm/{n}" if n in ("opencode.cmd", "opencode") else None)
    monkeypatch.setattr(install_agents.os, "name", "nt")
    assert install_agents.resolve_opencode("opencode") == "C:/npm/opencode.cmd"
