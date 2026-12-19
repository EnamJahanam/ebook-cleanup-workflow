from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from package_skill import REQUIRED_FILES, SKILL_SOURCE, package_skill
from qualify_release import ENTRYPOINTS
from update_skill import update_skill


def provide_release(root: Path, release: str) -> Path:
    source = root / f"source-{release}"
    for name in REQUIRED_FILES:
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{release}: {name}\n", encoding="utf-8")
    return package_skill(root / f"release-{release}", source)


def _digest(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def test_packaging_copies_allowlisted_files_only(tmp_path):
    canonical_fixture = tmp_path / "pretend checkout"
    for name in (*REQUIRED_FILES, "tests/test_demo.py"):
        path = canonical_fixture / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(name, encoding="utf-8")
    for name in ("scripts/__pycache__/inventory.pyc", "work/manifest.json",
                 "reports/preview.html", "Books/sample.mobi", "scripts/sample.log",
                 "scripts/run.json", "agents/private-agent.md"):
        path = canonical_fixture / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("exclude this", encoding="utf-8")

    packaged = package_skill(tmp_path / "portable package \u0394", canonical_fixture)
    actual = {path.relative_to(packaged).as_posix() for path in packaged.rglob("*") if path.is_file()}
    assert actual == set(REQUIRED_FILES) | {"tests/test_demo.py"}
    with pytest.raises(FileExistsError):
        package_skill(packaged.parent, canonical_fixture)


def test_legacy_launcher_forwards_arguments_and_status(tmp_path):
    legacy = SKILL_SOURCE.parent / "workflow" / "scripts" / "inventory.py"
    output = tmp_path / "inventory \u0394.json"
    env = dict(os.environ, PYTHONIOENCODING="cp1252")
    result = subprocess.run([sys.executable, "-B", str(legacy), str(tmp_path / "missing"),
                             "-o", str(output)],
                            cwd=tmp_path, env=env, capture_output=True, timeout=30)
    assert result.returncode == 2
    assert b"Traceback" not in result.stderr
    assert not output.exists()

    source = tmp_path / "source"
    source.mkdir()
    result = subprocess.run([sys.executable, "-B", str(legacy), str(source), "-o", str(output)],
                            cwd=tmp_path, env=env, capture_output=True, timeout=30)
    assert result.returncode == 0
    assert json.loads(output.read_text(encoding="utf-8")) == []


def test_upgrades_and_rolls_back_with_two_run_histories(tmp_path):
    versions = {name: provide_release(tmp_path, name) for name in ("v1", "v2", "v3")}
    project = tmp_path / "ebook project"
    destination = project / ".opencode" / "skills" / "pdf-cleanup"
    agents = project / ".opencode" / "agents"
    history = tmp_path / "external update history"
    shutil.copytree(versions["v1"], destination)
    shutil.copytree(versions["v1"] / "agents", agents)
    custom_file = destination / "references" / "local notes.md"
    custom_file.write_bytes(b"keep these private notes")
    custom_agent = agents / "local-agent.md"
    custom_agent.write_bytes(b"keep this agent")

    (destination / "work").mkdir()
    (destination / "reports").mkdir()
    (destination / "work" / "run-one.json").write_bytes(b"legacy run one")
    (destination / "reports" / "run-one.html").write_bytes(b"legacy report one")
    (destination / "work" / "run-two.json").write_bytes(b"legacy run two")
    (destination / "reports" / "run-two.html").write_bytes(b"legacy report two")

    def qualify(staged: Path, working: Path):
        assert staged.parent.resolve() == working.resolve()
        assert staged / "requirements.txt" != destination / "requirements.txt"
        assert (staged / "requirements.txt").is_file()

    def discovered_v2():
        for name in ("pdf-auditor.md", "pdf-documenter.md", "pdf-reader.md"):
            assert _digest(agents / name) == _digest(versions["v2"] / "agents" / name)
        assert _digest(destination / "SKILL.md") == _digest(versions["v2"] / "SKILL.md")

    record_path = update_skill(versions["v2"], destination, agents, history, revision="v2",
                               previous=versions["v1"], previous_revision="v1",
                               version_output="2.4.5", discover=discovered_v2, verify=qualify)
    record = json.loads(record_path.read_text(encoding="utf-8"))
    assert record["status"] == "active"
    assert record["previous_revision"] == "v1"
    assert "SKILL.md" in record["skill_changes"]
    assert (Path(record["previous_skill"]) / "SKILL.md").is_file()
    legacy_paths = [record_path.parent / filename for filename in
                    ("work/run-one.json", "reports/run-one.html", "work/run-two.json", "reports/run-two.html")]
    assert [path.read_bytes() for path in legacy_paths] == [
        b"legacy run one", b"legacy report one", b"legacy run two", b"legacy report two"
    ]
    assert not (destination / "work").exists()

    active_paths = [destination / "SKILL.md", agents / "pdf-auditor.md", agents / "pdf-documenter.md",
                    agents / "pdf-reader.md", custom_file, custom_agent, *legacy_paths]
    before = {path: _digest(path) for path in active_paths}

    def discovery_failed():
        assert _digest(destination / "SKILL.md") == _digest(versions["v3"] / "SKILL.md")
        for name in ("pdf-auditor.md", "pdf-documenter.md", "pdf-reader.md"):
            assert _digest(agents / name) == _digest(versions["v3"] / "agents" / name)
        raise OSError("OpenCode discovery failure")

    with pytest.raises(OSError, match="OpenCode discovery failure"):
        update_skill(versions["v3"], destination, agents, history, revision="v3",
                     previous=versions["v2"], previous_revision="v2",
                     version_output="2.4.5", discover=discovery_failed, verify=qualify)
    assert {path: _digest(path) for path in active_paths} == before
    records = [json.loads(path.read_text(encoding="utf-8")) for path in history.glob("*/update.json")]
    assert {(record["revision"], record["status"]) for record in records} == {
        ("v2", "active"), ("v3", "rolled_back")
    }


def test_update_preserves_modified_managed_file(tmp_path):
    previous = provide_release(tmp_path, "previous")
    candidate = provide_release(tmp_path, "candidate")
    destination = tmp_path / "installed" / "pdf-cleanup"
    shutil.copytree(previous, destination)
    modified = destination / "references" / "conventions.md"
    modified.write_bytes(b"workspace-specific policy")
    with pytest.raises(OSError, match="Managed skill has local changes"):
        update_skill(candidate, destination, tmp_path / "agents", tmp_path / "history",
                     revision="new", previous=previous, previous_revision="old",
                     version_output="1.18.35", discover=lambda: None, verify=lambda *_: None)
    assert modified.read_bytes() == b"workspace-specific policy"
    assert _digest(destination / "SKILL.md") == _digest(previous / "SKILL.md")


def test_copied_upgrade_detects_agent_conflict_before_activation(tmp_path):
    previous = provide_release(tmp_path, "previous")
    candidate = provide_release(tmp_path, "candidate")
    destination = shutil.copytree(previous, tmp_path / "installed" / "pdf-cleanup")
    agents = shutil.copytree(previous / "agents", tmp_path / "agents")
    (agents / "pdf-documenter.md").write_bytes(b"local edits")
    history = tmp_path / "history"
    with pytest.raises(OSError, match="local changes.*pdf-documenter"):
        update_skill(candidate, destination, agents, history, revision="new",
                     previous=previous, previous_revision="old", version_output="2.4.5",
                     discover=lambda: pytest.fail("discovery"), verify=lambda *_: None)
    assert (agents / "pdf-documenter.md").read_bytes() == b"local edits"
    assert _digest(agents / "pdf-auditor.md") == _digest(previous / "agents/pdf-auditor.md")
    assert _digest(destination / "SKILL.md") == _digest(previous / "SKILL.md")
    assert not history.exists()


def test_r04_keep_changes_during_discovery(tmp_path):
    old, new = (provide_release(tmp_path, name) for name in ("old", "new"))
    dest = tmp_path / "project/skills/pdf-cleanup"
    agents = tmp_path / "project/agents"
    history = tmp_path / "history"
    shutil.copytree(old, dest)
    shutil.copytree(old / "agents", agents)

    def fail():
        (dest / "notes.md").write_bytes(b"new content")
        raise OSError("discovery failed")

    with pytest.raises(OSError):
        update_skill(new, dest, agents, history, revision="new", previous=old,
                     previous_revision="old", version_output="2.5.1",
                     verify=lambda *_: None, discover=fail)
    record = json.loads(next(history.glob("*/update.json")).read_bytes())
    assert (dest / "SKILL.md").read_bytes() == (old / "SKILL.md").read_bytes()
    assert (Path(record["preserved_candidate"]) / "notes.md").read_bytes() == b"new content"


@pytest.mark.parametrize("discovery", ["passes", "fails"])
def test_upgrade_from_a_release_without_the_reader(tmp_path, discovery):
    old, new = (provide_release(tmp_path, name) for name in ("old", "new"))
    (old / "agents" / "pdf-reader.md").unlink()  # Released before the reader existed.
    dest = shutil.copytree(old, tmp_path / "project/skills/pdf-cleanup")
    agents = shutil.copytree(old / "agents", tmp_path / "project/agents")
    history = tmp_path / "history"

    def discover():
        assert _digest(agents / "pdf-reader.md") == _digest(new / "agents/pdf-reader.md")
        if discovery == "fails":
            raise OSError("discovery failed")

    run = lambda: update_skill(new, dest, agents, history, revision="new", previous=old,
                               previous_revision="old", version_output="2.5.1",
                               verify=lambda *_: None, discover=discover)
    if discovery == "passes":
        assert json.loads(run().read_bytes())["status"] == "active"
        assert tree(dest) == tree(new) and tree(agents) == tree(new / "agents")
        return
    with pytest.raises(OSError, match="discovery failed"):
        run()
    assert tree(dest) == tree(old) and tree(agents) == tree(old / "agents")
    assert not (agents / "pdf-reader.md").exists()


def tree(root: Path) -> dict:
    return {path.relative_to(root).as_posix(): path.read_bytes() if path.is_file() else None
            for path in root.rglob("*")}


@pytest.mark.parametrize("discovery", ["passes", "fails"])
@pytest.mark.parametrize("edit", [None, "added", "deleted", "managed", "pdf-auditor.md", "pdf-documenter.md",
                                  "pdf-reader.md"])
def test_r04_edits_during_discovery_are_kept(tmp_path, discovery, edit):
    old, new = (provide_release(tmp_path, name) for name in ("old", "new"))
    dest = shutil.copytree(old, tmp_path / "project/skills/pdf-cleanup")
    agents = shutil.copytree(old / "agents", tmp_path / "project/agents")
    history = tmp_path / "history"

    def discover():
        if edit == "added":
            (dest / "notes.md").write_bytes(b"added")
        elif edit == "deleted":
            (dest / "references/conventions.md").unlink()
        elif edit == "managed":
            (dest / "SKILL.md").write_bytes(b"managed edit")
        elif edit:
            (agents / edit).write_bytes(b"agent edit")
        if discovery == "fails":
            raise OSError("discovery failed")

    run = lambda: update_skill(new, dest, agents, history, revision="new", previous=old,
                               previous_revision="old", version_output="2.5.1",
                               verify=lambda *_: None, discover=discover)
    if discovery == "passes" and edit is None:
        record = json.loads(run().read_bytes())
        assert record["status"] == "active"
        assert tree(dest) == tree(new) and tree(agents) == tree(new / "agents")
        return
    with pytest.raises(OSError, match="discovery failed" if discovery == "fails" else "CONFLICT"):
        run()
    record = json.loads(next(history.glob("*/update.json")).read_bytes())
    kept = Path(record["preserved_candidate"])
    assert kept.is_relative_to(history)
    assert tree(dest) == tree(old)
    if edit and edit.endswith(".md"):
        assert record["status"] == "rollback_incomplete"
        assert record["agent_conflicts"] == [str(agents / edit)]
        assert (agents / edit).read_bytes() == b"agent edit"
        assert (Path(record["agent_backups"]) / edit).read_bytes() == (old / "agents" / edit).read_bytes()
        others = [name for name in ("pdf-auditor.md", "pdf-documenter.md", "pdf-reader.md") if name != edit]
        for other in others:
            assert (agents / other).read_bytes() == (old / "agents" / other).read_bytes()
        assert tree(kept) == tree(new)
        return
    assert tree(agents) == tree(old / "agents")
    expected = tree(new)
    if edit == "added":
        expected["notes.md"] = b"added"
    elif edit == "deleted":
        del expected["references/conventions.md"]
    elif edit == "managed":
        expected["SKILL.md"] = b"managed edit"
    assert tree(kept) == expected
    assert record["status"] == ("rolled_back_preserved_edits" if edit else "rolled_back")
    assert record["candidate_changes"] == ({"added": ["notes.md"], "deleted": ["references/conventions.md"],
                                            "managed": ["SKILL.md"]}[edit] if edit else [])


def test_r05_recover_interrupted_swap(tmp_path):
    old, new = (provide_release(tmp_path, name) for name in ("old", "new"))
    dest = tmp_path / "project/skills/pdf-cleanup"
    agents = tmp_path / "project/agents"
    history = tmp_path / "history"
    shutil.copytree(old, dest)
    shutil.copytree(old / "agents", agents)
    driver = """
import os, sys
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tools'))
from update_skill import update_skill
old, new, dest, agents, history = map(Path, sys.argv[1:])
rename = Path.rename
def stop_after_backup(path, target):
    result = rename(path, target)
    if path == dest:
        os._exit(77)
    return result
Path.rename = stop_after_backup
update_skill(new, dest, agents, history, revision='new', previous=old,
             previous_revision='old', version_output='2.5.1',
             verify=lambda *_: None, discover=lambda: None)
"""
    result = subprocess.run([sys.executable, "-B", "-c", driver, old, new, dest,
                             agents, history], cwd=SKILL_SOURCE.parent, timeout=30)
    assert result.returncode == 77
    from activation import recover_install
    record = next(history.glob("*/update.json"))
    for _ in range(2):
        recover_install(record, dest, agents, execute=True)
        assert (dest / "SKILL.md").read_bytes() == (old / "SKILL.md").read_bytes()


INTERRUPT = """
import os, sys
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tools'))
import update_skill as updater, install_agents, activation
point, old, new, dest, agents, history = sys.argv[1], *map(Path, sys.argv[2:])
rename, replace, save = Path.rename, install_agents.os.replace, updater.save_json
def renamed(path, target):
    result = rename(path, target)
    if (point == 'move_prior' and path == dest) or (point == 'expose' and target == dest):
        os._exit(77)
    return result
def replaced(source, target):
    replace(source, target)
    if point == Path(target).name:
        os._exit(77)
def saved(record, path):
    save(record, path)
    if point == 'commit' and record.get('status') == 'active':
        os._exit(77)
Path.rename, install_agents.os.replace, updater.save_json = renamed, replaced, saved
def discover():
    if point == 'discovery':
        os._exit(77)
updater.update_skill(new, dest, agents, history, revision='new', previous=old if dest.exists() else None,
                     previous_revision='old' if dest.exists() else None, version_output='2.5.1',
                     verify=lambda *_: None, discover=discover)
"""

RECOVER_ONCE = """
import os, sys
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tools'))
from activation import recover_install
record, dest, agents = map(Path, sys.argv[1:])
rename = Path.rename
def renamed(path, target):
    rename(path, target)
    os._exit(78)
Path.rename = renamed
recover_install(record, dest, agents, execute=True)
"""


def interrupted(tmp_path, point, first_install=False):
    old, new = (provide_release(tmp_path, name) for name in ("old", "new"))
    dest = tmp_path / "project/skills/pdf-cleanup"
    agents = tmp_path / "project/agents"
    history = tmp_path / "history"
    if not first_install:
        shutil.copytree(old, dest)
        shutil.copytree(old / "agents", agents)
    (history / "earlier-run").mkdir(parents=True)
    (history / "earlier-run/report.html").write_bytes(b"prior history")
    result = subprocess.run([sys.executable, "-B", "-c", INTERRUPT, point, old, new, dest, agents, history],
                            cwd=SKILL_SOURCE.parent, timeout=60)
    assert result.returncode == 77
    record = next(history.glob("pdf-cleanup-update-*/update.json"))
    return old, new, dest, agents, history, record


POINTS = ["move_prior", "expose", "pdf-auditor.md", "pdf-documenter.md", "pdf-reader.md", "discovery", "commit"]


@pytest.mark.parametrize("point,first_install", [(point, first) for first in (False, True) for point in POINTS
                                                  if not (first and point == "move_prior")])
def test_r05_recover_after_each_step(tmp_path, point, first_install):
    from activation import pointer_path, recover_install
    old, new, dest, agents, history, record = interrupted(tmp_path, point, first_install)

    with pytest.raises(OSError, match="unresolved"):
        update_skill(new, dest, agents, history, revision="again", previous=old, previous_revision="old",
                     version_output="2.5.1", verify=lambda *_: None, discover=lambda: None)
    before = (tree(dest) if dest.exists() else None, tree(agents) if agents.exists() else None)
    inspected = recover_install(record, dest, agents)
    assert inspected["conflicts"] == [] and inspected["actions"] and not inspected["executed"]
    assert (tree(dest) if dest.exists() else None, tree(agents) if agents.exists() else None) == before

    for attempt in range(2):
        outcome = recover_install(record, dest, agents, execute=True)
        assert outcome["conflicts"] == []
        assert outcome["executed"] == (attempt == 0)
        assert not pointer_path(dest).exists()
        if point == "commit":
            assert tree(dest) == tree(new) and tree(agents) == tree(new / "agents")
        elif first_install:
            assert not dest.exists() and tree(agents) == {}
        else:
            assert tree(dest) == tree(old) and tree(agents) == tree(old / "agents")
    saved = json.loads(record.read_bytes())
    assert saved["status"] == ("active" if point == "commit" else "recovered")
    assert (history / "earlier-run/report.html").read_bytes() == b"prior history"
    if point not in ("commit", "move_prior"):
        [kept] = saved["recovered_candidates"]
        assert Path(kept).is_relative_to(history) and (Path(kept) / "SKILL.md").read_bytes() == (
            new / "SKILL.md").read_bytes()
    leftover = list(dest.parent.glob(".pdf-cleanup-update-*"))
    if point == "commit" and not first_install:
        # A committed update keeps the prior skill as its recorded previous_skill.
        assert [path / "previous" for path in leftover] == [Path(saved["previous_skill"])]
        assert tree(Path(saved["previous_skill"])) == tree(old)
    else:
        assert not leftover


def test_r05_recovery_interrupted_twice(tmp_path):
    from activation import recover_install
    old, new, dest, agents, history, record = interrupted(tmp_path, "pdf-documenter.md")
    for _ in range(2):
        result = subprocess.run([sys.executable, "-B", "-c", RECOVER_ONCE, record, dest, agents],
                                cwd=SKILL_SOURCE.parent, timeout=60)
        assert result.returncode == 78
    outcome = recover_install(record, dest, agents, execute=True)
    assert outcome["conflicts"] == [] and outcome["executed"]
    assert tree(dest) == tree(old) and tree(agents) == tree(old / "agents")


@pytest.mark.parametrize("fault", ["changed_backup", "wrong_root", "other_record"])
def test_r05_unsafe_recovery_changes_nothing(tmp_path, fault):
    from activation import recover_install
    old, new, dest, agents, history, record = interrupted(tmp_path, "expose")
    target = dest
    if fault == "changed_backup":
        backup = Path(json.loads(record.read_bytes())["backup"])
        (backup / "SKILL.md").write_bytes(b"changed while moved aside")
    elif fault == "wrong_root":
        target = tmp_path / "elsewhere/skills/pdf-cleanup"
        shutil.copytree(old, target)
    else:
        other = record.parent.parent / "pdf-cleanup-update-other/update.json"
        other.parent.mkdir()
        other.write_bytes(record.read_bytes().replace(b'"operation_id": "', b'"operation_id": "0'))
        record = other
    before = {root: tree(root) for root in (tmp_path / "project", tmp_path / "elsewhere", history) if root.exists()}
    for execute in (False, True):
        outcome = recover_install(record, target, agents, execute=execute)
        assert outcome["conflicts"] and not outcome["executed"]
    assert {root: tree(root) for root in before} == before


@pytest.mark.parametrize("held", ["skill", "agents", "legacy"])
def test_r05_overlapping_updates_are_refused(tmp_path, held):
    from activation import skill_lock
    from install_agents import agent_lock
    old, new = (provide_release(tmp_path, name) for name in ("old", "new"))
    dest = shutil.copytree(old, tmp_path / "project/skills/pdf-cleanup")
    agents = shutil.copytree(old / "agents", tmp_path / "project/agents")
    run = lambda: update_skill(new, dest, agents, tmp_path / "history", revision="new", previous=old,
                               previous_revision="old", version_output="2.5.1",
                               verify=lambda *_: None, discover=lambda: None)
    if held == "legacy":
        (dest.parent / ".pdf-cleanup-update.lock").mkdir()
        with pytest.raises(OSError, match="earlier updater left a lock directory"):
            run()
        assert (dest.parent / ".pdf-cleanup-update.lock").is_dir()
    else:
        with skill_lock(dest) if held == "skill" else agent_lock(agents):
            with pytest.raises(OSError, match="already in progress"):
                run()
        assert json.loads(run().read_bytes())["status"] == "active"
    assert tree(dest) == (tree(old) if held == "legacy" else tree(new))


def test_release_inventory_matches_checkout():
    modules = {path.relative_to(SKILL_SOURCE).as_posix() for folder in ("scripts", "tests")
               for path in (SKILL_SOURCE / folder).glob("*.py")}
    assert modules == {name for name in REQUIRED_FILES if name.endswith(".py")}
    assert set(ENTRYPOINTS) == {Path(name).stem for name in modules if name.startswith("scripts/")
                               and "__main__" in (SKILL_SOURCE / name).read_text(encoding="utf-8")}


@pytest.fixture(scope="module")
def release_fixture(tmp_path_factory):
    return provide_release(tmp_path_factory.mktemp("release"), "complete")


@pytest.mark.parametrize("missing", REQUIRED_FILES)
def test_f13_incomplete(tmp_path, missing, release_fixture):
    original = release_fixture / missing
    saved = original.read_bytes()
    original.unlink()
    try:
        with pytest.raises(OSError, match=Path(missing).name):
            package_skill(tmp_path / "second", release_fixture)
        assert not (tmp_path / "second/pdf-cleanup").exists()
    finally:
        original.write_bytes(saved)


def test_staged_release_lost_file_is_not_published(tmp_path, monkeypatch, release_fixture):
    copy = shutil.copy2

    def lose_apply(source, destination):
        if source.name != "apply.py":
            copy(source, destination)

    monkeypatch.setattr(shutil, "copy2", lose_apply)
    with pytest.raises(OSError, match="apply.py"):
        package_skill(tmp_path, release_fixture)
    assert not (tmp_path / "pdf-cleanup").exists()


@pytest.mark.parametrize("fault", ["broken_import", "trivial_suite", "missing"])
def test_failed_qualification_prevents_activation(tmp_path, monkeypatch, fault):
    candidate = package_skill(tmp_path / "candidate")
    previous = provide_release(tmp_path, "previous")
    destination = shutil.copytree(previous, tmp_path / "installed" / "pdf-cleanup")
    agents = shutil.copytree(previous / "agents", tmp_path / "agents")
    history = tmp_path / "history"
    history.mkdir()
    (history / "existing").write_bytes(b"prior update")
    for name in ("work", "reports"):
        (destination / name).mkdir()
        (destination / name / "prior.json").write_bytes(b"run history")

    def snapshot():
        return {p: _digest(p) if p.is_file() else None
                for root in (destination.parent, history, agents) for p in root.rglob("*")}

    before = snapshot()
    if fault == "broken_import":
        (candidate / "scripts/inventory.py").write_text("import missing_qualification_module")
        (tmp_path / "missing_qualification_module.py").write_text('print("usage: fake")')
        monkeypatch.setenv("PYTHONPATH", str(tmp_path))
        error = subprocess.CalledProcessError
    elif fault == "trivial_suite":
        for module in (candidate / "tests").glob("test_*.py"):
            module.write_text("", encoding="utf-8")
        (candidate / "tests/test_cli.py").write_text("def test_trivial(): pass")
        error = OSError
    else:
        (candidate / "scripts/verify.py").unlink()
        error = OSError

    with pytest.raises(error) as caught:
        update_skill(candidate, destination, agents, history, revision="new", previous=previous,
                     previous_revision="old", version_output="2.4.5",
                     discover=lambda: pytest.fail("unexpected discovery"))
    if fault == "broken_import":
        assert b"missing_qualification_module" in caught.value.stderr
    elif fault == "trivial_suite":
        assert "No tests collected" in str(caught.value)
    else:
        assert "verify.py" in str(caught.value)
    assert snapshot() == before
