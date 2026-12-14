"""Metadata required for safe archival and restoration of originals."""
from __future__ import annotations

import os
from pathlib import Path


def stream_names(path: Path) -> list[str]:
    if os.name != "nt":
        return []

    import ctypes
    from ctypes import wintypes

    class StreamData(ctypes.Structure):
        _fields_ = [("StreamSize", ctypes.c_longlong),
                    ("cStreamName", wintypes.WCHAR * (wintypes.MAX_PATH + 36))]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    first = kernel.FindFirstStreamW
    first.argtypes = (wintypes.LPCWSTR, ctypes.c_int, ctypes.POINTER(StreamData), wintypes.DWORD)
    first.restype = wintypes.HANDLE
    next_stream = kernel.FindNextStreamW
    next_stream.argtypes = (wintypes.HANDLE, ctypes.POINTER(StreamData))
    next_stream.restype = wintypes.BOOL
    close = kernel.FindClose
    close.argtypes = (wintypes.HANDLE,)
    close.restype = wintypes.BOOL

    error_handle_eof = 38
    data = StreamData()
    handle = first(str(path), 0, ctypes.byref(data), 0)
    if handle == wintypes.HANDLE(-1).value:
        error = ctypes.get_last_error()
        if error == error_handle_eof:
            return []
        raise ctypes.WinError(error)
    try:
        names = [data.cStreamName]
        while next_stream(handle, ctypes.byref(data)):
            names.append(data.cStreamName)
        error = ctypes.get_last_error()
        if error != error_handle_eof:
            raise ctypes.WinError(error)
        return names
    finally:
        if not close(handle):
            raise ctypes.WinError(ctypes.get_last_error())


def capture_mtime(path: Path) -> int:
    try:
        names = stream_names(path)
    except OSError as exc:
        raise ValueError(f"cannot enumerate data streams on {path}: {exc}. "
                         "Choose hold, copy_only or retain mode.") from exc
    if any(name != "::$DATA" for name in names):
        raise ValueError(f"named data stream on {path}. Choose hold, copy_only or retain mode.")
    return path.stat().st_mtime_ns


def check_metadata(path: Path, expected_ns: int):
    if capture_mtime(path) != expected_ns:
        raise ValueError(f"modification time changed: {path}")


def preserve_mtime(staged: Path, expected_ns: int):
    os.utime(staged, ns=(staged.stat().st_atime_ns, expected_ns))
    check_metadata(staged, expected_ns)
