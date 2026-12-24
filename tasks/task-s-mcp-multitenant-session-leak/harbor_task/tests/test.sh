#!/usr/bin/env bash
set -euo pipefail
umask 077

EXPECTED=67
app="${APP_DIR:-/app}"
logs="${VERIFIER_LOG_DIR:-/logs/verifier}"
here="$(cd "$(dirname "$0")" && pwd -P)"
mkdir -p "$logs"
logs="$(cd "$logs" && pwd -P)"
rm -f "$logs/reward.json" "$logs/reward.txt"
printf '0.0\n' > "$logs/reward.txt"

infra() { echo "Verifier infrastructure error: $*" >&2; exit 2; }
[[ -d "$app" && ! -L "${app%/}" ]] || infra "invalid application directory"
app="$(cd "$app" && pwd -P)"
unset PYTHONPATH PYTHONHOME PYTHONSTARTUP PYTHONUSERBASE PYTHONINSPECT PYTEST_ADDOPTS PYTEST_PLUGINS
export PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cd "$work"

# Never run pytest inside the submission or use its interpreter/plugins.
python=""
for exe in "${VERIFIER_PYTHON:-}" /usr/local/bin/python3 /usr/bin/python3 "${VIRTUAL_ENV:-}/bin/python3"; do
    [[ "$exe" = /* && -x "$exe" ]] || continue
    case "$exe" in "$app"/*) continue ;; esac
    case "$(readlink -f "$exe" 2>/dev/null || echo "$exe")" in "$app"/*) continue ;; esac
    if "$exe" -IB -m pytest --version >/dev/null 2>&1; then
        python="$exe"
        break
    fi
done
[[ -n "$python" ]] || infra "no trusted Python with pytest"
"$python" -ISB - "$app" <<'PY' || exit 2
from pathlib import Path
import os, sys
for directory, dirs, files in os.walk(sys.argv[1], onerror=sys.exit):
    for name in dirs + files:
        p = Path(directory, name)
        if p.is_symlink() or not (p.is_dir() or p.is_file()):
            sys.exit(f"Rejected non-regular submission entry: {p}")
PY

cp "$here/test_outputs.py" .
rc=0
APP_DIR="$app" "$python" -IB -m pytest -q --tb=short -p no:cacheprovider \
    -c /dev/null --noconftest --rootdir="$work" --basetemp="$work/tmp" \
    --junitxml="$work/report.xml" test_outputs.py || rc=$?
[[ -f report.xml && "$rc" -le 1 ]] || infra "pytest failed to run (exit $rc)"
"$python" -ISB - "$EXPECTED" "$rc" <<'PY' || infra "invalid or incomplete test run"
import sys
from xml.etree import ElementTree
root = ElementTree.parse("report.xml").getroot()
suites = list(root.iter("testsuite"))
cases = list(root.iter("testcase"))
expected = int(sys.argv[1])
counts = {key: sum(int(s.attrib[key]) for s in suites)
          for key in ("tests", "errors", "skipped", "failures")}
print(f"Expected {expected} tests, observed {counts}", flush=True)
if (counts["tests"] != expected or len(cases) != expected
        or len({(c.get("classname"), c.get("name")) for c in cases}) != expected
        or bool(counts["failures"]) != bool(int(sys.argv[2]))
        or counts["errors"] or counts["skipped"]
        or any(c.find("skipped") is not None or c.find("error") is not None for c in cases)
        or counts["failures"] != sum(c.find("failure") is not None for c in cases)):
    sys.exit(2)
PY
if [[ "$rc" != 0 ]]; then
    echo "Submission failed behavioral checks" >&2
    exit 1
fi
printf '1.0\n' > "$logs/reward.txt"
