"""Check a proposed title, its authors and its file name against the file's own pages.

Pure module: it reads text and returns results, and never writes a file.
"""
from __future__ import annotations

import re
import unicodedata
import zipfile
from pathlib import Path, PurePosixPath
from typing import NamedTuple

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


class Hit(NamedTuple):
    """Where a value was found. proven is False when the match is real but does not settle the question."""
    page: int
    line: str = ""
    note: str = ""
    proven: bool = True


LOOSE = "the printed spelling differs"
# From a line that announces other books to the end of the page, a title belongs to another book.
OTHER_BOOKS = re.compile(
    r"\b(?:also (?:by|available|published|from)|by the same author|other (?:books|titles|works|novels)|"
    r"(?:more|further) (?:books|titles|novels) (?:by|from|in)|(?:books|novels|titles) (?:by|in this series)|"
    r"you (?:may|might) also (?:like|enjoy)|coming soon|forthcoming|du même auteur|del mismo autor|"
    r"vom selben autor|dello stesso autore)\b", re.I)
PRAISE = re.compile(r"\b(?:praise|acclaim) for\b", re.I)
GENERIC = frozenset(("introduction", "contents", "table of contents", "preface", "foreword", "prologue", "dedication",
                     "acknowledgements", "acknowledgments", "copyright", "cover", "title page", "index", "untitled",
                     "chapter 1", "chapter one", "about the author"))
ARTICLES = frozenset(("a", "an", "the"))
JOINERS = frozenset(("and", "at", "for", "from", "in", "of", "on", "to", "with", *ARTICLES))
CARRIES_ON = frozenset(("and", "for", "of", "to", "the"))       # a next line that starts so continues the title
BESIDE = frozenset(("by", "copyright", "written", "edited", "translated", "illustrated", "edition", "volume", "vol",
                    "first", "second", "third", "fourth", "fifth", "revised", "updated"))
# A mark that ends a phrase. A plain hyphen joins words, so it ends one only between spaces.
STOP = re.compile(r"[.,:;!?()\[\]{}|/\"\u201c\u201d\u00ab\u00bb\u2012-\u2015\u00a9\u00ae\u2122\u2022\u00b7=]|\s-\s")


class Word(NamedTuple):
    text: str
    line: int
    joined: bool        # no mark and no line end between this word and the one before


def _words(text: str) -> list[Word]:
    return [Word(word, number, index > 0)
            for number, line in enumerate(text.splitlines()) for part in STOP.split(line)
            for index, word in enumerate(text_key(part).split())]


def _printed(lines: list[str], first: int, last: int) -> str:
    return " / ".join(line.strip() for line in lines[first:last + 1] if line.strip())[:160]


def _loose(text: str) -> str:
    """The same text with ordinary typesetting differences removed."""
    text = re.sub(r"(\w)[-\u2010\u00ad][ \t]*\n[ \t]*(\w)", r"\1\2", text)          # a word broken over two lines
    text = text.replace("\u00ad", "-")          # many PDF fonts give a visible hyphen as a soft hyphen
    text = re.sub(r"(?<!\w)\w(?:[ \t]\w){2,}(?!\w)", lambda m: re.sub(r"\s", "", m[0]), text)      # D U N E
    text = re.sub("[\u0300-\u036f]", "", unicodedata.normalize("NFKD", text))       # Latin, Greek, Cyrillic marks
    return unicodedata.normalize("NFC", text).replace("&", " and ")


def _title_on(title: str, text: str, authors: list[str]) -> tuple[bool, str] | None:
    """(whole, printed line) for the title on one page, or None. whole is False when the words are only part
    of a longer phrase, such as The Art in The Art of Electronics."""
    key = text_key(title)
    if _no_space_script(key):
        return (True, "") if find_run(title, [(0, text)]) is not None else None
    want, words, lines, part = key.split(), _words(text), text.splitlines(), None
    beside = BESIDE | {word for name in authors for word in text_key(name).split()}
    for start in range(len(words) - len(want) + 1) if want else ():
        end = start + len(want)
        if [word.text for word in words[start:end]] != want:
            continue
        printed = _printed(lines, words[start].line, words[end - 1].line)
        before, after = words[start - 1] if start else None, words[end] if end < len(words) else None
        if before is None:
            left = True
        elif words[start].joined:
            left = before.text.isdecimal() or before.text in beside
        else:       # THE / HOBBIT: the line above ends in a word that needs this one
            left = not (before.line + 1 == words[start].line and before.text in JOINERS and want[0] not in ARTICLES)
        if after is None:
            right = True
        elif after.joined:
            right = after.text.isdecimal() or after.text in beside
        else:
            right = not (after.line == words[end - 1].line + 1 and after.text in CARRIES_ON)
        if left and right:
            return True, printed
        part = part or (False, printed)
    return part


def _best(pages: list[Page], look) -> Hit | None:
    """The first proven hit, else the first hit."""
    first = None
    for number, text in pages:
        hit = look(number, text)
        if hit and hit.proven:
            return hit
        first = first or hit
    return first


def title_finder(authors: list[str], front: int):
    """Find a book's title: whole, on one of the front pages, and outside a list of other books."""
    def on_page(title: str, number: int, text: str) -> Hit | None:
        found, note = _title_on(title, text, authors), ""
        if found is None or not found[0]:
            loose = _title_on(_loose(title), _loose(text), authors)
            if loose and (loose[0] or found is None):
                found, note = loose, LOOSE
        if found is None:
            return None
        whole, line = found
        if text_key(title) in GENERIC:
            return Hit(number, line, "too general to prove a title", False)
        if not whole:
            return Hit(number, line, "printed only inside a longer phrase", False)
        if number > front:
            return Hit(number, line, "printed only after the front pages", False)
        return Hit(number, line, note)

    def find(title: str, pages: list[Page]) -> Hit | None:
        own, others = [], []
        for number, text in pages:
            match = OTHER_BOOKS.search(text)
            cut = text.rfind("\n", 0, match.start()) + 1 if match else len(text)
            own.append((number, text[:cut]))
            others.append((number, text[cut:]))
        hit = _best(own, lambda number, text: on_page(title, number, text))
        if hit:
            return hit
        hit = _best(others, lambda number, text: on_page(title, number, text))
        return hit and hit._replace(note="printed only in a list of other books", proven=False)
    return find


def find_phrase(phrase: str, pages: list[Page]) -> Hit | None:
    """A subtitle, masthead or series: its words as one unbroken run anywhere on a page."""
    page = find_run(phrase, pages)
    if page is not None:
        return Hit(page)
    page = find_run(_loose(phrase), [(number, _loose(text)) for number, text in pages])
    return Hit(page, note=LOOSE) if page is not None else None


SUFFIXES = frozenset(("jr", "sr", "ii", "iii", "iv", "phd", "md"))
BETWEEN_NAMES = frozenset(("and", "with", "et", "und", "y", "by", "e"))


def _name_parts(name: str) -> tuple[list[str], str]:
    """The given names and initials in order, then the surname. Smith, John is read as John Smith."""
    last, comma, first = name.partition(",")
    if comma and text_key(first) and text_key(first).split()[0] not in SUFFIXES:
        name = f"{first} {last}"
    words = [word for word in text_key(name).split() if word not in SUFFIXES]
    surname = max((i for i, word in enumerate(words) if len(word) > 1), default=None)
    return (words[:surname], words[surname]) if surname is not None else ([], "")


def _same_given(given: list[str], printed: list[str]) -> bool | None:
    """True when printed says the same given names, None when it does so only by initials, False otherwise.

    An initial agrees with a name that starts with it. A name may be printed with extra initials or one
    extra middle name, and an initial of ours may be left out, but never a whole name."""
    if "".join(word[0] for word in given) == "".join(printed) and all(len(word) == 1 for word in given):
        return True                                                                  # J. R. R. printed as JRR
    exact, extra, rest = True, 0, list(printed)
    for index, word in enumerate(given):
        while rest and not (rest[0].startswith(word) if len(word) == 1 else rest[0] == word or rest[0] == word[0]):
            if index == 0:
                return False                        # the first name must be the first thing printed
            extra += len(rest.pop(0)) > 1
        if not rest:
            if len(word) > 1 or index == 0:
                return False
            continue
        exact &= len(word) == 1 or rest[0] == word
        rest.pop(0)
    extra += sum(len(word) > 1 for word in rest)
    return False if extra > 1 else True if exact else None


def _quoted(line: str, first: str) -> bool:
    """Whether a name is printed as the source of a quotation: after a closing quote, after a dash that
    starts the line, or after a comma that follows a lower-case word, as in `A triumph, Stephen King`."""
    found = re.search(rf"\b{re.escape(first)}", line, re.I)
    before = line[:found.start()] if found else ""
    return bool(re.search("[\u201d\"\u00bb][\\s,\u2012-\u2015-]*$|^\\s*[\u2012-\u2015~-]\\s*$", before)
                or re.search(r"(?<!\w)[a-z\u00df-\u00ff]+,\s*$", before))


def _author_on(name: str, number: int, text: str) -> Hit | None:
    given, surname = _name_parts(name)
    # A mark splits two names, but the point after an initial does not.
    words = _words(re.sub(r"\b(\w)\.", r"\1 ", text))
    lines, best = text.splitlines(), None

    def hit(first: int, last: int, start: str, note: str) -> Hit:
        line = _printed(lines, first, last)
        return (Hit(number, line, "printed only as the source of a quotation", False)
                if _quoted(lines[first], start) else Hit(number, line, note))

    for at, word in enumerate(words):
        if word.text != surname:
            continue
        if not given:                               # a single name such as Voltaire
            line = _printed(lines, word.line, word.line)
            found = _title_on(name, line, [])
            best = best or Hit(number, line, "", bool(found and found[0]))
            if best.proven:
                return best
            continue
        # John Smith, over two lines or with middle names. A name never runs past a mark or a word like and.
        for start in range(at - 1, max(at - len(given) - 5, -1), -1):
            if words[start].text in BETWEEN_NAMES or (not words[start + 1].joined
                                                      and words[start + 1].line == words[start].line):
                break
            same = _same_given(given, [word.text for word in words[start:at]])
            if same is False:
                continue
            clear = start == 0 or not words[start].joined or words[start - 1].text in BETWEEN_NAMES
            if same or clear:
                found = hit(words[start].line, word.line, words[start].text, "" if same else "printed with initials")
                if found.proven:
                    return found
                best = best or found
                break
        # Smith, John: nothing may be joined to either end, or Mary Smith, John Brown would name John Smith.
        if word.joined and words[at - 1].text not in BETWEEN_NAMES:
            continue
        for end in range(at + 1, min(at + len(given) + 3, len(words))):
            if words[end].line != word.line:
                break
            after = words[end + 1] if end + 1 < len(words) else None
            if after and after.joined and after.text not in BETWEEN_NAMES:
                continue
            same = _same_given(given, [w.text for w in words[at + 1:end + 1]])
            if same is not False:
                found = hit(word.line, word.line, word.text, "" if same else "printed with initials")
                if found.proven:
                    return found
                best = best or found
                break
    return best


def find_author(name: str, pages: list[Page]) -> Hit | None:
    """An author printed as one name, in either order, outside praise for the book."""
    key = text_key(name)
    if _no_space_script(key):
        # No word edges to split on, so match the whole name. One character would match almost any page.
        page = find_run(name, pages) if len(key.replace(" ", "")) > 1 else None
        return Hit(page) if page is not None else None
    if not _name_parts(name)[1]:
        return None

    def on_page(number: int, text: str) -> Hit | None:
        praise = PRAISE.search(text)
        text = text[:praise.start()] if praise else text
        found = _author_on(name, number, text)
        if found and found.proven:
            return found
        # Marks left out, and a footnote number after the name.
        plain = re.sub(r"(?<=[^\W\d_])\d{1,2}\b", "", _loose(unicodedata.normalize("NFKC", text)))
        loose = _author_on(_loose(name), number, plain)
        if loose and loose.proven:
            return loose._replace(note=loose.note or LOOSE)
        return found or loose
    return _best(pages, on_page)


def locate(finder, value: str, book_text: list[Page], read_text: list[Page]) -> dict:
    """Where value is found: proven in the book text, proven in the AI page readings, then uncertain in either."""
    hits = [("book_text", finder(value, book_text)), ("ai_reading", finder(value, read_text))]
    for source, hit in sorted(hits, key=lambda pair: not (pair[1] and pair[1].proven)):
        if hit:
            found = {"status": source if hit.proven else "uncertain", "page": hit.page}
            if not hit.proven:
                found["source"] = source
            return {**found, **{key: value for key, value in (("line", hit.line), ("note", hit.note)) if value}}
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
    return [_field("author", name, locate(find_author, name, book_text, read_text))
            for name in _author_names(row)]


def _name_words(row: dict) -> list[str]:
    """The words of the output name that are not in the title, the subtitle or an author."""
    main_title, subtitle = _title_parts(row)
    known = text_key(" ".join((main_title, subtitle, *_author_names(row)))).split()
    extra = []
    for word in text_key(_stem(row)).split():
        if word in known:
            known.remove(word)
        elif word not in ("and", "et", "al"):
            extra.append(word)
    return extra


def check_book(row: dict, book_text: list[Page], read_text: list[Page]) -> list[dict]:
    """Title, subtitle when nonblank, each author, then the file name."""
    main_title, subtitle = _title_parts(row)
    names = _author_names(row)
    front = EPUB_FIRST if str(row.get("src", "")).lower().endswith(".epub") else PDF_FIRST
    fields = [_field("title", main_title, locate(title_finder(names, front), main_title, book_text, read_text))]
    if subtitle.strip():
        fields.append(_field("subtitle", subtitle, locate(find_phrase, subtitle, book_text, read_text)))
    fields.extend(_author_fields(row, book_text, read_text))
    stem = _stem(row)
    name_page = [(0, stem)]
    extra = _name_words(row)
    matches = not extra and find_run(main_title, name_page) is not None and (
        not names or any(find_run(" ".join(text_key(name).split()), name_page) is not None for name in names))
    result = {"field": "file_name", "value": stem, "status": "matches" if matches else "differs"}
    if extra:
        result["note"] = f"words not in the title or authors: {' '.join(extra)}"
    fields.append(result)
    return fields


def _date_finder(year: int, month: str | None, day: int | None):
    def find(_value, pages: list[Page]) -> Hit | None:
        for number, text in pages:
            words = text_key(text).split()
            numbers = {int(word) for word in words if word.isdecimal()}
            if (str(year) in words
                    and (month is None or month in words or month[:3] in words)
                    and (day is None or day in numbers)):
                return Hit(number)
        return None
    return find


def _issue_finder(issue: int):
    def find(_value, pages: list[Page]) -> Hit | None:
        for number, text in pages:
            if any(int(match[1]) == issue for match in ISSUE.finditer(text)):
                return Hit(number)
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


def _all_words(value: str, pages: list[Page]) -> Hit | None:
    words = text_key(value).split()
    for number, text in pages:
        page = set(text_key(text).split())
        if all(word in page for word in words):
            return Hit(number)
    return None


def check_magazine(row: dict, book_text: list[Page], read_text: list[Page]) -> list[dict]:
    """Masthead, then date and issue number where the name states them, any other words, authors, file name."""
    title = row.get("title", "")
    parts, masthead, rest = _magazine_parts(title)
    fields = [_field("masthead", masthead, locate(find_phrase, masthead, book_text, read_text))]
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

    def find(_value, pages: list[Page]) -> Hit | None:
        for number, text in pages:
            if own.search(text):
                return Hit(number)
            # A bare number counts only alone on its own line, on a page that names the series and does not
            # label the number as the other kind. A price, "Book 3" or "3 of 6" proves nothing.
            if bare.search(text) and not other.search(text) and find_run(series, [(number, text)]) is not None:
                return Hit(number)
        return None
    return find


def _year_finder(year: int):
    def find(_value, pages: list[Page]) -> Hit | None:
        for number, text in pages:
            if str(year) in text_key(text).split():
                return Hit(number)
        return None
    return find


def check_comic(row: dict, book_text: list[Page], read_text: list[Page]) -> list[dict]:
    """Series, number and year where the comic name states them, then the file name."""
    title = row.get("title", "")
    parts = comic_parts(title)
    fields = [_field("series", parts["series"], locate(find_phrase, parts["series"], book_text, read_text))]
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
    """A label for each field that is not found or uncertain, or a file name that differs, with its note."""
    return [(f"author {field['value']}" if field["field"] == "author" else field["field"])
            + (f" ({field['note']})" if field.get("note") else "")
            for field in check["fields"] if field["status"] in ("not_found", "uncertain", "differs")]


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
