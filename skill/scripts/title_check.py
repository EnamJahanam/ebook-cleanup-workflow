"""Check a proposed title, its authors and its file name against the file's own pages.

Pure module: it reads text and returns results, and never writes a file.
"""
from __future__ import annotations

import re
import unicodedata
import zipfile
from pathlib import Path, PurePosixPath

import lxml.html
import lxml.html.defs
import pymupdf

from build_manifest import ISSUE, issue_fields
from common import edge_positions, text_key
from epub_package import EpubPackage
from metadata import split_creators

Page = tuple[int, str]

PDF_FIRST, PDF_LAST, EPUB_FIRST, EPUB_LAST = 10, 3, 5, 3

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
    key = text_key(name)
    if _no_space_script(key):
        return find_run(name, pages)        # no word edges to split on, so match the whole name
    words = [word for word in key.split() if len(word) > 1]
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


def _author_fields(row: dict, book_text: list[Page], read_text: list[Page]) -> list[dict]:
    # Every kind checks its authors: the row's author is written to the file whatever its type.
    return [_field("author", name, locate(find_words, name, book_text, read_text))
            for name in _author_names(row)]


def check_book(row: dict, book_text: list[Page], read_text: list[Page]) -> list[dict]:
    """Title, subtitle when nonblank, each author, then the file name."""
    main_title, subtitle = _title_parts(row)
    names = _author_names(row)
    fields = [_field("title", main_title, locate(find_run, main_title, book_text, read_text))]
    if subtitle.strip():
        fields.append(_field("subtitle", subtitle, locate(find_run, subtitle, book_text, read_text)))
    fields.extend(_author_fields(row, book_text, read_text))
    stem = _stem(row)
    name_page = [(0, stem)]
    matches = find_run(main_title, name_page) is not None and (
        not names or any(find_words(name, name_page) is not None for name in names))
    fields.append({"field": "file_name", "value": stem, "status": "matches" if matches else "differs"})
    return fields


def _date_finder(year: int, month: str | None, day: int | None):
    def find(_value, pages: list[Page]) -> int | None:
        for number, text in pages:
            words = text_key(text).split()
            numbers = {int(word) for word in words if word.isdecimal()}
            if (str(year) in words
                    and (month is None or month in words or month[:3] in words)
                    and (day is None or day in numbers)):
                return number
        return None
    return find


def _issue_finder(issue: int):
    def find(_value, pages: list[Page]) -> int | None:
        for number, text in pages:
            if any(int(match[1]) == issue for match in ISSUE.finditer(text)):
                return number
        return None
    return find


def check_magazine(row: dict, book_text: list[Page], read_text: list[Page]) -> list[dict]:
    """Masthead, then date and issue number where the issue name states them, authors, then the file name."""
    title = row.get("title", "")
    parts = issue_fields(title)
    # A name the issue parser finds no masthead in (no " - ") is checked whole, never skipped.
    masthead = parts["masthead"] or title
    fields = [_field("masthead", masthead, locate(find_run, masthead, book_text, read_text))]
    if parts["year"] is not None:
        month = parts["month"]
        date = " ".join(str(part) for part in (
            parts["day"], month and month.capitalize(), parts["year"])
            if part is not None)
        fields.append(_field("date", date, locate(
            _date_finder(parts["year"], month, parts["day"]), date, book_text, read_text)))
    if parts["issue number"] is not None:
        issue = parts["issue number"]
        fields.append(_field("issue_number", str(issue),
                             locate(_issue_finder(issue), str(issue), book_text, read_text)))
    fields.extend(_author_fields(row, book_text, read_text))
    stem = _stem(row)
    fields.append({"field": "file_name", "value": stem,
                   "status": "matches" if find_run(title, [(0, stem)]) is not None else "differs"})
    return fields


COMIC_NAME = re.compile(r"^(?P<series>.+?)(?: - (?P<kind>Issue|Volume) (?P<number>\d+))?"
                        r"(?: \((?P<year>(?:19|20)\d{2})\))?$")


def comic_parts(title: str) -> dict:
    """Series, issue or volume number and year from a comic name such as `Saga - Issue 012 (2016)`."""
    match = COMIC_NAME.match(title)
    if not match:
        return {"series": title.strip(), "kind": None, "number": None, "year": None}
    return {"series": match["series"].strip(),
            "kind": match["kind"].lower() if match["kind"] else None,
            "number": int(match["number"]) if match["number"] else None,
            "year": int(match["year"]) if match["year"] else None}


def _comic_number_finder(series: str, kind: str | None, issue: int):
    labels = {"issue": rf"(?:#|\bno\.?\s*|\bissue\s*#?\s*)0*{issue}\b",
              "volume": rf"\bvol(?:ume|\.)?\s*0*{issue}\b"}
    own = re.compile(labels["volume" if kind == "volume" else "issue"], re.I)
    other = re.compile(labels["issue" if kind == "volume" else "volume"], re.I)

    def find(_value, pages: list[Page]) -> int | None:
        for number, text in pages:
            if own.search(text):
                return number
            # A bare number beside the series name counts, unless the page labels it as the other kind.
            bare = any(word.isdecimal() and int(word) == issue for word in text_key(text).split())
            if bare and not other.search(text) and find_run(series, [(number, text)]) is not None:
                return number
        return None
    return find


def _year_finder(year: int):
    def find(_value, pages: list[Page]) -> int | None:
        for number, text in pages:
            if str(year) in text_key(text).split():
                return number
        return None
    return find


def check_comic(row: dict, book_text: list[Page], read_text: list[Page]) -> list[dict]:
    """Series, number and year where the comic name states them, then the file name."""
    title = row.get("title", "")
    parts = comic_parts(title)
    fields = [_field("series", parts["series"], locate(find_run, parts["series"], book_text, read_text))]
    if parts["number"] is not None:
        issue = parts["number"]
        fields.append(_field("number", str(issue), locate(
            _comic_number_finder(parts["series"], parts["kind"], issue), str(issue), book_text, read_text)))
    if parts["year"] is not None:
        fields.append(_field("year", str(parts["year"]), locate(
            _year_finder(parts["year"]), str(parts["year"]), book_text, read_text)))
    fields.extend(_author_fields(row, book_text, read_text))
    stem = _stem(row)
    fields.append({"field": "file_name", "value": stem,
                   "status": "matches" if find_run(title, [(0, stem)]) is not None else "differs"})
    return fields


CHECKS = {"magazine": check_magazine, "comic": check_comic}


def is_checked(row: dict) -> bool:
    """Whether the row gets a title check: a PDF or EPUB that is cleaned or copied to a new name."""
    return (row.get("action") in ("clean", "copy_only")
            and str(row.get("src", "")).lower().endswith((".pdf", ".epub")))


def check_row(row: dict, book_text: list[Page], read_text: list[Page]) -> dict | None:
    """The title check for one clean or copy_only PDF or EPUB row, or None for any other row."""
    if not is_checked(row):
        return None
    kind = row.get("type") if isinstance(row.get("type"), str) and row.get("type") in CHECKS else "book"
    return {"src": row["src"], "kind": kind,
            "fields": CHECKS.get(kind, check_book)(row, book_text, read_text)}


def unproven(check: dict) -> list[str]:
    """A label for each field that is not found, or a file name that differs."""
    return [f"author {field['value']}" if field["field"] == "author" else field["field"]
            for field in check["fields"] if field["status"] in ("not_found", "differs")]


def pdf_pages_text(path: Path) -> list[Page]:
    """The text layer of the first PDF_FIRST and last PDF_LAST pages, each page once."""
    with pymupdf.open(path) as doc:
        if doc.needs_pass:
            raise ValueError("PDF is password protected")
        return [(n, doc[n - 1].get_text()) for n in edge_positions(doc.page_count, PDF_FIRST, PDF_LAST)]


_BLOCK_TAGS = lxml.html.defs.block_tags | {"br", "section", "article", "header", "footer", "aside", "nav",
                                           "main", "figure", "figcaption"}


def _section_text(data: bytes) -> str:
    # lxml.html, not the strict parse_xml, because real books contain sections that are not well formed.
    try:
        root = lxml.html.fromstring(data)
        # The head is not visible text: its <title> often only repeats the embedded metadata.
        for element in list(root.iter("head", "title", "script", "style")):
            if element is root:
                return ""
            element.drop_tree()
        for element in root.iter():
            if element.tag in _BLOCK_TAGS:      # keep one block's words apart from the next block's
                if element.tag != "br":
                    element.text = "\n" + (element.text or "")
                element.tail = "\n" + (element.tail or "")
        return root.text_content()
    except Exception:
        return ""


def epub_pages_text(path: Path, rootfile: str | None = None) -> list[Page]:
    """The visible text of the first EPUB_FIRST and last EPUB_LAST spine documents, each once."""
    with zipfile.ZipFile(path) as archive:
        package = EpubPackage(archive, rootfile)
        return [(n, _section_text(archive.read(package.spine[n - 1])))
                for n in edge_positions(len(package.spine), EPUB_FIRST, EPUB_LAST)]


def readings(row: dict) -> list[Page]:
    """AI readings of rendered pages cited in the row's evidence. A blank reading is ignored."""
    pages = []
    for entry in row.get("evidence") or []:
        if not isinstance(entry, dict) or entry.get("source") != "rendered_page" or "text" not in entry:
            continue
        text = entry["text"]
        if not isinstance(text, str):
            raise ValueError(f"page reading must be text: {row['src']} page {entry.get('page')}")
        if text.strip():
            pages.append((entry["page"], text))
    return pages
