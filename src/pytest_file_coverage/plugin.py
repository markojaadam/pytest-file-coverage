"""pytest integration."""

from __future__ import annotations

import os
from collections.abc import Generator
from typing import Any

import pytest

from pytest_file_coverage import _inventory, _record
from pytest_file_coverage._report import FileCoverageReport

_OUTPUT_KEY = "file_coverage"
_MAX_LISTED = 20


class _Session:
    """State and hooks of one enabled session; registered only when enabled."""

    def __init__(
        self,
        config: pytest.Config,
        recorder: _record.Recorder,
        roots: list[str],
        report_path: str | None,
    ) -> None:
        self.config = config
        self.recorder = recorder
        self.roots = roots
        self.report_path = report_path
        self.report: FileCoverageReport | None = None
        self.problems: list[str] = []
        self.incomplete = False
        self.pending_workers: set[str] = set()

    @pytest.hookimpl(wrapper=True)
    def pytest_runtest_protocol(self, item: pytest.Item) -> Generator[None, object, object]:
        previous = self.recorder.nodeid
        self.recorder.nodeid = _record.text(item.nodeid)
        try:
            return (yield)
        finally:
            self.recorder.nodeid = previous

    def pytest_collectreport(self, report: pytest.CollectReport) -> None:
        # With --continue-on-collection-errors the run goes on without these tests.
        if report.failed:
            self.incomplete = True

    def pytest_keyboard_interrupt(self) -> None:
        # Also called for pytest.exit(), which may set a successful exit status.
        self.incomplete = True

    @pytest.hookimpl(optionalhook=True)
    def pytest_configure_node(self, node: Any) -> None:
        self.pending_workers.add(node.gateway.id)

    @pytest.hookimpl(optionalhook=True)
    def pytest_testnodedown(self, node: Any, error: object) -> None:
        self.pending_workers.discard(node.gateway.id)
        data = getattr(node, "workeroutput", {}).get(_OUTPUT_KEY)
        if error is not None or data is None:
            self.incomplete = True
        if data is None:
            return
        for absolute, real, ids in data["seen"]:
            for nodeid in ids:
                self.recorder.add(os.fsdecode(absolute), os.fsdecode(real), nodeid)
        self.incomplete = self.incomplete or data["incomplete"]

    @pytest.hookimpl(trylast=True)
    def pytest_sessionfinish(self, session: pytest.Session, exitstatus: int) -> None:
        _record.stop(self.recorder)
        stopped_early = bool(session.shouldstop or session.shouldfail) or exitstatus in (
            pytest.ExitCode.INTERRUPTED,
            pytest.ExitCode.INTERNAL_ERROR,
        )
        incomplete = self.incomplete or stopped_early or bool(self.pending_workers)

        output = getattr(self.config, "workeroutput", None)
        if output is not None:  # xdist worker: the controller builds the report
            output[_OUTPUT_KEY] = {
                # bytes, because execnet cannot send undecodable file names as str
                "seen": [
                    (os.fsencode(absolute), os.fsencode(real), sorted(ids))
                    for (absolute, real), ids in self.recorder.seen.items()
                ],
                "incomplete": incomplete,
            }
            return

        try:
            self.report = _inventory.build_report(
                self.roots,
                str(self.config.rootpath),
                self.recorder.seen,
                incomplete=incomplete,
                skip=self.report_path,
            )
        except _inventory.LimitExceeded as error:
            self.problems.append(f"no report: {error}")
            return
        if self.report_path is None:
            return
        try:
            os.makedirs(os.path.dirname(self.report_path), exist_ok=True)
            with open(self.report_path, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(self.report.to_json() + "\n")
        except OSError as error:
            self.problems.append(f"report not written ({type(error).__name__})")

    def pytest_terminal_summary(self, terminalreporter: pytest.TerminalReporter) -> None:
        line = terminalreporter.write_line
        terminalreporter.section("file coverage")
        for problem in self.problems:
            line(f"ERROR: {problem}")
        report = self.report
        if report is None:
            return
        line(
            f"{report.total_files} files, {len(report.observed)} observed, "
            f"{len(report.unobserved)} unobserved"
        )
        if report.incomplete:
            line("INCOMPLETE: some reads or files may be missing from these results")
        if report.unobserved:
            line("Unobserved (not proof that a file is unused):")
            for path in report.unobserved[:_MAX_LISTED]:
                line(f"  {path}")
            hidden = len(report.unobserved) - _MAX_LISTED
            if hidden > 0:
                line(f"  ... and {hidden} more")

    def pytest_unconfigure(self) -> None:
        _record.stop(self.recorder)


_RECORDER = pytest.StashKey[_record.Recorder]()


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("file coverage")
    group.addoption(
        "--file-coverage",
        action="store_true",
        help="Observe which files under the roots are opened for reading.",
    )
    group.addoption(
        "--file-coverage-root",
        action="append",
        default=[],
        metavar="DIR",
        help="Directory to inventory (repeatable; overrides ini file_coverage_roots).",
    )
    group.addoption(
        "--file-coverage-report", metavar="PATH", help="Write the JSON report to this file."
    )
    parser.addini("file_coverage_roots", "Directories to inventory.", type="paths", default=[])


def _start(config: pytest.Config) -> _record.Recorder:
    recorder = config.stash.get(_RECORDER, None)
    if recorder is None:
        recorder = config.stash[_RECORDER] = _record.start()
        config.add_cleanup(lambda: _record.stop(recorder))
    return recorder


@pytest.hookimpl(tryfirst=True)
def pytest_load_initial_conftests(early_config: pytest.Config) -> None:
    if getattr(early_config.known_args_namespace, "file_coverage", False):
        _start(early_config)


def _resolve_roots(config: pytest.Config) -> list[str]:
    base = str(config.invocation_params.dir)
    given: list[str] = config.getoption("file_coverage_root")
    if given:
        roots = [os.path.abspath(os.path.join(base, root)) if root else "" for root in given]
    else:
        roots = [os.path.abspath(path) for path in config.getini("file_coverage_roots")]
    if not roots:
        raise pytest.UsageError(
            "--file-coverage needs --file-coverage-root or the ini option file_coverage_roots"
        )
    for number, root in enumerate(roots, 1):
        if not os.path.isdir(root):
            raise pytest.UsageError(f"file coverage root #{number} is not an existing directory")
        try:
            os.path.relpath(root, config.rootpath)
        except ValueError:
            raise pytest.UsageError(
                f"file coverage root #{number} is on another drive than rootdir"
            ) from None
    return roots


def pytest_configure(config: pytest.Config) -> None:
    if not config.getoption("file_coverage"):
        return
    recorder = _start(config)
    try:
        roots = _resolve_roots(config)
    except pytest.UsageError:
        _record.stop(recorder)
        raise
    report = config.getoption("file_coverage_report")
    if report is not None:
        report = os.path.abspath(os.path.join(str(config.invocation_params.dir), report))
    config.pluginmanager.register(
        _Session(config, recorder, roots, report), "file_coverage_session"
    )
