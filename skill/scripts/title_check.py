"""Check a proposed title, its authors and its file name against the file's own pages.

Pure module: it reads text and returns results, and never writes a file.
"""
from __future__ import annotations

import re
import unicodedata
import zipfile
from functools import cache, lru_cache
from pathlib import Path, PurePosixPath
from typing import NamedTuple

import lxml.html
import lxml.html.defs
import pymupdf

from build_manifest import ISSUE_LABEL, MONTHS, NUMBER_LABEL, issue_fields, join_thousands, without_labelled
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
    above: str = ""         # the printed lines beside a proven title, which show a title cut at a line end
    below: str = ""


LOOSE = "the printed spelling differs"
# From a line that announces other books to the end of the page, a title belongs to another book.
# A space here matches any white space, so a marker may run over a line end. Only `books by` may not:
# PENGUIN BOOKS above `by Jane Roe` is a publisher and an author.
OTHER_BOOKS = re.compile((
    r"\b(?:also (?:by|published|from)|by the same author|other (?:books|titles|works|novels)|"
    r"(?:more|further) (?:books|titles|novels) (?:by|from|in)|(?:books|novels|titles)(?:[^\S\n]+by| in this series)|"
    r"previous titles|you (?:may|might) also (?:like|enjoy)|coming soon|forthcoming|du m[eê]me auteur|"
    r"del mismo autor|vom selben autor|dello stesso autore)\b|"
    r"^[^\S\n]*(?:works by|also in|also available)\b").replace(" ", r"\s+"), re.I | re.M)
PRAISE = re.compile(r"\b(?:praise|acclaim) for\b", re.I)
GENERIC = frozenset(("introduction", "contents", "table of contents", "preface", "foreword", "prologue", "dedication",
                     "acknowledgements", "acknowledgments", "copyright", "cover", "title page", "index", "untitled",
                     "chapter 1", "chapter one", "about the author"))
ARTICLES = frozenset(("a", "an", "the"))
JOINERS = frozenset(("and", "&", "at", "for", "from", "in", "of", "on", "to", "with", *ARTICLES))
# A next line that starts so continues the title. After a blank line, "To my parents" is a dedication. A line
# that starts with `the` is more often a subtitle or praise.
CARRIES_ON = frozenset(("and", "&", "for", "of", "to"))
CARRIES_OVER_A_BLANK = frozenset(("and", "&", "of"))
BESIDE = frozenset(("by", "copyright", "written", "edited", "translated", "illustrated", "edition", "volume", "vol",
                    "revised", "updated"))
# 2nd edition, 2020 edition, 40th anniversary edition or third revised edition
EDITION = re.compile(r"(?:(?:\d+(?:st|nd|rd|th)?|first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|"
                     r"twelfth|anniversary|revised) ){1,3}edition\b")
# A mark that ends a phrase. A plain hyphen joins words, so it ends one only between spaces.
MARKS = r".,:;!?()\[\]{}|/\"\u201c\u201d\u00ab\u00bb\u2012-\u2015\u00a9\u00ae\u2122\u2022\u00b7="
STOP = re.compile(rf"[{MARKS}]|\s-\s")
TOKEN = re.compile(rf"[^\s{MARKS}]+")
SHOWN = 160         # characters of the printed line that are kept


@lru_cache(maxsize=4096)
def _marks(gap: str) -> frozenset[str]:
    """The marks between two words that end a phrase."""
    return frozenset("".join(STOP.findall(gap))) - frozenset(" \t\n\u00a0")


class Word(NamedTuple):
    text: str
    start: int          # where the printed word stands in the page text
    end: int
    gap: str            # what is printed between the word before and this one

    @property
    def new_line(self) -> bool:
        return "\n" in self.gap

    @property
    def joined(self) -> bool:
        """No mark and no line end between this word and the one before."""
        return not self.new_line and not _marks(self.gap)


@lru_cache(maxsize=4096)
def _keys(printed: str) -> tuple[str, ...]:
    """The comparable words of one printed word: Jean-Paul is two. An & is a word of its own."""
    return tuple(key for part in re.split("(&)", unicodedata.normalize("NFKC", printed))
                 for key in (part if part == "&" else text_key(part)).split())


def _words(text: str) -> list[Word]:
    words, end = [], 0
    for token in TOKEN.finditer(text):
        keys = _keys(token[0])
        for index, key in enumerate(keys):
            words.append(Word(key, *token.span(), "" if index else text[end:token.start()]))
        if keys:
            end = token.end()
    return words


def _runs(want: list[str], words: list[Word]):
    """Each index in words where the words of want stand one after another."""
    for at in range(len(words) - len(want) + 1) if want else ():
        if words[at].text == want[0] and all(words[at + i].text == word for i, word in enumerate(want)):
            yield at


def _lines(text: str) -> str:
    """The text with every kind of line end as a line feed."""
    return "\n".join(text.splitlines())


def _printed(text: str, first: Word, last: Word) -> str:
    """The lines that hold first to last, cut to a window around them when they are long."""
    room = max(SHOWN - 2 * text.count("\n", first.start, last.end) - (last.end - first.start), 0)
    low = max(text.rfind("\n", max(first.start - SHOWN, 0), first.start) + 1, first.start - room // 2)
    high = text.find("\n", last.end, last.end + SHOWN)
    high = min(high if high >= 0 else len(text), last.end + room - (first.start - low))
    return " / ".join(line.strip() for line in text[low:high].split("\n") if line.strip())[:SHOWN]


def _lines_beside(text: str, first: Word, last: Word) -> tuple[str, str]:
    """The nearest nonblank lines above and below the lines that hold first to last, cut when they are long.
    The end of the line above and the start of the line below are kept: a cut title goes on there."""
    above = text[:first.start].rpartition("\n")[0].rstrip().rpartition("\n")[2].strip()
    below = text[last.end:].partition("\n")[2].lstrip().partition("\n")[0].strip()
    return above[-SHOWN:], below[:SHOWN]


def _loose(text: str) -> str:
    """The same text with ordinary typesetting differences removed."""
    text = re.sub(r"(\w)[-\u2010\u00ad][ \t]*\n[ \t]*(\w)", r"\1\2", _lines(text))  # a word broken over two lines
    text = text.replace("\u00ad", "-")          # many PDF fonts give a visible hyphen as a soft hyphen
    text = re.sub(r"(?<=[^\W\d_])[\u2012\u2013](?=[^\W\d_])", "-", text)       # Smith-Jones with a longer dash
    text = re.sub(r"(?<!\w)\w(?:[ \t\u00a0]\w){2,}(?!\w)", lambda m: re.sub(r"\s", "", m[0]), text)      # D U N E
    text = re.sub(r"(?<=[^\W\d_])[\u00b9\u00b2\u00b3\u2070\u2074-\u2079]+", "", text)                    # a footnote mark
    # Latin, Greek and Cyrillic marks, and Arabic vowel marks
    text = re.sub("[\u0300-\u036f\u064b-\u0652\u0670]", "", unicodedata.normalize("NFKD", text))
    return unicodedata.normalize("NFC", text).replace("&", " and ")


PART, NUMBERED, WHOLE = range(3)


def _title_on(title: str, text: str, authors: list[str], subtitle: str) -> tuple[int, str, str, str] | None:
    """(how, printed line, line above, line below) for the best occurrence of the title on one page, or None.
    PART is only part of a longer phrase, such as The Art in The Art of Electronics. NUMBERED has a number beside
    it, such as Catch 22."""
    key = text_key(title)
    if _no_space_script(key):
        return (WHOLE, "", "", "") if find_run(title, [(0, text)]) is not None else None
    want, words = [word.text for word in _words(title)], _words(text)
    own_subtitle = [word.text for word in _words(subtitle)]
    beside = BESIDE | {word for name in authors for word in text_key(name).split()}

    def joined_word(word: Word) -> int:
        return NUMBERED if word.text.isdecimal() else WHOLE if word.text in beside else PART

    def before(at: int) -> int:
        if at == 0:
            return WHOLE
        if words[at].joined:
            return joined_word(words[at - 1])
        # THE / HOBBIT: the line above ends in a word that needs this one
        cut = words[at].new_line and words[at - 1].text in JOINERS and want[0] not in ARTICLES
        return PART if cut else WHOLE

    def after(at: int) -> int:
        following = [word.text for word in words[at:at + max(len(own_subtitle), 4)]]
        if not following or (own_subtitle and following[:len(own_subtitle)] == own_subtitle):
            return WHOLE
        # LORD OF / THE RINGS and GUNS, GERMS: a title that ends so needs more
        comma = "," in words[at].gap
        if words[at].joined or comma or want[-1] in JOINERS:
            if following[:2] == ["a", "novel"]:
                return after(at + 2)
            if EDITION.match(" ".join(following)) or (
                    comma and (following[0].isdecimal() or following[0] == "or")):      # WALDEN, OR LIFE IN THE WOODS
                return WHOLE
            return joined_word(words[at])
        blank = re.search(r"\n\s*\n", words[at].gap)
        cut = words[at].new_line and following[0] in (CARRIES_OVER_A_BLANK if blank else CARRIES_ON)
        return PART if cut else WHOLE

    best = None
    for at in _runs(want, words):
        end = at + len(want)
        how = min(before(at), after(end))
        if best is None or how > best[0]:
            best = (how, _printed(text, words[at], words[end - 1]),
                    *_lines_beside(text, words[at], words[end - 1]))
        if how == WHOLE:
            break
    return best


def _best(pages: list[Page], look) -> Hit | None:
    """The first proven hit, else the first hit."""
    first = None
    for number, text in pages:
        hit = look(number, text)
        if hit and hit.proven:
            return hit
        first = first or hit
    return first


def _other_books(title: str, text: str) -> int:
    """Where a list of other books starts on a page, or its end. A marker that is part of the title is none."""
    own, at = None, 0
    for marker in OTHER_BOOKS.finditer(text):
        if own is None:
            want, words = [word.text for word in _words(title)], _words(text)
            own = [(words[run].start, words[run + len(want) - 1].end) for run in _runs(want, words)]
        while at < len(own) and own[at][1] <= marker.start():       # both lists are in page order
            at += 1
        if at == len(own) or own[at][0] >= marker.end():
            return text.rfind("\n", 0, marker.start()) + 1
    return len(text)


def title_finder(authors: list[str], front: int, subtitle: str = ""):
    """Find a book's title: whole, on one of the front pages, and outside a list of other books."""
    def on_page(title: str, number: int, text: str) -> Hit | None:
        found, note = _title_on(title, text, authors, subtitle), ""
        if found is None or found[0] != WHOLE:
            loose = _title_on(_loose(title), _loose(text), authors, _loose(subtitle))
            if loose and (found is None or loose[0] > found[0]):
                found, note = loose, LOOSE
        if found is None:
            return None
        how, line, above, below = found
        if text_key(title) in GENERIC:
            return Hit(number, line, "too general to prove a title", False)
        if how == PART:
            return Hit(number, line, "printed only inside a longer phrase", False)
        if how == NUMBERED:
            return Hit(number, line, "printed only beside a number", False)
        if number > front:
            return Hit(number, line, "printed only after the front pages", False)
        return Hit(number, line, note, above=above, below=below)

    def find(title: str, pages: list[Page]) -> Hit | None:
        own, others = [], []
        for number, text in pages:
            text = _lines(text)
            cut = _other_books(title, text)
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


SUFFIXES = frozenset(("jr", "sr", "ii", "iii", "iv", "phd", "md", "inc", "ltd", "llc"))
BETWEEN_NAMES = frozenset(("and", "&", "with", "et", "und", "by"))
# Words that may stand directly beside an author's name without being part of it.
ROLES = frozenset((
    "the", "author", "authors", "written", "edited", "editor", "editors", "translated", "translator", "illustrated",
    "illustrator", "story", "text", "art", "illustrations", "photographs", "foreword", "introduction", "afterword",
    "copyright", "dr", "prof", "professor", "sir", "rev", "mr", "mrs", "ms", "ph", *SUFFIXES))
WIDE = re.compile(r"[^\S\n]{2}|\t")         # wide spaces between two words on one line
SHORTENED = frozenset(("st", "dr", "prof", "mr", "mrs", "ms", "rev"))       # a point after these ends no phrase
# The words before a name that credit it: translated from the Spanish by, or translated by Ann Lee and. The first
# role word decides, so Edited with an introduction by Jane Doe names the editor.
CREDIT = re.compile(
    r"\b(edited|translated|translation|translator|foreword|preface|introduction|afterword|notes|annotated|cover|designed)\b"
    r"(?:(?!\bby\b)[^.:;])*\bby\b\W*"
    # Earlier names. Each part starts and ends in one way only, so a long list is still read in one pass.
    r"(?:(?=\w)(?:(?!\b(?:and|by)\b)[^.,:;&\n]|(?<=\b\w)\.)+(?:\n\s*)?(?:,\s*\band\b|,|&|\band\b)\s*)*"
    r"(?:(?:dr|prof|professor|sir|rev|mrs?|ms)\b\.?\s*)?$", re.I)


# An Introduction, or A Gentle Introduction, is a common subtitle. It is a credit only after with, and, or a comma
# that does not follow the book's title, which stands as points in the lines before a name. A new introduction is
# always a credit: a reissued classic prints it on the cover. Introduction to, as in A Beginner's Introduction to
# Programming, follows the same rule, with a few words between with, and or new and the introduction.
SUBTITLE = re.compile(
    r"(\bwith\s+|\band\s+|&\s*|(?<!\.),\s*)?\ban?\s+(?!new\b)(?:(?:very\s+)?[\w-]+\s+)?introduction\b|"
    r"(\b(?:with|and|new)\s+(?:[\w'\u2019-]+\s+){0,4}|(?:&\s*|(?<!\.),\s*)(?:an?\s+(?:[\w'\u2019-]+\s+){0,3})?)"
    r"introduction\s+to\b|\bintroduction\s+to\b", re.I)


def _helps(lead: str) -> bool:
    """Whether the lines before a name credit it as translator, foreword writer or designer."""
    credit = CREDIT.search(SUBTITLE.sub(lambda match: match[0] if match[1] or match[2] else ".", lead))
    return bool(credit and credit[1].lower() != "edited")


def _name_parts(name: str) -> list[str]:
    """The words of a name in the order it is spoken, without Jr. and the like. Smith, John is John Smith."""
    last, comma, first = name.partition(",")
    if comma and text_key(first) and text_key(first).split()[0] not in SUFFIXES:
        name = f"{first} {last}"
    return [word.text for word in _words(name) if word.text not in SUFFIXES]


def _same_given(given: list[str], printed: list[str]) -> bool | None:
    """True when printed says the same given names, None when it does so only by initials, False otherwise.

    An initial agrees with a name that starts with it. A name may be printed with extra initials or one
    extra middle name, and an initial of ours may be left out, but never a whole name."""
    if "".join(given) == "".join(printed) and any(all(len(word) == 1 for word in side) for side in (given, printed)):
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


def _name_runs(name: str, text: str, words: list[Word]):
    """(first, last, note, turned) for each place where the name may be printed. turned is Smith, John."""
    def inside(first: int, last: int, comma_at: int | None = None) -> bool:
        """No mark but a point splits the words, and a comma stands at comma_at when that is given."""
        return all(_marks(words[i].gap) - {"."} == ({","} if i == comma_at else set()) for i in range(first + 1, last + 1))

    # The whole name as it was proposed, with the marks it was proposed with.
    own = _words(name)
    for at in _runs([word.text for word in own], words):
        if all(_marks(words[at + i].gap) <= _marks(own[i].gap) | {"."} for i in range(1, len(own))):
            yield at, at + len(own) - 1, "", any("," in word.gap for word in own[1:])
    # The whole name turned: Garcia Marquez, Gabriel.
    spoken = _name_parts(name)
    for split in range(1, len(spoken)):
        for at in _runs(spoken[split:] + spoken[:split], words):
            comma, last = at + len(spoken) - split, at + len(spoken) - 1
            if inside(at, last, comma) and not any(word.new_line for word in words[at + 1:last + 1]):
                yield at, last, "", True
    # Other given names or initials beside the surname.
    given, surname = spoken[:-1], spoken[-1] if spoken else ""
    if not given or len(surname) == 1:
        return
    for at in _runs([surname], words):
        for start in range(at - 1, max(at - len(given) - 5, -1), -1):
            if not inside(start, start + 1) or _between(text, words[start]):
                break
            same = _same_given(given, [word.text for word in words[start:at]])
            if same is not False:
                yield start, at, "" if same else "printed with initials", False
        for end in range(at + 1, min(at + len(given) + 3, len(words))):
            comma = "," in words[at + 1].gap
            if words[end].new_line or not inside(at, end, at + 1 if comma else None):
                break
            same = _same_given(given, [word.text for word in words[at + 1:end + 1]])
            if same is not False:
                yield at, end, "printed with initials" if same is None else "" if comma else "printed in the other order", True


def _between(text: str, word: Word) -> bool:
    """Whether a word joins two names. A lone small e or y does in Portuguese and Spanish, an initial does not."""
    return word.text in BETWEEN_NAMES or (text[word.start:word.end] in ("e", "y") and text[word.end:word.end + 1] != ".")


def _quoted(before: str, above: str, title: str) -> bool:
    """Whether a name is printed as the source of a quotation: after a closing quote on its line or the one
    above, after a dash that starts the line or follows small letters, or after a comma that follows a word in
    small letters, as in `A triumph, Stephen King`. The book's own title before the name is no quotation."""
    said = before.strip() or above.strip()
    if text_key(said) and text_key(said) in {text_key(part) for part in (title, *title.split(": "))}:
        return False
    if re.search("(?:[\u201d\"\u00bb]|[.!?]['\u2019])[\\s,\u2012-\u2015-]*$", said):
        return True
    dash = re.search(r"(?:^|(\w)\W*?)(?:[\u2012-\u2015~]|(?<!\S)-)\s*$", before.lstrip())
    return bool(dash and (dash[1] is None or dash[1].islower()) or re.search(r"(?<!\w)[a-z\u00df-\u00ff]+,\s*$", before))


def _author_on(name: str, number: int, text: str, title: str) -> Hit | None:
    words, best = _words(text), None
    title_words = {word.text for word in _words(title)}
    # The page with the title as points, so Introduction to Algorithms by Jane Doe credits no introduction.
    untitled = list(text)
    for part in (title, *title.split(": ")):
        want = [word.text for word in _words(part)]
        for at in _runs(want, words):
            start, end = words[at].start, words[at + len(want) - 1].end
            untitled[start:end] = "." * (end - start)

    def tied(at: int) -> bool:
        """Whether words[at] and the word before it read as one phrase. The point of an initial ends none."""
        word, previous = words[at], words[at - 1]
        return word.joined or (word.gap.strip(" \t\u00a0") == "." and (len(previous.text) == 1 or previous.text in SHORTENED))

    def outside(word: Word) -> bool:
        return (word.text.isdecimal() or word.text in ROLES or word.text in title_words or _between(text, word))

    for first, last, note, turned in _name_runs(name, text, words):
        # Wide spaces split Jane Doe   John Roe, unless the name itself is printed with wide spaces.
        wide = first < last and not any(WIDE.search(word.gap) for word in words[first + 1:last + 1])

        def ends(at: int) -> bool:
            return not tied(at) or (wide and WIDE.search(words[at].gap) is not None)
        clear = ((first == 0 or ends(first) or outside(words[first - 1]))
                 and (last + 1 == len(words) or ends(last + 1) or outside(words[last + 1])))
        if turned and not clear:
            continue                                # Mary Smith, John Brown does not name John Smith
        start = words[first].start
        above, _, before = text[max(start - 300, 0):start].rpartition("\n")
        above = above.rstrip().rpartition("\n")[2]
        lead = "\n".join([line for line in "".join(untitled[max(start - 300, 0):start]).split("\n") if line.strip()][-3:])
        if not clear:
            problem = "printed only as part of a longer name"
        elif _helps(lead):
            problem = "printed after words such as translated, introduction, notes or cover"
        elif _quoted(before, above, title):
            problem = "printed only as the source of a quotation"
        else:
            return Hit(number, _printed(text, words[first], words[last]), note)
        best = best or Hit(number, _printed(text, words[first], words[last]), problem, False)
    return best


def find_author(name: str, pages: list[Page], title: str = "") -> Hit | None:
    """An author printed as one name, in either order, outside praise for the book. The words of the book's
    title may stand beside the name."""
    key = text_key(name)
    if _no_space_script(key):
        # No word edges to split on, so match the whole name. One character would match almost any page.
        page = find_run(name, pages) if len(key.replace(" ", "")) > 1 else None
        return Hit(page) if page is not None else None
    if all(len(word) == 1 for word in key.split()):
        return None

    def on_page(number: int, text: str) -> Hit | None:
        text = _lines(text)
        praise = PRAISE.search(text)
        text = text[:praise.start()] if praise else text
        found = _author_on(name, number, text, title)
        if found and found.proven:
            return found
        # Marks left out, and a footnote number after the name.
        plain = re.sub(r"(?<=[^\W\d_])\d{1,2}\b", "", _loose(unicodedata.normalize("NFKC", text)))
        loose = _author_on(_loose(name), number, plain, _loose(title))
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
            return {**found, **{key: value for key in ("line", "note", "above", "below") if (value := getattr(hit, key))}}
    return {"status": "not_found", "page": None}


def _field(field: str, value: str, found: dict) -> dict:
    return {"field": field, "value": value, **found}


def _stem(row: dict) -> str:
    return PurePosixPath(str(row.get("dst", "")).replace("\\", "/")).stem


def _file_name(stem: str, problem: str) -> dict:
    result = {"field": "file_name", "value": stem, "status": "differs" if problem else "matches"}
    return {**result, "note": problem} if problem else result


def _same_file_name(title: str, stem: str) -> dict:
    """The file name of a magazine or comic, which must equal its title."""
    return _file_name(stem, "" if text_key(title) == text_key(stem) else "the name is not the same as the title")


def _title_parts(row: dict) -> tuple[str, str]:
    if "main_title" in row:
        return row["main_title"], row.get("subtitle", "")
    main, _, subtitle = row.get("title", "").partition(": ")
    return main, subtitle


def _author_names(row: dict) -> list[str]:
    if "authors" in row:
        return list(row["authors"])
    return split_creators(row.get("author", ""))


def _locate_author(name: str, row: dict, book_text: list[Page], read_text: list[Page]) -> dict:
    return locate(lambda value, pages: find_author(value, pages, row.get("title", "")), name, book_text, read_text)


def _author_fields(row: dict, book_text: list[Page], read_text: list[Page]) -> list[dict]:
    # Every kind checks its authors: the row's author is written to the file whatever its type.
    return [_field("author", name, _locate_author(name, row, book_text, read_text)) for name in _author_names(row)]


def _kept_author_fields(value: str, row: dict, book_text: list[Page], read_text: list[Page]) -> list[dict]:
    """The whole stored value where it is proven, since a mark can be part of a name. Otherwise each name in it."""
    whole = _locate_author(value, row, book_text, read_text)
    names = [value] if whole["status"] in ("book_text", "ai_reading") else split_creators(value) or [value]
    return [_field("kept_author", name, _locate_author(name, row, book_text, read_text)) for name in names]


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
    fields = [_field("title", main_title, locate(
        title_finder(names, front, subtitle), main_title, book_text, read_text))]
    if subtitle.strip():
        fields.append(_field("subtitle", subtitle, locate(find_phrase, subtitle, book_text, read_text)))
    fields.extend(_author_fields(row, book_text, read_text))
    stem = _stem(row)
    name_page = [(0, stem)]
    extra = _name_words(row)
    problems = [f"words not in the title or authors: {' '.join(extra)}"] if extra else []
    if find_run(main_title, name_page) is None:
        problems.append("the name does not hold the whole main title")
    if names and all(find_run(" ".join(text_key(name).split()), name_page) is None for name in names):
        problems.append("no author in the name")
    fields.append(_file_name(stem, "; ".join(problems)))
    return fields


MONTH_WORDS = {name.casefold(): name.casefold() for name in MONTHS}
MONTH_WORDS.update({name[:3]: name for name in list(MONTH_WORDS)}, sept="september")
NEXT_ISSUE = re.compile(r"\bnext (issue|month|week|time)\b|"
                        r"^[ \t]*(?:coming )?next(?:[ \t]*[:!.\u2012-\u2015].*|[ \t]+-.*|[ \t]*)$", re.I)
PAGE_NUMBER = re.compile(r"^\s*\d{1,3}\b|\b\d{1,3}\s*$")
ON_SALE = re.compile(r"\bon sale\b\W*(.*)", re.I)
# An issue number, and what follows it when it is a double issue (25/26) or a range (#1-6). No issue has six digits.
NUMBER = re.compile(rf"(?:({ISSUE_LABEL})|{NUMBER_LABEL})(\d{{1,5}})\b"
                    r"(?:(?:\s*[/&]\s*|[\u2010-\u2015-]|\s*[\u2010-\u2015-]\s*(?=#))#?(\d{1,5})\b)?", re.I)
# `#1 magazine` is a claim. SAGA #1 OF 6 and No 1 October name the issue.
CLAIM = re.compile(rf"(?:-|[ \t]+)(?!(?:{'|'.join(MONTH_WORDS)}|of|cover|variant|spring|summer|autumn|fall|winter)\b)"
                   r"[^\W\d_]", re.I)
# Words that make a number or a page say something about another issue, or about none.
NOT_THIS = re.compile(
    rf"(?<!what['\u2019]s\s)\b(?:in|see|from|since|until)\s+(?:{ISSUE_LABEL}|#)\d+|\b(?:this|every|each)\s+issue\b|"
    r"\blgy(?:\s*#)?\s*\d+|\b(?:continue|conclude)[sd]?\s+in\b\s*.*", re.I)
CLOSING = frozenset(("before", "until", "till", "by", "ends", "closes", "expires"))


def _this_issue(text: str) -> str:
    """The page without what it says about another issue: from a next-issue line on, and any on-sale line, with
    the date below it and, when it starts with on sale, the issue number above it.
    A contents line, `98 Next month`, drops only itself."""
    lines = [line for line in join_thousands(text).splitlines() if line.strip()]
    kept, dated = [], False                 # dated: this line is the date of the on-sale line above it
    for at, line in enumerate(lines):
        match = NEXT_ISSUE.search(line)
        if match:
            if ((match[1] or "").lower() in ("issue", "month") and PAGE_NUMBER.search(line)
                    and not re.search(r"\bissue\b|#", line[match.end():], re.I)):
                continue
            break
        if dated:
            dated = False
            continue
        sale = ON_SALE.search(line)
        if sale and not re.match(r"\s*now\b", sale[1] or "".join(lines[at + 1:at + 2]), re.I):
            if kept and not re.search(r"\w", line[:sale.start()]) and NUMBER.search(kept[-1]):
                kept.pop()
            dated = not sale[1]
        else:
            kept.append(line)
    return NOT_THIS.sub(" ", "\n".join(kept))


def _date_finder(year: int, month: str | None, day: int | None):
    """The parts of the date printed together: 14 May 2016, May 14, 2016 or October/November 2016."""
    number = re.compile(r"(\d{1,2})(?:st|nd|rd|th)?")

    def find(_value, pages: list[Page]) -> Hit | None:
        for page, text in pages:
            words = text_key(without_labelled(_this_issue(text))).split()
            for at, word in enumerate(words):
                if word != str(year):
                    continue
                start = at
                while start and at - start < 7 and (words[start - 1] in MONTH_WORDS or words[start - 1] in ("to", "and")
                                                    or number.fullmatch(words[start - 1])):
                    start -= 1
                before = words[max(start - 2, 0):start]
                if before and before[-1] == "on":
                    before.pop()                        # closes on 30 November 2016
                if before and before[-1] in CLOSING:
                    continue
                if month is None:
                    return Hit(page)
                beside = [w for w in words[start:at] if w not in ("to", "and")]
                if beside and beside[-1] in MONTH_WORDS:
                    beside.reverse()                    # 28 April - 14 May: read backwards, each month comes first
                printed, current = set(), None
                for w in beside:
                    if w in MONTH_WORDS:
                        current = MONTH_WORDS[w]
                        printed.add((current, None))
                    else:
                        printed.add((current, int(number.fullmatch(w)[1])))
                if (month, day) in printed:
                    return Hit(page)
        return None
    return find


def _issue_numbers(text: str, series: str = "") -> list[tuple[int, ...]]:
    """The labelled issue numbers in the order they are printed, a double issue as one. For a comic, series is
    given: only `issue N` counts without the series on the page, and a range such as #1-6 is (). For a
    magazine, `issue N` outranks No N and #N: Vol. 3, No. 4 (Issue 25)."""
    named, found = bool(series) and find_run(series, [(0, text)]) is not None, []
    matches = list(NUMBER.finditer(text))
    if not series and any(match[1] for match in matches):
        matches = [match for match in matches if match[1]]
    for match in matches:
        first, second = int(match[2]), match[3] and int(match[3])
        if series and not (named or match[1]):
            continue
        if first == 1 and not match[1] and CLAIM.match(text, match.end()):
            before = text[max(match.start() - 2 * len(series) - 20, 0):match.start()].rpartition("\n")[2]
            if not (series and f" {text_key(before)}".endswith(f" {text_key(series)}")):
                continue
        if series:
            found.append(() if second or (match[1] or "").lower().lstrip().startswith("issues") else (first,))
        else:
            found.append((first, second) if second == first + 1 else (first,))      # not Issue 25-12 October
    return found


def _number_finder(numbers, wanted: int, *sources: list[Page]):
    """Find wanted among the numbers of a page. The first number printed is the number of the file, so wanted is
    uncertain after another number on its page, or on an earlier page of the book text or of the readings."""
    read = cache(lambda text: [number for number in numbers(_this_issue(text)) if number])

    def find(_value, pages: list[Page]) -> Hit | None:
        # A reading may cite a page that is no number: it comes last and is never an earlier page.
        for page, text in sorted(pages, key=lambda item: item[0] if isinstance(item[0], int) else float("inf")):
            found = read(text)
            if not any(wanted in number for number in found):
                continue
            before = [(other, read(earlier)[0]) for source in sources for other, earlier in source
                      if isinstance(other, int) and isinstance(page, int) and other < page and read(earlier)]
            if before and wanted not in min(before)[1]:
                return Hit(page, "", f"page {min(before)[0]} prints {min(before)[1][0]}", False)
            if wanted not in found[0]:
                return Hit(page, "", f"page {page} prints {found[0][0]} first", False)
            return Hit(page)
        return None
    return find


def _magazine_parts(title: str) -> tuple[dict, str, list[str]]:
    """The parsed parts, the masthead to look for, and the words of the name that nothing else accounts for.

    Every word of an issue name is the masthead, the date, the issue number, the country, or one of
    the other words, so no word of the name goes unchecked except the country."""
    parts = issue_fields(title)
    rest = text_key(join_thousands(title)).split()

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
    for form, note in ((str, ""), (_loose, LOOSE)):
        words = text_key(form(value)).split()
        for number, text in pages:
            page = set(text_key(form(text)).split())
            if all(word in page for word in words):
                return Hit(number, note=note)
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
        finder = _number_finder(_issue_numbers, issue, book_text, read_text)
        fields.append(_field("issue_number", str(issue), locate(finder, str(issue), book_text, read_text)))
    if rest:
        words = " ".join(rest)
        fields.append(_field("other_words", words, locate(_all_words, words, book_text, read_text)))
    fields.extend(_author_fields(row, book_text, read_text))
    fields.append(_same_file_name(title, _stem(row)))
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


def _comic_numbers(series: str, kind: str | None, issue: int):
    bare = re.compile(rf"(?m)^[ \t]*0*({issue})[ \t\r]*$")

    def numbers(text: str) -> list[tuple[int, ...]]:
        own = _issue_numbers(text, series)
        other = [(int(match[1]),) for match in re.finditer(r"\bvol(?:ume|\.)?\s*(\d{1,5})\b", text, re.I)]
        if kind == "volume":
            own, other = other, own
        # A bare number counts only alone on its own line, on a page that names the series and labels no number.
        # A price, "Book 3" or "3 of 6" proves nothing.
        if not own and not other and bare.search(text) and find_run(series, [(0, text)]) is not None:
            return [(issue,)]
        return own
    return numbers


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
        numbers = _comic_numbers(parts["series"], parts["kind"], issue)
        finder = _number_finder(numbers, issue, book_text, read_text)
        fields.append(_field("number", str(issue), locate(finder, str(issue), book_text, read_text)))
    if parts["year"] is not None:
        fields.append(_field("year", str(parts["year"]), locate(
            _year_finder(parts["year"]), str(parts["year"]), book_text, read_text)))
    fields.extend(_author_fields(row, book_text, read_text))
    fields.append(_same_file_name(title, _stem(row)))
    return fields


CHECKS = {"magazine": check_magazine, "comic": check_comic}


def is_checked(row: dict) -> bool:
    """Whether the row gets a title check: a PDF, EPUB or comic archive that is cleaned or copied to a new name."""
    return (row.get("action") in ("clean", "copy_only")
            and str(row.get("src", "")).lower().endswith((".pdf", ".epub", *COMIC_FORMATS)))


def check_row(row: dict, book_text: list[Page], read_text: list[Page], kept_authors=()) -> dict | None:
    """The title check for one clean or copy_only PDF, EPUB or comic archive row, or None for any other row.

    kept_authors are the author values the row leaves in the file, as stored. They are checked like proposed ones."""
    if not is_checked(row):
        return None
    kind = row.get("type") if isinstance(row.get("type"), str) and row.get("type") in CHECKS else "book"
    fields = CHECKS.get(kind, check_book)(row, book_text, read_text)
    for value in kept_authors:
        fields.extend(_kept_author_fields(value, row, book_text, read_text))
    return {"src": row["src"], "kind": kind, "fields": fields}


def unproven(check: dict) -> list[str]:
    """A label for each field that is not found or uncertain, or a file name that differs, with its note."""
    labels = {"author": "author {}", "kept_author": "author {} kept from the file"}
    return [labels.get(field["field"], field["field"]).replace("{}", field["value"])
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
