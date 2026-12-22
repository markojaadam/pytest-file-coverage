"""Audit hook that records which files are opened for reading."""

from __future__ import annotations

import os
import sys
import threading

SESSION = "<session>"


def text(value: str) -> str:
    """Make a path or node id valid Unicode (undecodable bytes become escapes)."""
    return value.encode("utf-8", "backslashreplace").decode("utf-8")


class Recorder:
    """Opened files of one pytest session."""

    def __init__(self) -> None:
        self.nodeid = SESSION
        # (absolute path, resolved path) -> node ids
        self.seen: dict[tuple[str, str], set[str]] = {}

    def add(self, absolute: str, real: str, nodeid: str) -> None:
        self.seen.setdefault((absolute, real), set()).add(nodeid)


# An audit hook cannot be removed, so it stays installed and does nothing
# while this list is empty. Several entries exist only for in-process nested runs.
_active: list[Recorder] = []
_installed = False
_local = threading.local()


def _is_read(mode: object, flags: object) -> bool:
    if isinstance(mode, str):
        return "r" in mode or "+" in mode
    if mode is None and isinstance(flags, int):
        return flags & (os.O_WRONLY | os.O_RDWR) != os.O_WRONLY
    return False


def _hook(event: str, args: tuple[object, ...]) -> None:
    # Python 3.12+ on Windows copies in shutil.copy2/copytree without opening the source.
    if event not in ("open", "_winapi.CopyFile2") or not _active or getattr(_local, "busy", False):
        return
    _local.busy = True
    try:
        if event == "open":
            path, mode, flags = args
            if isinstance(path, int) or not _is_read(mode, flags):
                return
        else:
            path = args[0]
        name = os.fsdecode(path)  # type: ignore[arg-type]
        absolute = os.path.abspath(name)
        real = os.path.realpath(name)
        for recorder in tuple(_active):
            recorder.add(absolute, real, recorder.nodeid)
    except Exception:
        # An exception here would make the observed program's open() fail.
        pass
    finally:
        _local.busy = False


def start() -> Recorder:
    """Begin recording, installing the hook on first use."""
    global _installed
    recorder = Recorder()
    _active.append(recorder)
    if not _installed:
        sys.addaudithook(_hook)
        _installed = True
    return recorder


def stop(recorder: Recorder) -> None:
    """Stop recording into ``recorder``; safe to call twice."""
    if recorder in _active:
        _active.remove(recorder)
