import json
from pathlib import Path

import pytest

import audit_done
import preview
import run_state
from common import BOOK_FORMATS, FORMATS, file_hashes, sha256_file
from preflight import validate_batch
from proposal import prepare_row
from recover import archive_state
from run_state import Events, initialize, plan_digest, run_formats, run_lock, source_paths
from test_review_regressions import Run, call, read


def test_decision_change_invalidates_approval():
    plan = {"archive_mode": "archive", "entries": [{"dst": "Books/A.pdf"}]}
    assert plan_digest(plan) == plan_digest(dict(reversed(list(plan.items()))))
    assert plan_digest(plan) != plan_digest(dict(plan, archive_mode="retain"))
    assert plan_digest(plan) != plan_digest(dict(plan, entries=[{"dst": "B.pdf"}]))


def test_a_run_folder_that_exists_is_refused_before_the_library_is_read(tmp_path, monkeypatch):
    import inventory
    from test_review_regressions import call
    source, run = tmp_path / "source", tmp_path / "run"
    source.mkdir()
    run.mkdir()
    monkeypatch.setattr(inventory, "inventory_dir", lambda *_: pytest.fail("the whole library was read first"))
    _, printed = call(inventory, source, "--run-dir", run, "--output-root", tmp_path / "out",
                      "--archive-mode", "retain", expect=2)
    assert "the run folder already exists" in printed and list(run.iterdir()) == []


@pytest.mark.parametrize("options, reason", [
    (["--done", "done", "--ebook-meta", "no-such-tool"], "ebook-meta executable is unavailable: no-such-tool"),
    ([], "archive mode requires an archive directory"),
])
def test_a_wrong_option_is_refused_before_the_library_is_read(tmp_path, monkeypatch, options, reason):
    import inventory
    from test_review_regressions import call
    (tmp_path / "source").mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(inventory, "inventory_dir", lambda *_: pytest.fail("the whole library was read first"))
    _, printed = call(inventory, "source", "--run-dir", "run", "--output-root", "out", *options, expect=2)
    assert reason in printed and not (tmp_path / "run").exists()


def test_history_has_immutable_ordered_evidence(tmp_path):
    with run_lock(tmp_path):
        history = Events(tmp_path, "run", "plan")
        history.add("東京.pdf", "publish_intent", output_sha256="a")
        history.add("東京.pdf", "published", output_sha256="a")
    reopened = Events(tmp_path, "run", "plan")
    assert reopened.get("東京.pdf", "published")["output_sha256"] == "a"
    assert len(list((tmp_path / "events").glob("*.json"))) == 2
    with pytest.raises(ValueError, match="different approved plan"):
        Events(tmp_path, "run", "changed")


def test_a_failed_event_write_leaves_no_gap(tmp_path, monkeypatch):
    events = run_state.Events(tmp_path, "r", "d")
    events.add("a.pdf", "apply_stage", stage_id="1")
    real, calls = run_state.save_once, []
    def failing(record, path):
        calls.append(path.name)
        if len(calls) == 1:
            raise PermissionError("locked")
        real(record, path)
    monkeypatch.setattr(run_state, "save_once", failing)
    with pytest.raises(PermissionError):
        events.add("a.pdf", "publish_intent", dst="x")
    assert events.get("a.pdf", "publish_intent") is None and events.sequence == 1
    events.add("a.pdf", "apply_stage_closed", stage_id="1")
    assert calls == ["000000000002.json", "000000000002.json"]
    assert run_state.Events(tmp_path, "r", "d").sequence == 2


def test_an_event_saved_before_an_interruption_is_kept(tmp_path, monkeypatch):
    events, real = run_state.Events(tmp_path, "r", "d"), run_state.save_once
    def interrupted(record, path):
        real(record, path)
        raise KeyboardInterrupt
    monkeypatch.setattr(run_state, "save_once", interrupted)
    with pytest.raises(KeyboardInterrupt):
        events.add("a.pdf", "published", dst="x")
    assert events.publication("a.pdf") == (1, events.get("a.pdf", "published"))
    monkeypatch.setattr(run_state, "save_once", real)
    events.add("a.pdf", "apply_stage_closed", stage_id="1")
    assert run_state.Events(tmp_path, "r", "d").sequence == 2


def test_a_refused_event_writes_no_file_and_uses_no_number(tmp_path):
    events = run_state.Events(tmp_path, "r", "d")
    with pytest.raises(ValueError, match="archive completion differs from intent"):
        events.add("a.pdf", "archived", source_sha256="a")
    assert events.sequence == 0 and events.get("a.pdf", "archived") is None
    assert not list(tmp_path.rglob("*.json"))
    events.add("a.pdf", "held", reason="x")
    assert run_state.Events(tmp_path, "r", "d").sequence == 1


def test_hash_reads_are_bounded(tmp_path, monkeypatch):
    path = tmp_path / "data.bin"
    path.write_bytes(b"1" * 2_500_000)
    original = Path.open
    calls = []

    class Stream:
        def __init__(self, file):
            self.file = file

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.file.close()

        def fileno(self):
            return self.file.fileno()

        def read(self, requested):
            calls.append(requested)
            return self.file.read(requested)

    def bounded_open(self, *args, **kwargs):
        return Stream(original(self, *args, **kwargs))

    monkeypatch.setattr(Path, "open", bounded_open)
    assert file_hashes(path)["sha256"] == sha256_file(path)
    assert len(calls) >= 6 and max(calls) <= 1024 * 1024


def test_archive_state():
    assert archive_state("a", "a", None) == "pending"
    assert archive_state("a", None, "a") == "archived"
    assert archive_state("a", "a", "a") == "both_present"
    assert archive_state("a", "b", "a") == "conflict"
    assert archive_state("a", None, None) == "conflict"

def test_output_belongs_to_one_approved_run(tmp_path):
    from run_state import claim_output

    output = tmp_path / "output"
    claim_output(output, "first", "one")
    claim_output(output, "first", "one")
    with pytest.raises(ValueError, match="owned by a different"):
        claim_output(output, "second", "two")
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    (foreign / "existing.pdf").write_bytes(b"unrelated book")
    with pytest.raises(ValueError, match="empty dedicated"):
        claim_output(foreign, "first", "one")
    assert list(foreign.iterdir()) == [foreign / "existing.pdf"]


def test_a_new_run_records_its_formats(tmp_path):
    source = tmp_path / "in"; source.mkdir()
    (source / "a.pdf").write_bytes(b"x"); (source / "b.cbz").write_bytes(b"x")
    config = initialize(tmp_path / "run", source, tmp_path / "out", None, "retain")
    assert config["formats"] == sorted(FORMATS) and source_paths(config) == {"a.pdf", "b.cbz"}
    earlier = {key: value for key, value in config.items() if key != "formats"}
    assert run_formats(earlier) == BOOK_FORMATS and source_paths(earlier) == {"a.pdf"}


def test_an_unknown_format_in_run_json_is_refused(tmp_path):
    r = Run(tmp_path, "r", "retain")
    config = read(r.run / "run.json"); config["formats"] = [".exe"]
    (r.run / "run.json").write_text(json.dumps(config), encoding="utf-8")
    assert "unrecognized run configuration" in call(preview, "--run-dir", r.run, expect=2)[1]


def test_an_earlier_run_keeps_ignoring_comic_files(tmp_path):
    r = Run(tmp_path, "r", "retain")
    config = read(r.run / "run.json"); del config["formats"]
    (r.run / "run.json").write_text(json.dumps(config), encoding="utf-8")
    (r.src.parent / "stray.cbz").write_bytes(b"x")
    r.publish()
    call(audit_done, r.man, r.rep)
    assert read(r.audit)["problems"] == []


def test_a_new_run_notices_a_comic_file_added_after_inventory(tmp_path):
    r = Run(tmp_path, "r", "retain")
    (r.src.parent / "stray.cbz").write_bytes(b"x")
    assert "source membership changed since inventory" in call(preview, "--run-dir", r.run, expect=1)[1]


def comic_row(**more):
    return {"src": "a.cbr", "dst": "Comics/Saga - Issue 012 (2016).cbz", "action": "clean", "type": "comic",
            "title": "Saga - Issue 012 (2016)", **more}

def test_a_cleaned_comic_archive_is_written_as_cbz(tmp_path):
    source = tmp_path / "in"; source.mkdir(); (source / "a.cbr").write_bytes(b"x")
    out = tmp_path / "out"
    assert validate_batch([comic_row()], source, out)[0]["dst"] == "Comics/Saga - Issue 012 (2016).cbz"
    with pytest.raises(ValueError, match="a cleaned comic archive is written as .cbz"):
        validate_batch([comic_row(dst="Comics/Saga.cbr")], source, out)
    with pytest.raises(ValueError, match="source and destination extensions differ"):
        validate_batch([comic_row(action="copy_only", dst="Comics/Saga.cbz")], source, out)
    assert validate_batch([comic_row(action="copy_only", dst="Comics/Saga.cbr")], source, out)

def test_rules_of_a_cleaned_comic_archive_row():
    item = {"metadata_error": ""}
    row = comic_row(authors=["Brian K. Vaughan", "Fiona Staples"])
    prepare_row(row, item)
    assert row["author"] == "Brian K. Vaughan; Fiona Staples"
    for change, message in (({"type": "book"}, "a cleaned comic archive must have type comic"),
                            ({"subject": "x"}, "subject cannot be written to a comic archive. Leave it empty."),
                            ({"keywords": "x"}, "keywords cannot be written to a comic archive. Leave it empty."),
                            ({"date": "2016"}, "date cannot be written to a comic archive. Leave it empty."),
                            ({"isbn": "9780306406157", "isbn_reason": "r"}, "isbn cannot be written to a comic archive. Leave it empty."),
                            ({"issn": ["0317-8471"]}, "issn cannot be written to a comic archive. Leave it empty.")):
        with pytest.raises(ValueError, match=message.replace(".", r"\.")):
            prepare_row(comic_row(**change), item)
    with pytest.raises(ValueError, match="this comic archive is not usable and cannot be cleaned"):
        prepare_row(comic_row(), {"metadata_error": "has no pages"})
    prepare_row(comic_row(action="review", type="unknown", subject="x"), {"metadata_error": "has no pages"})
