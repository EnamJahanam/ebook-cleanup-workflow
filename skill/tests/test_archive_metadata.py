import os
from pathlib import Path

import pytest

import archive_metadata
from archive_metadata import capture_mtime, check_metadata
from publish import publish_new, staged_copy


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "source.pdf"
    path.write_bytes(b"book")
    os.utime(path, (1000000000, 1000000000))
    return path


@pytest.mark.parametrize("names", [[], ["::$DATA"]])
def test_ordinary_streams(source, monkeypatch, names):
    monkeypatch.setattr(archive_metadata, "stream_names", lambda path: names)
    assert capture_mtime(source) == source.stat().st_mtime_ns


@pytest.mark.parametrize("fail", [False, True])
def test_late_stream_change_preserves_retired_path(source, monkeypatch, fail):
    stamp = capture_mtime(source)
    private = source.rename(source.with_name("original"))

    def streams(path):
        if fail:
            raise OSError("enumeration failed")
        return ["::$DATA", ":tag:$DATA"]

    monkeypatch.setattr(archive_metadata, "stream_names", streams)
    with pytest.raises(ValueError, match="stream") as exc:
        check_metadata(private, stamp)
    assert str(private) in str(exc.value)
    assert private.read_bytes() == b"book"


@pytest.mark.skipif(os.name != "nt", reason="Windows named streams")
def test_real_stream_added_after_capture(source):
    stamp = capture_mtime(source)
    note = Path(str(source) + ":review-note")
    note.write_bytes(b"private")
    with pytest.raises(ValueError, match="stream"):
        check_metadata(source, stamp)
    assert note.read_bytes() == b"private"


@pytest.mark.skipif(os.name != "nt", reason="Windows named streams")
@pytest.mark.parametrize("retiring", [False, True])
def test_archive_preserves_late_annotations(tmp_path, monkeypatch, retiring):
    from test_review_regressions import Run, archive_done, call

    run = Run(tmp_path, "late-stream")
    run.publish()
    rename = Path.rename
    if retiring:
        def annotate(path, target):
            result = rename(path, target)
            if path == run.src:
                Path(str(target) + ":note").write_bytes(b"private")
            return result

        monkeypatch.setattr(Path, "rename", annotate)
    else:
        Path(str(run.src) + ":note").write_bytes(b"private")

    code, message = call(archive_done, run.man, run.rep, expect=None)
    original = next(run.src.parent.glob(".pdf-cleanup-retire-*/original")) if retiring else run.src
    assert code and str(original) in message
    assert run.done.exists() == retiring
    assert call(archive_done, run.man, run.rep, expect=None)[0]
    assert Path(str(original) + ":note").read_bytes() == b"private"
    assert original.read_bytes() == run.orig


def test_preserve_timestamp_and_detect_changes(source):
    stamp = capture_mtime(source)
    target = source.with_name("done.pdf")
    with staged_copy(source, target, mtime_ns=stamp) as stage:
        check_metadata(stage.path, stamp)
        publish_new(stage.path, target)
    check_metadata(target, stamp)
    os.utime(target, (1000000001, 1000000001))
    with pytest.raises(ValueError, match="modification time"):
        check_metadata(target, stamp)


def test_destination_rounding_blocks_publication(source, monkeypatch):
    stamp = capture_mtime(source)
    target = source.with_name("done.pdf")
    utime = os.utime

    def rounded(path, *, ns):
        utime(path, ns=(ns[0], ns[1] - 1000000000))

    monkeypatch.setattr(os, "utime", rounded)
    with pytest.raises(ValueError, match="modification time"):
        with staged_copy(source, target, mtime_ns=stamp):
            pytest.fail("inexact modification timestamp accepted")
    assert source.read_bytes() == b"book"
    assert not target.exists()
