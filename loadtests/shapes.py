"""Staged load profile: warm up, hold steady, spike to 3x, recover.

The recovery stage matters as much as the spike: latency should come back to the
steady-state level once load drops. If it does not, something is queueing.
"""
from locust import LoadTestShape

STAGES = [  # (end_time_s, users, spawn_rate)
    (15, 10, 5),    # warm up
    (45, 20, 5),    # steady state
    (60, 60, 20),   # spike
    (80, 20, 20),   # recovery
]


class SpikeShape(LoadTestShape):
    def tick(self):
        t = self.get_run_time()
        for end, users, rate in STAGES:
            if t < end:
                return users, rate
        return None
