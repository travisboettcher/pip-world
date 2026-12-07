#!/bin/sh
# Gate 3's ZAP full scan (docs/AUDIT-test-lattice.md): the spider, then the active scan, which attacks what the spider found and the
# API the app's schema describes (ci/zap-hooks.py) with injection, traversal, header and parameter tampering, against the running
# two-world stack, from a container on its network. Any alert ci/zap-full-rules.tsv doesn't IGNORE fails it (no -I). Time-boxed: the
# spider for 2 minutes, the active scan for 6, each rule for 1.
# The reports land in $ZAP_OUT.
#   ci/zap-full-scan.sh http://engine:8000/ui/ owner-full
#   ci/zap-full-scan.sh http://public.pipci.test:8000/ui/ public-full
set -eu
url=$1
name=$2
out=${ZAP_OUT:-$PWD/zap-reports}
mkdir -p "$out"
chmod 777 "$out"                       # ZAP runs as its own user
exec docker run --rm --network "${PIPCI_NETWORK:-pipci3_default}" \
  -v "$out:/zap/wrk:rw" -v "$PWD/ci/zap-full-rules.tsv:/zap/wrk/zap-full-rules.tsv:ro" -v "$PWD/ci/zap-hooks.py:/zap/wrk/zap-hooks.py:ro" \
  -v "$PWD/tests/fixtures/openapi.json:/zap/wrk/openapi.json:ro" \
  zaproxy/zap-stable:2.17.0 zap-full-scan.py -t "$url" -c zap-full-rules.tsv --hook=/zap/wrk/zap-hooks.py -m 2 -T 10 \
  -z "-config scanner.maxScanDurationInMins=6 -config scanner.maxRuleDurationInMins=1 -config connection.timeoutInSecs=20" \
  -r "$name.html" -J "$name.json"
