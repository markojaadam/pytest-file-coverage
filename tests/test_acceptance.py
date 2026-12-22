from collections.abc import Callable
from typing import Any

import pytest

Data = Callable[..., None]
Run = Callable[..., pytest.RunResult]
Cover = Callable[..., tuple[pytest.RunResult, dict[str, Any]]]


def attributed_to(report: dict[str, Any], name: str) -> list[str]:
    tests: list[str] = report["observed"][f"data/{name}"]["tests"]
    return tests


def test_ac01_used_and_unused(pytester: pytest.Pytester, data: Data, cover: Cover) -> None:
    data("used.txt", "unused.txt")
    pytester.makepyfile("def test_a():\n    open('data/used.txt').close()\n")
    result, report = cover()
    result.assert_outcomes(passed=1)
    assert report == {
        "schema_version": 1,
        "tool": "pytest-file-coverage",
        "roots": ["data"],
        "total_files": 2,
        "observed": {
            "data/used.txt": {
                "tests": ["test_ac01_used_and_unused.py::test_a"],
                "test_count": 1,
            }
        },
        "unobserved": ["data/unused.txt"],
        "incomplete": False,
    }
    result.stdout.fnmatch_lines(
        ["*file coverage*", "2 files, 1 observed, 1 unobserved", "*data/unused.txt"]
    )


def test_ac02_attribution(pytester: pytest.Pytester, data: Data, cover: Cover) -> None:
    data("setup.txt", "teardown.txt", "module.txt")
    pytester.makepyfile(
        test_m="""
        import pytest

        open("data/module.txt").close()

        @pytest.fixture
        def reader():
            open("data/setup.txt").close()
            yield
            open("data/teardown.txt").close()

        def test_a(reader):
            pass
        """
    )
    _, report = cover()
    assert attributed_to(report, "setup.txt") == ["test_m.py::test_a"]
    assert attributed_to(report, "teardown.txt") == ["test_m.py::test_a"]
    assert attributed_to(report, "module.txt") == ["<session>"]


def test_ac03_relative_and_other_apis(pytester: pytest.Pytester, data: Data, cover: Cover) -> None:
    data("chdir.txt", "pathlib.txt", "io.txt", "os.txt", "bytes.txt", "plus.txt")
    pytester.makepyfile(
        """
        import io, os, pathlib

        def test_a(monkeypatch):
            pathlib.Path("data/pathlib.txt").read_text()
            io.open("data/io.txt").close()
            os.close(os.open("data/os.txt", os.O_RDONLY))
            open(b"data/bytes.txt").close()
            open("data/plus.txt", "a+").close()
            monkeypatch.chdir("data")
            open("chdir.txt").close()
        """
    )
    result, report = cover()
    result.assert_outcomes(passed=1)
    assert report["unobserved"] == []


def test_ac04_write_only_does_not_count(
    pytester: pytest.Pytester, data: Data, cover: Cover
) -> None:
    data("w.txt", "a.txt", "os.txt")
    pytester.makepyfile(
        """
        import os

        def test_a():
            open("data/w.txt", "w").close()
            open("data/a.txt", "a").close()
            os.close(os.open("data/os.txt", os.O_WRONLY))
            open("data/x.txt", "x").close()
        """
    )
    _, report = cover()
    assert report["observed"] == {}
    assert report["unobserved"] == ["data/a.txt", "data/os.txt", "data/w.txt", "data/x.txt"]


def test_ac05_xdist_equals_serial(pytester: pytest.Pytester, data: Data, cover: Cover) -> None:
    data("shared.txt", "unused.txt", "module.txt", *(f"{i}.txt" for i in range(6)))
    pytester.makepyfile(
        """
        import pytest

        open("data/module.txt").close()

        @pytest.mark.parametrize("i", range(6))
        def test_a(i):
            open(f"data/{i}.txt").close()
            open("data/shared.txt").close()
        """
    )
    _, serial = cover()
    result, parallel = cover("-n", "2")
    result.assert_outcomes(passed=6)
    assert parallel == serial
    assert parallel["observed"]["data/shared.txt"]["test_count"] == 6


def test_ac06_subprocess_reads_are_invisible(
    pytester: pytest.Pytester, data: Data, cover: Cover
) -> None:
    data("child.txt")
    pytester.makepyfile(
        """
        import subprocess, sys

        def test_a():
            code = "open('data/child.txt').read()"
            subprocess.run([sys.executable, "-c", code], check=True)
        """
    )
    result, report = cover()
    result.assert_outcomes(passed=1)
    assert report["unobserved"] == ["data/child.txt"]


def test_ac07_disabled_by_default(pytester: pytest.Pytester, data: Data, run: Run) -> None:
    data("a.txt")
    pytester.makepyfile(
        """
        from pytest_file_coverage import _record

        def test_a(pytestconfig):
            open("data/a.txt").close()
            assert not _record._installed
            assert not pytestconfig.pluginmanager.has_plugin("file_coverage_session")
        """
    )
    result = run("--file-coverage-root=data", "--file-coverage-report=report.json")
    result.assert_outcomes(passed=1)
    assert "file coverage" not in result.stdout.str()
    assert not (pytester.path / "report.json").exists()


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ((), "*needs --file-coverage-root*"),
        (("--file-coverage-root=secret-name",), "*root #1 is not an existing directory*"),
        (("--file-coverage-root=",), "*root #1 is not an existing directory*"),
        (("--file-coverage-root=afile",), "*root #1 is not an existing directory*"),
    ],
)
def test_ac07_usage_errors(
    pytester: pytest.Pytester, run: Run, args: tuple[str, ...], message: str
) -> None:
    (pytester.path / "afile").touch()
    result = run("--file-coverage", *args)
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    result.stderr.fnmatch_lines([message])
    assert "secret-name" not in result.stderr.str()


def test_ac07_deterministic_and_failure_exit_code(
    pytester: pytest.Pytester, data: Data, cover: Cover
) -> None:
    data("b.txt", "a.txt", "sub/c.txt", "z.txt")
    pytester.makepyfile(
        """
        def test_fail():
            open("data/z.txt").close()
            open("data/a.txt").close()
            assert False
        """
    )
    first_result, _ = cover()
    first = (pytester.path / "report.json").read_bytes()
    second_result, _ = cover()
    assert first_result.ret == second_result.ret == pytest.ExitCode.TESTS_FAILED
    assert (pytester.path / "report.json").read_bytes() == first
