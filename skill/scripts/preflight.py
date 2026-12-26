"""Validate a whole manifest before any file mutation."""
from __future__ import annotations

import ctypes
import os
import re
import stat
import unicodedata
from pathlib import Path, PureWindowsPath

from common import COMIC_FORMATS, FORMATS, isbn13, issn8

ACTIONS = {"clean", "review", "duplicate", "copy_only", "hold"}
TEXT_FIELDS = ("title", "author", "publisher", "date", "subject", "keywords", "isbn", "title_reason")
MAX_PATH_LENGTH = 259         # a whole Windows path when long paths are off
DEVICE = re.compile(r"^(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[1-9¹²³]|LPT[1-9¹²³])$", re.I)


def action_for(row):
    return row.get("action", "review" if row.get("type") == "review" else "clean")


def name_too_long(part: str) -> bool:
    """Whether one file or folder name is longer than this system stores."""
    # Windows counts UTF-16 units, other systems count bytes.
    size = len(part.encode("utf-16-le")) // 2 if os.name == "nt" else len(part.encode("utf-8"))
    return size > 255


def long_paths_allowed() -> bool:
    """Whether this process may use a path longer than MAX_PATH_LENGTH."""
    if os.name != "nt":
        return True
    enabled = getattr(ctypes.windll.ntdll, "RtlAreLongPathsEnabled", None)      # absent before Windows 10 1607
    return bool(enabled and enabled() & 0xFF)                                   # a BOOLEAN is one byte


def path_too_long(path: Path) -> bool:
    return not long_paths_allowed() and len(str(path).encode("utf-16-le")) // 2 > MAX_PATH_LENGTH


def _unstorable(c: str) -> bool:
    return c in "\ufffe\uffff" or unicodedata.category(c) in ("Cc", "Cs") and c not in "\t\n\r"


def control_field(row: dict) -> str | None:
    """The first field with a character the metadata cannot hold.

    That is a control character other than tab, line feed and carriage return, U+FFFE, U+FFFF or a lone surrogate."""
    for field in (*TEXT_FIELDS, "main_title", "subtitle", "authors"):
        if field == "title_reason":         # it is never written to a file
            continue
        value = row.get(field) or ""
        if any(_unstorable(c) for text in (value if field == "authors" else [value]) for c in text):
            return field
    return None


def overlaps(left: Path, right: Path) -> bool:
    left, right = left.resolve(), right.resolve()
    return left == right or left in right.parents or right in left.parents


def resolved_roots(source, output, done=None, run_dir=None):
    source, output = Path(source).resolve(), Path(output).resolve()
    done = Path(done).resolve() if done is not None else None
    if not source.is_dir():
        raise ValueError(f"source directory missing or inaccessible: {source}")
    if overlaps(source, output):
        raise ValueError("output and source directories must be disjoint")
    if done and (done == source or done in source.parents or overlaps(done, output)):
        raise ValueError("archive directory overlaps source or output")
    if run_dir and any(overlaps(Path(run_dir), root) for root in (source, output, done) if root):
        raise ValueError("run directory overlaps a library directory")
    for root in (output, done, Path(run_dir).resolve() if run_dir else None):
        if root and any(p.exists() and not p.is_dir() for p in (root, *root.parents)):
            raise ValueError(f"invalid directory: {root}")
    return source, output, done


def library_path(root: Path, rel: str, *, portable=False) -> Path:
    if not isinstance(rel, str) or not rel or "\0" in rel:
        raise ValueError("expected a nonempty relative path")
    rel = rel.replace("\\", "/")
    parts = rel.split("/")
    if PureWindowsPath(rel).anchor or any(p in ("", ".", "..") for p in parts):
        raise ValueError(f"invalid relative path: {rel!r}")
    if portable and any(
        p != p.rstrip(" .") or DEVICE.fullmatch(p.split(".")[0].rstrip(" "))
        or any(c in '<>:"|?*' or ord(c) < 32 for c in p) for p in parts
    ):
        raise ValueError(f"nonportable destination: {rel!r}")
    root = root.resolve()
    path = root
    for part in parts:
        path = path / part
        if path.is_symlink() or (path.exists() and
                getattr(path.lstat(), "st_file_attributes", 0) & 1024):
            raise ValueError(f"linked path component: {path}")
    candidate = path.resolve()
    if root not in candidate.parents:
        raise ValueError(f"path escapes root: {rel!r}")
    return candidate


def check_components(path: Path):
    """Inspect the actual directory entries before resolving any links."""
    for entry in (*reversed(path.parents), path):
        try:
            info = entry.lstat()
        except FileNotFoundError:
            continue
        if (stat.S_ISLNK(info.st_mode) or
                getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError(f"{path} blocked by linked component {entry}")
        if entry != path and not stat.S_ISDIR(info.st_mode):
            raise ValueError(f"{path} blocked by {entry}")
        if entry == path and not stat.S_ISREG(info.st_mode):
            raise ValueError(f"destination is not a regular file: {path}")


def checked_target(root: Path, relative: str, *, portable=False) -> Path:
    target = library_path(root, relative, portable=portable)
    check_components(root / target.relative_to(root.resolve()))
    return target


def destination_key(path: Path):
    return unicodedata.normalize("NFC", path.as_posix()).casefold()


def check_collisions(targets):
    keys = set()
    for path in targets:
        key = destination_key(path)
        if key in keys:
            raise ValueError(f"duplicate destination: {path}")
        keys.add(key)
    for key in sorted(keys):
        for parent in Path(key).parents:
            if parent.as_posix() in keys:
                raise ValueError(f"file/directory collision: {key} blocked by {parent}")


def require_record_path(path, *roots):
    resolved = Path(path).resolve()
    if resolved.suffix.lower() in FORMATS:
        raise ValueError(f"record path has an ebook extension: {resolved}")
    if any(root is not None and overlaps(resolved, Path(root)) for root in roots):
        raise ValueError(f"record path overlaps a library directory: {resolved}")
    return resolved


def validate_batch(manifest, src_root, out_root, *, require_sources=True, done_root=None, check_writable=True):
    source, output, done = resolved_roots(src_root, out_root, done_root)
    if not isinstance(manifest, list):
        raise ValueError("manifest must be an array")
    rows, errors, sources, targets = [], [], set(), []
    for index, raw in enumerate(manifest, 1):
        try:
            if not isinstance(raw, dict):
                raise ValueError("row must be an object")
            action = action_for(raw)
            if not isinstance(action, str) or action not in ACTIONS:
                raise ValueError("invalid action")
            for field in TEXT_FIELDS:
                if field in raw and not isinstance(raw[field], str):
                    raise ValueError(f"{field} must be text")
            if raw.get("isbn") and isbn13(raw["isbn"]) is None:
                raise ValueError("invalid ISBN")
            issns = raw.get("issn", [])
            if not isinstance(issns, list) or any(
                not isinstance(value, str) or issn8(value) != value.upper() for value in issns
            ):
                raise ValueError("ISSN must be a list of formatted identifiers")
            src = library_path(source, raw.get("src"))
            if src.suffix.lower() not in FORMATS or (done and overlaps(src, done)):
                raise ValueError("unsupported or archived source")
            if require_sources and action != "hold" and not src.is_file():
                raise ValueError(f"source missing: {raw.get('src')}")
            if src in sources:
                raise ValueError("duplicate source")
            row = dict(raw, src=src.relative_to(source).as_posix(), action=action)
            if action == "hold":
                if raw.get("dst") not in (None, ""):
                    raise ValueError("held items have no destination")
                row["dst"] = ""
            else:
                # Reading frozen evidence still checks containment. The output may
                # itself be damaged when restoring an independently proven original.
                resolve = checked_target if check_writable else library_path
                dst = resolve(output, raw.get("dst"), portable=True)
                if action == "clean" and src.suffix.lower() in COMIC_FORMATS:
                    if dst.suffix.lower() != ".cbz":
                        raise ValueError("a cleaned comic archive is written as .cbz")
                elif dst.suffix.lower() != src.suffix.lower():
                    raise ValueError("source and destination extensions differ")
                row["dst"] = dst.relative_to(output).as_posix()
                if action in {"review", "duplicate"}:
                    folder = "_REVIEW/" if action == "review" else "_DUPLICATES-for-review/"
                    if not row["dst"].startswith(folder):
                        raise ValueError(f"{action} destination must be under {folder}")
                targets.append(dst)
            sources.add(src)
            rows.append(row)
        except (ValueError, OSError, RuntimeError) as error:
            errors.append(f"row {index}: {error}")
    by_src = {row["src"]: row for row in rows}
    for row in rows:
        if row["action"] == "duplicate":
            keeper = row.get("keeper_src", "")
            keeper = by_src.get(keeper.replace("\\", "/")) if isinstance(keeper, str) else None
            if not keeper or keeper["action"] not in {"clean", "copy_only"}:
                errors.append(f"{row['src']}: duplicate requires a separate clean or copy-only keeper")
            else:
                row["keeper_src"] = keeper["src"]
    try:
        check_collisions(targets)
    except ValueError as error:
        errors.append(str(error))
    if errors:
        raise ValueError("\n".join(errors))
    return rows
