# Changelog

This project follows [Semantic Versioning](https://semver.org). Before 1.0, minor releases may break the API.

## 0.1.2 - 2026-12-24

- Package metadata: added links to the repository, issues and changelog. No code changes.

## 0.1.1 - 2026-12-22

- Fixed files that were read but listed as unobserved: copies made by `shutil.copy2`/`copytree` on
  Windows with Python 3.12+, reads through hard links or differently-cased names on
  case-insensitive filesystems, and `symlinked_dir/../name` paths.
- Fixed `incomplete` staying `false` after a collection error with
  `--continue-on-collection-errors`, or after `pytest.exit()` with a successful return code.
- Documented more limitations and the cost while enabled.

## 0.1.0 - 2026-12-22

- Initial release: pytest plugin with `--file-coverage`, per-test attribution of file reads,
  pytest-xdist merge, JSON report (`FileCoverageReport`) and terminal summary.
