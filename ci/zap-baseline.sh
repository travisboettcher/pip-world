#!/bin/sh
# The ZAP baseline scan (passive: it spiders and reads responses, it attacks nothing) of the running ci/compose.yml stack, from a
# container on the stack's network. Any alert ci/zap-rules.tsv doesn't IGNORE fails it (no -I). The reports land in $ZAP_OUT.
#   ci/zap-baseline.sh http://engine:8000/ui/ owner
#   ci/zap-baseline.sh http://public.pipci.test:8000/ui/ public
set -eu
url=$1
name=$2
out=${ZAP_OUT:-$PWD/zap-reports}
mkdir -p "$out"
chmod 777 "$out"                       # ZAP runs as its own user
exec docker run --rm --network "${PIPCI_NETWORK:-pipci_default}" \
  -v "$out:/zap/wrk:rw" -v "$PWD/ci/zap-rules.tsv:/zap/wrk/zap-rules.tsv:ro" \
  zaproxy/zap-stable:2.17.0 zap-baseline.py -t "$url" -c zap-rules.tsv -r "$name.html" -J "$name.json"
