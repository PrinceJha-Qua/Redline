import os

import pytest
from fastapi.testclient import TestClient

# Answers must not depend on whether this machine has the citation directory; tests/test_directory.py makes its own.
os.environ["REDLINE_DIRECTORY"] = "none"


@pytest.fixture(scope="session")
def core_store():
    from redline.store import DEFAULT_STORE, Store
    return Store(DEFAULT_STORE)


@pytest.fixture(scope="session")
def client():
    """One app client per run: the MCP session manager starts once per process."""
    from redline.api import app
    with TestClient(app, base_url="http://localhost:8000") as c:
        yield c
