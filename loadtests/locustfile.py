"""Locust workload for the detonation triage agent service.

The mix is modelled on how a triage queue is actually hit:
  70% samples whose hash is already in threat intel (C001-C011)
  25% unknown samples that need the full playbook
   5% bad requests (unknown sample IDs) that must return 404 quickly

Run headless against a local service:
    locust -f loadtests/locustfile.py --host http://localhost:8080 \
        --headless -u 20 -r 5 -t 60s --csv results/locust
Add the spike profile:
    locust -f loadtests/locustfile.py,loadtests/shapes.py --host ... --headless --csv results/locust
"""
from __future__ import annotations

import random

from locust import HttpUser, between, events, task

KNOWN_PREFIXES = ("SMP-00", "SMP-010", "SMP-011")  # C001-C011 have hashes in intel


def _split(samples: list[str]) -> tuple[list[str], list[str]]:
    known = [s for s in samples if s.startswith(KNOWN_PREFIXES)]
    unknown = [s for s in samples if s not in known]
    return known, unknown


class TriageUser(HttpUser):
    wait_time = between(0.2, 1.0)
    known: list[str] = []
    unknown: list[str] = []

    def on_start(self):
        with self.client.get("/v1/samples", name="/v1/samples", catch_response=True) as resp:
            if resp.status_code != 200:
                resp.failure(f"could not list samples: {resp.status_code}")
                return
            TriageUser.known, TriageUser.unknown = _split(resp.json())

    def _triage(self, sample_id: str, label: str):
        with self.client.post("/v1/triage", json={"sample_id": sample_id},
                              name=f"/v1/triage [{label}]", catch_response=True) as resp:
            if resp.status_code != 200:
                resp.failure(f"HTTP {resp.status_code}")
                return
            body = resp.json()
            if body.get("verdict") not in ("malicious", "suspicious", "benign"):
                resp.failure(f"bad verdict payload: {body}")

    @task(70)
    def known_sample(self):
        if self.known:
            self._triage(random.choice(self.known), "known")

    @task(25)
    def unknown_sample(self):
        if self.unknown:
            self._triage(random.choice(self.unknown), "unknown")

    @task(5)
    def bad_request(self):
        with self.client.post("/v1/triage", json={"sample_id": "SMP-DOES-NOT-EXIST"},
                              name="/v1/triage [404 expected]", catch_response=True) as resp:
            if resp.status_code == 404:
                resp.success()
            else:
                resp.failure(f"expected 404, got {resp.status_code}")


@events.test_stop.add_listener
def _report(environment, **_):
    total = environment.stats.total
    if total.num_requests:
        print(f"requests={total.num_requests} failures={total.num_failures} "
              f"p95={total.get_response_time_percentile(0.95)}ms rps={total.total_rps:.1f}")
