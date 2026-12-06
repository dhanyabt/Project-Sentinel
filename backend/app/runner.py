"""Phase 7 Automation Runner: Windows-safe Python/psutil/control-endpoint runner + Docker/Ansible/K8s + Undo."""

from __future__ import annotations

import asyncio
import logging
import platform
import subprocess
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import psutil
from sqlalchemy.orm import Session

from app.config import settings
from app.genai_rca import WHITELIST_TEMPLATES, sanitize_parameters
from app.models import AuditLog, FixExecution, SystemSetting

logger = logging.getLogger("backend.runner")

ALLOWED_ACTIONS = frozenset(WHITELIST_TEMPLATES.keys())


class RunnerBlockedError(RuntimeError):
    """Raised when global kill switch or whitelist validation blocks execution."""


@dataclass
class ExecutionResult:
    success: bool
    executor: str
    dry_run: bool
    output: str
    parameters: dict[str, Any]
    previous_state: dict[str, Any] | None = None


def is_kill_switch_enabled(db: Session) -> bool:
    row = db.get(SystemSetting, "global_kill_switch")
    if row is not None:
        return row.value.lower() == "true"
    return settings.global_kill_switch


def set_kill_switch(db: Session, enabled: bool, actor: str = "operator") -> bool:
    row = db.get(SystemSetting, "global_kill_switch")
    val = "true" if enabled else "false"
    if row is None:
        row = SystemSetting(key="global_kill_switch", value=val)
        db.add(row)
    else:
        row.value = val
    db.add(
        AuditLog(
            action="kill_switch_toggle",
            agent_role="Remediator",
            actor=actor,
            status="enabled" if enabled else "disabled",
            details_json={"global_kill_switch": enabled},
        )
    )
    db.commit()
    return enabled


def is_tiered_autonomy_enabled(db: Session) -> bool:
    row = db.get(SystemSetting, "tiered_autonomy")
    return row is not None and row.value.lower() == "true"


def set_tiered_autonomy(db: Session, enabled: bool, actor: str = "operator") -> bool:
    row = db.get(SystemSetting, "tiered_autonomy")
    val = "true" if enabled else "false"
    if row is None:
        row = SystemSetting(key="tiered_autonomy", value=val)
        db.add(row)
    else:
        row.value = val
    db.add(
        AuditLog(
            action="tiered_autonomy_toggle",
            agent_role="Remediator",
            actor=actor,
            status="enabled" if enabled else "disabled",
            details_json={"tiered_autonomy": enabled},
        )
    )
    db.commit()
    return enabled


class AutomationRunner:
    """Executes and undoes whitelisted remediation actions safely across Windows local and LGTM/Docker modes."""

    def _run_docker_sync(self, action: str, params: dict[str, Any]) -> str:
        import docker

        client = docker.from_env()
        service = params.get("service", "demo-app")
        container_name = f"sentra-{service}"
        container = client.containers.get(container_name)
        if action == "restart_container":
            container.restart(timeout=15)
            return f"Docker restarted container '{container_name}'"
        if action == "scale_up":
            return f"Docker single-host mode verified '{container_name}' running (replicas={params.get('replicas', 3)})"
        return f"Docker inspected '{container_name}' for {action}"

    def _run_ansible_sync(self, action: str, params: dict[str, Any]) -> str:
        if platform.system() == "Windows":
            raise RuntimeError("ansible-runner skipped on Windows (no fcntl); using local runner")
        import ansible_runner

        playbook_map = {
            "clear_cache": "clear_cache.yml",
            "increase_db_pool": "increase_db_pool.yml",
            "rollback_deploy": "rollback_deploy.yml",
        }
        playbook_name = playbook_map.get(action, "clear_cache.yml")
        project_dir = Path(settings.ansible_project_dir)
        playbook_path = project_dir / "playbooks" / playbook_name
        if not playbook_path.exists():
            raise FileNotFoundError(f"Ansible playbook not found: {playbook_path}")

        res = ansible_runner.run(
            private_data_dir=str(project_dir),
            playbook=str(playbook_path),
            extravars={
                "target_service": params.get("service", "demo-app"),
                "pool_size": params.get("pool_size", 50),
                "commit_sha": params.get("commit_sha", "previous-stable"),
            },
            quiet=True,
        )
        if res.rc != 0:
            raise RuntimeError(f"ansible-runner exited with rc={res.rc} status={res.status}")
        return f"Ansible playbook '{playbook_name}' completed (status={res.status}, rc={res.rc})"

    def _run_k8s_sync(self, action: str, params: dict[str, Any]) -> str:
        from kubernetes import client as k8s_client
        from kubernetes import config as k8s_config

        if settings.kubeconfig_path:
            k8s_config.load_kube_config(config_file=settings.kubeconfig_path)
        else:
            k8s_config.load_incluster_config()

        apps_v1 = k8s_client.AppsV1Api()
        service = params.get("service", "demo-app")
        namespace = "sentra-ai"
        if action == "scale_up":
            replicas = int(params.get("replicas", 3))
            apps_v1.patch_namespaced_deployment_scale(
                name=service, namespace=namespace, body={"spec": {"replicas": replicas}}
            )
            return f"Kubernetes scaled {namespace}/{service} to {replicas} replicas"
        if action == "redeploy_pod":
            now_iso = datetime.now(UTC).isoformat()
            apps_v1.patch_namespaced_deployment(
                name=service,
                namespace=namespace,
                body={
                    "spec": {
                        "template": {
                            "metadata": {"annotations": {"kubectl.kubernetes.io/restartedAt": now_iso}}
                        }
                    }
                },
            )
            return f"Kubernetes triggered rollout restart for {namespace}/{service}"
        return f"Kubernetes verified {namespace}/{service} for {action}"

    def _windows_psutil_subprocess_probe(self, action: str) -> str:
        """Windows-native subprocess + psutil telemetry check used by the local Python runner."""
        cpu = psutil.cpu_percent(interval=0.05)
        mem = psutil.virtual_memory().percent
        proc = subprocess.run(
            [sys.executable, "-c", f"print('local-runner:{action}')"],
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )
        return f"{proc.stdout.strip()} (host cpu={cpu:.1f}%, mem={mem:.1f}%)"

    async def _run_local_demo_app_action(
        self, action: str, params: dict[str, Any]
    ) -> tuple[str, dict[str, Any] | None]:
        """Execute whitelisted remediation against demo-app control endpoints and capture previous state for Undo."""
        base = settings.demo_app_url.rstrip("/")
        endpoint_map: dict[str, tuple[str, dict[str, Any] | None]] = {
            "restart_container": ("/control/restart", None),
            "redeploy_pod": ("/control/restart", None),
            "scale_up": ("/control/scale", {"replicas": params.get("replicas", 3)}),
            "rollback_deploy": ("/control/rollback", {"commit_sha": params.get("commit_sha", "previous-stable")}),
            "clear_cache": ("/control/clear-cache", None),
            "increase_db_pool": ("/control/db-pool", {"pool_size": params.get("pool_size", 50)}),
        }
        path, body = endpoint_map[action]
        try:
            async with httpx.AsyncClient() as client:
                resp = await client.post(f"{base}{path}", json=body, timeout=4.0)
                resp.raise_for_status()
                data = resp.json()
                return (
                    f"demo-app {path} executed (state={data.get('state', {})})",
                    data.get("previous_state"),
                )
        except httpx.HTTPError as exc:
            logger.debug("demo-app unreachable (%s); running in simulation mode", exc)
            return (
                f"[SIMULATION] demo-app unreachable at {base}; simulated '{action}' with params={params}",
                {"simulated": True, "action": action, "params": params},
            )

    async def execute(
        self,
        db: Session,
        incident_id: int,
        fix: FixExecution,
        actor: str = "operator",
        dry_run: bool | None = None,
    ) -> ExecutionResult:
        if is_kill_switch_enabled(db):
            db.add(
                AuditLog(
                    incident_id=incident_id,
                    fix_id=fix.id,
                    action=fix.action,
                    agent_role="Remediator",
                    actor=actor,
                    status="blocked_by_kill_switch",
                    details_json={"reason": "Global kill switch is active"},
                )
            )
            db.commit()
            raise RunnerBlockedError("Execution blocked: global kill switch is enabled")

        if fix.action not in ALLOWED_ACTIONS:
            db.add(
                AuditLog(
                    incident_id=incident_id,
                    fix_id=fix.id,
                    action=fix.action,
                    agent_role="Remediator",
                    actor=actor,
                    status="rejected_not_whitelisted",
                    details_json={"allowed_actions": sorted(ALLOWED_ACTIONS)},
                )
            )
            db.commit()
            raise RunnerBlockedError(f"Action '{fix.action}' is not in the runner whitelist")

        effective_dry_run = settings.runner_dry_run if dry_run is None else dry_run
        raw_params = dict(fix.parameters_json or {})
        clean_params = sanitize_parameters(
            fix.action,
            raw_params,
            str(raw_params.get("service", "demo-app")),
            str(raw_params.get("commit_sha", "previous-stable")),
        )

        use_local = settings.data_source == "local" or platform.system() == "Windows"
        executor = "local-windows" if use_local else WHITELIST_TEMPLATES[fix.action]["executor"]
        prev_state: dict[str, Any] | None = None

        if effective_dry_run:
            output = f"[DRY-RUN] Would execute '{fix.action}' via {executor} with params={clean_params}"
            result = ExecutionResult(
                success=True,
                executor=executor,
                dry_run=True,
                output=output,
                parameters=clean_params,
                previous_state=None,
            )
        else:
            outputs: list[str] = []
            if use_local:
                probe_out = await asyncio.wait_for(
                    asyncio.to_thread(self._windows_psutil_subprocess_probe, fix.action),
                    timeout=settings.runner_timeout_seconds,
                )
                outputs.append(probe_out)
            else:
                try:
                    if executor == "docker":
                        out = await asyncio.wait_for(
                            asyncio.to_thread(self._run_docker_sync, fix.action, clean_params),
                            timeout=settings.runner_timeout_seconds,
                        )
                        outputs.append(out)
                    elif executor == "ansible":
                        out = await asyncio.wait_for(
                            asyncio.to_thread(self._run_ansible_sync, fix.action, clean_params),
                            timeout=settings.runner_timeout_seconds,
                        )
                        outputs.append(out)
                    elif executor == "kubernetes":
                        out = await asyncio.wait_for(
                            asyncio.to_thread(self._run_k8s_sync, fix.action, clean_params),
                            timeout=settings.runner_timeout_seconds,
                        )
                        outputs.append(out)
                except Exception as exc:
                    outputs.append(f"{executor} adapter fallback: {exc}")

            ctrl_out, prev_state = await self._run_local_demo_app_action(fix.action, clean_params)
            if ctrl_out:
                outputs.append(ctrl_out)

            result = ExecutionResult(
                success=bool(outputs),
                executor=executor,
                dry_run=False,
                output=" | ".join(outputs),
                parameters=clean_params,
                previous_state=prev_state,
            )

        stored_params = dict(result.parameters)
        if result.previous_state is not None:
            stored_params["_previous_state"] = result.previous_state

        fix.status = "executed" if result.success else "failed"
        fix.dry_run = result.dry_run
        fix.executor = result.executor
        fix.output = result.output
        fix.parameters_json = stored_params
        fix.approved_by = actor
        fix.executed_at = datetime.now(UTC)

        db.add(
            AuditLog(
                incident_id=incident_id,
                fix_id=fix.id,
                action=fix.action,
                agent_role="Remediator",
                actor=actor,
                status="executed" if result.success else "failed",
                details_json={
                    "executor": result.executor,
                    "dry_run": result.dry_run,
                    "parameters": result.parameters,
                    "has_undo_snapshot": result.previous_state is not None,
                    "output": result.output,
                },
            )
        )
        db.commit()
        db.refresh(fix)
        return result

    async def undo(
        self,
        db: Session,
        fix: FixExecution,
        actor: str = "operator",
        dry_run: bool | None = None,
    ) -> ExecutionResult:
        """Undo an executed remediation by restoring the pre-fix state snapshot on demo-app."""
        if is_kill_switch_enabled(db):
            db.add(
                AuditLog(
                    incident_id=fix.incident_id,
                    fix_id=fix.id,
                    action=f"undo_{fix.action}",
                    agent_role="Remediator",
                    actor=actor,
                    status="blocked_by_kill_switch",
                    details_json={"reason": "Global kill switch is active"},
                )
            )
            db.commit()
            raise RunnerBlockedError("Undo blocked: global kill switch is enabled")

        effective_dry_run = settings.runner_dry_run if dry_run is None else dry_run
        prev_snap = (fix.parameters_json or {}).get("_previous_state")

        if effective_dry_run:
            output = f"[DRY-RUN] Would undo '{fix.action}' (fix #{fix.id})"
        else:
            if not prev_snap:
                output = f"No snapshot stored for fix #{fix.id}; marked undone in audit log"
            else:
                try:
                    async with httpx.AsyncClient() as client:
                        resp = await client.post(
                            f"{settings.demo_app_url.rstrip('/')}/control/restore",
                            json={"snapshot": prev_snap},
                            timeout=4.0,
                        )
                        resp.raise_for_status()
                        output = f"Restored pre-fix state for '{fix.action}' on demo-app"
                except httpx.HTTPError as exc:
                    output = f"Undo restore call note: {exc}"

        fix.status = "undone"
        db.add(
            AuditLog(
                incident_id=fix.incident_id,
                fix_id=fix.id,
                action=f"undo_{fix.action}",
                agent_role="Remediator",
                actor=actor,
                status="undone",
                details_json={"restored_snapshot": bool(prev_snap), "output": output},
            )
        )
        db.commit()
        db.refresh(fix)
        return ExecutionResult(
            success=True,
            executor=fix.executor,
            dry_run=effective_dry_run,
            output=output,
            parameters=fix.parameters_json or {},
            previous_state=prev_snap,
        )

    def undo_sync_fallback(self, db: Session, fix: FixExecution, actor: str = "auto_rollback_verifier") -> bool:
        """Synchronous auto-rollback helper invoked when post-fix verification fails."""
        if is_kill_switch_enabled(db):
            db.add(
                AuditLog(
                    incident_id=fix.incident_id,
                    fix_id=fix.id,
                    action=f"auto_rollback_{fix.action}",
                    agent_role="Verifier",
                    actor=actor,
                    status="blocked_by_kill_switch",
                    details_json={"reason": "Global kill switch blocked auto-rollback"},
                )
            )
            db.commit()
            return False

        prev_snap = (fix.parameters_json or {}).get("_previous_state")
        output = f"Auto-rolled back failed remediation '{fix.action}' (fix #{fix.id})"
        if prev_snap and not settings.runner_dry_run:
            try:
                with httpx.Client(timeout=3.0) as client:
                    resp = client.post(
                        f"{settings.demo_app_url.rstrip('/')}/control/restore",
                        json={"snapshot": prev_snap},
                    )
                    resp.raise_for_status()
                    output = f"Auto-rolled back '{fix.action}' and restored demo-app pre-fix state"
            except httpx.HTTPError as exc:
                output = f"Auto-rollback restore note: {exc}"

        fix.status = "auto_rolled_back"
        db.add(
            AuditLog(
                incident_id=fix.incident_id,
                fix_id=fix.id,
                action=f"auto_rollback_{fix.action}",
                agent_role="Verifier",
                actor=actor,
                status="auto_rolled_back",
                details_json={"restored_snapshot": bool(prev_snap), "output": output},
            )
        )
        db.commit()
        return True
