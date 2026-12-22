"""List the files under the roots and match observations against them."""

from __future__ import annotations

import os
import stat
from collections.abc import Iterable, Mapping

from pytest_file_coverage._record import text
from pytest_file_coverage._report import FileCoverageReport

MAX_FILES = 100_000
MAX_NODEIDS = 50


class LimitExceeded(ValueError):
    """More files under the roots than the documented limit."""


def _relative(path: str, rootdir: str) -> str:
    return text(os.path.relpath(path, rootdir).replace(os.sep, "/"))


_Identity = tuple[int, int]  # (device, inode)


def _identity(path: str) -> _Identity | None:
    try:
        status = os.stat(path)
    except (OSError, ValueError):
        return None
    return status.st_dev, status.st_ino


def _walk(
    roots: Iterable[str], skip: str | None
) -> tuple[dict[str, tuple[str, str, _Identity]], bool]:
    """Return ``{absolute: (absolute, resolved, identity)}`` and whether anything was unreadable."""
    files: dict[str, tuple[str, str, _Identity]] = {}
    errors: list[OSError] = []
    for root in roots:
        real_root = os.path.realpath(root)
        for directory, subdirs, names in os.walk(root, onerror=errors.append):
            subdirs[:] = sorted(d for d in subdirs if d != "__pycache__")
            for name in sorted(names):
                if name.endswith(".pyc"):
                    continue
                path = os.path.join(directory, name)
                try:
                    status = os.lstat(path)
                except OSError as error:
                    errors.append(error)
                    continue
                if not stat.S_ISREG(status.st_mode):
                    continue
                real = os.path.join(real_root, os.path.relpath(path, root))
                if skip is not None and os.path.normcase(real) == skip:
                    continue
                files[path] = (path, real, (status.st_dev, status.st_ino))
                if len(files) > MAX_FILES:
                    raise LimitExceeded(f"more than {MAX_FILES} files under the roots")
    return files, bool(errors)


def build_report(
    roots: Iterable[str],
    rootdir: str,
    seen: Mapping[tuple[str, str], set[str]],
    *,
    incomplete: bool,
    skip: str | None = None,
) -> FileCoverageReport:
    """Inventory ``roots`` now and attribute the recorded opens to the files.

    ``skip`` is a file to leave out of the inventory (the report itself).
    """
    roots = sorted(set(roots))
    skip_key = None if skip is None else os.path.normcase(os.path.realpath(skip))
    files, unreadable = _walk(roots, skip_key)
    by_absolute = {os.path.normcase(a): a for a, _, _ in files.values()}
    by_real = {os.path.normcase(r): a for a, r, _ in files.values()}
    # Finds hard links and other spellings on case-insensitive filesystems. Inode 0 means unknown.
    by_identity = {key: a for a, _, key in files.values() if key[1]}

    nodeids: dict[str, set[str]] = {}
    for (absolute, real), ids in seen.items():
        key, real_key = os.path.normcase(absolute), os.path.normcase(real)
        # Resolved first: the absolute form is wrong for "symlinked_dir/../name".
        match = by_real.get(real_key) or by_absolute.get(real_key) or by_absolute.get(key)
        if match is None and (identity := _identity(real)) is not None:
            match = by_identity.get(identity)
        if match is not None:
            nodeids.setdefault(_relative(match, rootdir), set()).update(ids)

    everything = {_relative(path, rootdir) for path in files}
    return FileCoverageReport(
        roots=tuple(sorted(_relative(root, rootdir) for root in roots)),
        total_files=len(everything),
        observed={p: tuple(sorted(nodeids[p])[:MAX_NODEIDS]) for p in sorted(nodeids)},
        test_counts={p: len(nodeids[p]) for p in sorted(nodeids)},
        unobserved=tuple(sorted(everything - nodeids.keys())),
        incomplete=incomplete or unreadable,
    )
