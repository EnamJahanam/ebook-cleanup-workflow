from audit_done import audit


def setup(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.pdf").write_bytes(b"a")
    (src / "b.pdf").write_bytes(b"b")
    (src / "notes.txt").write_text("leftover, not an ebook")
    out = tmp_path / "out"
    (out / "Books").mkdir(parents=True)
    (out / "Books" / "A.pdf").write_bytes(b"a")
    (out / "Books" / "B.pdf").write_bytes(b"b")
    done = tmp_path / "done"
    done.mkdir()
    (done / "a.pdf").write_bytes(b"a")
    (done / "b.pdf").write_bytes(b"b")
    (src / "a.pdf").unlink()          # already archived
    (src / "b.pdf").unlink()
    man = [{"src": "a.pdf", "dst": "Books/A.pdf"}, {"src": "b.pdf", "dst": "Books/B.pdf"}]
    ver = [{"src": "a.pdf", "dst": "Books/A.pdf", "ok": True, "problems": []},
           {"src": "b.pdf", "dst": "Books/B.pdf", "ok": True, "problems": []}]
    return src, out, done, man, ver


def test_clean_run_has_no_problems(tmp_path):
    src, out, done, man, ver = setup(tmp_path)
    r = audit(man, ver, src, done, out)
    assert r["problems"] == []
    assert r["unprocessed_source"] == []


def test_missed_source_file_is_flagged(tmp_path):
    src, out, done, man, ver = setup(tmp_path)
    (src / "c.pdf").write_bytes(b"c")          # never processed
    r = audit(man, ver, src, done, out)
    assert "c.pdf" in r["unprocessed_source"]
    assert r["problems"]


def test_missing_done_file_is_flagged(tmp_path):
    src, out, done, man, ver = setup(tmp_path)
    (done / "a.pdf").unlink()
    r = audit(man, ver, src, done, out)
    assert "a.pdf" in r["missing_from_done"]


def test_missing_output_is_flagged(tmp_path):
    src, out, done, man, ver = setup(tmp_path)
    (out / "Books" / "B.pdf").unlink()
    r = audit(man, ver, src, done, out)
    assert "Books/B.pdf" in r["outputs_missing"]


def test_non_ebook_leftovers_are_ignored(tmp_path):
    src, out, done, man, ver = setup(tmp_path)
    r = audit(man, ver, src, done, out)
    assert "notes.txt" not in r["unprocessed_source"]


def test_unverified_entry_is_flagged(tmp_path):
    src, out, done, man, ver = setup(tmp_path)
    ver[0]["ok"] = False
    r = audit(man, ver, src, done, out)
    assert "a.pdf" in r["unverified"]


def test_done_and_output_inside_source_are_not_flagged(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.pdf").write_bytes(b"a")
    done = src / "done"
    done.mkdir()
    (done / "a.pdf").write_bytes(b"a")
    out = src / "out"
    out.mkdir()
    (out / "A.pdf").write_bytes(b"a")
    (src / "a.pdf").unlink()                      # archived
    man = [{"src": "a.pdf", "dst": "A.pdf"}]
    ver = [{"src": "a.pdf", "dst": "A.pdf", "ok": True, "problems": []}]
    r = audit(man, ver, src, done, out)
    assert r["unprocessed_source"] == []
    assert r["problems"] == []
