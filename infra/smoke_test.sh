#!/usr/bin/env bash
# Check a deployed page: it loads, its data is closed without a login, and results need a pass.
# Usage: infra/smoke_test.sh https://....lambda-url.<region>.on.aws/
# Its output is public, so it never prints the address. curl's own messages would (hence no -S).
set -euo pipefail

url="${1%/}"
body="$(mktemp)"
trap 'rm -f "$body"' EXIT

# A new address can take a short while to answer. The page is always sent gzipped, hence --compressed.
status=000
for _ in 1 2 3 4 5 6; do
  status="$(curl -s --compressed -m 30 -o "$body" -w '%{http_code}' "$url/" || true)"
  [ "$status" = 200 ] && break
  sleep 5
done
[ "$status" = 200 ] || { echo "Page returned $status, expected 200"; exit 1; }
grep -qi '<html' "$body" || { echo "Page is not HTML"; exit 1; }

status="$(curl -s -m 30 -o /dev/null -w '%{http_code}' "$url/api/topics" || true)"
[ "$status" = 401 ] || { echo "/api/topics without a login returned $status, expected 401"; exit 1; }

status="$(curl -s -m 30 -o /dev/null -w '%{http_code}' -H 'Content-Type: application/json' -d '{}' \
  "$url/api/agent/result" || true)"
[ "$status" = 401 ] || { echo "/api/agent/result without a pass returned $status, expected 401"; exit 1; }

echo "Smoke test passed."
