"""Check a proposed title, its authors and its file name against the file's own pages.

Pure module: it reads text and returns results, and never writes a file.
"""
from __future__ import annotations

import unicodedata
from pathlib import PurePosixPath

from common import text_key
from metadata import split_creators

Page = tuple[int, str]

NO_SPACE_SCRIPTS = ("CJK", "HIRAGANA", "KATAKANA", "THAI")


def _no_space_script(key: str) -> bool:
    return any(unicodedata.name(c, "").startswith(NO_SPACE_SCRIPTS) for c in key)


def find_run(phrase: str, pages: list[Page]) -> int | None:
    """First page where the words of phrase appear as one unbroken run of whole words."""
    key = text_key(phrase)
    if not key:
        return None
    # ponytail: only CJK, Hiragana, Katakana and Thai are treated as scripts written
    # without spaces; any other such script still needs word edges to match.
    joined = key.replace(" ", "") if _no_space_script(key) else None
    for number, text in pages:
        page = text_key(text)
        if f" {key} " in f" {page} " or (joined is not None and joined in page.replace(" ", "")):
            return number
    return None


def find_words(name: str, pages: list[Page]) -> int | None:
    """First page that holds every word of name longer than one character, in any order."""
    words = [word for word in text_key(name).split() if len(word) > 1]
    if not words:
        return None
    for number, text in pages:
        page = set(text_key(text).split())
        if all(word in page for word in words):
            return number
    return None


def locate(finder, value: str, book_text: list[Page], read_text: list[Page]) -> dict:
    """Where value is found: the book text first, then the AI page readings."""
    page = finder(value, book_text)
    if page is not None:
        return {"status": "book_text", "page": page}
    page = finder(value, read_text)
    if page is not None:
        return {"status": "ai_reading", "page": page}
    return {"status": "not_found", "page": None}


def _field(field: str, value: str, found: dict) -> dict:
    return {"field": field, "value": value, **found}


def _stem(row: dict) -> str:
    return PurePosixPath(str(row.get("dst", "")).replace("\\", "/")).stem


def _title_parts(row: dict) -> tuple[str, str]:
    if "main_title" in row:
        return row["main_title"], row.get("subtitle", "")
    main, _, subtitle = row.get("title", "").partition(": ")
    return main, subtitle


def _author_names(row: dict) -> list[str]:
    if "authors" in row:
        return list(row["authors"])
    return split_creators(row.get("author", ""))


def check_book(row: dict, book_text: list[Page], read_text: list[Page]) -> list[dict]:
    """Title, subtitle when nonblank, each author, then the file name."""
    main_title, subtitle = _title_parts(row)
    names = _author_names(row)
    fields = [_field("title", main_title, locate(find_run, main_title, book_text, read_text))]
    if subtitle.strip():
        fields.append(_field("subtitle", subtitle, locate(find_run, subtitle, book_text, read_text)))
    for name in names:
        fields.append(_field("author", name, locate(find_words, name, book_text, read_text)))
    stem = _stem(row)
    name_page = [(0, stem)]
    matches = find_run(main_title, name_page) is not None and (
        not names or any(find_words(name, name_page) is not None for name in names))
    fields.append({"field": "file_name", "value": stem, "status": "matches" if matches else "differs"})
    return fields
