from pathlib import Path

import pytest

from common import isbn13, md5_file, safe_join


def test_isbn13_valid_13():
    assert isbn13("978-0-486-24898-1") == "9780486248981"


def test_isbn13_converts_valid_10():
    assert isbn13("0-486-24898-4") == "9780486248981"


def test_isbn13_rejects_bad_check_digit():
    assert isbn13("9780486248982") is None


def test_isbn13_rejects_garbage():
    assert isbn13("hello") is None
    assert isbn13(None) is None


def test_safe_join_ok(tmp_path):
    assert safe_join(tmp_path, "Books/a.pdf") == tmp_path / "Books" / "a.pdf"


def test_safe_join_rejects_escape(tmp_path):
    with pytest.raises(ValueError):
        safe_join(tmp_path, "..\\..\\evil.pdf")


def test_safe_join_normalizes_windows_separators(tmp_path):
    # a Windows-style manifest path must mean the same on Linux/macOS
    assert safe_join(tmp_path, "sub\\file.pdf") == tmp_path / "sub" / "file.pdf"
    assert safe_join(tmp_path, "sub/file.pdf") == tmp_path / "sub" / "file.pdf"


def test_md5_file(tmp_path):
    p = tmp_path / "x.bin"
    p.write_bytes(b"abc")
    assert md5_file(p) == "900150983cd24fb0d6963f7d28e17f72"
