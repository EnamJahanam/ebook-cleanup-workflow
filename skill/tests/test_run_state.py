import json
from pathlib import Path

import pytest

import audit_done
import preview
from common import BOOK_FORMATS, FORMATS, file_hashes, sha256_file
from recover import archive_state
from run_state import Events, initialize, plan_digest, run_formats, run_lock, source_paths
from test_review_regressions import Run, call, read


def test_decision_change_invalidates_approval():
    plan = {"archive_mode": "archive", "entries": [{"dst": "Books/A.pdf"}]}
    assert plan_digest(plan) == plan_digest(dict(reversed(list(plan.items()))))
    assert plan_digest(plan) != plan_digest(dict(plan, archive_mode="retain"))
    assert plan_digest(plan) != plan_digest(dict(plan, entries=[{"dst": "B.pdf"}]))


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
