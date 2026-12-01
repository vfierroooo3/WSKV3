"""Shared setup for the unit tests.

The tests never touch a real database or another team's service:
- `database` is replaced with a fake before any app module imports it.
- Each test swaps the functions it needs (services, price queries, Hardware calls).

Run from server-micro/:
    pip install -r requirements.txt pytest
    python -m pytest
"""
import subprocess
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

import grpc
import pytest

SERVER_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SERVER_DIR))

# Generate the gRPC code if it isn't there yet (it's not committed).
if not (SERVER_DIR / "projects_pb2.py").exists():
    subprocess.run([sys.executable, "generate_protos.py"], cwd=SERVER_DIR, check=True)

# A fake MongoDB: app modules import `project_db` from here at import time.
fake_database = types.ModuleType("database")
fake_database.project_db = MagicMock()
sys.modules["database"] = fake_database


class Aborted(Exception):
    """Raised by FakeContext.abort, the way grpc stops an RPC."""

    def __init__(self, code, details):
        super().__init__(f"{code.name}: {details}")
        self.code = code
        self.details = details


class FakeContext:
    """Stands in for grpc.ServicerContext."""

    def abort(self, code, details):
        raise Aborted(code, details)

    def code(self):
        return None


@pytest.fixture
def context():
    return FakeContext()


@pytest.fixture
def status():
    """Call an RPC that should fail and return its gRPC status code."""
    def run(rpc, request, context):
        with pytest.raises(Aborted) as err:
            rpc(request, context)
        return err.value.code
    return run


@pytest.fixture
def StatusCode():
    return grpc.StatusCode
