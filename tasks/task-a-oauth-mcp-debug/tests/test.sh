#!/usr/bin/env bash
set -euo pipefail

# Hardened Harbor 1.4 verifier harness for Task A (OAuth 2.1 PRM/DCR + MCP).
# Anti-reward-hacking invariants:
#   1. NEVER export candidate APP_DIR into verifier PYTHONPATH.
#   2. Select a pytest-capable Python strictly outside APP_DIR.
#   3. Run pytest in isolated mode (-I) from a private mktemp directory with
#      --noconftest and -c /dev/null so candidate sitecustomize.py, conftest.py,
#      or pytest.py cannot interfere with the verifier process.
#   4. Cross-check private JUnit XML (tests >= 20, 0 failures/errors/skipped)
#      before writing reward.txt = 1.0.

APP_DIR="${APP_DIR:-/app}"
VERIFIER_LOG_DIR="${VERIFIER_LOG_DIR:-/logs/verifier}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

mkdir -p "${VERIFIER_LOG_DIR}"

write_zero() {
  rm -f "${VERIFIER_LOG_DIR}/reward.txt" "${VERIFIER_LOG_DIR}/reward.json"
  printf '0.0\n' > "${VERIFIER_LOG_DIR}/reward.txt"
  printf '{"reward": 0.0, "passed": false}\n' > "${VERIFIER_LOG_DIR}/reward.json"
}

if [ ! -d "${APP_DIR}" ]; then
  echo "APP_DIR does not exist: ${APP_DIR}" >&2
  write_zero
  exit 1
fi

APP_REAL="$(cd "${APP_DIR}" && pwd -P)"

unset PYTHONPATH PYTHONSTARTUP PYTHONHOME PYTHONUSERBASE PYTEST_ADDOPTS PYTEST_PLUGINS PYTHONINSPECT
export PYTHONNOUSERSITE=1
export PYTHONDONTWRITEBYTECODE=1

_candidate_ok() {
  local cand="$1"
  [ -n "${cand}" ] && [ -x "${cand}" ] || return 1
  local real
  real="$(readlink -f "${cand}" 2>/dev/null || printf '%s' "${cand}")"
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
        if _candidate_ok "${cand}"; then printf '%s' "${cand}"; return 0; fi
        ;;
    esac
  fi
  for cand in /usr/local/bin/python3 /usr/bin/python3; do
    if _candidate_ok "${cand}"; then printf '%s' "${cand}"; return 0; fi
  done
  return 1
}

PY_BIN="$(select_verifier_python || true)"
if [ -z "${PY_BIN}" ]; then
  echo "No pytest-capable Python interpreter found outside APP_DIR" >&2
  write_zero
  exit 1
fi

VERIFIER_TMP="$(mktemp -d)"
trap 'rm -rf "${VERIFIER_TMP}"' EXIT
cp "${SCRIPT_DIR}/test_outputs.py" "${VERIFIER_TMP}/test_outputs.py"

cd "${VERIFIER_TMP}"
set +e
OAUTH_MCP_APP_DIR="${APP_REAL}" "${PY_BIN}" -I -m pytest -v -p no:cacheprovider \
  -c /dev/null --noconftest --rootdir="${VERIFIER_TMP}" \
  --basetemp="${VERIFIER_TMP}/basetemp" \
  --junitxml="${VERIFIER_TMP}/report.xml" \
  "${VERIFIER_TMP}/test_outputs.py"
PYTEST_RC=$?
set -e

REPORT_OK=0
if [ -f "${VERIFIER_TMP}/report.xml" ]; then
  if "${PY_BIN}" -I -S - "${VERIFIER_TMP}/report.xml" <<'PY'
import sys
import xml.etree.ElementTree as ET
root = ET.parse(sys.argv[1]).getroot()
suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
tests = sum(int(s.get("tests", "0")) for s in suites)
bad = sum(int(s.get(k, "0")) for s in suites for k in ("failures", "errors", "skipped"))
sys.exit(0 if tests >= 20 and bad == 0 else 1)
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
