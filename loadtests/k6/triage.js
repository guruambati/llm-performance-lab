// k6 load test for the triage agent service.
//   k6 run -e BASE_URL=http://localhost:8080 --summary-export results/k6-summary.json loadtests/k6/triage.js
//
// Two scenarios: an open-model steady arrival rate (requests arrive whether or not the
// service keeps up, which is how a real alert queue behaves) and a burst afterwards.
// Thresholds make k6 exit non-zero if the budget is missed.
import http from 'k6/http';
import { check } from 'k6';
import { Trend } from 'k6/metrics';

const BASE = __ENV.BASE_URL || 'http://localhost:8080';
const agentSteps = new Trend('agent_tool_steps');

export const options = {
  summaryTrendStats: ['avg', 'min', 'med', 'max', 'p(90)', 'p(95)', 'p(99)'],
  scenarios: {
    steady: {
      executor: 'constant-arrival-rate',
      rate: 20, timeUnit: '1s', duration: '30s',
      preAllocatedVUs: 20, maxVUs: 60,
    },
    burst: {
      executor: 'ramping-arrival-rate',
      startTime: '30s', startRate: 20, timeUnit: '1s',
      preAllocatedVUs: 40, maxVUs: 120,
      stages: [
        { target: 60, duration: '10s' },
        { target: 60, duration: '10s' },
        { target: 10, duration: '5s' },
      ],
    },
  },
  thresholds: {
    'http_req_failed{expected:yes}': ['rate<0.01'],
    'http_req_duration{scenario:steady}': ['p(95)<500', 'p(99)<1000'],
    'http_req_duration{scenario:burst}': ['p(95)<1500'],
    checks: ['rate>0.99'],
    dropped_iterations: ['count<50'],
  },
};

export function setup() {
  const res = http.get(`${BASE}/v1/samples`);
  check(res, { 'samples listed': (r) => r.status === 200 });
  return { samples: res.json() };
}

export default function (data) {
  const id = data.samples[Math.floor(Math.random() * data.samples.length)];
  const res = http.post(`${BASE}/v1/triage`, JSON.stringify({ sample_id: id }), {
    headers: { 'Content-Type': 'application/json' },
    tags: { expected: 'yes' },
  });
  const ok = check(res, {
    'status 200': (r) => r.status === 200,
    'has verdict': (r) => ['malicious', 'suspicious', 'benign'].includes(r.json('verdict')),
  });
  if (ok) agentSteps.add(res.json('steps'));
}
