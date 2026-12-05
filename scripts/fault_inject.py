"""CLI helper to inject or reset faults on demo-app."""

from __future__ import annotations

import argparse
import os
import sys

import httpx
from dotenv import load_dotenv

load_dotenv()
_raw_demo = os.getenv("DEMO_APP_URL", "http://localhost:8001").rstrip("/")
DEMO_APP_URL = "http://localhost:8001" if _raw_demo == "http://demo-app:8001" else _raw_demo


def main() -> int:
    parser = argparse.ArgumentParser(description="Inject faults into Sentra demo-app")
    parser.add_argument(
        "--fault",
        required=True,
        choices=["cpu", "memory", "slow-db", "error-500", "bad-deploy", "reset", "status"],
    )
    parser.add_argument("--commit-sha", default="bad-commit-deadbeef")
    args = parser.parse_args()

    with httpx.Client(timeout=10.0) as client:
        if args.fault == "status":
            resp = client.get(f"{DEMO_APP_URL}/fault/status")
        elif args.fault == "bad-deploy":
            resp = client.post(f"{DEMO_APP_URL}/fault/bad-deploy", json={"commit_sha": args.commit_sha})
        else:
            resp = client.post(f"{DEMO_APP_URL}/fault/{args.fault}")
        resp.raise_for_status()
        print(resp.json())
    return 0


if __name__ == "__main__":
    sys.exit(main())
