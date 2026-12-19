"""Regression tests for the verification event boundary and recovery decisions."""
import os
from pathlib import Path
import subprocess
import sys

import pytest

from common import load_json, save_json
from run_state import Events, plan_digest, run_lock
from test_review_regressions import Run, call
import apply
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
    approval["payload"].pop("title_checks")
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


CRASH_DRIVER = """
import importlib, os, sys
sys.path.insert(0, sys.argv[1])
from run_state import Events
real = Events.add
def crash(self, name, operation, **data):
    if operation == sys.argv[2]:
        os._exit(77)
    return real(self, name, operation, **data)
Events.add = crash
importlib.import_module(sys.argv[3]).main(sys.argv[4:])
"""


def crash(operation, module, *args):
    """Run a CLI in a child process that exits abruptly before recording operation."""
    scripts = Path(recover.__file__).parent
    result = subprocess.run([sys.executable, "-B", "-c", CRASH_DRIVER, str(scripts), operation, module,
                             *map(str, args)], capture_output=True, timeout=60)
    assert result.returncode == 77, result.stderr


def crash_restore(r, operation):
    crash(operation, "recover", "restore", "--run-dir", r.run, "--execute")


@pytest.mark.parametrize("operation", ["restored", "restore_stage_closed"])
def test_interrupted_restore_resumes_without_staging_conflict(tmp_path, operation):
    r = Run(tmp_path, "staged")
    r.archive()
    crash_restore(r, operation)
    stages = list(r.src.parent.glob(".pdf-cleanup-*"))
    # A crash before completion leaves the marked stage; a crash at closure has already removed it.
    assert len(stages) == (operation == "restored") and r.src.read_bytes() == r.orig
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


def test_r02_reused_stage_is_private_to_its_new_owner(tmp_path):
    r = Run(tmp_path, "reuse")
    r.archive()
    assert r.recover("restore", "--execute")[0] == 0
    records = [load_json(p) for p in sorted((r.run / "events").glob("*.json"))]
    stage = Path(next(e["stage"] for e in records if e["operation"] == "restore_stage"))
    assert stage.is_relative_to(tmp_path.resolve()) and not stage.exists()
    stage.mkdir()
    note = stage / "notes.txt"
    note.write_bytes(b"local edit")
    assert r.recover("restore", "--execute")[0] == 0
    assert note.read_bytes() == b"local edit"
    assert r.done.read_bytes() == r.src.read_bytes() == r.orig


def test_r01_restore_after_republication(tmp_path, monkeypatch):
    import apply
    import pikepdf
    r = Run(tmp_path, "republish")
    r.archive()
    original_output = load_json(r.rep)[0]["output_sha256"]
    r.dst.unlink()
    assert r.recover("restore", "--execute")[0] == 0
    writer = apply.write_pdf_meta

    def reserialize(path, entry):
        writer(path, entry)
        with pikepdf.open(path, allow_overwriting_input=True) as doc:
            doc.save(path, linearize=True)

    monkeypatch.setattr(apply, "write_pdf_meta", reserialize)
    call(apply, r.man)
    call(verify, r.man)
    assert load_json(r.rep)[0]["output_sha256"] != original_output
    call(audit_done, r.man, r.rep)
    assert r.recover("restore", "--execute")[0] == 0
    assert r.src.read_bytes() == r.done.read_bytes() == r.orig


def republish(r, monkeypatch):
    """Restore an archived original, then publish a different output for it."""
    import apply
    import pikepdf
    r.dst.unlink()
    assert r.recover("restore", "--execute")[0] == 0
    writer = apply.write_pdf_meta

    def reserialize(path, entry):
        writer(path, entry)
        with pikepdf.open(path, allow_overwriting_input=True) as doc:
            doc.save(path, linearize=True)

    with monkeypatch.context() as patch:
        patch.setattr(apply, "write_pdf_meta", reserialize)
        call(apply, r.man)
    call(verify, r.man)


def history(r):
    return {p: p.read_bytes() for folder in ("events", "verifications") for p in (r.run / folder).glob("*.json")
            } | {r.run / "approved.json": (r.run / "approved.json").read_bytes()}


@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize("later", [None, "failed-recheck", "damaged-snapshot"])
def test_r01_archive_proof_survives_later_history(tmp_path, monkeypatch, legacy, later):
    import verification_run
    r = Run(tmp_path, f"{legacy}-{later}")
    if legacy:
        # Rows written before publication sequences existed.
        commit = verification_run.commit_attempt

        def without_sequence(directory, events, rows):
            commit(directory, events, [{k: v for k, v in row.items() if k != "publication_sequence"}
                                       for row in rows])

        with monkeypatch.context() as patch:
            patch.setattr(verification_run, "commit_attempt", without_sequence)
            r.archive()
    else:
        r.archive()
    archived = next(load_json(p) for p in (r.run / "events").glob("*.json")
                    if load_json(p)["operation"] == "archived")
    snapshot = r.run / "verifications" / f"{archived['attempt_id']}.json"
    assert ("publication_sequence" in load_json(snapshot)["rows"][0]) != legacy
    republish(r, monkeypatch)
    if later == "failed-recheck":
        r.dst.write_bytes(b"changed")
        call(verify, r.man, expect=1)
    elif later == "damaged-snapshot":
        data = load_json(snapshot)
        data["rows"][0]["output_sha256"] = "0" * 64
        save_json(data, snapshot)
    before = history(r)
    r.src.unlink()  # The restored copy is gone. Only the archive can bring it back.
    code, output = r.recover("restore", "--src", r.src.name, "--execute")
    if later == "damaged-snapshot":
        assert code != 0 and not r.src.exists()
    else:
        assert code == 0, output
        assert r.src.read_bytes() == r.done.read_bytes() == r.orig
    assert {p: b for p, b in history(r).items() if p in before} == before


def test_r01_unresolved_move_blocks_new_publication(tmp_path):
    r = Run(tmp_path, "unresolved")
    r.archive()
    crash_restore(r, "restored")  # The original is back but the restore is not recorded as complete.
    r.dst.unlink()
    events = sorted((r.run / "events").glob("*.json"))
    code, output = call(apply, r.man, expect=None)
    assert code != 0 and "unresolved" in output
    added = [load_json(p)["operation"] for p in sorted((r.run / "events").glob("*.json"))[len(events):]]
    assert "publish_intent" not in added and "published" not in added
    assert not r.dst.exists() and r.src.read_bytes() == r.done.read_bytes() == r.orig


class StubEvents:
    """The parts of Events that archive_proof reads, for publication ordering cases."""

    def __init__(self, row, publications):
        self.run_id, self.digest = "r" * 32, "d" * 64
        self.attempts = {"a" * 32: {"verification_sha256": "v"}}
        self.snapshots = {"a" * 32: {row["src"]: row}}
        self.attempt_sequence = {"a" * 32: 10}
        self.publications = {row["src"]: publications}

    def publication(self, source, **where):
        return Events.publication(self, source, **where)


@pytest.mark.parametrize("reference, publications, valid", [
    (3, [(3, "good"), (7, "bad")], True),
    (None, [(3, "good")], True),
    (None, [(3, "good"), (7, "bad")], False),  # Never search past the last earlier publication.
    (None, [(3, "good"), (12, "bad")], True),  # Later publications are irrelevant.
    (12, [(3, "good"), (12, "good")], False),  # Forward reference.
    (5, [(3, "good"), (7, "good")], False),  # Missing reference.
    ("3", [(3, "good")], False),
    (None, [(12, "good")], False),
])
def test_r01_resolve_exact_earlier_publication(reference, publications, valid):
    planned = {"src": "a.pdf", "dst": "Books/a.pdf", "source_sha256": "s" * 64}
    outputs = {"good": "o" * 64, "bad": "b" * 64}
    row = dict(planned, action="clean", outcome="verified", ok=True, problems=[], output_sha256="o" * 64,
               run_id="r" * 32, plan_sha256="d" * 64)
    if reference is not None:
        row["publication_sequence"] = reference
    events = StubEvents(row, [(seq, {"dst": planned["dst"], "source_sha256": planned["source_sha256"],
                                     "output_sha256": outputs[kind]}) for seq, kind in publications])
    event = {"attempt_id": "a" * 32, "verification_sha256": "v", "source_sha256": planned["source_sha256"]}
    if valid:
        verification_history.archive_proof(None, events, planned, event)
    else:
        with pytest.raises(ValueError, match="unproven archive"):
            verification_history.archive_proof(None, events, planned, event)


def interrupted_stage(r, step):
    """Stop step after publication and before its completion event. Return its stage."""
    if step == "apply":
        r.approve()
        crash("published", "apply", r.man)
        parent = r.dst.parent
    elif step == "archive":
        r.publish()
        crash("archived", "archive_done", r.man, r.rep)
        parent = r.done.parent
    else:
        r.archive()
        crash_restore(r, "restored")
        parent = r.src.parent
    stage, = [p for p in parent.glob(".pdf-cleanup-*") if not p.name.startswith(".pdf-cleanup-retire-")]
    return stage


def link_directory(link, target):
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    else:
        os.symlink(target, link, target_is_directory=True)


@pytest.mark.parametrize("step", ["apply", "archive", "restore"])
@pytest.mark.parametrize("tamper", [None, "child", "marker", "link", "legacy"])
def test_r02_interrupted_stage_cleanup_requires_ownership(tmp_path, step, tamper):
    import shutil
    from publish import STAGE_MARKER
    r = Run(tmp_path, f"{step}-{tamper}")
    stage = interrupted_stage(r, step)
    assert (stage / STAGE_MARKER).is_file()
    protected = {}
    if tamper == "child":
        protected[stage / "notes.txt"] = b"sentinel"
    elif tamper == "marker":
        protected[stage / STAGE_MARKER] = b"0" * 32
    elif tamper == "link":
        outside = tmp_path / "outside"
        shutil.copytree(stage, outside)
        protected[outside / "notes.txt"] = b"sentinel"
        protected.update({p: p.read_bytes() for p in outside.iterdir() if p.name != "notes.txt"})
        shutil.rmtree(stage)
        link_directory(stage, outside)
    elif tamper == "legacy":
        path = next(p for p in sorted((r.run / "events").glob("*.json"), reverse=True)
                    if load_json(p)["operation"] == f"{step}_stage")
        event = load_json(path)
        for field in ("stage_id", "leaf", "identity"):
            event.pop(field)
        save_json(event, path)
    for path, data in protected.items():
        path.write_bytes(data)
    code, output = r.recover("resume")
    originals = [p for p in (r.src, r.done) if p.exists()]
    assert originals and all(p.read_bytes() == r.orig for p in originals)
    if tamper is None:
        assert code == 0 and not os.path.lexists(stage)
    else:
        assert f"KEPT {stage}" in output and os.path.lexists(stage)
        assert all(path.read_bytes() == data for path, data in protected.items())
        if tamper == "link":
            os.unlink(stage) if os.name != "nt" else os.rmdir(stage)


def test_refresh_before_first_audit(tmp_path):
    import make_audit_html
    r = Run(tmp_path, "refresh-html", "retain")
    r.publish()
    target = r.run / "reports" / "preliminary.html"
    for _ in range(2):
        call(make_audit_html, r.man, r.inv, r.rep, r.audit, "-o", target)
        assert "Re-audit required" in target.read_text(encoding="utf-8")


def test_r11_failed_check_records_both_hashes(tmp_path):
    from common import sha256_file
    r = Run(tmp_path, "changed")
    r.publish()
    expected = load_json(r.rep)[0]["output_sha256"]
    r.dst.write_bytes(b"unexpected content")
    call(verify, r.man, expect=1)
    row, = load_json(r.rep)
    assert row["output_sha256"] == expected
    assert row["observed_output_sha256"] == sha256_file(r.dst) != expected
    assert row["observed_source_sha256"] == row["source_sha256"]
    assert not row["ok"]
    call(archive_done, r.man, r.rep, expect=1)
    assert r.src.read_bytes() == r.orig


def r11_operations(r):
    return [load_json(path)["operation"] for path in sorted((r.run / "events").glob("*.json"))]


def r11_reports(r, row):
    import make_audit_html
    manifest, inventory = load_json(r.man), load_json(r.inv)
    return report.build_report(manifest, inventory, [row]), make_audit_html.render_html(
        manifest, inventory, [row], None, generated_at="fixed")


def r11_rebuild_keeps(r):
    before = load_json(r.rep)
    assert r.recover("rebuild-report")[0] == 0
    assert load_json(r.rep) == before


def test_r11_source_and_output_changed_together(tmp_path):
    from common import sha256_file
    r = Run(tmp_path, "both")
    r.publish()
    expected = load_json(r.rep)[0]
    r.src.write_bytes(b"new source")
    r.dst.write_bytes(b"new output")
    call(verify, r.man, expect=1)
    row, = load_json(r.rep)
    assert (row["source_sha256"], row["output_sha256"]) == (expected["source_sha256"], expected["output_sha256"])
    assert (row["observed_source_sha256"], row["observed_output_sha256"]) == (
        sha256_file(r.src), sha256_file(r.dst))
    assert row["observation_errors"] == [] and "publication_sequence" not in row
    markdown, page = r11_reports(r, row)
    for side, path in (("source", r.src), ("output", r.dst)):
        detail = f"{side} expected {row[side + '_sha256']}, observed {sha256_file(path)}"
        assert detail in markdown and detail in page
    r11_rebuild_keeps(r)


def test_r11_removed_output_is_a_null_observation_with_its_path(tmp_path):
    import html
    r = Run(tmp_path, "A & B")
    r.publish()
    r.dst.unlink()
    call(verify, r.man, expect=1)
    row, = load_json(r.rep)
    assert row["observed_output_sha256"] is None and row["observed_source_sha256"] == row["source_sha256"]
    error, = row["observation_errors"]
    assert error.startswith("output missing") and str(r.dst) in error
    markdown, page = r11_reports(r, row)
    assert "observed unavailable" in markdown and "observed unavailable" in page
    assert html.escape(error) in page and "A & B" not in page.split("<h2>Verification</h2>")[1]
    assert str(r.dst).replace("\\", "\\\\") in markdown
    r11_rebuild_keeps(r)


def test_r11_unreadable_output_records_the_read_error(tmp_path, monkeypatch):
    import verification_run
    r = Run(tmp_path, "denied")
    r.publish()
    real = verification_run.sha256_file

    def denied(path):
        if path == r.dst.resolve():
            raise PermissionError(13, "Permission denied", str(path))
        return real(path)

    monkeypatch.setattr(verification_run, "sha256_file", denied)
    call(verify, r.man, expect=1)
    row, = load_json(r.rep)
    assert row["observed_output_sha256"] is None and row["observed_source_sha256"] == row["source_sha256"]
    assert row["observation_errors"] == [f"output could not be read: {r.dst.resolve()}: Permission denied"]


def test_r11_change_during_readback_keeps_both_observations(tmp_path, monkeypatch):
    from common import sha256_file
    r = Run(tmp_path, "during")
    r.publish()
    real = verify.verify_file

    def changing(src, dst, entry, tool):
        result = real(src, dst, entry, tool)
        dst.write_bytes(b"changed while reading")
        return result

    monkeypatch.setattr(verify, "verify_file", changing)
    call(verify, r.man, expect=1)
    row, = load_json(r.rep)
    assert row["problems"] == ["file changed during verification"] and not row["ok"]
    change = row["readback_change"]
    assert change["before"]["observed_output_sha256"] == row["output_sha256"] == row["observed_output_sha256"]
    assert change["after"]["observed_output_sha256"] == sha256_file(r.dst)
    markdown, page = r11_reports(r, row)
    detail = f"output changed during readback: {row['output_sha256']} then {sha256_file(r.dst)}"
    assert detail in markdown and detail in page
    r11_rebuild_keeps(r)


def test_r11_failed_recheck_after_archive_adds_no_archive_event(tmp_path):
    r = Run(tmp_path, "archived")
    r.archive()
    r.dst.write_bytes(b"damaged after archive")
    call(verify, r.man, expect=1)
    row, = load_json(r.rep)
    assert row["observed_source_sha256"] == row["source_sha256"]       # read from the archive
    assert row["observed_output_sha256"] != row["output_sha256"]
    archives = r11_operations(r).count("archived")
    call(archive_done, r.man, r.rep, expect=None)
    assert r11_operations(r).count("archived") == archives
    assert r.done.read_bytes() == r.orig
    r11_rebuild_keeps(r)


def test_r11_older_rows_without_observations_are_reported_unavailable():
    row = {"src": "a.pdf", "dst": "a.pdf", "ok": False, "outcome": "failed", "plan_sha256": "p",
           "problems": ["source or output fingerprint differs from publication"], "reason": "",
           "source_sha256": "s", "output_sha256": "o"}
    assert report.problem_text(row)[-1] == "observed hashes unavailable: not recorded by this verification"
    assert report.hash_details(dict(row, ok=True)) == []
