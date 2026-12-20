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
from common import COMIC_FORMATS, edge_positions, text_key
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
        # No word edges to split on, so match the whole name. One character would match almost any page.
        return find_run(name, pages) if len(key.replace(" ", "")) > 1 else None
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


def _magazine_parts(title: str) -> tuple[dict, str, list[str]]:
    """The parsed parts, the masthead to look for, and the words of the name that nothing else accounts for.

    Every word of an issue name is the masthead, the date, the issue number, the country, or one of
    the other words, so no word of the name goes unchecked except the country."""
    parts = issue_fields(title)
    rest = text_key(title).split()

    def drop(matches) -> None:
        for index, word in enumerate(rest):
            if matches(word):
                del rest[index]
                return

    for stated in (parts["masthead"] or "").split():
        drop(lambda word: word == stated)
    for number in (parts["year"], parts["day"], parts["issue number"]):
        if number is not None:
            drop(lambda word: word.isdecimal() and int(word) == number)
    if parts["month"]:
        drop(lambda word: word in (parts["month"], parts["month"][:3]))
    if parts["issue number"] is not None:
        drop(lambda word: word in ("issue", "no"))
    if parts["region"]:
        drop(lambda word: word == parts["region"].casefold())
    if parts["masthead"]:
        return parts, parts["masthead"], rest
    # The issue parser found no masthead (a name with no " - "): what is left of the name is the masthead.
    return parts, " ".join(rest) or title, []


def _all_words(value: str, pages: list[Page]) -> int | None:
    words = text_key(value).split()
    for number, text in pages:
        page = set(text_key(text).split())
        if all(word in page for word in words):
            return number
    return None


def check_magazine(row: dict, book_text: list[Page], read_text: list[Page]) -> list[dict]:
    """Masthead, then date and issue number where the name states them, any other words, authors, file name."""
    title = row.get("title", "")
    parts, masthead, rest = _magazine_parts(title)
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
    if rest:
        words = " ".join(rest)
        fields.append(_field("other_words", words, locate(_all_words, words, book_text, read_text)))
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
    bare = re.compile(rf"(?m)^[ \t]*0*{issue}[ \t\r]*$")

    def find(_value, pages: list[Page]) -> int | None:
        for number, text in pages:
            if own.search(text):
                return number
            # A bare number counts only alone on its own line, on a page that names the series and does not
            # label the number as the other kind. A price, "Book 3" or "3 of 6" proves nothing.
            if bare.search(text) and not other.search(text) and find_run(series, [(number, text)]) is not None:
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
    """Whether the row gets a title check: a PDF, EPUB or comic archive that is cleaned or copied to a new name."""
    return (row.get("action") in ("clean", "copy_only")
            and str(row.get("src", "")).lower().endswith((".pdf", ".epub", *COMIC_FORMATS)))


def check_row(row: dict, book_text: list[Page], read_text: list[Page]) -> dict | None:
    """The title check for one clean or copy_only PDF, EPUB or comic archive row, or None for any other row."""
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


_UNSEEN_TAGS = {"head", "title", "script", "style", "rt", "rp"}
_HIDDEN_STYLE = re.compile(r"display\s*:\s*none", re.I)


def _decoded(data: bytes) -> str | bytes:
    # An EPUB section is UTF-8 or UTF-16. lxml reads bytes that declare no encoding as Latin-1,
    # so decode first. Bytes that are neither are left for lxml to work out.
    try:
        text = data.decode("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig")
    except UnicodeDecodeError:
        return data
    return re.sub(r"^\s*<\?xml[^>]*\?>", "", text)     # lxml refuses text that still declares an encoding


def _section_text(data: bytes) -> str:
    # lxml.html, not the strict parse_xml, because real books contain sections that are not well formed.
    try:
        root = lxml.html.fromstring(_decoded(data))
        # The head is not visible text: its <title> often only repeats the embedded metadata. Hidden
        # elements are not visible either, and ruby readings (rt, rp) would split the name they annotate.
        for element in list(root.iter()):
            if not isinstance(element.tag, str):
                continue
            if (element.tag in _UNSEEN_TAGS or element.get("hidden") is not None
                    or _HIDDEN_STYLE.search(element.get("style") or "")):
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
