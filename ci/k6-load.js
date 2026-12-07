// Gate 3's load test (docs/AUDIT-test-lattice.md), run by ci/k6-load.sh in CI only (the gate3 workflow): modest on purpose, for what one
// host serves today, against Pip's world in the two-world stack (ci/compose.gate3.yml).
//   - visitors: VUS public visitors (50) for DURATION (60 s), each loading the page (/ui/) and its state (/state) about once a second;
//   - streams: STREAMS (5) public visitors holding the live event stream (/stream) open STREAM_SECONDS (15 s) at a time;
//   - health: the owner's /healthz once a second, as a monitor reads it.
// Thresholds: under 1% of page and health requests fail, every stream stays open until the visitor lets go, and the page's p95 stays
// under P95_MS (the gate3 workflow sets it from measured runs; docs/AUDIT-test-lattice.md says how). Locally, a short, low run only
// (this is a shared host):  LOAD_VUS=5 LOAD_DURATION=10s LOAD_STREAM_SECONDS=5 ci/k6-load.sh
import http from 'k6/http';
import { check, sleep } from 'k6';
import { Rate } from 'k6/metrics';

const OWNER = __ENV.LOAD_OWNER || 'http://engine:8000';
const PUBLIC = __ENV.LOAD_PUBLIC || 'http://public.pipci.test:8000';
const VUS = Number(__ENV.LOAD_VUS || 50);
const STREAMS = Number(__ENV.LOAD_STREAMS || 5);
const DURATION = __ENV.LOAD_DURATION || '60s';
const STREAM_SECONDS = Number(__ENV.LOAD_STREAM_SECONDS || 15);
const P95_MS = Number(__ENV.LOAD_P95_MS || 500);

const streamHeld = new Rate('stream_held');

export const options = {
  scenarios: {
    visitors: { executor: 'constant-vus', exec: 'visitor', vus: VUS, duration: DURATION },
    streams: { executor: 'constant-vus', exec: 'stream', vus: STREAMS, duration: DURATION, gracefulStop: `${STREAM_SECONDS + 5}s` },
    health: { executor: 'constant-arrival-rate', exec: 'health', rate: 1, timeUnit: '1s', duration: DURATION, preAllocatedVUs: 2 },
  },
  thresholds: {
    'http_req_failed{kind:page}': ['rate<0.01'],
    'http_req_failed{kind:health}': ['rate<0.01'],
    'http_req_duration{kind:page}': [`p(95)<${P95_MS}`],
    stream_held: ['rate>0.99'],
    checks: ['rate>0.99'],
  },
  summaryTrendStats: ['avg', 'med', 'p(90)', 'p(95)', 'p(99)', 'max'],
};

export function visitor() {
  const page = http.get(`${PUBLIC}/ui/`, { tags: { kind: 'page', name: 'public /ui/' } });
  const state = http.get(`${PUBLIC}/state`, { tags: { kind: 'page', name: 'public /state' } });
  check(page, { 'the page loads': (r) => r.status === 200 && r.body.includes('dashboard.js') });
  check(state, { 'the state names the agent': (r) => r.status === 200 && !!r.json('identity.name') });
  sleep(0.5 + Math.random());
}

// k6 has no event-stream client: a GET that the server keeps open until the timeout is a stream that held. Its timeout is the visitor
// letting go (k6 reports it as a failed request, so streams are kept out of the page's error rate and judged by stream_held instead).
export function stream() {
  const r = http.get(`${PUBLIC}/stream`, { timeout: `${STREAM_SECONDS}s`, tags: { kind: 'stream', name: 'public /stream' } });
  streamHeld.add(r.error_code === 1050 || r.status === 200);       // 1050: the request timed out, i.e. the stream was still open
}

export function health() {
  const r = http.get(`${OWNER}/healthz`, { tags: { kind: 'health', name: 'owner /healthz' } });
  check(r, { 'the owner sees /healthz ok': (res) => res.status === 200 && res.json('ok') === true });
}
