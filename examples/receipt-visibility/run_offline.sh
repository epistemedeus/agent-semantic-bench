#!/usr/bin/env bash
# Usage: bash run_offline.sh /path/to/cloud/apps/x402
set -euo pipefail
src=${1:?Provide the apps/x402 directory at f074ac8da698b9b10cb711fb9c1afc9eedb68f73}
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
cp "$(dirname "$0")/statement_404_test.go" "$tmp/"
# Keep the HTTP status reader and reconciliation intact. Omit an unused import.
sed -n '1,5p;7,202p' "$src/reconcile_facilitator.go" > "$tmp/statement.go"
# Retain only the two store methods, statuses and fields used here.
sed -n '1p;1a\
import "context"
26p;28p;30,32p;137,138p;141,142p;146p;148,149p;155p;191p;195p;197,198p' "$src/facilitator.go" > "$tmp/types.go"
cd "$tmp"
check_file() {
    local result
    if command -v sha256sum >/dev/null; then
        result=$(sha256sum "$1")
    else
        result=$(shasum -a 256 "$1")
    fi
    if [[ ${result%% *} != "$2" ]]; then
        echo "Unexpected $1 extract. Use PR 479 at f074ac8da698b9b10cb711fb9c1afc9eedb68f73 with LF endings." >&2
        exit 1
    fi
}
check_file statement.go 682f6579abf2f72b0d541dcef99b06dbe5bb54e9aabafd7223caa6293e9cd350
check_file types.go 4ede0c7d518e8523a5c4c7bc055fac0b91b2b510d722d82a3d72fc6a770e2878
export GOENV=off GOFLAGS='' GOWORK=off GOTOOLCHAIN=local GOPROXY=off GOSUMDB=off CGO_ENABLED=0
go test -count=1 -v -run '^TestProviderStatement404$' statement.go types.go statement_404_test.go
