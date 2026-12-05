"""Phase 7 unit tests: Automation runner whitelist, dry-run, kill switch, and audit logs."""

from __future__ import annotations

import asyncio

import pytest
from app.models import AuditLog, FixExecution
from app.runner import AutomationRunner, RunnerBlockedError, set_kill_switch


def test_runner_whitelist_and_kill_switch(db_session) -> None:
    runner = AutomationRunner()

    # 1. Non-whitelisted arbitrary action must be blocked & audited
    bad_fix = FixExecution(
        incident_id=1,
        action="rm_rf_root",
        parameters_json={"service": "demo-app"},
        context_bucket="ctx",
    )
    db_session.add(bad_fix)
    db_session.commit()
    db_session.refresh(bad_fix)

    with pytest.raises(RunnerBlockedError, match="not in the runner whitelist"):
        asyncio.run(runner.execute(db_session, 1, bad_fix, actor="tester", dry_run=True))

    # 2. Global kill switch blocks even whitelisted actions
    good_fix = FixExecution(
        incident_id=1,
        action="restart_container",
        parameters_json={"service": "demo-app"},
        context_bucket="ctx",
    )
    db_session.add(good_fix)
    db_session.commit()
    db_session.refresh(good_fix)

    set_kill_switch(db_session, True, actor="sre-lead")
    with pytest.raises(RunnerBlockedError, match="global kill switch"):
        asyncio.run(runner.execute(db_session, 1, good_fix, actor="tester", dry_run=True))

    # 3. Disabling kill switch permits dry-run execution and writes audit log
    set_kill_switch(db_session, False, actor="sre-lead")
    res = asyncio.run(runner.execute(db_session, 1, good_fix, actor="tester", dry_run=True))
    assert res.success is True
    assert res.dry_run is True
    assert "[DRY-RUN]" in res.output

    audits = db_session.query(AuditLog).filter(AuditLog.fix_id == good_fix.id).all()
    assert any(a.status == "blocked_by_kill_switch" for a in audits)
    assert any(a.status == "executed" for a in audits)

    # 4. Undo reverses fix and writes undo audit log
    undo_res = asyncio.run(runner.undo(db_session, good_fix, actor="tester", dry_run=True))
    assert undo_res.success is True
    assert good_fix.status == "undone"
    audits_after = db_session.query(AuditLog).filter(AuditLog.fix_id == good_fix.id).all()
    assert any(a.status == "undone" for a in audits_after)

    # 5. Risk levels exist for every whitelisted action
    from app.genai_rca import WHITELIST_TEMPLATES, get_action_risk_level

    for act in WHITELIST_TEMPLATES:
        assert get_action_risk_level(act) in {"low", "medium", "high"}
    assert get_action_risk_level("clear_cache") == "low"
    assert get_action_risk_level("rollback_deploy") == "high"
