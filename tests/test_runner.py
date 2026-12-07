"""Both module runners pass the RunnerContract (tests/runner_contract.py): the in-process one, and runner_service.py started for real
(`python -m app.runner_service`, as the pip-runner container runs it) on a Unix socket in a temp directory, no Docker."""
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from app import modules as M
from tests.runner_contract import RunnerContract

pytestmark = pytest.mark.security
ROOT = Path(__file__).resolve().parent.parent


class LocalHarness:
    remote = False

    def __init__(self):
        self.runner = M.LocalRunner()


class ServiceHarness:
    remote = True

    def __init__(self, sock: str):
        self.sock = sock
        self.runner = M.HttpRunner(f"unix://{sock}")

    async def raw(self, method, path, body=None):
        async with httpx.AsyncClient(transport=httpx.AsyncHTTPTransport(uds=self.sock), timeout=10) as c:
            r = await c.request(method, "http://runner" + path, content=body)
        return r.status_code, r.headers, r.json()

    def down(self):
        return M.HttpRunner(f"unix://{self.sock}.gone")


@pytest.fixture(scope="module")
def service(tmp_path_factory):
    """The runner service as its container starts it (RUNNER_SOCKET set), from this checkout."""
    sock = str(tmp_path_factory.mktemp("runner") / "r.sock")
    proc = subprocess.Popen([sys.executable, "-m", "app.runner_service"], cwd=ROOT, env={**os.environ, "RUNNER_SOCKET": sock},
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    deadline = time.monotonic() + 15
    while not os.path.exists(sock):
        if proc.poll() is not None or time.monotonic() > deadline:
            proc.kill()
            pytest.fail(f"runner_service didn't start: {proc.stderr.read().decode()[-2000:]}")
        time.sleep(0.02)
    yield sock
    proc.terminate()
    proc.wait(10)


class TestLocalRunner(RunnerContract):
    @pytest.fixture
    def harness(self):
        return LocalHarness()


class TestRunnerService(RunnerContract):
    @pytest.fixture
    def harness(self, service):
        return ServiceHarness(service)

    def test_the_socket_is_open_to_the_engine_user(self, service):
        assert oct(os.stat(service).st_mode & 0o777) == "0o666"
