#!/usr/bin/env bash
# Hardened Harbor 1.4 verifier entry point for api-mcp-semantic-breaking-diff.
set -uo pipefail

unset PYTHONPATH PYTHONSTARTUP PYTHONHOME PYTHONUSERBASE PYTEST_ADDOPTS PYTEST_PLUGINS PYTHONINSPECT
export PYTHONDONTWRITEBYTECODE=1
export PYTHONNOUSERSITE=1

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VERIFIER_LOG_DIR="${VERIFIER_LOG_DIR:-/logs/verifier}"
TESTS_DIR="${TESTS_DIR:-${SCRIPT_DIR}}"
APP_DIR="${APP_DIR:-/app}"
OUTPUT_PATH="${OUTPUT_PATH:-${APP_DIR}/output/migration_impact.json}"

mkdir -p "${VERIFIER_LOG_DIR}"
rm -f "${VERIFIER_LOG_DIR}/reward.txt" "${VERIFIER_LOG_DIR}/reward.json"

fail_zero() {
  echo "VERIFIER_REJECTED: $1" >&2
  printf '0.0\n' > "${VERIFIER_LOG_DIR}/reward.txt"
  printf '{"reward": 0.0, "passed": false, "reason": "%s"}\n' "$1" > "${VERIFIER_LOG_DIR}/reward.json"
  exit 1
}

if [ -L "${APP_DIR}" ]; then fail_zero "APP_DIR must not be a symlink"; fi
if [ ! -d "${APP_DIR}" ]; then fail_zero "APP_DIR does not exist"; fi
REAL_APP_DIR="$(readlink -f "${APP_DIR}")"

_candidate_ok() {
  local cand="$1" real
  [ -n "${cand}" ] && [ -x "${cand}" ] || return 1
  real="$(readlink -f "${cand}" 2>/dev/null)" || return 1
  [ -n "${real}" ] || return 1
  case "${real}" in
    "${REAL_APP_DIR}"|"${REAL_APP_DIR}"/*) return 1 ;;
  esac
  env -u PYTHONPATH -u PYTHONSTARTUP -u PYTHONHOME -u PYTHONUSERBASE -u PYTEST_ADDOPTS -u PYTEST_PLUGINS \
    "${cand}" -I -m pytest --version >/dev/null 2>&1
}

select_verifier_python() {
  local cand pytest_path pytest_dir shebang
  if [ -n "${VERIFIER_PYTHON:-}" ] && _candidate_ok "${VERIFIER_PYTHON}"; then
    printf '%s' "${VERIFIER_PYTHON}"; return 0
  fi
  if [ -n "${PYTHON_BIN:-}" ]; then
    cand="${PYTHON_BIN}"
    if [[ "${cand}" != /* ]]; then cand="$(command -v "${cand}" 2>/dev/null || true)"; fi
    if _candidate_ok "${cand}"; then printf '%s' "${cand}"; return 0; fi
    return 1
  fi
  if [ -n "${VIRTUAL_ENV:-}" ]; then
    for cand in "${VIRTUAL_ENV}/bin/python3" "${VIRTUAL_ENV}/bin/python"; do
      if _candidate_ok "${cand}"; then printf '%s' "${cand}"; return 0; fi
    done
  fi
  if pytest_path="$(command -v pytest 2>/dev/null)" && [ -n "${pytest_path}" ]; then
    pytest_dir="$(dirname "${pytest_path}")"
    if _candidate_ok "${pytest_dir}/python3"; then printf '%s' "${pytest_dir}/python3"; return 0; fi
  fi
  for cand in /usr/local/bin/python3 /usr/bin/python3; do
    if _candidate_ok "${cand}"; then printf '%s' "${cand}"; return 0; fi
  done
  return 1
}

PY_BIN="$(select_verifier_python || true)"
if [ -z "${PY_BIN}" ]; then
  fail_zero "No trusted pytest-capable Python interpreter found outside APP_DIR"
fi

if [ -L "${OUTPUT_PATH}" ]; then fail_zero "OUTPUT_PATH must not be a symlink"; fi
if [ -e "${OUTPUT_PATH}" ]; then
  REAL_OUT="$(readlink -f "${OUTPUT_PATH}")"
  case "${OUTPUT_PATH}" in
    "${APP_DIR}"/*)
      case "${REAL_OUT}" in
        "${REAL_APP_DIR}"/*) ;;
        *) fail_zero "OUTPUT_PATH resolves outside APP_DIR" ;;
      esac
      ;;
  esac
fi

VERIFIER_TMP="$(mktemp -d "${TMPDIR:-/tmp}/api_diff_verifier.XXXXXX")"
cleanup() { rm -rf "${VERIFIER_TMP}"; }
trap cleanup EXIT

cp "${TESTS_DIR}/test_outputs.py" "${VERIFIER_TMP}/test_outputs.py"
mkdir -p "${VERIFIER_TMP}/basetemp"

cd "${VERIFIER_TMP}"
set +e
OUTPUT_PATH="${OUTPUT_PATH}" "${PY_BIN}" -I -m pytest -v -p no:cacheprovider \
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
