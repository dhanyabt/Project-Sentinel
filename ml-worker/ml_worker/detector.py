"""Adaptive ML detection engine: River HST + ADWIN, Drain3 log mining, DBSCAN storm clustering."""

from __future__ import annotations

import json
import time
from collections import Counter, deque
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from drain3 import TemplateMiner
from drain3.template_miner_config import TemplateMinerConfig
from river import anomaly, drift, preprocessing
from sklearn.cluster import DBSCAN

from ml_worker.config import MLWorkerConfig


@dataclass
class DetectionResult:
    timestamp: float
    anomaly_score: float
    drift_detected: bool
    drift_signals: list[str]
    is_anomaly: bool
    incident_emitted: bool
    cluster_id: int | None
    incident_type: str
    features: dict[str, float]
    novel_templates: list[str] = field(default_factory=list)
    rare_templates: list[str] = field(default_factory=list)
    predictive_warning: bool = False
    predictive_signal: str | None = None
    eta_seconds: float | None = None
    slope_per_min: float | None = None


class AdaptiveDetector:
    """Streaming anomaly, concept-drift, log-template, and storm-clustering detector."""

    def __init__(self, config: MLWorkerConfig | None = None) -> None:
        self.config = config or MLWorkerConfig()
        self.scaler = preprocessing.MinMaxScaler()
        self.hst = anomaly.HalfSpaceTrees(n_trees=15, height=6, window_size=60, seed=42)
        self.adwin_req_rate = drift.ADWIN(delta=0.002)
        self.adwin_latency = drift.ADWIN(delta=0.005)

        drain_cfg = TemplateMinerConfig()
        drain_cfg.profiling_enabled = False
        self.template_miner = TemplateMiner(config=drain_cfg)
        self.template_counts: Counter[int] = Counter()

        self.ticks_seen: int = 0
        self.high_streak: int = 0
        self.low_streak: int = 0
        self.in_anomaly_state: bool = False
        self.drift_cooldown_ticks: int = 0
        self.recent_anomalies: deque[dict[str, Any]] = deque(maxlen=40)
        self.emitted_clusters: set[int] = set()
        self._last_emitted_at: float = 0.0
        self.trend_history: deque[tuple[float, float, float, float]] = deque(maxlen=12)
        self._last_predictive_at: float = 0.0

    def _forecast_predictive_warning(self, now_ts: float) -> tuple[bool, str | None, float | None, float | None]:
        """Linear regression trend forecasting on memory, latency, and error_rate before SLO breach."""
        if len(self.trend_history) < 5 or (now_ts - self._last_predictive_at) < 180.0:
            return False, None, None, None

        times = np.array([pt[0] - self.trend_history[0][0] for pt in self.trend_history], dtype=float)
        if float(np.ptp(times)) < 30.0:
            return False, None, None, None

        specs = [
            ("memory", 1, 450.0, 180.0, 10.0 / 60.0),      # threshold 450 MB, min 180 MB, min slope 10 MB/min
            ("latency", 2, 1.0, 0.25, 0.08 / 60.0),          # threshold 1.0 s, min 0.25 s, min slope 0.08 s/min
            ("error_rate", 3, 0.25, 0.05, 0.02 / 60.0),      # threshold 25%, min 5%, min slope 2%/min
        ]
        for name, col_idx, threshold, min_cur, min_slope_s in specs:
            vals = np.array([pt[col_idx] for pt in self.trend_history], dtype=float)
            cur = float(vals[-1])
            if cur < min_cur or cur >= threshold:
                continue
            # Ordinary least-squares slope (units per second)
            slope_s = float(np.polyfit(times, vals, 1)[0])
            if slope_s >= min_slope_s and vals[-1] > vals[-4]:
                eta_s = (threshold - cur) / slope_s
                if 0.0 < eta_s <= 600.0:
                    self._last_predictive_at = now_ts
                    return True, name, round(eta_s, 1), round(slope_s * 60.0, 3)
        return False, None, None, None

    def _reset_anomaly_baseline(self) -> None:
        """Adapt to concept drift online without offline retraining."""
        self.scaler = preprocessing.MinMaxScaler()
        self.hst = anomaly.HalfSpaceTrees(n_trees=15, height=6, window_size=60, seed=42)
        self.high_streak = 0
        self.in_anomaly_state = False
        self.drift_cooldown_ticks = 4

    def mine_logs(self, log_lines: list[str]) -> tuple[float, int, list[str], list[str]]:
        """Mine online log templates with Drain3 and extract error/novelty signals."""
        if not log_lines:
            return 0.0, 0, [], []

        error_count = 0
        novel_templates: list[str] = []
        rare_templates: list[str] = []
        seen_clusters = set(self.template_counts.keys())

        for raw in log_lines:
            msg = raw
            level = "INFO"
            try:
                parsed = json.loads(raw)
                msg = str(parsed.get("message", raw))
                level = str(parsed.get("level", "INFO")).upper()
            except (json.JSONDecodeError, TypeError, AttributeError):
                if "ERROR" in raw.upper() or "CRITICAL" in raw.upper():
                    level = "ERROR"

            if level in {"ERROR", "CRITICAL"} or "exception" in msg.lower() or "500" in msg:
                error_count += 1

            res = self.template_miner.add_log_message(msg)
            cid = res["cluster_id"]
            self.template_counts[cid] += 1
            change = res.get("change_type")
            if change == "cluster_created" or cid not in seen_clusters:
                novel_templates.append(res["template_mined"])
                seen_clusters.add(cid)
            elif self.template_counts[cid] <= 3 and level in {"ERROR", "WARNING", "CRITICAL"}:
                rare_templates.append(res["template_mined"])

        log_error_rate = error_count / max(1, len(log_lines))
        novelty_count = len(novel_templates) + len(rare_templates)
        return log_error_rate, novelty_count, novel_templates[:5], rare_templates[:5]

    def _infer_incident_type(self, features: dict[str, float]) -> str:
        if features["error_rate"] >= 0.15 or features["log_error_rate"] >= 0.20:
            if features["novelty_count"] > 0:
                return "bad_deploy_or_500_storm"
            return "http_500_spike"
        if features["latency"] >= 0.5:
            return "slow_db_latency"
        if features["cpu"] >= 70.0:
            return "cpu_saturation"
        if features["memory"] >= 300.0:
            return "memory_leak"
        return "anomalous_telemetry"

    def _cluster_alert_storm(self, now_ts: float, features: dict[str, float]) -> tuple[int, bool]:
        """Cluster bursts of anomaly ticks with DBSCAN so a storm becomes ONE incident."""
        vec = [
            now_ts / 60.0,
            min(features["latency"], 5.0),
            features["error_rate"] * 5.0,
            features["cpu"] / 100.0,
            features["memory"] / 500.0,
            features["log_error_rate"] * 5.0,
        ]
        self.recent_anomalies.append({"ts": now_ts, "vec": vec})

        # Prune points older than 5 minutes
        while self.recent_anomalies and now_ts - self.recent_anomalies[0]["ts"] > 300:
            self.recent_anomalies.popleft()

        matrix = np.array([item["vec"] for item in self.recent_anomalies], dtype=float)
        clustering = DBSCAN(eps=self.config.dbscan_eps_time, min_samples=1).fit(matrix)
        latest_cluster = int(clustering.labels_[-1])

        # Also enforce minimum cooldown between separate incidents for the same storm
        is_new_incident = (
            latest_cluster not in self.emitted_clusters and (now_ts - self._last_emitted_at) >= 45.0
        ) or len(self.recent_anomalies) == 1 and (now_ts - self._last_emitted_at) >= 45.0

        if is_new_incident:
            self.emitted_clusters.add(latest_cluster)
            self._last_emitted_at = now_ts
        return latest_cluster, is_new_incident

    def process_tick(
        self,
        metrics: dict[str, float],
        log_lines: list[str] | None = None,
        now_ts: float | None = None,
    ) -> DetectionResult:
        """Process one 15s observation of Prometheus metrics and Loki logs."""
        now_ts = now_ts if now_ts is not None else time.time()
        self.ticks_seen += 1

        log_error_rate, novelty_count, novel_templates, rare_templates = self.mine_logs(log_lines or [])
        features = {
            "latency": float(metrics.get("latency", 0.0)),
            "error_rate": float(metrics.get("error_rate", 0.0)),
            "cpu": float(metrics.get("cpu", 0.0)),
            "memory": float(metrics.get("memory", 0.0)),
            "request_rate": float(metrics.get("request_rate", 0.0)),
            "log_error_rate": float(log_error_rate),
            "novelty_count": float(novelty_count),
        }

        # 1. ADWIN concept-drift detection on traffic volume & latency (when healthy)
        drift_signals: list[str] = []
        self.adwin_req_rate.update(features["request_rate"])
        if self.adwin_req_rate.drift_detected and features["error_rate"] < 0.05:
            drift_signals.append("request_rate")

        self.adwin_latency.update(features["latency"])
        if self.adwin_latency.drift_detected and features["error_rate"] < 0.05 and features["latency"] < 0.35:
            drift_signals.append("latency_baseline")

        drift_detected = len(drift_signals) > 0
        if drift_detected:
            self._reset_anomaly_baseline()

        # 2. River MinMaxScaler + HalfSpaceTrees streaming anomaly scoring
        self.scaler.learn_one(features)
        scaled = self.scaler.transform_one(features)
        raw_hst_score = float(self.hst.score_one(scaled))
        self.hst.learn_one(scaled)

        # Combine unsupervised HST score with hard SLO symptom signals for fast fault sensitivity
        symptom_score = min(
            1.0,
            max(
                features["error_rate"] * 2.0,
                max(0.0, (features["latency"] - 0.25) / 0.90),
                max(0.0, (features["cpu"] - 60.0) / 30.0),
                max(0.0, (features["memory"] - 220.0) / 200.0),
                features["log_error_rate"] * 1.8,
            ),
        )
        anomaly_score = round(min(1.0, max(raw_hst_score, symptom_score)), 4)

        if self.drift_cooldown_ticks > 0:
            self.drift_cooldown_ticks -= 1
            # Suppress false positives right after a pure traffic-volume shift
            if symptom_score < 0.35:
                anomaly_score = min(anomaly_score, 0.30)

        # 3. Hysteresis thresholding to separate true anomalies from transient noise
        if self.ticks_seen >= self.config.warmup_ticks or symptom_score >= 0.45:
            if anomaly_score >= self.config.anomaly_high_threshold:
                self.high_streak += 1
                self.low_streak = 0
                if self.high_streak >= self.config.hysteresis_count:
                    self.in_anomaly_state = True
            elif anomaly_score <= self.config.anomaly_low_threshold:
                self.low_streak += 1
                self.high_streak = 0
                if self.low_streak >= self.config.hysteresis_count:
                    self.in_anomaly_state = False
        else:
            self.in_anomaly_state = False

        incident_emitted = False
        cluster_id: int | None = None
        incident_type = self._infer_incident_type(features)

        if self.in_anomaly_state and not drift_detected:
            cluster_id, incident_emitted = self._cluster_alert_storm(now_ts, features)

        self.trend_history.append(
            (now_ts, features["memory"], features["latency"], features["error_rate"])
        )
        pred_warn, pred_sig, eta_s, slope_min = (False, None, None, None)
        if not self.in_anomaly_state and not drift_detected:
            pred_warn, pred_sig, eta_s, slope_min = self._forecast_predictive_warning(now_ts)

        return DetectionResult(
            timestamp=now_ts,
            anomaly_score=anomaly_score,
            drift_detected=drift_detected,
            drift_signals=drift_signals,
            is_anomaly=self.in_anomaly_state,
            incident_emitted=incident_emitted,
            cluster_id=cluster_id,
            incident_type=incident_type,
            features=features,
            novel_templates=novel_templates,
            rare_templates=rare_templates,
            predictive_warning=pred_warn,
            predictive_signal=pred_sig,
            eta_seconds=eta_s,
            slope_per_min=slope_min,
        )

    def export_state(self) -> dict[str, Any]:
        return {
            "scaler": self.scaler,
            "hst": self.hst,
            "adwin_req_rate": self.adwin_req_rate,
            "adwin_latency": self.adwin_latency,
            "template_miner": self.template_miner,
            "template_counts": self.template_counts,
            "ticks_seen": self.ticks_seen,
        }

    def load_state(self, state: dict[str, Any]) -> None:
        self.scaler = state.get("scaler", self.scaler)
        self.hst = state.get("hst", self.hst)
        self.adwin_req_rate = state.get("adwin_req_rate", self.adwin_req_rate)
        self.adwin_latency = state.get("adwin_latency", self.adwin_latency)
        self.template_miner = state.get("template_miner", self.template_miner)
        self.template_counts = state.get("template_counts", self.template_counts)
        self.ticks_seen = int(state.get("ticks_seen", self.ticks_seen))
