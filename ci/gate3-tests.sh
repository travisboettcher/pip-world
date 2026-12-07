#!/bin/sh
# Gate 3's tests against the running two-world stack: the browser tests (tests/test_e2e.py, tests/test_staged_axe.py: `pytest -m e2e`),
# or, with GATE3_MARK=verify and GATE3_LOGS (a file in $GATE3_OUT), the logs and metrics check after the other cells (test_stack_logs.py),
# on ci/compose.yml + ci/compose.gate3.yml, from Microsoft's Playwright image on the stack's network: its Chromium has every library it
# needs, and it reaches each world by its name on the network, as the owner and by its public host. Runs as the calling user, so what it
# writes ($GATE3_OUT: the JUnit report, traces of failures, the refusals the tests made) is theirs. Extra arguments go to pytest.
#   ci/gate3-tests.sh                 # GATE3_NETWORK defaults to pipci3_default
set -eu
out=${GATE3_OUT:-$PWD/gate3-reports}
cache=${GATE3_PIP_CACHE:-$out/.pip-cache}
mkdir -p "$out" "$cache"
exec docker run --rm --network "${GATE3_NETWORK:-pipci3_default}" --user "$(id -u):$(id -g)" \
  -v "$PWD:/src:ro" -v "$out:/out" -v "$cache:/pip-cache" -w /src \
  -e HOME=/tmp -e PIP_CACHE_DIR=/pip-cache -e PYTHONDONTWRITEBYTECODE=1 -e GATE3_OUT=/out -e GATE3_LOGS="${GATE3_LOGS:+/out/$(basename "$GATE3_LOGS")}" -e GATE3_MARK="${GATE3_MARK:-e2e}" \
  -e GATE3_PIP_OWNER=http://engine:8000 -e GATE3_PIP_PUBLIC=http://public.pipci.test:8000 \
  -e GATE3_ASHFALL_OWNER=http://ashfall-engine:8000 -e GATE3_ASHFALL_PUBLIC=http://public-ashfall.pipci.test:8000 \
  mcr.microsoft.com/playwright/python:v1.65.3-noble sh -c '
    pip install --quiet --user --break-system-packages --no-warn-script-location --require-hashes -r requirements-dev.lock &&
    python -m pytest -q -p no:cacheprovider -m "$GATE3_MARK" --junitxml="/out/junit-$GATE3_MARK.xml" "$@"' gate3 "$@"
