"""ModelMesh load test — measures p50/p95/p99 latency and throughput.

Workflow:
  1. Register a small sklearn LogisticRegression model
  2. Fire N async requests against /predict/{model_name} at target RPS
  3. Capture latencies, throughput, error rate
  4. Write reports/load_test_output.json + reports/load_test_summary.md
"""

from __future__ import annotations

import asyncio
import json
import logging
import statistics
import time
from pathlib import Path

import httpx
import numpy as np

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

BASE_URL = "http://127.0.0.1:8765"
MODEL_NAME = "load-test-classifier"
TOTAL_REQUESTS = 5000
CONCURRENCY = 50


async def register_model(client: httpx.AsyncClient) -> None:
    """Register a tiny sklearn model so /predict has something to call."""
    from sklearn.linear_model import LogisticRegression
    import joblib

    rng = np.random.default_rng(42)
    X = rng.normal(size=(200, 4))
    y = (X[:, 0] + X[:, 1] > 0).astype(int)
    clf = LogisticRegression(max_iter=1000).fit(X, y)

    # Save artifact to disk and pass its path
    artifacts = Path("artifacts")
    artifacts.mkdir(exist_ok=True)
    artifact_path = artifacts / f"{MODEL_NAME}_v1.joblib"
    joblib.dump(clf, artifact_path)
    logger.info("Saved artifact to %s", artifact_path)

    payload = {
        "name": MODEL_NAME,
        "version": "1.0.0",
        "framework": "sklearn",
        "artifact_path": str(artifact_path.resolve()),
        "input_schema": {"type": "array", "items": {"type": "number"}},
        "output_schema": {"type": "object"},
        "extra_metadata": {"trained_on": "synthetic 4-d Gaussian"},
    }
    resp = await client.post(f"{BASE_URL}/models", json=payload, timeout=30)
    if resp.status_code not in (200, 201, 409):
        logger.warning("Register failed: %s %s", resp.status_code, resp.text[:400])
    else:
        logger.info("Registered model: %s (status=%s)", MODEL_NAME, resp.status_code)


async def hit_predict(client: httpx.AsyncClient, payload: dict, sem: asyncio.Semaphore) -> tuple[int, float]:
    """Fire one /predict request. Returns (status_code, latency_seconds)."""
    async with sem:
        t0 = time.perf_counter()
        try:
            resp = await client.post(f"{BASE_URL}/predict/{MODEL_NAME}", json=payload, timeout=30)
            elapsed = time.perf_counter() - t0
            return resp.status_code, elapsed
        except Exception as e:
            logger.debug("Request error: %s", e)
            return 0, time.perf_counter() - t0


async def main() -> None:
    async with httpx.AsyncClient() as client:
        # Warm up + verify server
        try:
            r = await client.get(f"{BASE_URL}/", timeout=5)
            r.raise_for_status()
        except Exception as e:
            logger.error("Server not reachable at %s: %s", BASE_URL, e)
            raise SystemExit(1)

        await register_model(client)

        sem = asyncio.Semaphore(CONCURRENCY)
        rng = np.random.default_rng(42)
        # sklearn expects a 2D array (n_samples, n_features) — wrap inputs accordingly
        payloads = [
            {"inputs": [rng.normal(size=4).tolist()]} for _ in range(TOTAL_REQUESTS)
        ]

        logger.info(
            "Firing %d requests at concurrency %d against %s",
            TOTAL_REQUESTS, CONCURRENCY, BASE_URL,
        )
        t0 = time.perf_counter()
        tasks = [hit_predict(client, p, sem) for p in payloads]
        results = await asyncio.gather(*tasks)
        wall_clock = time.perf_counter() - t0

    status_codes = [r[0] for r in results]
    latencies_s = [r[1] for r in results if r[0] == 200]
    latencies_ms = [x * 1000 for x in latencies_s]
    n_success = sum(1 for c in status_codes if c == 200)
    n_failed = TOTAL_REQUESTS - n_success
    n_5xx = sum(1 for c in status_codes if 500 <= c < 600)
    n_4xx = sum(1 for c in status_codes if 400 <= c < 500)
    n_conn_err = sum(1 for c in status_codes if c == 0)

    summary = {
        "total_requests": TOTAL_REQUESTS,
        "concurrency": CONCURRENCY,
        "wall_clock_seconds": round(wall_clock, 2),
        "throughput_rps": round(TOTAL_REQUESTS / wall_clock, 1),
        "successful_requests": n_success,
        "failed_requests": n_failed,
        "error_rate": round(n_failed / TOTAL_REQUESTS, 4),
        "status_code_4xx": n_4xx,
        "status_code_5xx": n_5xx,
        "connection_errors": n_conn_err,
    }

    if latencies_ms:
        arr = np.asarray(latencies_ms)
        summary.update({
            "p50_latency_ms": round(float(np.percentile(arr, 50)), 2),
            "p95_latency_ms": round(float(np.percentile(arr, 95)), 2),
            "p99_latency_ms": round(float(np.percentile(arr, 99)), 2),
            "mean_latency_ms": round(float(np.mean(arr)), 2),
            "max_latency_ms": round(float(np.max(arr)), 2),
            "stdev_latency_ms": round(float(np.std(arr)), 2),
        })

    reports = Path("reports")
    reports.mkdir(exist_ok=True)
    (reports / "load_test_output.json").write_text(json.dumps(summary, indent=2))

    lines = [
        "# ModelMesh Load Test (measured)",
        "",
        "## Test config",
        f"- Total requests: **{TOTAL_REQUESTS:,}**",
        f"- Concurrency: **{CONCURRENCY}**",
        f"- Wall-clock: **{summary['wall_clock_seconds']:.2f}s**",
        f"- Throughput: **{summary['throughput_rps']:.1f} RPS**",
        "",
        "## Latency (successful requests only)",
        f"- p50: **{summary.get('p50_latency_ms', 'n/a')} ms**",
        f"- p95: **{summary.get('p95_latency_ms', 'n/a')} ms**",
        f"- p99: **{summary.get('p99_latency_ms', 'n/a')} ms**",
        f"- max: **{summary.get('max_latency_ms', 'n/a')} ms**",
        "",
        "## Reliability",
        f"- Success: **{n_success}/{TOTAL_REQUESTS}** ({(n_success/TOTAL_REQUESTS)*100:.2f}%)",
        f"- 4xx: {n_4xx} | 5xx: {n_5xx} | connection errors: {n_conn_err}",
    ]
    (reports / "load_test_summary.md").write_text("\n".join(lines))

    print("\n=== LOAD TEST HEADLINE ===")
    for k, v in summary.items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    asyncio.run(main())
