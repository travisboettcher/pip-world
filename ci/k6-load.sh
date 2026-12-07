#!/bin/sh
# Gate 3's load test (ci/k6-load.js) from Grafana's k6 image on the running stack's network. The summary (k6-summary.json) lands in
# $K6_OUT; k6 exits non-zero when a threshold fails. LOAD_* variables pass through (ci/k6-load.js lists them; k6 itself reads K6_*).
# Full size in CI only.
set -eu
out=${K6_OUT:-$PWD/k6-reports}
mkdir -p "$out"
env | grep '^LOAD_' > "$out/.env" || true
exec docker run --rm --network "${PIPCI_NETWORK:-pipci3_default}" --user "$(id -u):$(id -g)" --env-file "$out/.env" \
  -v "$PWD/ci/k6-load.js:/scripts/k6-load.js:ro" -v "$out:/out" \
  grafana/k6:2.4.0 run --quiet --summary-export /out/k6-summary.json /scripts/k6-load.js
