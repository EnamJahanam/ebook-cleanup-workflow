"""Shared constants and helpers for the ebook cleanup workflow."""
from __future__ import annotations

import hashlib
import json
import os
import sys
from tempfile import NamedTemporaryFile
import re
import unicodedata
from pathlib import Path

BOOK_FORMATS = frozenset({".pdf", ".epub", ".mobi", ".azw3"})
COMIC_FORMATS = frozenset({".cbz", ".cbr"})
FORMATS = BOOK_FORMATS | COMIC_FORMATS
IDENTIFIER_DASHES = "-‐‑‒–—−"
ISBN_LABEL = (rf"(?:urn:isbn:|(?:(?:print|ebook|electronic)[ \t]+|e[{re.escape(IDENTIFIER_DASHES)}]?)?"
              rf"ISBN(?:[{re.escape(IDENTIFIER_DASHES)} \t]?(?:10|13))?\b"
              r"(?:[ \t]*\((?:print|ebook|electronic|hardcover|paperback)\))?)")
_ID_SEPARATOR = re.compile(r"[ \t\u00a0\u202f" + re.escape(IDENTIFIER_DASHES) + "]")


def load_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def save_text(text: str, path: Path) -> None:
    from publish import sync_directory

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                            prefix=".pdf-cleanup-", delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        temp.replace(path)
        sync_directory(path.parent)
    finally:
        temp.unlink(missing_ok=True)


def save_json(obj, path: Path) -> None:
    save_text(json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False), path)


def announce(text="", *, stream=None):
    stream = sys.stdout if stream is None else stream
    encoding = getattr(stream, "encoding", None)
    if encoding:
        text = text.encode(encoding, errors="backslashreplace").decode(encoding)
    print(text, file=stream)


def file_hashes(path: Path, algorithms=("sha256", "md5")) -> dict[str, str]:
    hashes = {name: hashlib.new(name, usedforsecurity=name != "md5") for name in algorithms}
    with Path(path).open("rb") as stream:
        before = os.fstat(stream.fileno())
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            for digest in hashes.values():
                digest.update(block)
        after = Path(path).stat()
        if (before.st_ino, before.st_dev, before.st_size, before.st_mtime_ns) != (
            after.st_ino, after.st_dev, after.st_size, after.st_mtime_ns
        ):
            raise OSError(f"file changed while hashing: {path}")
    return {key: value.hexdigest() for key, value in hashes.items()}


def md5_file(path: Path) -> str:
    return file_hashes(path, ("md5",))["md5"]


def sha256_file(path: Path) -> str:
    return file_hashes(path, ("sha256",))["sha256"]


def _isbn10_check(digits: str) -> bool:
    total = sum((10 - i) * (10 if c == "X" else int(c)) for i, c in enumerate(digits))
    return total % 11 == 0


def _isbn13_check(digits: str) -> bool:
    total = sum((1 if i % 2 == 0 else 3) * int(c) for i, c in enumerate(digits))
    return total % 10 == 0


def isbn13(value: str | None) -> str | None:
    """Normalize a complete ISBN-10 or ISBN-13, including recognized labels."""
    if not isinstance(value, str):
        return None
    raw = re.sub(rf"^{ISBN_LABEL}\s*:?\s*", "", value.strip(), flags=re.I)
    raw = _ID_SEPARATOR.sub("", raw).upper()
    if re.fullmatch(r"97[89][0-9]{10}", raw):
        return raw if _isbn13_check(raw) else None
    if re.fullmatch(r"[0-9]{9}[0-9X]", raw) and _isbn10_check(raw):
        core = "978" + raw[:9]
        total = sum((1 if i % 2 == 0 else 3) * int(c) for i, c in enumerate(core))
        return core + str((10 - total % 10) % 10)
    return None


def issn8(value: str | None) -> str | None:
    """Normalize a complete printed ISSN and check its modulo-11 digit."""
    if not isinstance(value, str):
        return None
    raw = re.sub(r"^(?:urn:)?ISSN\b\s*:?\s*", "", value.strip(), flags=re.I)
    raw = _ID_SEPARATOR.sub("", raw).upper()
    if not re.fullmatch(r"[0-9]{7}[0-9X]", raw):
        return None
    total = sum((8 - i) * (10 if c == "X" else int(c)) for i, c in enumerate(raw))
    return f"{raw[:4]}-{raw[4:]}" if total % 11 == 0 else None


_KEPT = "\ue000\ue001"      # private-use stand-ins while every other symbol becomes a space
_KEEP, _BACK = str.maketrans("+#", _KEPT), str.maketrans(_KEPT, "+#")


def text_key(value: str | None) -> str:
    """Normalize text for comparisons without removing marks from any script.

    Invisible format characters (soft hyphen, zero-width space) are dropped, not turned into spaces.
    A + or # that directly follows a letter or digit is kept, so C, C++ and C# stay different.
    A single + between words, as in D3+K2, is a separator like any other symbol.
    A # before a digit is an issue number, as in Issue#25, and is a separator too."""
    text = unicodedata.normalize("NFKC", value or "").casefold()
    text = "".join(" " if c in _KEPT else c for c in text if unicodedata.category(c) != "Cf")
    text = re.sub(r"(?<=[^\W_])(\+{2,}|\+(?!\w)|#+(?![#\d]))", lambda m: m[1].translate(_KEEP) + " ", text)
    return " ".join("".join(
        c if c.isalnum() or unicodedata.category(c).startswith("M") or c in _KEPT else " "
        for c in text
    ).split()).translate(_BACK)


def edge_positions(count: int, first: int, last: int) -> list[int]:
    """1-based positions of the first and last items of count, ascending, none repeated."""
    return sorted({*range(1, min(first, count) + 1), *range(max(count - last, 0) + 1, count + 1)})


def safe_join(root: Path, rel: str) -> Path:
    """Join rel under root, refusing any path that escapes root.

    Backslashes are normalized to '/' first so Windows-style manifest paths mean
    the same thing on every platform (on Linux a backslash is a literal filename
    character, which would otherwise hide a traversal).
    """
    root_r = Path(root).resolve()
    rel = str(rel).replace("\\", "/")
    p = (root_r / rel).resolve()
    if p != root_r and root_r not in p.parents:
        raise ValueError(f"path escapes root: {rel!r}")
    return p


def iter_ebooks(source: Path, excluded=(), formats=FORMATS) -> list[Path]:
    source = Path(source)
    if not source.is_dir():
        raise FileNotFoundError(f"source directory missing or inaccessible: {source}")
    excludes = {Path(p).resolve() for p in excluded}

    def fail(error):
        raise error

    def unlinked(path):
        return not path.is_symlink() and not getattr(path.lstat(), "st_file_attributes", 0) & 1024

    books = []
    for root, dirs, files in os.walk(source, onerror=fail):
        parent = Path(root)
        dirs[:] = [name for name in dirs if unlinked(parent / name) and
                   (parent / name).resolve() not in excludes]
        books.extend(parent / name for name in files if Path(name).suffix.lower() in formats)
    return sorted(books)
