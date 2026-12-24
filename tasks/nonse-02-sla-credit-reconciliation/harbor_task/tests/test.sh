#!/usr/bin/env bash
set -euo pipefail

# Only the complete isolated suite can award credit. Exit 2 denotes a harness error.
EXPECTED_TESTS=49
export PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
unset PYTHONPATH PYTHONSTARTUP PYTHONUSERBASE PYTHONHOME PYTEST_ADDOPTS PYTEST_PLUGINS PYTHONINSPECT
export PYTHONNOUSERSITE=1
export PYTHONDONTWRITEBYTECODE=1

APP_DIR="${APP_DIR:-/app}"
LOGS_DIR="${LOGS_DIR:-${VERIFIER_LOG_DIR:-/logs/verifier}}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"

mkdir -p "${LOGS_DIR}"

rm -f "$LOGS_DIR/reward.json" "$LOGS_DIR/reward.txt"
printf '0\n' > "$LOGS_DIR/reward.txt"

infrastructure_error() {
  echo "VERIFIER ERROR: $1" >&2
  exit 2
}

reject() {
  echo "REJECTED: $1" >&2
  exit 1
}

if [ -L "${APP_DIR}" ]; then
  reject "APP_DIR is a symlink: ${APP_DIR}"
fi
if [ ! -d "${APP_DIR}" ]; then
  reject "APP_DIR is not a directory: ${APP_DIR}"
fi
APP_REAL="$(cd "${APP_DIR}" && pwd -P)"

SCAN_PY=""
for cand in /usr/local/bin/python3 /usr/bin/python3; do
  if [ -x "${cand}" ]; then SCAN_PY="${cand}"; break; fi
done
[ -n "${SCAN_PY}" ] || infrastructure_error "no system python3 for symlink scan"

if ! "${SCAN_PY}" -I -S - "${APP_REAL}" <<'PY'
import os, sys
root = sys.argv[1]
bad = []
for d, dirs, files in os.walk(root):
    for n in dirs + files:
        p = os.path.join(d, n)
        if os.path.islink(p):
            bad.append(os.path.relpath(p, root))
if bad:
    print("symlinks inside APP_DIR: " + ", ".join(sorted(bad)), file=sys.stderr)
    sys.exit(1)
PY
then
  reject "symlink found inside APP_DIR"
fi

# A workspace conftest.py is ignored by --noconftest and the private root.
for hook in sitecustomize.py usercustomize.py pytest.py pytest.ini pyproject.toml setup.cfg tox.ini; do
  if [ -e "${APP_REAL}/${hook}" ] || [ -L "${APP_REAL}/${hook}" ]; then
    reject "planted interpreter or pytest hook in APP_DIR: ${hook}"
  fi
done

_candidate_ok() {
  local cand="$1"
  [ -n "${cand}" ] && [ -x "${cand}" ] || return 1
  case "${cand}" in
    /*) ;;
    *) return 1 ;;
  esac
  local real
  real="$(readlink -f "${cand}" 2>/dev/null || printf '%s' "${cand}")"
  case "${real}" in
    "${APP_REAL}"|"${APP_REAL}"/*) return 1 ;;
  esac
  env -u PYTHONPATH -u PYTHONSTARTUP -u PYTHONHOME -u PYTHONUSERBASE -u PYTEST_ADDOPTS -u PYTEST_PLUGINS \
    "${cand}" -I -c 'import pytest' >/dev/null 2>&1
}

select_verifier_python() {
  local cand
  if [ -n "${VERIFIER_PYTHON:-}" ] && _candidate_ok "${VERIFIER_PYTHON}"; then
    printf '%s' "${VERIFIER_PYTHON}"; return 0
  fi
  for cand in /usr/local/bin/python3 /usr/bin/python3; do
    if _candidate_ok "${cand}"; then printf '%s' "${cand}"; return 0; fi
  done
  return 1
}

PY_BIN="$(select_verifier_python || true)"
if [ -z "${PY_BIN}" ]; then
  infrastructure_error "no trusted pytest-capable Python interpreter found outside APP_DIR"
fi

VERIFIER_TMP="$(mktemp -d)"
trap 'rm -rf "${VERIFIER_TMP}"' EXIT
cp "${SCRIPT_DIR}/test_outputs.py" "${VERIFIER_TMP}/test_outputs.py"

cd "${VERIFIER_TMP}"
set +e
MERIDIAN_APP_DIR="${APP_REAL}" "${PY_BIN}" -I -m pytest -v -p no:cacheprovider \
  -c /dev/null --noconftest --rootdir="${VERIFIER_TMP}" \
  --basetemp="${VERIFIER_TMP}/basetemp" \
  --junitxml="${VERIFIER_TMP}/report.xml" \
  "${VERIFIER_TMP}/test_outputs.py"
PYTEST_RC=$?
set -e

if [ "$PYTEST_RC" -gt 1 ] || [ ! -s "$VERIFIER_TMP/report.xml" ]; then
  infrastructure_error "pytest failed to run (exit $PYTEST_RC)"
fi

if ! "$PY_BIN" -I -S - "$VERIFIER_TMP/report.xml" "$EXPECTED_TESTS" "$PYTEST_RC" <<'PY'
import sys
import xml.etree.ElementTree as ET

root = ET.parse(sys.argv[1]).getroot()
expected, rc = map(int, sys.argv[2:])
suites = list(root.iter("testsuite"))
tests = sum(int(s.attrib["tests"]) for s in suites)
cases = list(root.iter("testcase"))
bad = sum(int(s.attrib[k]) for s in suites for k in ("failures", "errors", "skipped"))
print(f"JUNIT tests={tests} expected={expected} bad={bad}")
if tests != expected or len(cases) != expected or (rc == 0 and bad):
    sys.exit(1)
PY
then
  infrastructure_error "invalid or incomplete JUnit report"
fi

[ "$PYTEST_RC" -eq 0 ] || reject "submission failed verification"
printf '1\n' > "$LOGS_DIR/reward.txt"
