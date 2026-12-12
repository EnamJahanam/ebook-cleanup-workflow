"""Shared constants and helpers for the ebook cleanup workflow."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

FORMATS = {".pdf", ".epub", ".mobi", ".azw3"}


def load_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def save_json(obj, path: Path) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(obj, indent=1, ensure_ascii=False), encoding="utf-8")


def md5_file(path: Path) -> str:
    return hashlib.md5(Path(path).read_bytes()).hexdigest()


def _isbn10_check(digits: str) -> bool:
    total = sum((10 - i) * (10 if c == "X" else int(c)) for i, c in enumerate(digits))
    return total % 11 == 0


def _isbn13_check(digits: str) -> bool:
    total = sum((1 if i % 2 == 0 else 3) * int(c) for i, c in enumerate(digits))
    return total % 10 == 0


def isbn13(value: str | None) -> str | None:
    """Normalize an ISBN-10/13 (any separators) to a valid 13-digit ISBN, else None."""
    if not value:
        return None
    raw = re.sub(r"[^0-9Xx]", "", str(value)).upper()
    if len(raw) == 13 and raw.isdigit():
        return raw if _isbn13_check(raw) else None
    if len(raw) == 10 and _isbn10_check(raw):
        core = "978" + raw[:9]
        total = sum((1 if i % 2 == 0 else 3) * int(c) for i, c in enumerate(core))
        return core + str((10 - total % 10) % 10)
    return None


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


def iter_ebooks(source: Path) -> list[Path]:
    source = Path(source)
    return sorted(
        p for p in source.rglob("*") if p.is_file() and p.suffix.lower() in FORMATS
    )
