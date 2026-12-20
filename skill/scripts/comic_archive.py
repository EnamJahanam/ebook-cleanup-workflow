"""Open a zip or RAR comic archive, decide whether it is usable, list its pages in reading order,
hash its entries and write the output zip. No XML here: ComicInfo.xml content is comic_info.py's job."""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import struct
import zipfile
from pathlib import Path, PureWindowsPath

import rarfile

PICTURE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".tif", ".tiff", ".avif")
TAG_NAME = "ComicInfo.xml"
MAX_ENTRIES = 10_000
MAX_TAG_BYTES = 5_000_000
EARLIEST = (1980, 1, 1, 0, 0, 0)
NEED_PROGRAM = "Install 7-Zip with RAR support or unrar."
# The methods that every supported Python's zipfile reads.
READABLE_METHODS = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED, zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA)

_looked_for_seven_zip = False


class NotUsable(ValueError):
    """The archive cannot be cleaned. The text is the reason, with no file name in front."""


def natural_key(name: str) -> tuple:
    parts = []
    for part in name.casefold().split("/"):
        pieces = re.split(r"(\d+)", part)
        pieces[1::2] = [int(number) for number in pieces[1::2]]
        parts.append(tuple(pieces))
    return tuple(parts), name


def zip_date(value) -> tuple:
    if value is None or value[0] < 1980:
        return EARLIEST
    return tuple(value)


def seven_zip_in_program_files(environ) -> str | None:
    for key in ("ProgramFiles", "ProgramFiles(x86)"):
        if environ.get(key):
            tool = Path(environ[key]) / "7-Zip" / "7z.exe"
            if tool.is_file():
                return str(tool)
    return None


def _find_seven_zip() -> None:
    """The 7-Zip installer does not put 7z.exe on the PATH, so look in Program Files once."""
    global _looked_for_seven_zip
    if _looked_for_seven_zip:
        return
    _looked_for_seven_zip = True
    if os.name == "nt" and not shutil.which(rarfile.SEVENZIP_TOOL):
        found = seven_zip_in_program_files(os.environ)
        if found:
            rarfile.SEVENZIP_TOOL = found


class ComicArchive:
    def __init__(self, container: str, handle):
        self.container = container
        self._handle = handle
        infos = handle.infolist()
        self._infos = {info.filename: info for info in infos}
        self.names = [info.filename for info in infos]
        self.comment = handle.comment if container == "zip" else b""
        tags = [name for name in self.names if "/" not in name and name.casefold() == TAG_NAME.casefold()]
        self.tag = tags[0] if tags else None
        self.pages = sorted((name for name in self.names if _is_page(name)), key=natural_key)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def read(self, name: str) -> bytes:
        return self._handle.read(name)

    def stream(self, name: str):
        return self._handle.open(name)

    def size(self, name: str) -> int:
        return self._infos[name].file_size

    def date(self, name: str) -> tuple:
        return zip_date(self._infos[name].date_time)

    def close(self) -> None:
        self._handle.close()


def _is_page(name: str) -> bool:
    parts = name.split("/")
    return (not name.endswith("/") and name.lower().endswith(PICTURE_EXTENSIONS)
            and not parts[-1].startswith(".") and "__MACOSX" not in parts)


def _safe(name: str, info, container: str) -> bool:
    # zipfile cuts filename at the first NUL, so a zip's NUL is looked for in orig_filename.
    return not (name == "" or name.startswith("/") or "\0" in name or ".." in name.split("/")
                or PureWindowsPath(name).anchor or "\\" in name
                or (container == "zip" and ("\\" in info.orig_filename or "\0" in info.orig_filename)))


def _unicode_path_field(extra: bytes) -> bool:
    """Whether zip extra data holds an Info-ZIP Unicode Path record (0x7075). Data that cannot be
    walked as (id, size, data) records counts as holding none."""
    while len(extra) >= 4:
        kind, size = struct.unpack("<HH", extra[:4])
        if 4 + size > len(extra):
            return False
        if kind == 0x7075:
            return True
        extra = extra[4 + size:]
    return False


def _check(archive: ComicArchive) -> None:
    handle, zipped = archive._handle, archive.container == "zip"
    infos = handle.infolist()
    if any(info.flag_bits & 1 for info in infos) if zipped else handle.needs_password():
        raise NotUsable("is password protected")
    if len(infos) > MAX_ENTRIES:
        raise NotUsable(f"has more than {MAX_ENTRIES} entries")
    for info in infos:
        if not _safe(info.filename, info, archive.container):
            shown = info.orig_filename if zipped and "\0" in info.orig_filename else info.filename
            raise NotUsable(f"entry name is not a safe relative path: {shown!r}")
    for info in infos:
        # rarfile turns a RAR name it cannot decode into U+FFFD, or a RAR3 name without the Unicode
        # flag into a guess, so writing either back would rename the entry. A zip Unicode Path field
        # is applied by some Python versions and readers and ignored by others.
        if zipped:
            unmarked = not info.flag_bits & 0x800 and (not info.filename.isascii() or _unicode_path_field(info.extra))
        else:
            unmarked = "\ufffd" in info.filename or (
                isinstance(info, rarfile.Rar3Info) and not info.orig_filename.isascii()
                and not info.flags & rarfile.RAR_FILE_UNICODE)
        if unmarked:
            raise NotUsable(f"entry name is not ASCII and not marked UTF-8: {info.filename!r}")
        if zipped and _unicode_path_field(info.extra):
            raise NotUsable(f"entry name has a second, Unicode form that readers apply differently: {info.filename!r}")
    seen = set()
    for name in archive.names:
        if name in seen:
            raise NotUsable(f"two entries share the name {name!r}")
        seen.add(name)
    for info in infos:
        if info.filename.endswith("/") and info.file_size > 0:
            raise NotUsable(f"folder entry holds data: {info.filename!r}")
        if zipped and info.compress_type not in READABLE_METHODS:
            raise NotUsable(f"entry uses a compression method this tool cannot read: {info.filename!r}")
    if not zipped:
        for info in infos:
            if info.is_symlink():
                raise NotUsable(f"holds a symbolic link: {info.filename!r}")
    if sum("/" not in name and name.casefold() == TAG_NAME.casefold() for name in archive.names) > 1:
        raise NotUsable(f"has more than one {TAG_NAME} at the top level")
    if archive.tag is not None and archive.size(archive.tag) > MAX_TAG_BYTES:
        raise NotUsable(f"{TAG_NAME} is larger than {MAX_TAG_BYTES} bytes")
    if not zipped:
        packed = [info for info in infos if not info.filename.endswith("/") and info.compress_type != rarfile.RAR_M0]
        if packed:
            try:
                with archive.stream(min(packed, key=lambda info: info.file_size).filename) as stream:
                    while stream.read(1 << 20):
                        pass
            except rarfile.RarCannotExec:
                raise NotUsable(f"needs a RAR program and none was found. {NEED_PROGRAM}") from None
            except rarfile.Error as exc:
                raise NotUsable(f"the RAR program could not read it. {NEED_PROGRAM} ({exc})") from None
    if not archive.pages:
        raise NotUsable("has no pages")


def open_archive(path: Path) -> ComicArchive:
    if rarfile.is_rarfile(path):
        container = "rar"
    elif zipfile.is_zipfile(path):
        container = "zip"
    else:
        raise NotUsable("is not a zip or RAR archive")
    try:
        if container == "zip":
            handle = zipfile.ZipFile(path)
        else:
            _find_seven_zip()
            handle = rarfile.RarFile(path, errors="strict")
    except rarfile.NeedFirstVolume:
        raise NotUsable("is one part of a multi-part RAR") from None
    except (rarfile.Error, zipfile.BadZipFile, OSError) as exc:
        raise NotUsable(f"cannot be opened: {exc}") from None
    try:
        if container == "rar" and len(handle.volumelist()) > 1:
            raise NotUsable("is one part of a multi-part RAR")
        archive = ComicArchive(container, handle)
        _check(archive)
    except BaseException:
        handle.close()
        raise
    return archive


def entry_hashes(archive: ComicArchive) -> list[tuple[str, str]]:
    hashes = []
    for name in archive.names:
        if name == archive.tag:
            continue
        digest = hashlib.sha256()
        if not name.endswith("/"):
            with archive.stream(name) as stream:
                for block in iter(lambda: stream.read(1 << 20), b""):
                    digest.update(block)
        hashes.append((name, digest.hexdigest()))
    return hashes


def write_cbz(source: ComicArchive, target: Path, tag_xml: bytes) -> None:
    with zipfile.ZipFile(target, "w") as output:
        output.comment = source.comment
        for name in source.names:
            if name == source.tag:
                continue
            info = zipfile.ZipInfo("x", source.date(name))
            info.filename = name
            info.file_size = source.size(name)
            if name.endswith("/"):
                output.writestr(info, b"")
                continue
            info.compress_type = zipfile.ZIP_STORED if name.lower().endswith(PICTURE_EXTENSIONS) else zipfile.ZIP_DEFLATED
            with source.stream(name) as data, output.open(info, "w") as entry:
                shutil.copyfileobj(data, entry)
        tag = zipfile.ZipInfo(TAG_NAME, EARLIEST)
        tag.compress_type = zipfile.ZIP_DEFLATED
        output.writestr(tag, tag_xml)
