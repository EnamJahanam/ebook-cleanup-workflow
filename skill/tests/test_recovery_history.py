"""Regression tests for the verification event boundary and recovery decisions."""
from pathlib import Path
import subprocess
import sys

import pytest

from common import load_json, save_json
from run_state import Events, plan_digest, run_lock
from test_review_regressions import Run, call
import archive_done
import audit_done
import recover
import report
import verification_history
import verify


def test_failure_before_verification_event_leaves_previous_attempt(tmp_path, monkeypatch):
    r = Run(tmp_path, "before")
    r.publish()
    before = r.rep.read_bytes()

    def interrupt(*args, **kwargs):
        raise OSError("interrupted event")

    with monkeypatch.context() as patch:
        patch.setattr(Events, "add", interrupt)
        call(verify, r.man, expect=2)
    assert len(list((r.run / "verifications").glob("*.json"))) == 2
    assert r.rep.read_bytes() == before
    call(archive_done, r.man, r.rep)
    assert r.done.read_bytes() == r.orig


def test_failure_after_event_can_rebuild_projection(tmp_path, monkeypatch):
    r = Run(tmp_path, "projection")
    r.publish()
    r.dst.rename(r.base / "aside.pdf")

    def interrupt(*args):
        raise OSError("interrupted report")

    with monkeypatch.context() as patch:
        patch.setattr(verification_history, "save_json", interrupt)
        call(verify, r.man, expect=2)
    call(archive_done, r.man, r.rep, expect=1)
    call(audit_done, r.man, r.rep, expect=1)
    assert r.src.read_bytes() == r.orig
    assert load_json(r.rep)[0]["ok"]
    assert r.recover("rebuild-report")[0] == 0
    assert not load_json(r.rep)[0]["ok"]
    call(audit_done, r.man, r.rep, expect=1)
    assert load_json(r.audit)["outputs_missing"]


@pytest.mark.parametrize("damage", ["archive_attempt", "sequence"])
def test_missing_archive_evidence_blocks_restore(tmp_path, damage):
    r = Run(tmp_path, "tampered")
    r.archive()
    if damage == "sequence":
        sorted((r.run / "events").glob("*.json"))[1].unlink()
    else:
        snapshot = next((r.run / "verifications").glob("*.json"))
        data = load_json(snapshot)
        data["rows"][0]["source_sha256"] = "0" * 64
        save_json(data, snapshot)
    assert r.recover("restore", "--execute")[0] != 0
    assert not r.src.exists() and r.done.read_bytes() == r.orig


def test_fresh_attempt_or_restore_expires_audit(tmp_path):
    r = Run(tmp_path, "refresh")
    r.archive()
    out = r.run / "reports" / "check.md"

    def render():
        call(report, r.man, r.inv, r.rep, "-o", out)
        return out.read_text(encoding="utf-8")

    assert "Audit passed" in render()
    call(verify, r.man)
    assert "Re-audit required" in render()
    call(audit_done, r.man, r.rep)
    assert "Audit passed" in render()
    assert r.recover("restore", "--execute")[0] == 0
    assert "Re-audit required" in render()
    call(audit_done, r.man, r.rep)
    assert "Audit passed" in render()


def test_resume_cannot_enter_locked_run(tmp_path):
    r = Run(tmp_path, "locked")
    r.publish()
    with run_lock(r.run):
        result = subprocess.run(
            [sys.executable, "-B", str(Path(recover.__file__)), "resume", "--run-dir", str(r.run)],
            capture_output=True, timeout=30)
    assert result.returncode == 1 and b"Traceback" not in result.stderr
    assert r.src.read_bytes() == r.orig and not r.done.exists()


def test_legacy_restore_preserves_current_archive_and_old_plan(tmp_path):
    r = Run(tmp_path, "legacy")
    r.archive()
    config = load_json(r.run / "run.json")
    config["schema_version"] = 1
    save_json(config, r.run / "run.json")
    approval = load_json(r.run / "approved.json")
    approval["payload"]["config"] = config
    approval["payload"].pop("visual_evidence")
    approval["digest"] = plan_digest(approval["payload"])
    save_json(approval, r.run / "approved.json")
    for path in sorted((r.run / "events").glob("*.json")):
        event = load_json(path)
        event["plan_sha256"] = approval["digest"]
        if event["operation"] == "verification_completed":
            path.unlink()
            continue
        for field in ("attempt_id", "verification_sha256", "mtime_ns"):
            event.pop(field, None)
        path.unlink()
        seq = len([p for p in (r.run / "events").glob("*.json") if p < path]) + 1
        save_json(event, path.with_name(f"{seq:012d}.json"))
    before = (r.run / "approved.json").read_bytes()
    assert r.recover("resume")[0] != 0
    assert r.recover("restore", "--execute")[0] == 0
    assert r.src.read_bytes() == r.done.read_bytes() == r.orig
    assert (r.run / "approved.json").read_bytes() == before


def test_interrupted_restore_resumes_without_staging_conflict(tmp_path, monkeypatch):
    r = Run(tmp_path, "staged")
    r.archive()
    import publish
    from contextlib import contextmanager
    from tempfile import mkdtemp

    @contextmanager
    def leave_stage(**kwargs):
        yield mkdtemp(**kwargs)

    real = Events.add

    def interrupt(self, name, operation, **kwargs):
        if operation == "restored":
            raise OSError("completion interrupted")
        return real(self, name, operation, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(publish, "TemporaryDirectory", leave_stage)
        patch.setattr(Events, "add", interrupt)
        assert r.recover("restore", "--execute")[0] != 0
    assert r.src.read_bytes() == r.orig
    assert r.recover("resume")[0] == 0
    assert not list(r.src.parent.glob(".pdf-cleanup-*"))
    assert r.src.read_bytes() == r.done.read_bytes() == r.orig


def test_restore_with_directory_at_output(tmp_path):
    r = Run(tmp_path, "output-conflict")
    r.archive()
    r.dst.unlink()
    r.dst.mkdir()
    call(verify, r.man, expect=1)
    call(audit_done, r.man, r.rep, expect=1)
    assert r.recover("restore", "--execute")[0] == 0
    assert r.src.read_bytes() == r.done.read_bytes() == r.orig
    assert r.dst.is_dir()


def test_refresh_before_first_audit(tmp_path):
    import make_audit_html
    r = Run(tmp_path, "refresh-html", "retain")
    r.publish()
    target = r.run / "reports" / "preliminary.html"
    for _ in range(2):
        call(make_audit_html, r.man, r.inv, r.rep, r.audit, "-o", target)
        assert "Re-audit required" in target.read_text(encoding="utf-8")
