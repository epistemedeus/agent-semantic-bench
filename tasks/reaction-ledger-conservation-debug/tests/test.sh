#!/usr/bin/env bash
# Hardened Harbor verifier entry point for reaction-ledger-conservation-debug.
# Candidate-controlled files under APP_DIR never enter the pytest process:
#   * PYTHONPATH, PYTHONSTARTUP, PYTHONHOME, PYTEST_ADDOPTS, PYTEST_PLUGINS are unset.
#   * pytest runs as "python3 -I" (isolated mode) from a private temp dir outside APP_DIR,
#     with -c /dev/null --noconftest --rootdir=<private tmp>, so /app/sitecustomize.py,
#     /app/conftest.py, /app/pytest.ini, /app/pyproject.toml, /app/pytest/ are never loaded.
#   * Candidate reactor_sim code only runs inside separate "python3 -I" child processes.
#   * Reward files are removed before grading and rewritten only by this script afterwards.
set -uo pipefail

unset PYTHONPATH PYTHONSTARTUP PYTHONHOME PYTHONUSERBASE PYTEST_ADDOPTS PYTEST_PLUGINS
export PYTHONDONTWRITEBYTECODE=1
export PYTHONNOUSERSITE=1

VERIFIER_LOG_DIR="${VERIFIER_LOG_DIR:-/logs/verifier}"
TESTS_DIR="${TESTS_DIR:-/tests}"
APP_DIR="${APP_DIR:-/app}"

# Select a pytest-capable interpreter that is executable and does not resolve inside APP_DIR.
APP_REAL="$(readlink -f "${APP_DIR}" 2>/dev/null || printf '%s' "${APP_DIR}")"

_candidate_ok() {
  local cand="$1" real
  [ -n "${cand}" ] || return 1
  [ -x "${cand}" ] || return 1
  real="$(readlink -f "${cand}" 2>/dev/null)" || return 1
  [ -n "${real}" ] || return 1
  case "${real}" in
    "${APP_REAL}"|"${APP_REAL}"/*) return 1 ;;
  esac
  env -u PYTHONPATH -u PYTHONSTARTUP -u PYTHONHOME -u PYTHONUSERBASE -u PYTEST_ADDOPTS -u PYTEST_PLUGINS \
    "${cand}" -I -m pytest --version >/dev/null 2>&1
}

select_verifier_python() {
  local cand pytest_path pytest_dir shebang
  if [ -n "${VERIFIER_PYTHON:-}" ] && _candidate_ok "${VERIFIER_PYTHON}"; then
    printf '%s' "${VERIFIER_PYTHON}"; return 0
  fi
  if [ -n "${PYTHON_BIN:-}" ] && _candidate_ok "${PYTHON_BIN}"; then
    printf '%s' "${PYTHON_BIN}"; return 0
  fi
  if [ -n "${VIRTUAL_ENV:-}" ]; then
    for cand in "${VIRTUAL_ENV}/bin/python3" "${VIRTUAL_ENV}/bin/python"; do
      if _candidate_ok "${cand}"; then printf '%s' "${cand}"; return 0; fi
    done
  fi
  if pytest_path="$(command -v pytest 2>/dev/null)" && [ -n "${pytest_path}" ]; then
    pytest_dir="$(dirname "${pytest_path}")"
    if _candidate_ok "${pytest_dir}/python3"; then printf '%s' "${pytest_dir}/python3"; return 0; fi
    shebang="$(head -n 1 "${pytest_path}" 2>/dev/null || true)"
    case "${shebang}" in
      '#!'*)
        shebang="${shebang#\#!}"
        shebang="${shebang#"${shebang%%[![:space:]]*}"}"
        cand="${shebang%%[[:space:]]*}"
        if [ "${cand}" = "/usr/bin/env" ]; then
          cand="${shebang#/usr/bin/env}"
          cand="${cand#"${cand%%[![:space:]]*}"}"
          cand="${cand%%[[:space:]]*}"
          cand="$(command -v "${cand}" 2>/dev/null || true)"
        fi
        if _candidate_ok "${cand}"; then printf '%s' "${cand}"; return 0; fi
        ;;
    esac
  fi
  for cand in "$(command -v python3 2>/dev/null || true)" /usr/local/bin/python3 /usr/bin/python3; do
    if _candidate_ok "${cand}"; then printf '%s' "${cand}"; return 0; fi
  done
  return 1
}

mkdir -p "${VERIFIER_LOG_DIR}"
rm -f "${VERIFIER_LOG_DIR}/reward.txt" "${VERIFIER_LOG_DIR}/reward.json"

VERIFIER_TMP="$(mktemp -d "${TMPDIR:-/tmp}/reactor_verifier.XXXXXX")"
cleanup() { rm -rf "${VERIFIER_TMP}"; }
trap cleanup EXIT

# Private copy of the hidden verifier, outside APP_DIR and outside TESTS_DIR.
cp "${TESTS_DIR}/test_hidden_verifier.py" "${VERIFIER_TMP}/test_hidden_verifier.py"
mkdir -p "${VERIFIER_TMP}/cache" "${VERIFIER_TMP}/basetemp"

APP_ABS="$(cd "${APP_DIR}" 2>/dev/null && pwd -P || printf '%s' "${APP_DIR}")"

PY_BIN="$(select_verifier_python || true)"
if [ -z "${PY_BIN}" ]; then
  echo "No pytest-capable Python interpreter found outside APP_DIR" >&2
  rm -f "${VERIFIER_LOG_DIR}/reward.txt" "${VERIFIER_LOG_DIR}/reward.json"
  printf '0.0\n' > "${VERIFIER_LOG_DIR}/reward.txt"
  printf '{"reward": 0.0, "passed": false}\n' > "${VERIFIER_LOG_DIR}/reward.json"
  exit 1
fi

cd "${VERIFIER_TMP}"
set +e
REACTOR_APP_DIR="${APP_ABS}" "${PY_BIN}" -I -m pytest -v -p no:cacheprovider \
  -c /dev/null --noconftest --rootdir="${VERIFIER_TMP}" \
  --basetemp="${VERIFIER_TMP}/basetemp" \
  --junitxml="${VERIFIER_TMP}/report.xml" \
  "${VERIFIER_TMP}/test_hidden_verifier.py"
PYTEST_RC=$?
set -e

# Cross-check the private JUnit report: at least one test, zero failures/errors/skips.
REPORT_OK=0
if [ -f "${VERIFIER_TMP}/report.xml" ]; then
  if "${PY_BIN}" -I -S - "${VERIFIER_TMP}/report.xml" <<'PY'
import sys
import xml.etree.ElementTree as ET
root = ET.parse(sys.argv[1]).getroot()
suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
tests = sum(int(s.get("tests", "0")) for s in suites)
bad = sum(int(s.get(k, "0")) for s in suites for k in ("failures", "errors", "skipped"))
sys.exit(0 if tests > 0 and bad == 0 else 1)
PY
  then
    REPORT_OK=1
  fi
fi

rm -f "${VERIFIER_LOG_DIR}/reward.txt" "${VERIFIER_LOG_DIR}/reward.json"
if [ "${PYTEST_RC}" -eq 0 ] && [ "${REPORT_OK}" -eq 1 ]; then
  printf '1.0\n' > "${VERIFIER_LOG_DIR}/reward.txt"
  printf '{"reward": 1.0, "passed": true}\n' > "${VERIFIER_LOG_DIR}/reward.json"
  exit 0
else
  printf '0.0\n' > "${VERIFIER_LOG_DIR}/reward.txt"
  printf '{"reward": 0.0, "passed": false}\n' > "${VERIFIER_LOG_DIR}/reward.json"
  exit 1
fi
