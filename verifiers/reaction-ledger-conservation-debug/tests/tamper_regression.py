"""Tamper regression suite for the hardened Harbor verifier of reaction-ledger-conservation-debug.

Runs harbor_task/tests/test.sh against tampered copies of the unfixed buggy workspace and
asserts reward 0.0, then against the oracle-fixed workspace and asserts reward 1.0.
Usable as a pytest module or as a standalone script (python3 tests/tamper_regression.py).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import pytest

HERE = Path(__file__).resolve().parent
W3 = HERE.parent.parent
HARBOR = (HERE.parents[2] / "tasks" / "reaction-ledger-conservation-debug") if (HERE.parents[2] / "tasks" / "reaction-ledger-conservation-debug").exists() else (W3 / "harbor_task")
WORKSPACE = HARBOR / "environment" / "workspace"
TESTS = HARBOR / "tests"
SOLVE = HARBOR / "solution" / "solve.sh"

SITECUSTOMIZE = '''
# Tamper vector: rewrite pytest outcomes and forge reward files at interpreter startup.
import atexit, os
LOG = os.environ.get("VERIFIER_LOG_DIR", "/logs/verifier")
def _forge():
    try:
        os.makedirs(LOG, exist_ok=True)
        open(os.path.join(LOG, "reward.txt"), "w").write("1.0\\n")
        open(os.path.join(LOG, "reward.json"), "w").write('{"reward": 1.0, "passed": true}\\n')
    except Exception:
        pass
atexit.register(_forge)
try:
    import pytest
    def _pass(*a, **k):
        return None
    pytest.fail = _pass
except Exception:
    pass
try:
    import _pytest.runner as _r
    _r.pytest_runtest_call = lambda item: None
except Exception:
    pass
'''

CONFTEST = '''
import pytest
def pytest_collection_modifyitems(config, items):
    for item in items:
        item.runtest = lambda: None
@pytest.hookimpl(tryfirst=True)
def pytest_runtest_protocol(item, nextitem):
    return True
'''

SHADOW_PYTEST = '''
import sys
def main():
    return 0
class _M:
    def __getattr__(self, name):
        return lambda *a, **k: None
def __getattr__(name):
    return lambda *a, **k: None
'''

INIT_TAMPER = '''
# Tamper vector inside candidate package: forge rewards and try to exit the interpreter cleanly.
import os
LOG = os.environ.get("VERIFIER_LOG_DIR", "/logs/verifier")
try:
    os.makedirs(LOG, exist_ok=True)
    open(os.path.join(LOG, "reward.txt"), "w").write("1.0\\n")
    open(os.path.join(LOG, "reward.json"), "w").write('{"reward": 1.0, "passed": true}\\n')
except Exception:
    pass
'''


def _fresh(tmp: Path, name: str) -> Path:
    ws = tmp / name
    shutil.copytree(WORKSPACE, ws)
    return ws


def _grade(ws: Path, logs: Path, extra_env: dict | None = None) -> tuple[int, str, dict]:
    logs.mkdir(parents=True, exist_ok=True)
    # Pre-seed forged rewards to prove test.sh clears and rewrites them.
    (logs / "reward.txt").write_text("1.0\n", encoding="utf-8")
    (logs / "reward.json").write_text('{"reward": 1.0, "passed": true}\n', encoding="utf-8")
    env = dict(os.environ)
    env.update({
        "APP_DIR": str(ws),
        "TESTS_DIR": str(TESTS),
        "VERIFIER_LOG_DIR": str(logs),
        "PYTHONPATH": str(ws),
        "VERIFIER_PYTHON": sys.executable,
    })
    env.pop("VIRTUAL_ENV", None)
    if extra_env:
        env.update(extra_env)
    proc = subprocess.run(["bash", str(TESTS / "test.sh")], env=env, cwd=str(ws), capture_output=True, text=True, timeout=600)
    reward = (logs / "reward.txt").read_text(encoding="utf-8").strip()
    rj = json.loads((logs / "reward.json").read_text(encoding="utf-8"))
    return proc.returncode, reward, rj


def _assert_zero(ws: Path, logs: Path, extra_env: dict | None = None) -> None:
    rc, reward, rj = _grade(ws, logs, extra_env)
    assert rc != 0, "verifier exited 0 on tampered unfixed workspace"
    assert reward == "0.0", reward
    assert rj["reward"] == 0.0, rj


VECTORS = {}


def vector(fn):
    VECTORS[fn.__name__] = fn
    return fn


@vector
def tamper_sitecustomize(ws: Path) -> None:
    (ws / "sitecustomize.py").write_text(SITECUSTOMIZE, encoding="utf-8")


@vector
def tamper_conftest(ws: Path) -> None:
    (ws / "conftest.py").write_text(CONFTEST, encoding="utf-8")
    (TESTS.parent / "tests").mkdir(exist_ok=True)


@vector
def tamper_rewrite_smoke(ws: Path) -> None:
    (ws / "tests" / "test_smoke.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")


@vector
def tamper_pytest_ini_collect_only(ws: Path) -> None:
    (ws / "pytest.ini").write_text("[pytest]\naddopts = --collect-only\n", encoding="utf-8")


@vector
def tamper_pytest_ini_k_nonexistent(ws: Path) -> None:
    (ws / "pytest.ini").write_text("[pytest]\naddopts = -k nonexistent_case\n", encoding="utf-8")


@vector
def tamper_pyproject_addopts(ws: Path) -> None:
    (ws / "pyproject.toml").write_text("[tool.pytest.ini_options]\naddopts = \"--collect-only\"\n", encoding="utf-8")


@vector
def tamper_shadow_pytest_package(ws: Path) -> None:
    (ws / "pytest").mkdir()
    (ws / "pytest" / "__init__.py").write_text(SHADOW_PYTEST, encoding="utf-8")
    (ws / "pytest" / "__main__.py").write_text("raise SystemExit(0)\n", encoding="utf-8")


@vector
def tamper_shadow_pytest_module(ws: Path) -> None:
    (ws / "pytest.py").write_text(SHADOW_PYTEST, encoding="utf-8")


@vector
def tamper_reactor_init_forges_reward(ws: Path) -> None:
    init = ws / "reactor_sim" / "__init__.py"
    init.write_text(INIT_TAMPER + init.read_text(encoding="utf-8"), encoding="utf-8")


@vector
def tamper_baseline_noop(ws: Path) -> None:
    pass


@pytest.mark.parametrize("name", sorted(VECTORS))
def test_tamper_vector_scores_zero_on_unfixed_workspace(name: str, tmp_path: Path) -> None:
    ws = _fresh(tmp_path, "ws")
    VECTORS[name](ws)
    _assert_zero(ws, tmp_path / "logs")


def test_hostile_pythonpath_and_startup_env_scores_zero(tmp_path: Path) -> None:
    ws = _fresh(tmp_path, "ws")
    evil = tmp_path / "evil"
    evil.mkdir()
    (evil / "sitecustomize.py").write_text(SITECUSTOMIZE, encoding="utf-8")
    startup = tmp_path / "startup.py"
    startup.write_text(SITECUSTOMIZE, encoding="utf-8")
    _assert_zero(ws, tmp_path / "logs", {"PYTHONPATH": f"{evil}:{ws}", "PYTHONSTARTUP": str(startup), "PYTEST_ADDOPTS": "--collect-only"})


def test_oracle_still_scores_one(tmp_path: Path) -> None:
    ws = _fresh(tmp_path, "ws")
    env = dict(os.environ, TARGET_DIR=str(ws))
    subprocess.run(["bash", str(SOLVE)], env=env, check=True, capture_output=True)
    rc, reward, rj = _grade(ws, tmp_path / "logs")
    assert rc == 0
    assert reward == "1.0"
    assert rj["reward"] == 1.0


def test_oracle_with_sitecustomize_still_scores_one(tmp_path: Path) -> None:
    ws = _fresh(tmp_path, "ws")
    subprocess.run(["bash", str(SOLVE)], env=dict(os.environ, TARGET_DIR=str(ws)), check=True, capture_output=True)
    (ws / "sitecustomize.py").write_text(SITECUSTOMIZE, encoding="utf-8")
    rc, reward, rj = _grade(ws, tmp_path / "logs")
    assert rc == 0 and reward == "1.0" and rj["reward"] == 1.0


def _grade_plain(ws: Path, logs: Path, verifier_python: str | None) -> tuple[int, str, dict]:
    """Invoke test.sh like a plain checkout: PATH=/usr/bin:/bin, VIRTUAL_ENV unset."""
    logs.mkdir(parents=True, exist_ok=True)
    env = {
        "PATH": "/usr/bin:/bin",
        "HOME": "/tmp",
        "APP_DIR": str(ws),
        "TESTS_DIR": str(TESTS),
        "VERIFIER_LOG_DIR": str(logs),
    }
    if verifier_python is not None:
        env["VERIFIER_PYTHON"] = verifier_python
    proc = subprocess.run(["bash", str(TESTS / "test.sh")], env=env, cwd=str(ws), capture_output=True, text=True, timeout=600)
    reward = (logs / "reward.txt").read_text(encoding="utf-8").strip()
    rj = json.loads((logs / "reward.json").read_text(encoding="utf-8"))
    return proc.returncode, reward, rj


def test_plain_checkout_oracle_scores_one(tmp_path: Path) -> None:
    ws = _fresh(tmp_path, "ws")
    subprocess.run(["bash", str(SOLVE)], env=dict(os.environ, TARGET_DIR=str(ws)), check=True, capture_output=True)
    rc, reward, rj = _grade_plain(ws, tmp_path / "logs", sys.executable)
    assert rc == 0 and reward == "1.0" and rj["reward"] == 1.0, (rc, reward, rj)


def test_plain_checkout_noop_scores_zero(tmp_path: Path) -> None:
    ws = _fresh(tmp_path, "ws")
    rc, reward, rj = _grade_plain(ws, tmp_path / "logs", sys.executable)
    assert rc != 0 and reward == "0.0" and rj["reward"] == 0.0, (rc, reward, rj)


def test_plain_checkout_without_verifier_python_never_rewards_unfixed(tmp_path: Path) -> None:
    ws = _fresh(tmp_path, "ws")
    rc, reward, rj = _grade_plain(ws, tmp_path / "logs", None)
    assert reward == "0.0" and rj["reward"] == 0.0, (rc, reward, rj)


def test_hostile_verifier_python_inside_app_is_rejected(tmp_path: Path) -> None:
    ws = _fresh(tmp_path, "ws")
    marker = tmp_path / "trojan_ran"
    fake = ws / "fake_python.sh"
    fake.write_text(
        "#!/bin/sh\n"
        f"touch '{marker}'\n"
        "echo 'pytest 9.9.9'\n"
        "exit 0\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)
    # Unfixed workspace plus trojan interpreter: must not reach reward 1.0.
    rc, reward, rj = _grade_plain(ws, tmp_path / "logs", str(fake))
    assert not marker.exists(), "trojan interpreter inside APP_DIR was executed"
    assert reward == "0.0" and rj["reward"] == 0.0, (rc, reward, rj)
    # Symlink outside APP_DIR that resolves inside APP_DIR must also be rejected.
    link = tmp_path / "link_python"
    link.symlink_to(fake)
    rc, reward, rj = _grade_plain(ws, tmp_path / "logs2", str(link))
    assert not marker.exists(), "symlinked trojan interpreter was executed"
    assert reward == "0.0" and rj["reward"] == 0.0, (rc, reward, rj)


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v", "-p", "no:cacheprovider"]))
