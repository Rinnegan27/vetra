"""Pytest configuration.

Tests must never write scans into the real workspace database or report folder.
Set the data directory and auth values before any app module imports Settings.
"""

from __future__ import annotations

import os
import shutil
import tempfile

_TEST_DATA_DIR = tempfile.mkdtemp(prefix="vetra-pytest-data-")

os.environ["VETRA_DATA_DIR"] = _TEST_DATA_DIR
os.environ["VETRA_ACCESS_PASSWORD"] = "vetra-test-pass"
os.environ["VETRA_AUTH_SECRET"] = "vetra-test-session-secret"
os.environ["VETRA_ENVIRONMENT"] = "test"


def pytest_sessionfinish(session, exitstatus) -> None:  # noqa: ANN001, ARG001
    """Remove the temporary scan database and reports after the test run."""
    shutil.rmtree(_TEST_DATA_DIR, ignore_errors=True)
