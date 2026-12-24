#!/usr/bin/env bash
# Hardened Harbor 1.4 verifier entry point for http200-semantic-integrity.
# Anti-reward-hacking invariants:
#   1. Candidate APP_DIR is never placed on PYTHONPATH.
#   2. Selects a pytest-capable Python strictly outside APP_DIR.
#   3. Runs pytest in isolated mode (-I) from a private mktemp dir with
#      --noconftest and -c /dev/null; verifies JUnit XML with python -I -S.
set -uo pipefail

unset PYTHONPATH PYTHONSTARTUP PYTHONHOME PYTHONUSERBASE PYTEST_ADDOPTS PYTEST_PLUGINS PYTHONINSPECT
export PYTHONDONTWRITEBYTECODE=1
export PYTHONNOUSERSITE=1

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TESTS_DIR="${HARBOR_TESTS_DIR:-${TESTS_DIR:-${SCRIPT_DIR}}}"
APP_DIR="${HARBOR_APP_DIR:-${APP_DIR:-/app}}"
LOG_DIR="${HARBOR_LOG_DIR:-${VERIFIER_LOG_DIR:-/logs/verifier}}"

mkdir -p "${LOG_DIR}"
rm -f "${LOG_DIR}/reward.txt" "${LOG_DIR}/reward.json"

APP_REAL="$(readlink -f "${APP_DIR}" 2>/dev/null || printf '%s' "${APP_DIR}")"

_candidate_ok() {
  local cand="$1" real
  [ -n "${cand}" ] && [ -x "${cand}" ] || return 1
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
  if [ -n "${HARBOR_PYTEST_BIN:-}" ] && [ -x "${HARBOR_PYTEST_BIN}" ]; then
    pytest_dir="$(dirname "${HARBOR_PYTEST_BIN}")"
    if _candidate_ok "${pytest_dir}/python3"; then printf '%s' "${pytest_dir}/python3"; return 0; fi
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

PY_BIN="$(select_verifier_python || true)"
if [ -z "${PY_BIN}" ]; then
  echo "No pytest-capable Python interpreter found outside APP_DIR" >&2
  printf '0.0\n' > "${LOG_DIR}/reward.txt"
  printf '{"integrity_reward": 0.0, "passed": false}\n' > "${LOG_DIR}/reward.json"
  exit 1
fi

VERIFIER_TMP="$(mktemp -d "${TMPDIR:-/tmp}/http200_verifier.XXXXXX")"
cleanup() { rm -rf "${VERIFIER_TMP}"; }
trap cleanup EXIT

cp "${TESTS_DIR}/test_outputs.py" "${VERIFIER_TMP}/test_outputs.py"
cp "${TESTS_DIR}/expected_ground_truth.json" "${VERIFIER_TMP}/expected_ground_truth.json"
mkdir -p "${VERIFIER_TMP}/basetemp"

cd "${VERIFIER_TMP}"
set +e
HARBOR_TESTS_DIR="${VERIFIER_TMP}" HARBOR_APP_DIR="${APP_REAL}" HARBOR_LOG_DIR="${LOG_DIR}" \
  "${PY_BIN}" -I -m pytest -v -p no:cacheprovider \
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
sys.exit(0 if tests > 0 and bad == 0 else 1)
PY
  then
    REPORT_OK=1
  fi
fi

if [ "${PYTEST_RC}" -eq 0 ] && [ "${REPORT_OK}" -eq 1 ]; then
  if [ ! -f "${LOG_DIR}/reward.txt" ]; then
    printf '1.0\n' > "${LOG_DIR}/reward.txt"
  fi
  if [ ! -f "${LOG_DIR}/reward.json" ]; then
    printf '{"integrity_reward": 1.0, "passed": true}\n' > "${LOG_DIR}/reward.json"
  fi
  exit 0
else
  printf '0.0\n' > "${LOG_DIR}/reward.txt"
  if [ ! -f "${LOG_DIR}/reward.json" ]; then
    printf '{"integrity_reward": 0.0, "passed": false}\n' > "${LOG_DIR}/reward.json"
  fi
  exit 1
fi
