from archive_done import archive_done


def make_tree(tmp_path):
    src = tmp_path / "src"
    (src / "bundle").mkdir(parents=True)
    (src / "bundle" / "a.pdf").write_bytes(b"a")
    (src / "bundle" / "b.pdf").write_bytes(b"b")
    (src / "c.pdf").write_bytes(b"c")
    return src


def manifest():
    return [{"src": "bundle/a.pdf", "dst": "Books/A.pdf"},
            {"src": "bundle/b.pdf", "dst": "Books/B.pdf"},
            {"src": "c.pdf", "dst": "Books/C.pdf"}]


def verify_rows():
    return [{"src": "bundle/a.pdf", "dst": "Books/A.pdf", "ok": True, "problems": []},
            {"src": "bundle/b.pdf", "dst": "Books/B.pdf", "ok": False, "problems": ["title mismatch"]},
            {"src": "c.pdf", "dst": "Books/C.pdf", "ok": True, "problems": []}]


def test_moves_only_verified_files_and_keeps_structure(tmp_path):
    src = make_tree(tmp_path)
    done = tmp_path / "done"
    log = archive_done(manifest(), verify_rows(), src, done)
    assert (done / "bundle" / "a.pdf").exists()
    assert (done / "c.pdf").exists()
    assert (src / "bundle" / "b.pdf").exists()          # failed one stays
    assert not (src / "bundle" / "a.pdf").exists()      # verified one moved
    assert any(l.startswith("SKIP bundle/b.pdf") for l in log)


def test_dry_run_moves_nothing(tmp_path):
    src = make_tree(tmp_path)
    done = tmp_path / "done"
    log = archive_done(manifest(), verify_rows(), src, done, dry_run=True)
    assert (src / "bundle" / "a.pdf").exists()
    assert not done.exists()
    assert any(l.startswith("MOVE bundle/a.pdf") for l in log)


def test_never_overwrites_existing_done_file(tmp_path):
    src = make_tree(tmp_path)
    done = tmp_path / "done"
    (done / "bundle").mkdir(parents=True)
    (done / "bundle" / "a.pdf").write_bytes(b"older")
    log = archive_done(manifest(), verify_rows(), src, done)
    assert (done / "bundle" / "a.pdf").read_bytes() == b"older"
    assert (src / "bundle" / "a.pdf").exists()
    assert any(l.startswith("SKIP bundle/a.pdf") and "already" in l for l in log)


def test_creates_done_folder_when_missing(tmp_path):
    src = make_tree(tmp_path)
    done = tmp_path / "deep" / "done"
    archive_done([], [], src, done)
    assert done.is_dir()
