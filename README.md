# pytest-file-coverage

Observe which test-data files are opened during pytest runs.

Test data directories accumulate files that nobody reads. This pytest plugin records which files
under chosen directories are opened for reading, by which tests, and lists the rest.

"Unobserved" **never** means "safe to delete". The plugin never deletes anything and never changes
the outcome of a run.

## Install

    pip install pytest-file-coverage

Requires Python 3.11 or newer and pytest 8 or newer. pytest-xdist is optional.

## Quickstart

With the files `tests/data/used.txt` and `tests/data/old.txt`, and this `tests/test_greeting.py`:

```python
from pathlib import Path


def test_greeting():
    assert (Path(__file__).parent / "data" / "used.txt").read_text() == "hello\n"
```

run:

```console
pytest --file-coverage --file-coverage-root tests/data --file-coverage-report file-coverage.json
```

The end of the output contains:

```text
2 files, 1 observed, 1 unobserved
Unobserved (not proof that a file is unused):
  tests/data/old.txt
```

## Options

| Option | Meaning |
| --- | --- |
| `--file-coverage` | Enable. Without it the plugin does nothing and installs no hook. |
| `--file-coverage-root DIR` | Directory to inventory; repeatable. Overrides the ini option. |
| `--file-coverage-report PATH` | Also write the JSON report here (parent directories are created). |
| ini `file_coverage_roots` | Roots, relative to the ini file. |

Command-line paths are relative to the directory pytest was started in. Enabling the plugin without
a root, or with a root that is not an existing directory, is a usage error.

The terminal summary shows the counts and up to 20 unobserved paths.

## Report fields

| Field | Meaning |
| --- | --- |
| `schema_version`, `tool` | `1`, `"pytest-file-coverage"`. |
| `roots` | The inventoried directories, relative to pytest's rootdir, with `/`. |
| `total_files` | Regular files under the roots at session end (the denominator: `observed` plus `unobserved`). |
| `observed` | Object keyed by path. `tests`: sorted node ids, at most 50. `test_count`: number of distinct entries before that bound, so `test_count > len(tests)` means the list was cut. |
| `unobserved` | Sorted paths for which no read was seen. |
| `incomplete` | `true` if a worker crashed or did not report, the run stopped early (`-x`, `--maxfail`, interrupt, `pytest.exit`, collection error, internal error), or part of a root could not be listed. |

The node id `<session>` stands for reads outside any test (module level, conftest, collection). It
is one entry in `tests` and counts once in `test_count`.

In Python the report is `pytest_file_coverage.FileCoverageReport`; there the counts are in the
separate `test_counts` mapping.

## How reads are recorded

A [`sys.addaudithook`](https://docs.python.org/3/library/sys.html#sys.addaudithook) hook watches the
`open` event. An open counts when its mode contains `r` or `+`, or, for `os.open`, when the flags are
not write-only. The source of a native Windows file copy (`shutil.copy2` and `copytree` on Python
3.12+) counts too. Opened paths are matched by resolved path, then by absolute path, then by file
identity (device and inode), so hard links and other spellings on case-insensitive filesystems
count. A read is
attributed to the test whose setup, call or teardown is running.

The inventory skips `__pycache__` directories and `*.pyc` files, does not follow or list symlinks
(a read through a symlink counts for its target), and leaves out the report file itself.

With pytest-xdist, each worker sends its observations to the controller, which merges them.

## Limitations

- This is not OS-level coverage. Reads by subprocesses and by native extensions (including SQLite
  databases opened with `sqlite3.connect`) are invisible, as are `stat`, `exists` and directory
  listing.
- "Unobserved" never means "safe to delete". The plugin never deletes and never fails a run.
- Reads that happen before the plugin starts are missed: those made while Python starts, while
  pytest and other plugins are imported, or by plugins that run before this one. A plugin enabled
  from a conftest (`-p` not on the command line, no installed entry point) starts later still.
  Reads after the session finishes (terminal summary, unconfigure, `atexit`) are missed as well.
- Deselected, skipped or never-run tests read nothing, and a failing test may stop before its reads,
  so results describe only the run you made. `--collect-only` and `--setup-plan` run no tests.
- Fixtures shared between tests (module or session scope) and in-process caches read a file once, so
  it is attributed to whichever test triggered the read. With xdist that can differ between runs and
  from a serial run, because every worker has its own fixtures and caches.
- Reads from background threads are attributed to the test running at that moment.
- The event is raised for the attempt: an open that then fails still counts if the file exists at
  session end.
- `os.open` with `dir_fd` reports only the relative name, which is resolved against the current
  directory and can be missed or misattributed.
- Any read counts, including pytest's own (conftest files, test sources, tracebacks). Python sources
  under a root may be listed as unobserved when a cached `.pyc` was used.
- Undecodable bytes in file names appear as `\udcxx` escapes.

## Limits and cost

- At most 100 000 files under the roots. Beyond that an error is shown, no report is written (an
  older report at the same path is left as it was) and the exit code is unchanged.
- At most 50 node ids are listed per file.
- While enabled, the audit hook is called for every audit event of the process (not only `open`),
  every read open costs a path resolution, which makes opening a small file several times slower,
  and memory grows with the number of distinct (file, test) pairs, including files outside the
  roots.

## Alternatives

- [`pytest-filecov`](https://pypi.org/project/pytest-filecov/) also reports which files are accessed
  during a test run. Its documentation (0.1.2) says it needs Linux with `inotifywait` and takes the
  file list from `git ls-files`.
- [`pytest-deadfixtures`](https://pypi.org/project/pytest-deadfixtures/) reports unused fixture
  functions, not data files.
