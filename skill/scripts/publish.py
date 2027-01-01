"""Own staging files and publish without replacing an existing path."""
from __future__ import annotations

import os
import shutil
import sys
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

STAGE_PREFIX = ".pdf-cleanup-"
STAGE_MARKER = ".pdf-cleanup-stage"


def _identity(path: Path):
    info = path.lstat()
    return [info.st_dev, info.st_ino]


def _linked(path: Path):
    """True for a symlink or any Windows reparse point, such as a junction."""
    return path.is_symlink() or bool(getattr(path.lstat(), "st_file_attributes", 0) & 1024)


def temp_path(folder: Path, prefix: str, suffix: str = "") -> Path:
    """An unused name in folder for a file or folder that is filled first, then moved or linked into place.

    Deliberately not tempfile, which has no option for this: its files (Linux) and folders (Windows) open only
    for their owner, and a book, record or report made in one stays closed to every other account. Only the name
    is made here. Create it the ordinary way, so it gets the access of any new file in folder.
    """
    return folder / f"{prefix}{uuid4().hex[:8]}{suffix}"


def stage_paths(target: Path) -> list[Path]:
    """The longest paths staged_copy and the metadata writers create for target, with a stand-in random part."""
    folder = target.parent / (STAGE_PREFIX + "x" * 8)       # temp_path adds eight characters
    # The writers' temporary file, .tag-xxxxxxxx.tmp, is shorter than the marker.
    return [folder / target.name, folder / STAGE_MARKER]


class Stage:
    """A staging directory of its own, holding its marker and one expected file."""

    def __init__(self, folder: Path, leaf: str):
        self.folder, self.path = folder, folder / leaf
        self.stage_id = uuid4().hex
        self.leaf_identity = None

    def register(self):
        """Record the staged file's identity. Call again after anything replaces it."""
        self.leaf_identity = _identity(self.path)

    def owns(self, path: Path):
        return self.leaf_identity is not None and _identity(path) == self.leaf_identity

    def record(self):
        return {"stage": str(self.folder), "stage_id": self.stage_id, "leaf": self.path.name,
                "identity": _identity(self.folder)}


@contextmanager
def staged_copy(source: Path, target: Path, *, opened=None, closed=None, mtime_ns=None):
    """Copy source into a new stage of its own beside target.

    opened(record) runs once the stage and its marker exist, before any data is copied.
    closed(stage_id) runs only after the stage was proven ours and removed.
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    folder = temp_path(target.parent, STAGE_PREFIX)
    folder.mkdir()
    # Archive and restore never tag the staging copy. Keep it out of ebook
    # discovery if the process stops before the staging directory is removed.
    stage = Stage(folder, target.name if mtime_ns is None else "original.part")
    with (folder / STAGE_MARKER).open("xb") as marker:
        marker.write(stage.stage_id.encode("ascii"))
    record = stage.record()
    if opened is not None:
        opened(record)
    try:
        # Create the file first so a copy that fails partway is still provably ours.
        with source.open("rb") as reader, stage.path.open("xb") as writer:
            stage.register()
            shutil.copyfileobj(reader, writer, 1024 * 1024)
        if mtime_ns is not None:
            from archive_metadata import preserve_mtime
            preserve_mtime(stage.path, mtime_ns)
        stage.register()
        yield stage
    finally:
        if discard_stage(record, target, owns=stage.owns) and closed is not None:
            closed(stage.stage_id)


def discard_stage(record, target: Path, *, hashes=(), owns=None):
    """Remove a staging directory only when every entry is proven to belong to it.

    Returns True when nothing of the stage remains. Anything unproven is left in
    place and reported on stderr with its exact path.
    """
    if not record:
        return True
    folder = Path(record["stage"])
    if not os.path.lexists(folder):
        return True

    def keep(reason):
        print(f"KEPT {folder}: {reason}. Inspect it before removing anything.", file=sys.stderr)
        return False

    if "stage_id" not in record:
        return keep("staging folder from an older version has no ownership marker")
    if (folder.parent != target.parent or not folder.name.startswith(STAGE_PREFIX)
            or _linked(folder) or not folder.is_dir() or folder.resolve() != folder):
        return keep("unexpected staging location")
    if _identity(folder) != record["identity"]:
        return keep("directory was replaced after staging")
    marker = folder / STAGE_MARKER
    if (not os.path.lexists(marker) or _linked(marker) or not marker.is_file()
            or marker.read_bytes() != record["stage_id"].encode("ascii")):
        return keep("ownership marker missing or changed")
    leaf = folder / record["leaf"]
    names = {entry.name for entry in folder.iterdir()}
    if not names <= {STAGE_MARKER, leaf.name}:
        return keep(f"unexpected entries {sorted(names - {STAGE_MARKER, leaf.name})}")
    if leaf.name in names:
        if _linked(leaf) or not leaf.is_file():
            return keep("staged file is not a regular file")
        if not ((owns and owns(leaf)) or _hash_matches(leaf, hashes)):
            return keep("staged file does not match recorded evidence")
        leaf.unlink()
    marker.unlink()
    folder.rmdir()
    sync_directory(folder.parent)
    return True


def _hash_matches(path: Path, hashes):
    from common import sha256_file
    wanted = {value for value in hashes if value}
    return bool(wanted) and sha256_file(path) in wanted


def discard_recorded_stage(events, source, operation, target: Path, hashes=()):
    """Clean up the latest recorded stage for operation unless it was already closed."""
    record = events.get(source, operation)
    if not record:
        return
    closed = events.get(source, operation + "_closed")
    if closed and record.get("stage_id") and closed.get("stage_id") == record["stage_id"]:
        return
    if os.path.lexists(record["stage"]) and discard_stage(record, target, hashes=hashes):
        events.add(source, operation + "_closed", stage_id=record["stage_id"])


def publish_new(staged: Path, target: Path):
    with staged.open("rb+") as stream:
        os.fsync(stream.fileno())
    os.link(staged, target)
    sync_directory(target.parent)


def sync_directory(path: Path):
    if os.name != "nt":
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
