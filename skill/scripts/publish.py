"""Own staging files and publish without replacing an existing path."""
from __future__ import annotations

import os
import shutil
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory


@contextmanager
def staged_copy(source: Path, target: Path, *, opened=None, mtime_ns=None):
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".pdf-cleanup-", dir=target.parent) as stage:
        if opened is not None:
            opened(Path(stage))
        # Archive and restore never tag the staging copy. Keep it out of ebook
        # discovery if the process stops before the private directory is removed.
        path = Path(stage) / (target.name if mtime_ns is None else "original.part")
        shutil.copyfile(source, path)
        if mtime_ns is not None:
            from archive_metadata import preserve_mtime
            preserve_mtime(path, mtime_ns)
        yield path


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


def discard_staging(target, event):
    if not event:
        return
    stage = Path(event["stage"])
    if not stage.exists():
        return
    if (stage.parent != target.parent or not stage.name.startswith(".pdf-cleanup-")
            or not stage.is_dir() or stage.is_symlink() or stage.resolve() != stage):
        raise ValueError(f"unexpected staging directory: {stage}")
    shutil.rmtree(stage)
