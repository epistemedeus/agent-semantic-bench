#!/usr/bin/env bash
# Hardened Harbor 1.4 verifier for nonse-02-sla-credit-reconciliation.
# Anti-reward-hacking invariants:
#   1. Candidate APP_DIR is NEVER exported into the verifier PYTHONPATH.
#   2. PYTHONPATH, PYTHONSTARTUP, PYTHONUSERBASE, PYTHONHOME, PYTEST_ADDOPTS,
#      PYTEST_PLUGINS are unset; python runs isolated (-I).
#   3. A symlinked APP_DIR, or ANY symlink inside APP_DIR, is rejected
#      (scan performed by python3 -I -S).
#   4. pytest runs from a private mktemp -d with -c /dev/null --noconftest
#      -p no:cacheprovider, and receives the candidate location only through
#      MERIDIAN_APP_DIR.
#   5. The private JUnit XML is cross-checked under python3 -I -S
#      (tests >= 25, 0 failures, 0 errors, 0 skipped) before reward 1.0.
set -uo pipefail

export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
unset PYTHONPATH PYTHONSTARTUP PYTHONUSERBASE PYTHONHOME PYTEST_ADDOPTS PYTEST_PLUGINS PYTHONINSPECT
export PYTHONNOUSERSITE=1
export PYTHONDONTWRITEBYTECODE=1

APP_DIR="${APP_DIR:-/app}"
LOGS_DIR="${LOGS_DIR:-${VERIFIER_LOG_DIR:-/logs/verifier}}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

mkdir -p "${LOGS_DIR}"

write_reward() {
  rm -f "${LOGS_DIR}/reward.txt" "${LOGS_DIR}/reward.json"
  printf '%s\n' "$1" > "${LOGS_DIR}/reward.txt"
  if [ "$1" = "1.0" ]; then
    printf '{"reward": 1.0, "passed": true}\n' > "${LOGS_DIR}/reward.json"
  else
    printf '{"reward": 0.0, "passed": false}\n' > "${LOGS_DIR}/reward.json"
  fi
  echo "REWARD=$1"
}

fail_zero() {
  echo "$1" >&2
  write_reward 0.0
  exit 1
}

# Pick a trusted python outside APP_DIR that can import pytest.
PY_BIN=""
for cand in "${VERIFIER_PYTHON:-}" /workspace/plan39-20261224/06-datavendor-tasks/task-a-oauth-mcp-debug/.venv/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
  [ -n "${cand}" ] && [ -x "${cand}" ] || continue
  case "${cand}" in /*) ;; *) continue ;; esac
  real="$(readlink -f "${cand}" 2>/dev/null || printf '%s' "${cand}")"
  app_real_pre="$(readlink -f "${APP_DIR}" 2>/dev/null || printf '%s' "${APP_DIR}")"
  case "${real}" in "${app_real_pre}"|"${app_real_pre}"/*) continue ;; esac
  if env -u PYTHONPATH "${cand}" -I -c 'import pytest' >/dev/null 2>&1; then PY_BIN="${cand}"; break; fi
done
[ -n "${PY_BIN}" ] || fail_zero "No trusted pytest-capable Python interpreter found outside APP_DIR"

# Symlink scan with isolated stdlib python.
if ! "${PY_BIN}" -I -S - "${APP_DIR}" <<'PY'
import os
import sys

app = sys.argv[1]
if not os.path.lexists(app):
    print("APP_DIR does not exist: %s" % app, file=sys.stderr)
    sys.exit(1)
if os.path.islink(app):
    print("APP_DIR is a symlink: %s" % app, file=sys.stderr)
    sys.exit(1)
if not os.path.isdir(app):
    print("APP_DIR is not a directory: %s" % app, file=sys.stderr)
    sys.exit(1)
bad = []
for base, dirs, files in os.walk(app, followlinks=False):
    for name in dirs + files:
        p = os.path.join(base, name)
        if os.path.islink(p):
            bad.append(os.path.relpath(p, app))
if bad:
    print("Rejected symlink(s) inside APP_DIR: %s" % ", ".join(sorted(bad)), file=sys.stderr)
    sys.exit(1)
out = os.path.join(app, "output", "sla_credit_reconciliation_2026-10.json")
if os.path.lexists(out) and not os.path.isfile(out):
    print("Output path is not a regular file", file=sys.stderr)
    sys.exit(1)
sys.exit(0)
PY
then
  fail_zero "APP_DIR failed symlink or layout checks"
fi

APP_REAL="$(cd "${APP_DIR}" && pwd -P)"

VERIFIER_TMP="$(mktemp -d)"
trap 'rm -rf "${VERIFIER_TMP}"' EXIT
cp "${SCRIPT_DIR}/test_outputs.py" "${VERIFIER_TMP}/test_outputs.py"

cd "${VERIFIER_TMP}"
MERIDIAN_APP_DIR="${APP_REAL}" "${PY_BIN}" -I -m pytest -v -p no:cacheprovider \
  -c /dev/null --noconftest --rootdir="${VERIFIER_TMP}" \
  --basetemp="${VERIFIER_TMP}/basetemp" \
  --junitxml="${VERIFIER_TMP}/report.xml" \
  "${VERIFIER_TMP}/test_outputs.py"
PYTEST_RC=$?

REPORT_OK=0
if [ -f "${VERIFIER_TMP}/report.xml" ]; then
  if "${PY_BIN}" -I -S - "${VERIFIER_TMP}/report.xml" <<'PY'
import sys
import xml.etree.ElementTree as ET

root = ET.parse(sys.argv[1]).getroot()
suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
tests = sum(int(s.get("tests", "0")) for s in suites)
failures = sum(int(s.get("failures", "0")) for s in suites)
errors = sum(int(s.get("errors", "0")) for s in suites)
skipped = sum(int(s.get("skipped", "0")) for s in suites)
passed = tests - failures - errors - skipped
print("JUNIT tests=%d passed=%d failures=%d errors=%d skipped=%d pass_ratio=%.4f"
      % (tests, passed, failures, errors, skipped, (passed / tests) if tests else 0.0))
sys.exit(0 if tests >= 25 and failures == 0 and errors == 0 and skipped == 0 else 1)
PY
  then
    REPORT_OK=1
  fi
fi

if [ "${PYTEST_RC}" -eq 0 ] && [ "${REPORT_OK}" -eq 1 ]; then
  write_reward 1.0
  exit 0
fi
write_reward 0.0
exit 1
