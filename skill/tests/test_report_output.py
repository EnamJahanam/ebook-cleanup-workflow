import os
from argparse import Namespace
from pathlib import Path

import pytest

from preflight import checked_target, check_collisions
from report_output import report_destination
from run_state import initialize


def arguments(folder, target):
    args = Namespace(output=target, replace_report=False)
    for name in ("manifest", "inventory", "verify_report", "audit"):
        path = folder / (name + ".json")
        path.write_text("[]", encoding="utf-8")
        setattr(args, name, path)
    return args


@pytest.fixture
def bound(tmp_path):
    source = tmp_path / "input"
    source.mkdir()
    run = tmp_path / "run"
    initialize(run, source, tmp_path / "output", tmp_path / "done", "archive")
    return arguments(run, run / "reports" / "report.md")


@pytest.mark.parametrize("suffix", [".md", ".html"])
def test_historical_requires_explicit_replacement(tmp_path, suffix):
    args = arguments(tmp_path, tmp_path / ("report" + suffix))
    report_destination(args, suffix).publish("first")
    with pytest.raises(ValueError, match="--replace-report"):
        report_destination(args, suffix)
    assert args.output.read_bytes() == b"first"
    args.replace_report = True
    report_destination(args, suffix).publish("second")
    assert args.output.read_bytes() == b"second"


def test_refresh_only_matching_latest_report(bound):
    for text in ("first", "second"):
        report_destination(bound, ".md").publish(text)
        assert bound.output.read_bytes() == text.encode()
    bound.output.write_bytes(b"first")
    with pytest.raises(ValueError, match="--replace-report"):
        report_destination(bound, ".md")
    assert bound.output.read_bytes() == b"first"
    bound.replace_report = True
    report_destination(bound, ".md").publish("third")
    assert bound.output.read_bytes() == b"third"


def test_override_cannot_overwrite_unrelated_ownership_file(bound):
    report_destination(bound, ".md").publish("original")
    record = next((bound.manifest.parent / "report_history").glob("*.json"))
    record.write_bytes(b"{}")
    bound.replace_report = True
    with pytest.raises(ValueError, match="ownership"):
        report_destination(bound, ".md")
    assert bound.output.read_bytes() == b"original"
    assert record.read_bytes() == b"{}"


def test_recheck_ownership_before_refresh(bound):
    report_destination(bound, ".md").publish("original")
    destination = report_destination(bound, ".md")
    next((bound.manifest.parent / "report_history").glob("*.json")).unlink()
    with pytest.raises(ValueError, match="ownership"):
        destination.publish("new")
    assert bound.output.read_bytes() == b"original"


@pytest.mark.parametrize("key", ["inventory", "audit", "verify_report"])
def test_single_input_identifies_run(bound, key, tmp_path):
    history = tmp_path / "history"
    history.mkdir()
    args = arguments(history, history / "book.md")
    setattr(args, key, getattr(bound, key))
    args.replace_report = True
    for directory in ("input", "output", "done", "history"):
        args.output = tmp_path / directory / "book.md"
        with pytest.raises(ValueError):
            report_destination(args, ".md")
        assert not args.output.exists()
    args.output = bound.output
    assert report_destination(args, ".md").directory == bound.manifest.parent


@pytest.mark.parametrize("suffix", [".pdf", ".html", ".md:extra.md"])
def test_wrong_or_stream_suffix_even_with_override(tmp_path, suffix):
    args = arguments(tmp_path, tmp_path / ("report" + suffix))
    args.replace_report = True
    with pytest.raises(ValueError):
        report_destination(args, ".md")


def test_hard_link_input_and_non_regular_target(tmp_path):
    args = arguments(tmp_path, tmp_path / "report.md")
    args.replace_report = True
    args.output.hardlink_to(args.audit)
    with pytest.raises(ValueError):
        report_destination(args, ".md")
    assert args.audit.read_bytes() == b"[]"
    args.output.unlink()
    args.output.mkdir()
    with pytest.raises(ValueError):
        report_destination(args, ".md")


@pytest.mark.parametrize("parent", [True, False])
def test_linked_report_path(tmp_path, parent):
    real = tmp_path / "real"
    real.mkdir()
    args = arguments(tmp_path, tmp_path / "report.md")
    args.replace_report = True
    try:
        if parent:
            alias = tmp_path / "alias"
            alias.symlink_to(real, target_is_directory=True)
            args.output = alias / "report.md"
        else:
            args.output.symlink_to(real / "missing.md")
    except OSError as exc:
        pytest.skip(str(exc))
    with pytest.raises(ValueError):
        report_destination(args, ".md")
    assert not list(real.iterdir())


@pytest.mark.skipif(os.name != "nt", reason="Windows junction")
def test_junction_rejected_for_reports_and_archives(bound, tmp_path):
    import _winapi

    real = tmp_path / "outside"
    real.mkdir()
    _winapi.CreateJunction(str(real), str(bound.output.parent))
    bound.replace_report = True
    with pytest.raises(ValueError, match="linked"):
        report_destination(bound, ".md")
    with pytest.raises(ValueError, match="linked"):
        checked_target(bound.output.parent, "a.pdf")
    assert not list(real.iterdir())


@pytest.mark.parametrize("existing", [False, True])
def test_recheck_identity_just_before_publish(bound, existing):
    if existing:
        report_destination(bound, ".md").publish("original")
    destination = report_destination(bound, ".md")
    bound.output.parent.mkdir(exist_ok=True)
    replacement = bound.output.with_suffix(".other")
    replacement.write_bytes(b"original")
    replacement.replace(bound.output)
    with pytest.raises((ValueError, FileExistsError)):
        destination.publish("report")
    assert bound.output.read_bytes() == b"original"


def test_archive_and_restore_destination_checks(tmp_path):
    blocker = tmp_path / "z"
    blocker.write_bytes(b"blocker")
    with pytest.raises(ValueError, match="z"):
        checked_target(tmp_path, "z/b.pdf")
    with pytest.raises(ValueError, match="collision"):
        check_collisions([Path("folder.pdf"), Path("Folder.pdf/child.pdf")])
    with pytest.raises(ValueError, match="duplicate"):
        check_collisions([Path("book.pdf"), Path("BOOK.pdf")])
    assert blocker.read_bytes() == b"blocker"


def test_r03_dry_run_preserves_other_approval(tmp_path):
    from test_review_regressions import Run, call, apply
    a, b = Run(tmp_path, "first"), Run(tmp_path, "second")
    b.approve()
    approval = b.run / "approved.json"
    before = approval.read_bytes()
    code, _ = call(apply, a.man, "--dry-run", "--log", approval, expect=None)
    assert code != 0
    assert approval.read_bytes() == before


def snapshot(*folders):
    return {p: p.read_bytes() for folder in folders if folder.exists()
            for p in folder.rglob("*") if p.is_file()}


def link_directory(link, target):
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    else:
        os.symlink(target, link, target_is_directory=True)


def test_r03_reports_linked_into_library_blocks_preview(tmp_path):
    from test_review_regressions import Run, call, preview
    r = Run(tmp_path, "linked")
    reports = r.run / "reports"
    assert not reports.exists()
    link_directory(reports, r.src.parent)
    before = snapshot(r.src.parent)
    assert call(preview, "--run-dir", r.run, expect=None)[0] != 0
    assert not (r.run / "preview.json").exists()
    assert snapshot(r.src.parent) == before


def test_r03_unowned_preview_page_needs_review(tmp_path):
    from test_review_regressions import Run, call, preview, read
    r = Run(tmp_path, "page")
    page = r.run / "reports" / "preview.html"
    page.parent.mkdir()
    page.write_bytes(b"older preview kept for review")
    assert call(preview, "--run-dir", r.run, expect=None)[0] != 0
    assert page.read_bytes() == b"older preview kept for review"
    assert not (r.run / "preview.json").exists()
    call(preview, "--run-dir", r.run, "--replace-report")
    for _ in range(2):
        call(preview, "--run-dir", r.run)
    digest = read(r.run / "preview.json")["digest"]
    assert digest in page.read_text(encoding="utf-8")
    call(preview, "--run-dir", r.run, "--approve", digest)


def test_r03_failed_page_blocks_approval(tmp_path, monkeypatch):
    import report_output
    from test_review_regressions import Run, call, preview, read
    r = Run(tmp_path, "failed-page")

    def fail(self, text):
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(report_output.Destination, "publish", fail)
        assert call(preview, "--run-dir", r.run, expect=None)[0] != 0
    digest = read(r.run / "preview.json")["digest"]
    assert call(preview, "--run-dir", r.run, "--approve", digest, expect=None)[0] != 0
    assert not (r.run / "approved.json").exists()
    call(preview, "--run-dir", r.run)
    call(preview, "--run-dir", r.run, "--approve", digest)


def test_r03_page_swapped_before_publish(tmp_path):
    from test_review_regressions import Run, call, preview, read
    from preview import preview_page
    from run_state import load_config
    r = Run(tmp_path, "swap")
    call(preview, "--run-dir", r.run)
    page = preview_page(r.run, load_config(r.run))
    page.target.write_bytes(b"swapped in")
    with pytest.raises((ValueError, FileExistsError)):
        page.publish("new page")
    assert page.target.read_bytes() == b"swapped in"
    digest = read(r.run / "preview.json")["digest"]
    assert call(preview, "--run-dir", r.run, "--approve", digest, expect=None)[0] != 0
    assert not (r.run / "approved.json").exists()


def test_r03_notes_and_reserved_names_under_reports(tmp_path):
    from test_review_regressions import Run, apply, call, report, verify
    r = Run(tmp_path, "notes", "retain")
    r.publish()
    reports = r.run / "reports"
    note, log_note = reports / "notes.md", reports / "notes.log"
    note.write_bytes(b"my notes")
    log_note.write_bytes(b"my log notes")
    protected = snapshot(r.run)
    attempts = [
        (report, r.man, r.inv, r.rep, "-o", note),
        (report, r.man, r.inv, r.rep, "-o", reports / "preview.html"),
        (apply, r.man, "--dry-run", "--log", note),
        (apply, r.man, "--dry-run", "--log", log_note),
        (apply, r.man, "--dry-run", "--log", r.run / "events" / "dry.log"),
        (verify, r.man, "-o", r.run / "preview.json"),
        (verify, r.man, "-o", reports / "verify.log"),
    ]
    for module, *args in attempts:
        assert call(module, *args, expect=None)[0] != 0, args
        assert snapshot(r.run) == protected


def test_r03_logs_and_alternate_outputs(tmp_path):
    from test_review_regressions import Run, apply, archive_done, audit_done, call, verify
    r = Run(tmp_path, "logs")
    r.approve()
    external = tmp_path / "external" / "apply.log"
    call(apply, r.man, "--dry-run", "--log", external)
    written = external.read_bytes()
    assert b"dry run" in written
    assert call(apply, r.man, "--log", external, expect=None)[0] != 0
    assert external.read_bytes() == written and not r.dst.exists()
    inside = r.run / "apply.log"
    for _ in range(2):
        call(apply, r.man, "--log", inside)
    assert r.dst.exists()
    for _ in range(2):
        call(verify, r.man, "-o", r.rep)
        call(verify, r.man, "-o", r.run / "reports" / "recheck.json")
    call(archive_done, r.man, r.rep, "--log", r.run / "reports" / "archive.log")
    call(audit_done, r.man, r.rep, "-o", r.run / "reports" / "audit-copy.json")
    assert (r.run / "reports" / "audit-copy.json").is_file()


@pytest.mark.parametrize("link", ["hard", "other-run"])
def test_r03_inputs_and_other_runs_are_protected(tmp_path, link):
    from test_review_regressions import Run, apply, call, verify
    a, b = Run(tmp_path, "a"), Run(tmp_path, "b")
    a.approve()
    b.approve()
    if link == "hard":
        log, alt = a.run / "alias.log", a.run / "reports" / "alias.json"
        log.hardlink_to(a.man)
        alt.parent.mkdir(exist_ok=True)
        alt.hardlink_to(a.run / "approved.json")
    else:
        log, alt = b.run / "a.log", b.run / "reports" / "a.json"
    protected = snapshot(a.run, b.run)
    assert call(apply, a.man, "--log", log, expect=None)[0] != 0
    assert call(verify, a.man, "-o", alt, expect=None)[0] != 0
    assert snapshot(a.run, b.run) == protected
    assert not a.dst.exists()


def test_r03_receipt_from_earlier_version_still_refreshes(bound):
    import hashlib
    import json
    report_destination(bound, ".md").publish("first")
    history = bound.manifest.parent / "report_history"
    current, = history.glob("*.json")
    record = json.loads(current.read_text(encoding="utf-8"))
    name = os.path.normcase("report.md")
    legacy = history / (hashlib.sha256(os.fsencode(name)).hexdigest() + ".json")
    legacy.write_text(json.dumps({"name": name, "run_id": record["run_id"], "sha256": record["sha256"]}),
                      encoding="utf-8")
    current.unlink()
    report_destination(bound, ".md").publish("second")
    assert bound.output.read_bytes() == b"second"


@pytest.mark.parametrize("html", [False, True])
def test_report_commands_refresh_and_override(tmp_path, html):
    from test_review_regressions import Run, audit_done, call, make_audit_html, report

    run = Run(tmp_path, "refresh", "retain")
    run.publish()
    call(audit_done, run.man, run.rep)
    module, suffix = (make_audit_html, ".html") if html else (report, ".md")
    target = run.run / "reports" / ("audit" + suffix)
    args = [run.man, run.inv, run.rep] + ([run.audit] if html else []) + ["-o", target]
    call(module, *args)
    call(module, *args)
    target.write_bytes(b"manual notes")
    assert call(module, *args, expect=None)[0]
    assert target.read_bytes() == b"manual notes"
    call(module, *args, "--replace-report")
    assert b"1/1 outputs verified" in target.read_bytes()
