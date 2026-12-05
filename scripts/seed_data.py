"""Seed initial deployment metadata and custom runbooks into the Sentra AI backend."""

from __future__ import annotations

import os
import sys

import httpx
from dotenv import load_dotenv

load_dotenv()
_raw_backend = os.getenv("BACKEND_URL", "http://localhost:8000").rstrip("/")
BACKEND_URL = "http://localhost:8000" if _raw_backend == "http://backend:8000" else _raw_backend


def main() -> int:
    runbooks = [
        {
            "name": "Payment Gateway 500 Circuit Break",
            "service": "demo-app",
            "incident_type": "http_500_spike",
            "description": "Restart service or rollback deploy when checkout-service -> payment-gateway returns 500s.",
            "recommended_action": "restart_container",
            "parameters": {"service": "demo-app"},
        },
        {
            "name": "Postgres Pool Exhaustion Relief",
            "service": "demo-app",
            "incident_type": "slow_db_latency",
            "description": "Increase DB pool size via Ansible when p95 latency spikes on /products or /checkout.",
            "recommended_action": "increase_db_pool",
            "parameters": {"service": "demo-app", "pool_size": 60},
        },
    ]

    with httpx.Client(timeout=10.0) as client:
        dep_resp = client.post(
            f"{BACKEND_URL}/api/deployments",
            json={
                "commit_sha": "baseline-v1.0.0",
                "service": "demo-app",
                "author": "sre-seed",
                "version": "v1.0.0",
            },
        )
        dep_resp.raise_for_status()
        print("Seeded baseline deployment:", dep_resp.json())

        for rb in runbooks:
            r = client.post(f"{BACKEND_URL}/api/runbooks", json=rb)
            if r.status_code < 400:
                print("Seeded runbook:", r.json())

    return 0


if __name__ == "__main__":
    sys.exit(main())
