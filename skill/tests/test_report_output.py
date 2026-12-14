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
