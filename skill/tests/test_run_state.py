from pathlib import Path

import pytest

from common import file_hashes, sha256_file
from recover import archive_state
from run_state import Events, plan_digest, run_lock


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
