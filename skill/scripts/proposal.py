"""Normalize and validate managed schema 2 proposals before computing the approval digest."""
from pathlib import Path

from common import COMIC_FORMATS, isbn13
from metadata import checked_authors, checked_title, epub_authors, pdf_authors


ISBN_DECISION = "record isbn_reason for the manual ISBN decision or leave isbn blank"


def isbn_decision_problem(row, *, historical=False) -> str | None:
    """Why the row's ISBN needs a recorded decision, or None.

    An ISBN needs one uniquely supported, uncontradicted candidate or a nonblank isbn_reason.
    historical reproduces the rule that bound earlier approvals, which checked only rows with candidates."""
    if not row.get("isbn"):
        return None
    evidence = row.get("evidence") or []
    candidates = [e for e in evidence if isinstance(e, dict) and e.get("kind") in ("isbn", "isbn_lookup")]
    if historical and not candidates:
        return None
    supported = {isbn13(e.get("value")) for e in candidates if e.get("status") == "supported"}
    conflict = any(e.get("status") == "contradiction" for e in candidates)
    reason = row.get("isbn_reason")
    if (conflict or supported != {isbn13(row["isbn"])}) and not (isinstance(reason, str) and reason.strip()):
        return ISBN_DECISION
    return None


def prepare_row(row, item, *, historical=False):
    ext = Path(row["src"]).suffix.lower()
    if "keyword_mode" in row and (ext != ".pdf" or row["keyword_mode"] not in ("merge", "replace")):
        raise ValueError("keyword_mode must be merge or replace on a PDF")
    if ext == ".pdf" and (row.get("keywords") or row.get("issn")):
        row.setdefault("keyword_mode", "merge")
    if "main_title" in row or "subtitle" in row:
        if ext != ".epub":
            raise ValueError("main_title and subtitle are for EPUB only")
        checked_title(row)
    if "authors" in row:
        if ext not in (".epub", ".pdf", *COMIC_FORMATS):
            raise ValueError("authors is for EPUB, PDF and comic archives only")
        row["author"] = "; ".join(checked_authors(row))
    elif ext == ".pdf" and row.get("author"):
        # Only an inventory that recorded XMP creators can add structure, so older
        # approved payloads replay unchanged. Edited displays keep the legacy split.
        if (names := pdf_authors(row, item.get("meta") or {})) is not None:
            row.update(authors=names, author="; ".join(names))
    elif ext == ".epub" and row.get("author"):
        meta = item.get("epub_meta") or {}
        existing = meta.get("authors", meta.get("creator") or [])
        names = epub_authors(row, existing)
        if row["author"] != "; ".join(existing) and any(c in row["author"] for c in ";&"):
            row["author_warning"] = "Legacy separators interpreted as separate names. Check authors before approval."
        row.update(authors=names, author="; ".join(names))
    if "remove" in row:
        if row["remove"] != ["author"]:
            raise ValueError('remove must be ["author"]')
        if ext != ".pdf" or row.get("action") != "clean":
            raise ValueError("remove is for a cleaned PDF only")
        if row.get("author"):
            raise ValueError("remove needs a blank author")
    if row.get("action") == "clean" and ext in COMIC_FORMATS:
        if row.get("type") != "comic":
            raise ValueError("a cleaned comic archive must have type comic")
        if item.get("metadata_error"):
            raise ValueError("this comic archive is not usable and cannot be cleaned")
        for field in ("subject", "keywords", "date", "isbn", "issn"):
            if row.get(field):
                raise ValueError(f"{field} cannot be written to a comic archive. Leave it empty.")
    if problem := isbn_decision_problem(row, historical=historical):
        raise ValueError(problem)
