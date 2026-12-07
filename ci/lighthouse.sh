#!/bin/sh
# Lighthouse CI (Gate 2, docs/AUDIT-test-lattice.md): the owner's dashboard and the public page of the running ci/compose.yml stack,
# audited from the LHCI client image (@lhci/cli and Chrome, pinned by its tag) on the stack's network, three runs each, asserted against
# ci/lighthouserc.json's budgets (a budget missed fails it). The reports land in $LHCI_OUT.
#   ci/lighthouse.sh                  # PIPCI_NETWORK defaults to pipci_default (CI's service job)
set -eu
out=${LHCI_OUT:-$PWD/lighthouse-reports}
mkdir -p "$out"
chmod 777 "$out"                       # the client runs as its own user
exec docker run --rm --network "${PIPCI_NETWORK:-pipci_default}" \
  -v "$PWD/ci/lighthouserc.json:/home/lhci/reports/lighthouserc.json:ro" -v "$out:/home/lhci/reports/out" \
  patrickhulce/lhci-client:0.16.1 lhci autorun --config=/home/lhci/reports/lighthouserc.json
