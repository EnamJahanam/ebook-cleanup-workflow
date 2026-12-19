import hashlib
import shutil
import subprocess

import pytest
from install_agents import install_agents, is_v2, parse_major


def make_agents(tmp_path):
    src = tmp_path / "agents"
    src.mkdir()
    (src / "pdf-auditor.md").write_text("---\nmode: subagent\n---\naudit")
    (src / "pdf-documenter.md").write_text("---\nmode: subagent\n---\ndocument")
    (src / "pdf-reader.md").write_text("---\nmode: subagent\n---\nread")
    return src


def two_agent_release(tmp_path):
    """A release from before the reader: only the auditor and the documenter."""
    src = tmp_path / "release-two"
    src.mkdir()
    (src / "pdf-auditor.md").write_text("---\nmode: subagent\n---\naudit v1")
    (src / "pdf-documenter.md").write_text("---\nmode: subagent\n---\ndocument v1")
    return src


def three_agent_release(tmp_path):
    """The next release: all three agents, the first two changed so they report UPDATE."""
    src = tmp_path / "release-three"
    src.mkdir()
    (src / "pdf-auditor.md").write_text("---\nmode: subagent\n---\naudit v2")
    (src / "pdf-documenter.md").write_text("---\nmode: subagent\n---\ndocument v2")
    (src / "pdf-reader.md").write_text("---\nmode: subagent\n---\nread v2")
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
    assert (target / "pdf-reader.md").exists()
    assert all(l.startswith("OK ") for l in log)


def test_skip_on_v1(tmp_path):
    src = make_agents(tmp_path)
    target = tmp_path / "target"
    log = install_agents(src, target, "opencode v1.18.0")
    assert not target.exists()
    assert log[0].startswith("SKIP")


def test_dry_run_copies_nothing(tmp_path):
    source = make_agents(tmp_path)
    target = tmp_path / "agents-installed"
    target.mkdir()
    existing = target / "pdf-auditor.md"
    existing.write_bytes(b"local customization")
    log = install_agents(source, target, "opencode v2.4.5", dry_run=True)
    assert existing.read_bytes() == b"local customization"
    assert not (target / "pdf-documenter.md").exists()
    assert [line.split()[0] for line in log] == ["CONFLICT", "INSTALL", "INSTALL"]


def agent_hashes(target):
    return {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in target.iterdir() if path.is_file()}


@pytest.mark.parametrize("failing", ["pdf-auditor.md", "pdf-documenter.md", "pdf-reader.md"])
def test_agent_failure_restores_existing_set(tmp_path, monkeypatch, failing):
    import install_agents as installer

    source = make_agents(tmp_path)
    target = tmp_path / "installed"
    target.mkdir()
    (target / "pdf-auditor.md").write_bytes(b"previous auditor")
    (target / "pdf-documenter.md").write_bytes(b"previous documenter")
    (target / "custom.md").write_bytes(b"unmanaged custom agent")
    previous = shutil.copytree(target, tmp_path / "previous")
    before = agent_hashes(target)
    replace = installer.os.replace

    def fail_replacing(staged, destination):
        if destination.name == failing:
            raise OSError("injected installation failure")
        replace(staged, destination)

    monkeypatch.setattr(installer.os, "replace", fail_replacing)
    with pytest.raises(OSError, match="injected installation failure"):
        install_agents(source, target, "opencode v2.4.5", previous_source=previous)
    assert agent_hashes(target) == before
    assert len(list(target.iterdir())) == 3


def test_failed_discovery_removes_new_agent_and_restores_previous(tmp_path):
    source = make_agents(tmp_path)
    target = tmp_path / "installed"
    target.mkdir()
    (target / "pdf-auditor.md").write_bytes(b"previous auditor")
    previous = shutil.copytree(target, tmp_path / "previous")
    before = agent_hashes(target)

    def failed_discovery():
        assert (target / "pdf-documenter.md").is_file()
        assert (target / "pdf-reader.md").is_file()
        raise RuntimeError("discovery failed")

    with pytest.raises(RuntimeError, match="discovery failed"):
        install_agents(source, target, "2.4.5", check=failed_discovery, previous_source=previous)
    assert agent_hashes(target) == before


def test_resolve_prefers_cmd_shim_on_windows(monkeypatch):
    import install_agents

    monkeypatch.setattr(install_agents.shutil, "which",
                        lambda n: f"C:/npm/{n}" if n in ("opencode.cmd", "opencode") else None)
    monkeypatch.setattr(install_agents.os, "name", "nt")
    assert install_agents.resolve_opencode("opencode") == "C:/npm/opencode.cmd"


def test_previous_release_and_unchanged_agent(tmp_path):
    source = make_agents(tmp_path)
    target = shutil.copytree(source, tmp_path / "installed")
    auditor = target / "pdf-auditor.md"
    auditor.write_bytes(b"old")
    previous = shutil.copytree(target, tmp_path / "pristine")
    unchanged = target / "pdf-documenter.md"
    before = unchanged.stat().st_ino
    log = install_agents(source, target, "2.4.5", dry_run=True, previous_source=previous)
    assert [line.split()[0] for line in log] == ["UPDATE", "UNCHANGED", "UNCHANGED"]
    assert auditor.read_bytes() == b"old"
    install_agents(source, target, "2.4.5", previous_source=previous)
    assert agent_hashes(source) == agent_hashes(target)
    assert unchanged.stat().st_ino == before


def test_second_agent_conflict_blocks_both_and_cli(tmp_path, monkeypatch, capsys):
    import install_agents as installer

    source = make_agents(tmp_path)
    target = shutil.copytree(source, tmp_path / "installed")
    (target / "pdf-auditor.md").write_bytes(b"old")
    previous = shutil.copytree(target, tmp_path / "pristine")
    (target / "pdf-documenter.md").write_bytes(b"custom")
    before = agent_hashes(target)
    with pytest.raises(OSError, match="local changes.*pdf-documenter"):
        install_agents(source, target, "2.4.5", previous_source=previous)
    monkeypatch.setattr(installer.subprocess, "run", lambda *a, **kw:
                        subprocess.CompletedProcess([], 0, stdout="2.4.5"))
    args = ["--target", str(target), "--previous-source", str(previous)]
    for flags in (["--dry-run"], []):
        assert installer.main([*args, *flags]) == 1
        captured = capsys.readouterr()
        assert "CONFLICT pdf-documenter.md" in captured.out + captured.err
        assert agent_hashes(target) == before


def test_late_agent_edit_rolls_back_first_agent(tmp_path, monkeypatch):
    import install_agents as installer

    source = make_agents(tmp_path)
    target = tmp_path / "installed"
    target.mkdir()
    second = target / "pdf-documenter.md"
    replace = installer.os.replace

    def edit_second(staged, destination):
        replace(staged, destination)
        second.write_bytes(b"late edit")

    monkeypatch.setattr(installer.os, "replace", edit_second)
    with pytest.raises(OSError, match="pdf-documenter"):
        install_agents(source, target, "2.4.5")
    assert second.read_bytes() == b"late edit"
    assert not (target / "pdf-auditor.md").exists()


@pytest.mark.parametrize("discovery", ["passes", "fails"])
@pytest.mark.parametrize("edited", ["pdf-auditor.md", "pdf-documenter.md", "pdf-reader.md", "deleted"])
def test_r04_agent_edited_during_discovery_is_kept(tmp_path, discovery, edited):
    from install_agents import AgentRollbackError

    source = make_agents(tmp_path)
    target = shutil.copytree(source, tmp_path / "installed")
    (target / "pdf-auditor.md").write_bytes(b"old auditor")  # UPDATE; documenter and reader stay UNCHANGED
    previous = shutil.copytree(target, tmp_path / "pristine")

    def check():
        if edited == "deleted":
            (target / "pdf-auditor.md").unlink()
        else:
            (target / edited).write_bytes(b"edit during discovery")
        if discovery == "fails":
            raise RuntimeError("discovery failed")

    with pytest.raises(AgentRollbackError) as caught:
        install_agents(source, target, "2.5.1", check=check, previous_source=previous)
    if edited == "deleted":
        assert caught.value.conflicts == [str(target / "pdf-auditor.md")]
        assert not (target / "pdf-auditor.md").exists()
        assert (caught.value.backups / "pdf-auditor.md").read_bytes() == b"old auditor"
        return
    assert caught.value.conflicts == [str(target / edited)]
    assert (target / edited).read_bytes() == b"edit during discovery"
    if edited == "pdf-auditor.md":
        assert (caught.value.backups / edited).read_bytes() == b"old auditor"
    else:
        assert (target / "pdf-auditor.md").read_bytes() == b"old auditor"


def test_previous_source_cannot_be_active_directory(tmp_path):
    source = make_agents(tmp_path)
    target = shutil.copytree(source, tmp_path / "installed")
    custom = target / "pdf-auditor.md"
    custom.write_bytes(b"custom")
    with pytest.raises(OSError, match="pristine"):
        install_agents(source, target, "2.4.5", previous_source=target)
    assert custom.read_bytes() == b"custom"


def test_a_release_with_a_new_agent_installs_it_beside_the_updated_ones(tmp_path):
    previous, incoming, target = two_agent_release(tmp_path), three_agent_release(tmp_path), tmp_path / "agents"
    shutil.copytree(previous, target)  # Installed by the earlier release, which managed two agents.
    log = install_agents(incoming, target, "2.5.1", previous_source=previous)
    assert sorted(line.split()[1] for line in log) == ["INSTALL", "UPDATE", "UPDATE"]
    assert (target / "pdf-reader.md").read_bytes() == (incoming / "pdf-reader.md").read_bytes()


def test_a_failed_check_removes_the_newly_installed_agent(tmp_path):
    previous, incoming, target = two_agent_release(tmp_path), three_agent_release(tmp_path), tmp_path / "agents"
    shutil.copytree(previous, target)  # Installed by the earlier release, which managed two agents.
    before = agent_hashes(target)
    with pytest.raises(OSError, match="discovery failed"):
        install_agents(incoming, target, "2.5.1", previous_source=previous,
                       check=lambda: (_ for _ in ()).throw(OSError("discovery failed")))
    assert agent_hashes(target) == before and not (target / "pdf-reader.md").exists()
