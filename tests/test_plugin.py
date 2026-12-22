import json
import os
import re
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from pytest_file_coverage import FileCoverageReport, _inventory, _record

Data = Callable[..., None]
Run = Callable[..., pytest.RunResult]
Cover = Callable[..., tuple[pytest.RunResult, dict[str, Any]]]


def test_empty_root(pytester: pytest.Pytester, cover: Cover) -> None:
    (pytester.path / "data").mkdir()
    result, report = cover()
    assert result.ret == pytest.ExitCode.NO_TESTS_COLLECTED
    assert (report["total_files"], report["observed"], report["unobserved"]) == (0, {}, [])


def test_inventory_exclusions_and_report_inside_root(
    pytester: pytest.Pytester, data: Data, run: Run
) -> None:
    data("a.txt", "x.pyc", "__pycache__/y.txt")
    args = ("--file-coverage", "--file-coverage-root=data", "--file-coverage-root=data")
    for _ in range(2):
        run(*args, "--file-coverage-report=data/report.json")
    report = json.loads((pytester.path / "data/report.json").read_text())
    assert report["unobserved"] == ["data/a.txt"]
    assert report["roots"] == ["data"]


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges")
def test_symlinks(pytester: pytest.Pytester, data: Data, cover: Cover) -> None:
    data("via_link.txt", "via_root_link.txt")
    (pytester.path / "outside").symlink_to(pytester.path / "data" / "via_link.txt")
    (pytester.path / "data" / "inner").symlink_to(pytester.path / "data" / "via_link.txt")
    (pytester.path / "alias").symlink_to(pytester.path / "data")
    pytester.makepyfile(
        """
        def test_a():
            open("outside").close()
            open("alias/via_root_link.txt").close()
        """
    )
    _, report = cover()
    assert sorted(report["observed"]) == ["data/via_link.txt", "data/via_root_link.txt"]
    assert report["total_files"] == 2

    result = pytester.runpytest_subprocess(
        "--file-coverage", "--file-coverage-root=alias", "--file-coverage-report=r.json"
    )
    result.assert_outcomes(passed=1)
    linked = json.loads((pytester.path / "r.json").read_text())
    assert linked["unobserved"] == []


def test_ini_roots_override_and_outside_rootdir(
    pytester: pytest.Pytester, data: Data, run: Run
) -> None:
    data("a.txt")
    (pytester.path / "other").mkdir()
    (pytester.path / "other" / "o.txt").touch()
    (pytester.path / "project").mkdir()
    (pytester.path / "project" / "pytest.ini").write_text(
        "[pytest]\nfile_coverage_roots = ../data\n"
    )
    common = ("-c", "project/pytest.ini", "--file-coverage", "--file-coverage-report=r.json")
    run(*common)
    assert json.loads((pytester.path / "r.json").read_text())["unobserved"] == ["../data/a.txt"]
    run(*common, "--file-coverage-root=other")
    assert json.loads((pytester.path / "r.json").read_text())["roots"] == ["../other"]


def test_conftest_import_reads_are_seen(
    pytester: pytest.Pytester, data: Data, cover: Cover
) -> None:
    data("conf.txt")
    pytester.makeconftest("open('data/conf.txt').close()")
    _, report = cover()
    assert report["observed"]["data/conf.txt"]["tests"] == ["<session>"]


def test_nodeid_list_is_bounded(pytester: pytest.Pytester, data: Data, cover: Cover) -> None:
    data("a.txt")
    pytester.makepyfile(
        """
        import pytest

        @pytest.mark.parametrize("i", range(51))
        def test_a(i):
            open("data/a.txt").close()
        """
    )
    _, report = cover()
    entry = report["observed"]["data/a.txt"]
    assert entry["test_count"] == 51
    assert len(entry["tests"]) == 50


def test_summary_lists_at_most_twenty(data: Data, cover: Cover) -> None:
    data(*(f"{i:02}.txt" for i in range(23)))
    result, report = cover()
    assert len(report["unobserved"]) == 23
    result.stdout.fnmatch_lines(["*data/19.txt", "*and 3 more"])
    assert "data/20.txt" not in result.stdout.str()


def test_file_limit_reports_error_without_failing(
    pytester: pytest.Pytester, data: Data, run: Run
) -> None:
    data("a", "b", "c")
    pytester.makeconftest("from pytest_file_coverage import _inventory\n_inventory.MAX_FILES = 2")
    pytester.makepyfile("def test_a(): pass")
    result = run(
        "--file-coverage", "--file-coverage-root=data", "--file-coverage-report=report.json"
    )
    assert result.ret == pytest.ExitCode.OK
    result.stdout.fnmatch_lines(["*no report: more than 2 files*"])
    assert not (pytester.path / "report.json").exists()


def test_limit_boundary(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "a").touch()
    (tmp_path / "b").touch()
    monkeypatch.setattr(_inventory, "MAX_FILES", 2)
    report = _inventory.build_report([str(tmp_path)], str(tmp_path), {}, incomplete=False)
    assert report.total_files == 2
    (tmp_path / "c").touch()
    with pytest.raises(_inventory.LimitExceeded):
        _inventory.build_report([str(tmp_path)], str(tmp_path), {}, incomplete=False)


def test_unwritable_report_does_not_fail_run(pytester: pytest.Pytester, run: Run) -> None:
    (pytester.path / "data").mkdir()
    pytester.makepyfile("def test_a(): pass")
    result = run("--file-coverage", "--file-coverage-root=data", "--file-coverage-report=data")
    assert result.ret == pytest.ExitCode.OK
    result.stdout.fnmatch_lines(["*report not written*"])


def test_stopped_early_is_incomplete(pytester: pytest.Pytester, data: Data, cover: Cover) -> None:
    data("a.txt")
    pytester.makepyfile("def test_a(): assert False\ndef test_b(): pass")
    result, report = cover("-x")
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert report["incomplete"] is True


def test_crashed_worker_is_incomplete(pytester: pytest.Pytester, data: Data, cover: Cover) -> None:
    data("a.txt")
    pytester.makepyfile("import os\ndef test_crash(): os._exit(3)\ndef test_b(): pass")
    result, report = cover("-n", "2")
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert report["incomplete"] is True


def test_works_without_xdist(data: Data, cover: Cover) -> None:
    data("a.txt")
    _, report = cover("-p", "no:xdist")
    assert report["unobserved"] == ["data/a.txt"]


@pytest.mark.skipif(sys.platform != "linux", reason="needs non-UTF-8 file names")
def test_undecodable_file_name(pytester: pytest.Pytester, data: Data, cover: Cover) -> None:
    data("a.txt")
    with open(os.fsencode(pytester.path / "data") + b"/bad\xff", "wb"):
        pass
    pytester.makepyfile("def test_a(): open(b'data/bad\\xff').close()")
    for args in ((), ("-n", "2")):
        result, report = cover(*args)
        result.assert_outcomes(passed=1)
        assert list(report["observed"]) == ["data/bad\\udcff"]


@pytest.mark.parametrize(
    "args",
    [
        (3, "r", 0),
        (None, "r", 0),
        ("a\0b", "r", 0),
        ("file", None, None),
        ("file", None, os.O_WRONLY),
        ("malformed",),
    ],
)
def test_hook_ignores_bad_arguments(args: tuple[object, ...]) -> None:
    recorder = _record.start()
    try:
        _record._hook("open", args)
        assert not [key for key in recorder.seen if key[0].endswith(("file", "3", "None"))]
    finally:
        _record.stop(recorder)
    _record.stop(recorder)


def test_report_serialization_is_sorted() -> None:
    report = FileCoverageReport(("r",), 2, {"b": ("t",), "a": ("t",)}, {"b": 1, "a": 1}, (), False)
    assert list(report.to_dict())[:2] == ["schema_version", "tool"]
    assert list(report.to_dict()["observed"]) == ["a", "b"]
    assert report.to_json() == report.to_json()


def test_readme_quickstart(pytester: pytest.Pytester) -> None:
    readme = (Path(__file__).parent.parent / "README.md").read_text(encoding="utf-8")
    section = readme.split("## Quickstart")[1].split("\n## ")[0]
    source, command, output = re.findall(r"```\w*\n(.*?)```", section, re.S)
    data = pytester.path / "tests" / "data"
    data.mkdir(parents=True)
    (data / "used.txt").write_text("hello\n")
    (data / "old.txt").write_text("bye\n")
    (pytester.path / "tests" / "test_greeting.py").write_text(source)
    result = pytester.runpytest_subprocess(*command.split()[1:])
    result.assert_outcomes(passed=1)
    for line in output.splitlines():
        assert line in result.stdout.lines
    assert json.loads((pytester.path / "file-coverage.json").read_text())["total_files"] == 2


@pytest.mark.parametrize("extra", [(), ("-n", "2")])
def test_collection_error_with_continue_is_incomplete(
    pytester: pytest.Pytester, data: Data, cover: Cover, extra: tuple[str, ...]
) -> None:
    data("a.txt")
    pytester.makepyfile(test_ok="def test_a(): pass", test_broken="import does_not_exist")
    _, report = cover("--continue-on-collection-errors", *extra)
    assert report["incomplete"] is True


def test_pytest_exit_is_incomplete(pytester: pytest.Pytester, data: Data, cover: Cover) -> None:
    data("a.txt")
    pytester.makepyfile(
        """
        import pytest

        def test_a():
            pytest.exit("stop", returncode=0)

        def test_b():
            open("data/a.txt").close()
        """
    )
    result, report = cover()
    assert result.ret == pytest.ExitCode.OK
    assert report["incomplete"] is True


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges")
def test_dotdot_after_symlinked_directory(
    pytester: pytest.Pytester, data: Data, cover: Cover
) -> None:
    data("x.txt", "other/x.txt", "other/sub/y.txt")
    (pytester.path / "data" / "link").symlink_to(pytester.path / "data" / "other" / "sub")
    pytester.makepyfile("def test_a(): open('data/link/../x.txt').close()")
    _, report = cover()
    assert list(report["observed"]) == ["data/other/x.txt"]


def test_hard_link_outside_root_counts(pytester: pytest.Pytester, data: Data, cover: Cover) -> None:
    data("a.txt")
    os.link(pytester.path / "data" / "a.txt", pytester.path / "linked")
    pytester.makepyfile("def test_a(): open('linked').close()")
    _, report = cover()
    assert report["unobserved"] == []


def test_copied_files_are_observed(pytester: pytest.Pytester, data: Data, cover: Cover) -> None:
    data("a.txt", "sub/b.txt")
    pytester.makepyfile(
        "import shutil\ndef test_a(tmp_path): shutil.copytree('data', tmp_path / 'c')"
    )
    _, report = cover()
    assert report["unobserved"] == []


def test_windows_copy_event_counts_the_source(tmp_path: Path) -> None:
    source, target = str(tmp_path / "source"), str(tmp_path / "target")
    recorder = _record.start()
    try:
        _record._hook("_winapi.CopyFile2", (source, target, 0))
    finally:
        _record.stop(recorder)
    assert [absolute for absolute, _ in recorder.seen] == [source]
