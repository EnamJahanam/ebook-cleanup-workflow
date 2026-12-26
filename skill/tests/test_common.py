from pathlib import Path

import pytest

from common import BOOK_FORMATS, edge_positions, isbn13, issn8, iter_ebooks, md5_file, safe_join, text_key


def test_comic_formats_are_listed_unless_the_caller_narrows_them(tmp_path):
    for name in ("a.pdf", "b.cbz", "c.CBR", "d.txt"):
        (tmp_path / name).write_bytes(b"x")
    assert [p.name for p in iter_ebooks(tmp_path)] == ["a.pdf", "b.cbz", "c.CBR"]
    assert [p.name for p in iter_ebooks(tmp_path, formats=BOOK_FORMATS)] == ["a.pdf"]


def test_isbn13_valid_13():
    assert isbn13("978-0-486-24898-1") == "9780486248981"


def test_isbn13_converts_valid_10():
    assert isbn13("0-486-24898-4") == "9780486248981"


def test_isbn13_rejects_bad_check_digit():
    assert isbn13("9780486248982") is None


def test_isbn13_rejects_garbage():
    assert isbn13("hello") is None
    assert isbn13(None) is None


@pytest.mark.parametrize("value", ["4006381333931", "X306406152", "ISBN-13 978048624898X",
                                  "prefix 9780486248981 suffix", "978/0486248981", "９７８０４８６２４８９８１"])
def test_isbn13_requires_a_complete_isbn(value):
    assert isbn13(value) is None


def test_isbn13_accepts_recognized_labels_and_final_x():
    assert isbn13("ISBN-10: 0‑8044‑2957‑x") == "9780804429573"
    assert isbn13("urn:isbn:978 0 486 24898 1") == "9780486248981"


def test_issn_check_digit_is_separate():
    assert issn8("ISSN: 2434-561X") == "2434-561X"
    assert issn8("ISSN: 2434-5610") is None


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


def test_edge_positions():
    assert edge_positions(20, 10, 3) == [*range(1, 11), 18, 19, 20]
    assert edge_positions(11, 10, 3) == list(range(1, 12))
    assert edge_positions(1, 10, 3) == [1] and edge_positions(0, 10, 3) == []


@pytest.mark.parametrize("value, key", [
    ("Programming in C++", "programming in c++"), ("Programming in C#", "programming in c#"),
    ("C++20", "c++ 20"), ("Issue #25", "issue 25"), ("Issue#25", "issue 25"), ("AT&T", "at t"),
    ("Ency\u00adclo\u00adpedia", "encyclopedia"), ("zero\u200bwidth", "zerowidth"),
    ("The O\ufb03ce", "the office"), ("\u6771\u4eac", "\u6771\u4eac"), ("\ue000x", "x"), ("+ #", ""),
    ("A+B", "a b"), ("D3+K2", "d3 k2"), ("C##5", "c 5"), ("a_+b", "a b"),
    ("Canal+", "canal+"), ("A+ Guide", "a+ guide")])
def test_text_key(value, key):
    assert text_key(value) == key
