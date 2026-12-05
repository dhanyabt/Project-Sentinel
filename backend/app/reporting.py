"""Per-incident chronological timeline builder and downloadable Markdown / PDF recovery reports."""

from __future__ import annotations

import textwrap
from typing import Any

from app.models import AuditLog, FixExecution, Incident, RewardEvent


def build_incident_timeline(
    inc: Incident,
    fixes: list[FixExecution],
    audits: list[AuditLog],
    rewards: list[RewardEvent],
) -> list[dict[str, Any]]:
    """Construct an ordered chronological timeline across all autonomous loop stages."""
    events: list[dict[str, Any]] = []
    created_iso = inc.created_at.isoformat() if inc.created_at else ""

    events.append(
        {
            "stage": "detected",
            "agent_role": "Monitor",
            "timestamp": created_iso,
            "summary": f"Detected '{inc.incident_type}' on {inc.service} (anomaly={inc.anomaly_score:.2f}, severity={inc.severity})",
        }
    )

    corr_msg = f"Identified root-cause node '{inc.root_cause_service or inc.service}'"
    if inc.recent_deploy_sha:
        corr_msg += f" correlated with recent deploy {inc.recent_deploy_sha}"
    events.append(
        {
            "stage": "correlated",
            "agent_role": "Investigator",
            "timestamp": created_iso,
            "summary": corr_msg,
        }
    )

    rca = inc.rca_json or {}
    events.append(
        {
            "stage": "rca",
            "agent_role": "Diagnoser",
            "timestamp": created_iso,
            "summary": f"[{rca.get('rca_source', 'Fallback')}] {rca.get('what_happened', inc.summary)}",
        }
    )

    ranked = inc.ranked_fixes_json or []
    if ranked:
        top = ranked[0]
        events.append(
            {
                "stage": "recommended",
                "agent_role": "Diagnoser",
                "timestamp": created_iso,
                "summary": (
                    f"Ranked top fix '{top.get('action')}' (risk={top.get('risk_level', 'medium')}, "
                    f"bandit={top.get('sampled_score', 0):.2f}, gatekeeper={(inc.gatekeeper_json or {}).get('route', 'open')})"
                ),
            }
        )

    for f in sorted(fixes, key=lambda x: x.id):
        ts_f = (f.executed_at or f.created_at).isoformat() if (f.executed_at or f.created_at) else created_iso
        if f.approved_by and f.status != "rejected":
            events.append(
                {
                    "stage": "approved",
                    "agent_role": "Remediator",
                    "timestamp": ts_f,
                    "summary": f"Approved '{f.action}' by {f.approved_by}",
                }
            )
        if f.status == "rejected":
            events.append(
                {
                    "stage": "rejected",
                    "agent_role": "Remediator",
                    "timestamp": ts_f,
                    "summary": f"Rejected '{f.action}' by {f.approved_by or 'operator'}: {f.rejection_reason or '-'}",
                }
            )
        elif f.executed_at:
            events.append(
                {
                    "stage": "executed",
                    "agent_role": "Remediator",
                    "timestamp": f.executed_at.isoformat(),
                    "summary": f"Executed '{f.action}' via {f.executor} ({'dry-run' if f.dry_run else 'live'}): {f.output[:140]}",
                }
            )

    for a in sorted(audits, key=lambda x: x.id):
        ts_a = a.created_at.isoformat() if a.created_at else created_iso
        if a.status in {"recovered", "escalated"}:
            events.append(
                {
                    "stage": "verified",
                    "agent_role": "Verifier",
                    "timestamp": ts_a,
                    "summary": f"Verification outcome: {a.status} (latency={(a.details_json or {}).get('latency_s', '-')}s)",
                }
            )
        elif a.status in {"auto_rolled_back", "undone"}:
            events.append(
                {
                    "stage": "rolled_back",
                    "agent_role": a.agent_role or "Verifier",
                    "timestamp": ts_a,
                    "summary": f"{a.action}: {(a.details_json or {}).get('output', a.status)}",
                }
            )

    for r in sorted(rewards, key=lambda x: x.id):
        ts_r = r.created_at.isoformat() if r.created_at else created_iso
        events.append(
            {
                "stage": "learned",
                "agent_role": "Verifier",
                "timestamp": ts_r,
                "summary": (
                    f"Updated Bandit ({r.action}: reward={r.reward:+.1f}, alpha={r.alpha_after:.2f}, beta={r.beta_after:.2f}), "
                    "Adaptive RAG weights, and Jev trust"
                ),
            }
        )

    return events


def render_markdown_report(
    inc: Incident,
    timeline: list[dict[str, Any]],
    fixes: list[FixExecution],
) -> str:
    rca = inc.rca_json or {}
    gk = inc.gatekeeper_json or {}
    prio = inc.priority_breakdown_json or {}
    lines = [
        f"# Sentra AI Recovery Report — Incident #{inc.id}",
        "",
        f"- **Service:** `{inc.service}`",
        f"- **Incident Type:** `{inc.incident_type}`",
        f"- **Severity / Status:** `{inc.severity}` / `{inc.status}`",
        f"- **Priority Score:** `{inc.priority_score}` ({prio.get('priority_tier', 'P2')})",
        f"- **Root Cause Service:** `{inc.root_cause_service or inc.service}`",
        f"- **Recent Deployment SHA:** `{inc.recent_deploy_sha or 'none'}`",
        f"- **Gatekeeper Decision:** `{gk.get('route', '-')}` (confidence={gk.get('confidence', 0):.2f})",
        f"- **Created At:** `{inc.created_at.isoformat() if inc.created_at else '-'}`",
        "",
        "## Root Cause Analysis",
        "",
        f"- **Source / Model:** `{rca.get('rca_source', 'Fallback')}` (`{rca.get('model_used', 'deterministic-fallback')}`)",
        f"- **What Happened:** {rca.get('what_happened', inc.summary)}",
        f"- **Why It Happened:** {rca.get('why_it_happened', '-')}",
        "",
        "### Evidence Cited",
        "",
    ]
    for ev in rca.get("evidence_cited", []):
        lines.append(f"- {ev}")

    lines.extend(["", "## Chronological Timeline", "", "| Stage | Agent | Timestamp | Summary |", "|---|---|---|---|"])
    for item in timeline:
        lines.append(
            f"| `{item['stage']}` | {item['agent_role']} | `{item['timestamp']}` | {item['summary'].replace('|', '/')} |"
        )

    lines.extend(["", "## Remediation Executions", ""])
    if not fixes:
        lines.append("- No remediations executed yet.")
    else:
        for f in fixes:
            lines.append(
                f"- Fix #{f.id}: `{f.action}` | status=`{f.status}` | executor=`{f.executor}` | output=`{f.output}`"
            )

    return "\n".join(lines) + "\n"


def _pdf_escape(text: str) -> str:
    ascii_safe = text.encode("latin-1", "replace").decode("latin-1")
    return ascii_safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def render_pdf_report(markdown_text: str) -> bytes:
    """Render a valid multi-page PDF-1.4 document from report text lines with zero external binary deps."""
    wrapped_lines: list[str] = []
    for raw_line in markdown_text.splitlines():
        clean = raw_line.strip("# ").replace("`", "")
        if not clean:
            wrapped_lines.append("")
        else:
            wrapped_lines.extend(textwrap.wrap(clean, width=92) or [""])

    lines_per_page = 46
    pages_lines = [
        wrapped_lines[i : i + lines_per_page] for i in range(0, max(1, len(wrapped_lines)), lines_per_page)
    ]

    # Object 1: Catalog, Object 2: Pages, Object 3: Font, followed by Page + Content pairs
    objects: list[str] = []
    num_pages = len(pages_lines)
    page_obj_ids = [4 + idx * 2 for idx in range(num_pages)]

    objects.append("1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    kids = " ".join(f"{pid} 0 R" for pid in page_obj_ids)
    objects.append(f"2 0 obj\n<< /Type /Pages /Kids [{kids}] /Count {num_pages} >>\nendobj\n")
    objects.append("3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n")

    for idx, page_lines in enumerate(pages_lines):
        page_id = 4 + idx * 2
        content_id = page_id + 1
        stream_cmds = ["BT", "/F1 10 Tf", "45 755 Td", "14 TL"]
        for line in page_lines:
            stream_cmds.append(f"({_pdf_escape(line)}) Tj T*")
        stream_cmds.append("ET")
        stream_data = "\n".join(stream_cmds)
        objects.append(
            f"{page_id} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>\nendobj\n"
        )
        objects.append(
            f"{content_id} 0 obj\n<< /Length {len(stream_data.encode('latin-1'))} >>\n"
            f"stream\n{stream_data}\nendstream\nendobj\n"
        )

    chunks = [b"%PDF-1.4\n"]
    offsets = [0]
    pos = len(chunks[0])
    for obj in objects:
        raw = obj.encode("latin-1")
        offsets.append(pos)
        chunks.append(raw)
        pos += len(raw)

    xref_pos = pos
    xref_lines = [f"xref\n0 {len(offsets)}\n0000000000 65535 f \n"]
    for off in offsets[1:]:
        xref_lines.append(f"{off:010d} 00000 n \n")
    trailer = (
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\n"
        f"startxref\n{xref_pos}\n%%EOF\n"
    )
    chunks.append("".join(xref_lines).encode("latin-1"))
    chunks.append(trailer.encode("latin-1"))
    return b"".join(chunks)
