"""The report dataclass."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class FileCoverageReport:
    """Files under the roots, split into observed and unobserved.

    All paths are relative to the pytest rootdir and use ``/``.
    """

    roots: tuple[str, ...]
    total_files: int
    observed: Mapping[str, tuple[str, ...]]
    """Path to sorted node ids (at most 50); ``<session>`` marks reads outside any test."""
    test_counts: Mapping[str, int]
    """Path to the number of distinct node ids before the list was bounded."""
    unobserved: tuple[str, ...]
    incomplete: bool

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON-compatible form of the report."""
        return {
            "schema_version": 1,
            "tool": "pytest-file-coverage",
            "roots": list(self.roots),
            "total_files": self.total_files,
            "observed": {
                path: {"tests": list(self.observed[path]), "test_count": self.test_counts[path]}
                for path in sorted(self.observed)
            },
            "unobserved": list(self.unobserved),
            "incomplete": self.incomplete,
        }

    def to_json(self) -> str:
        """Serialize deterministically."""
        return json.dumps(
            self.to_dict(), sort_keys=True, ensure_ascii=False, indent=2, allow_nan=False
        )
