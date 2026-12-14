import json

from archive_done import archive_done, main


def test_legacy_report_cannot_move_originals(tmp_path):
    source = tmp_path / "src"
    source.mkdir()
    (source / "a.pdf").write_bytes(b"original")
    manifest = [{"src": "a.pdf", "dst": "Books/A.pdf"}]
    rows = [{"src": "a.pdf", "dst": "Books/A.pdf", "ok": True}]
    plan, report = tmp_path / "manifest.json", tmp_path / "verify.json"
    plan.write_text(json.dumps(manifest), encoding="utf-8")
    report.write_text(json.dumps(rows), encoding="utf-8")
    done = tmp_path / "done"
    assert main([str(plan), str(report), "--source", str(source), "--done", str(done)]) == 1
    assert (source / "a.pdf").read_bytes() == b"original"
    assert not done.exists()
    assert archive_done(manifest, rows, source, done, True)[0].startswith("HELD")
