import json
from collections.abc import Callable
from typing import Any

import pytest

pytest_plugins = ["pytester"]


@pytest.fixture
def run(pytester: pytest.Pytester) -> Callable[..., pytest.RunResult]:
    def _run(*args: str) -> pytest.RunResult:
        return pytester.runpytest_subprocess("-p", "no:cacheprovider", *args)

    return _run


@pytest.fixture
def cover(
    pytester: pytest.Pytester, run: Callable[..., pytest.RunResult]
) -> Callable[..., tuple[pytest.RunResult, dict[str, Any]]]:
    """Run with coverage of ``data/`` and return the result and the parsed report."""

    def _cover(*args: str) -> tuple[pytest.RunResult, dict[str, Any]]:
        result = run(
            "--file-coverage",
            "--file-coverage-root=data",
            "--file-coverage-report=report.json",
            *args,
        )
        report = json.loads((pytester.path / "report.json").read_text(encoding="utf-8"))
        return result, report

    return _cover


@pytest.fixture
def data(pytester: pytest.Pytester) -> Callable[..., None]:
    def _data(*names: str) -> None:
        for name in names:
            path = pytester.path / "data" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("synthetic\n", encoding="utf-8")

    return _data
