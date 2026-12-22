import pytest_file_coverage


def test_import() -> None:
    assert pytest_file_coverage.__doc__
