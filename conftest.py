"""Refuses to run tests by hand against the real stack's databases (clearledger/real_names.py).

pytest.ini next to this file makes this the root for any folder pytest starts from.
"""

import os

import pytest

from clearledger.real_names import real_settings


def pytest_configure(config):
    hits = real_settings(os.environ)
    if hits:
        named = ", ".join(f"{setting} resolves to {name}" for setting, name in hits)
        raise pytest.UsageError(
            f"refusing to run tests against the real stack: {named}. Run ./scripts/ci-local.sh, which sets "
            "every one to a _ci name, or set CLEARLEDGER_TESTS_ALLOW_REAL_NAMES=1 if this stack is a throwaway."
        )
