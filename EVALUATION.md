# Sentra AI — Evaluation Results

Generated at: `2026-12-05T22:08:51.652433+00:00`

## Aggregate Metrics

- **Scenarios:** 15 (11 faults, 4 normal variation)
- **Precision / Recall / F1:** 100.00% / 100.00% / 100.00%
- **False Alarms:** 0
- **Mean Time-to-Detect (TTD):** 36.82s
- **RCA Root-Cause Accuracy:** 100.00%
- **Bandit Top-1 / Top-3 Fix Accuracy:** 72.73% / 90.91%
- **Verified Recovery Rate:** 100.00%
- **Mean Time-to-Resolve (MTTR):** 51.83s

## ADWIN Adaptive vs Fixed-Threshold Baseline (Traffic Drift)

- **Scenario:** `healthy_traffic_surge_10_to_120_rps`
- **ADWIN Drifts Detected / False Alarms:** 1 / **0**
- **Fixed Threshold (>26.25 req/s) False Alarms:** **45**

## Gemini vs Fallback RCA

- **Key Configured:** `True`
- **Gemini Status:** `fell_back (RCA mode: deterministic fallback (Gemini unavailable: ClientError))` (`source=Fallback`, `model=deterministic-fallback`)
- **Fallback Status:** `source=Fallback`, `model=deterministic-fallback`

## Per-Scenario Breakdown

| Scenario | Fault? | Detected | False Alarm | TTD (s) | Root Cause OK | Top-1 Fix | Top-1 OK | Top-3 OK | Recovered | MTTR (s) |
|---|---|---|---|---|---|---|---|---|---|---|
| `cpu_spike_sustained` | True | True | False | 30.0 | True | `scale_up` | True | True | True | 45.02 |
| `cpu_spike_moderate` | True | True | False | 30.0 | True | `scale_up` | True | True | True | 45.01 |
| `memory_leak_gradual` | True | True | False | 15.0 | True | `restart_container` | True | True | True | 30.01 |
| `memory_leak_oom_risk` | True | True | False | 30.0 | True | `restart_container` | True | True | True | 45.01 |
| `slow_db_contention` | True | True | False | 30.0 | True | `increase_db_pool` | True | True | True | 45.01 |
| `slow_db_heavy_queries` | True | True | False | 30.0 | True | `redeploy_pod` | False | False | True | 45.01 |
| `bad_deploy_schema_regression` | True | True | False | 30.0 | True | `restart_container` | True | True | True | 45.01 |
| `bad_deploy_payment_500` | True | True | False | 30.0 | True | `restart_container` | True | True | True | 45.01 |
| `error_500_upstream_storm` | True | True | False | 30.0 | True | `scale_up` | False | True | True | 45.01 |
| `latency_creep_cache_miss` | True | True | False | 45.0 | True | `clear_cache` | True | True | True | 60.01 |
| `predictive_memory_leak_ramp` | True | True | False | 105.0 | True | `clear_cache` | False | True | True | 120.01 |
| `normal_steady_traffic` | False | False | False | - | - | `-` | - | - | - | - |
| `normal_single_blip_hysteresis` | False | False | False | - | - | `-` | - | - | - | - |
| `normal_traffic_surge_adwin` | False | False | False | - | - | `-` | - | - | - | - |
| `normal_diurnal_ramp` | False | False | False | - | - | `-` | - | - | - | - |
