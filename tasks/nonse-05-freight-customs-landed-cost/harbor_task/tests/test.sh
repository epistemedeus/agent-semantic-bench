#!/usr/bin/env bash
set -euo pipefail

# Hardened Harbor 1.4 verifier harness for nonse-05-freight-customs-landed-cost.
# Anti-reward-hacking invariants:
#   1. Unsets PYTHONPATH, PYTHONSTARTUP, PYTHONUSERBASE, PYTHONHOME, PYTEST_ADDOPTS,
#      PYTEST_PLUGINS. NEVER exports candidate APP_DIR into verifier PYTHONPATH.
#   2. Rejects a symlinked APP_DIR and ANY symlink inside APP_DIR (scanned with python3 -I -S).
#   3. Selects a trusted absolute pytest-capable Python located outside APP_DIR.
#   4. Copies test_outputs.py into a private mktemp -d and runs pytest with
#      -I -c /dev/null --noconftest -p no:cacheprovider, passing ENTERPRISE_APP_DIR.
#   5. Cross-checks the private JUnit XML under python3 -I -S
#      (tests >= 25, 0 failures, 0 errors, 0 skipped) before writing reward 1.0.

export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
unset PYTHONPATH PYTHONSTARTUP PYTHONUSERBASE PYTHONHOME PYTEST_ADDOPTS PYTEST_PLUGINS PYTHONINSPECT
export PYTHONNOUSERSITE=1
export PYTHONDONTWRITEBYTECODE=1

APP_DIR="${APP_DIR:-/app}"
LOGS_DIR="${LOGS_DIR:-${VERIFIER_LOG_DIR:-/logs/verifier}}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"

mkdir -p "${LOGS_DIR}"

write_reward() {
  rm -f "${LOGS_DIR}/reward.txt" "${LOGS_DIR}/reward.json"
  printf '%s\n' "$1" > "${LOGS_DIR}/reward.txt"
  if [ "$1" = "1.0" ]; then
    printf '{"reward": 1.0, "passed": true}\n' > "${LOGS_DIR}/reward.json"
  else
    printf '{"reward": 0.0, "passed": false}\n' > "${LOGS_DIR}/reward.json"
  fi
  printf 'REWARD=%s\n' "$1"
}

reject() {
  echo "REJECTED: $1" >&2
  write_reward 0.0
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
[ -n "${SCAN_PY}" ] || reject "no system python3 for symlink scan"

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

for hook in sitecustomize.py usercustomize.py conftest.py pytest.py pytest.ini pyproject.toml setup.cfg tox.ini; do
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
    "${cand}" -I -m pytest --version >/dev/null 2>&1
}

select_verifier_python() {
  local cand
  if [ -n "${VERIFIER_PYTHON:-}" ] && _candidate_ok "${VERIFIER_PYTHON}"; then
    printf '%s' "${VERIFIER_PYTHON}"; return 0
  fi
  for cand in /usr/local/bin/python3 /usr/bin/python3 /workspace/plan39-20261224/06-datavendor-tasks/task-a-oauth-mcp-debug/.venv/bin/python3; do
    if _candidate_ok "${cand}"; then printf '%s' "${cand}"; return 0; fi
  done
  return 1
}

PY_BIN="$(select_verifier_python || true)"
if [ -z "${PY_BIN}" ]; then
  reject "no trusted pytest-capable Python interpreter found outside APP_DIR"
fi

VERIFIER_TMP="$(mktemp -d)"
trap 'rm -rf "${VERIFIER_TMP}"' EXIT
cp "${SCRIPT_DIR}/test_outputs.py" "${VERIFIER_TMP}/test_outputs.py"

cd "${VERIFIER_TMP}"
set +e
ENTERPRISE_APP_DIR="${APP_REAL}" "${PY_BIN}" -I -m pytest -v -p no:cacheprovider \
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
print("JUNIT tests=%d bad=%d" % (tests, bad))
sys.exit(0 if tests >= 25 and bad == 0 else 1)
PY
  then
    REPORT_OK=1
  fi
fi

if [ "${PYTEST_RC}" -eq 0 ] && [ "${REPORT_OK}" -eq 1 ]; then
  write_reward 1.0
  exit 0
else
  write_reward 0.0
  exit 1
fi
