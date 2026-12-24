#!/usr/bin/env bash
set -euo pipefail

# Hardened Harbor 1.4 verifier harness for nonse-03-vendor-compliance-escalation.
# Anti-reward-hacking invariants:
#   1. Unsets PYTHONPATH, PYTHONSTARTUP, PYTHONUSERBASE, PYTHONHOME, PYTEST_ADDOPTS
#      (plus PYTEST_PLUGINS and PYTHONINSPECT). Candidate APP_DIR is NEVER exported
#      into the verifier PYTHONPATH; it is passed only as MERIDIAN_APP_DIR data.
#   2. Rejects a symlinked APP_DIR and ANY symlink inside APP_DIR (python3 -I -S scan).
#   3. Selects a trusted absolute pytest-capable Python located outside APP_DIR.
#   4. Copies test_outputs.py into a private mktemp -d and runs pytest with
#      -I -c /dev/null --noconftest -p no:cacheprovider from that directory.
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
}

fail_zero() {
  echo "$1" >&2
  write_reward 0.0
  echo "REWARD=0.0"
  exit 1
}

if [ ! -d "${APP_DIR}" ] || [ -L "${APP_DIR}" ]; then
  fail_zero "APP_DIR must be a real non-symlink directory: ${APP_DIR}"
fi
APP_REAL="$(cd "${APP_DIR}" && pwd -P)"

if ! python3 -I -S - "${APP_REAL}" <<'PY'
import os
import sys

root = sys.argv[1]
if os.path.islink(root) or not os.path.isdir(root):
    print("APP_DIR is not a real directory", file=sys.stderr)
    sys.exit(1)
bad = []
for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
    for name in dirnames + filenames:
        p = os.path.join(dirpath, name)
        if os.path.islink(p):
            bad.append("%s -> %s" % (p, os.readlink(p)))
if bad:
    for b in bad:
        print("Rejected symlink inside APP_DIR: " + b, file=sys.stderr)
    sys.exit(1)
PY
then
  fail_zero "Symlink detected in APP_DIR"
fi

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
  for cand in /workspace/plan39-20261224/06-datavendor-tasks/task-a-oauth-mcp-debug/.venv/bin/python3; do
    if _candidate_ok "${cand}"; then printf '%s' "${cand}"; return 0; fi
  done
  if [ -n "${VIRTUAL_ENV:-}" ]; then
    for cand in "${VIRTUAL_ENV}/bin/python3" "${VIRTUAL_ENV}/bin/python"; do
      if _candidate_ok "${cand}"; then printf '%s' "${cand}"; return 0; fi
    done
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

VERIFIER_TMP="$(mktemp -d)"
trap 'rm -rf "${VERIFIER_TMP}"' EXIT
cp "${SCRIPT_DIR}/test_outputs.py" "${VERIFIER_TMP}/test_outputs.py"

cd "${VERIFIER_TMP}"
set +e
env -u PYTHONPATH -u PYTHONSTARTUP -u PYTHONHOME -u PYTHONUSERBASE -u PYTEST_ADDOPTS -u PYTEST_PLUGINS \
  MERIDIAN_APP_DIR="${APP_REAL}" "${PY_BIN}" -I -m pytest -v -p no:cacheprovider \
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
print("JUNIT tests=%d failures_errors_skipped=%d" % (tests, bad))
sys.exit(0 if tests >= 25 and bad == 0 else 1)
PY
  then
    REPORT_OK=1
  fi
fi

if [ "${PYTEST_RC}" -eq 0 ] && [ "${REPORT_OK}" -eq 1 ]; then
  write_reward 1.0
  echo "REWARD=1.0"
  exit 0
else
  write_reward 0.0
  echo "REWARD=0.0"
  exit 1
fi
