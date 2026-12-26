"""Workflow telemetry aggregation, percentiles, and audit export."""

from collections import defaultdict
from datetime import datetime
import json
from pathlib import Path

try:
    from . import integrity, state_manager
except ImportError:
    import integrity
    import state_manager


def _percentile(values, pct):
    """Return nearest-rank linear-interpolated percentile for a numeric list."""
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(float(ordered[0]), 3)
    rank = (pct / 100.0) * (len(ordered) - 1)
    lower = int(rank)
    upper = min(lower + 1, len(ordered) - 1)
    weight = rank - lower
    return round(float(ordered[lower] + (ordered[upper] - ordered[lower]) * weight), 3)


def _parse_iso(ts):
    if not ts or not isinstance(ts, str):
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


def workflow_duration_seconds(workflow):
    """Estimate workflow wall duration from metrics or timestamps."""
    start = _parse_iso(workflow.get("created_at"))
    end = _parse_iso(workflow.get("updated_at"))
    if start and end:
        delta = (end - start).total_seconds()
        if delta >= 0:
            return round(delta, 3)

    durations = []
    for agent_state in workflow.get("agents", {}).values():
        metrics = agent_state.get("metrics") or {}
        total = metrics.get("total_duration_seconds")
        if isinstance(total, (int, float)) and total > 0:
            durations.append(float(total))
    synth_dur = (workflow.get("synthesis") or {}).get("duration_seconds")
    if isinstance(synth_dur, (int, float)) and synth_dur > 0:
        durations.append(float(synth_dur))
    if not durations:
        return 0.0
    if workflow.get("execution_mode") == "parallel":
        return round(max(durations), 3)
    return round(sum(durations), 3)


def workflow_cost_usd(workflow):
    total = 0.0
    for agent_state in workflow.get("agents", {}).values():
        cost = (agent_state.get("metrics") or {}).get("cost_usd")
        if isinstance(cost, (int, float)):
            total += float(cost)
    synth_cost = (workflow.get("synthesis") or {}).get("cost_usd")
    if isinstance(synth_cost, (int, float)):
        total += float(synth_cost)
    return round(total, 6)


def _load_workflows(workflow_dir=None):
    target_dir = Path(workflow_dir) if workflow_dir is not None else state_manager.WORKFLOW_DIR
    if not target_dir.is_dir():
        return []
    items = []
    for path in sorted(target_dir.glob("WF-*.json"), reverse=True):
        try:
            with path.open("r", encoding="utf-8") as stream:
                items.append(json.load(stream))
        except (OSError, json.JSONDecodeError):
            continue
    return items


def compute_analytics(workflows=None, workflow_dir=None, project_root=None, result_dir=None):
    """Aggregate KPIs, per-agent latency/retries/cost, and integrity breakdown."""
    if workflows is None:
        workflows = _load_workflows(workflow_dir)

    by_status = defaultdict(int)
    by_mode = defaultdict(int)
    wf_durations = []
    total_cost = 0.0
    total_tokens = 0
    synthesis_durations = []
    synthesis_cost = 0.0

    agent_buckets = defaultdict(lambda: {
        "runs": 0,
        "successes": 0,
        "failures": 0,
        "partials": 0,
        "skipped": 0,
        "retries": 0,
        "durations": [],
        "cost_usd": 0.0,
    })

    integrity_counts = {
        "verified": 0,
        "legacy_valid": 0,
        "tampered": 0,
        "incomplete": 0,
    }

    for wf in workflows:
        status = wf.get("status", "UNKNOWN")
        by_status[status] += 1
        mode = wf.get("execution_mode", "sequential")
        by_mode[mode] += 1

        dur = workflow_duration_seconds(wf)
        wf_durations.append(dur)
        total_cost += workflow_cost_usd(wf)

        synth = wf.get("synthesis") or {}
        if isinstance(synth.get("duration_seconds"), (int, float)):
            synthesis_durations.append(float(synth["duration_seconds"]))
        if isinstance(synth.get("cost_usd"), (int, float)):
            synthesis_cost += float(synth["cost_usd"])
        synth_usage = synth.get("usage")
        if isinstance(synth_usage, dict):
            total_tokens += int(synth_usage.get("total_tokens", 0) or 0)

        for agent_id, agent_state in wf.get("agents", {}).items():
            bucket = agent_buckets[agent_id]
            bucket["runs"] += 1
            a_status = agent_state.get("status", "UNKNOWN")
            if a_status == "SUCCESS":
                bucket["successes"] += 1
            elif a_status == "FAILED":
                bucket["failures"] += 1
            elif a_status == "PARTIAL":
                bucket["partials"] += 1
            elif a_status == "SKIPPED":
                bucket["skipped"] += 1

            metrics = agent_state.get("metrics") or {}
            attempts = int(metrics.get("attempts") or 0)
            if attempts > 1:
                bucket["retries"] += attempts - 1
            a_dur = metrics.get("duration_seconds")
            if isinstance(a_dur, (int, float)):
                bucket["durations"].append(float(a_dur))
            a_cost = metrics.get("cost_usd")
            if isinstance(a_cost, (int, float)):
                bucket["cost_usd"] += float(a_cost)
            usage = metrics.get("usage")
            if isinstance(usage, dict):
                total_tokens += int(usage.get("total_tokens", 0) or 0)

        wf_id = wf.get("workflow_id")
        if wf_id and workflow_dir is not None:
            v = integrity.verify_workflow(
                wf_id,
                workflow_dir=workflow_dir,
                project_root=project_root,
                result_dir=result_dir,
            )
            key = v["status"].lower()
            if key in integrity_counts:
                integrity_counts[key] += 1
        elif wf_id and workflows is not None:
            v = integrity.verify_workflow(
                wf_id,
                workflow_dir=workflow_dir,
                project_root=project_root,
                result_dir=result_dir,
            )
            key = v["status"].lower()
            if key in integrity_counts:
                integrity_counts[key] += 1

    total_workflows = len(workflows)
    success_count = by_status.get("SUCCESS", 0)
    success_rate = round((success_count / total_workflows) * 100.0, 2) if total_workflows else 0.0

    per_agent = {}
    for agent_id in sorted(agent_buckets):
        b = agent_buckets[agent_id]
        durations = b["durations"]
        per_agent[agent_id] = {
            "runs": b["runs"],
            "successes": b["successes"],
            "failures": b["failures"],
            "partials": b["partials"],
            "skipped": b["skipped"],
            "retries": b["retries"],
            "success_rate_pct": round((b["successes"] / b["runs"]) * 100.0, 2) if b["runs"] else 0.0,
            "avg_duration_seconds": round(sum(durations) / len(durations), 3) if durations else None,
            "p50_duration_seconds": _percentile(durations, 50),
            "p95_duration_seconds": _percentile(durations, 95),
            "total_cost_usd": round(b["cost_usd"], 6),
        }

    return {
        "total_workflows": total_workflows,
        "success_rate_pct": success_rate,
        "by_status": dict(sorted(by_status.items())),
        "by_mode": dict(sorted(by_mode.items())),
        "duration": {
            "avg_seconds": round(sum(wf_durations) / len(wf_durations), 3) if wf_durations else 0.0,
            "p50_seconds": _percentile(wf_durations, 50) or 0.0,
            "p95_seconds": _percentile(wf_durations, 95) or 0.0,
        },
        "total_cost_usd": round(total_cost, 6),
        "total_tokens": total_tokens,
        "synthesis": {
            "count": len(synthesis_durations),
            "avg_duration_seconds": (
                round(sum(synthesis_durations) / len(synthesis_durations), 3)
                if synthesis_durations
                else None
            ),
            "total_cost_usd": round(synthesis_cost, 6),
        },
        "integrity": integrity_counts,
        "agents": per_agent,
    }


def export_workflow(
    workflow_id,
    fmt="markdown",
    workflow_dir=None,
    project_root=None,
    result_dir=None,
):
    """Export a standalone audit report for a single workflow in Markdown or JSON."""
    if fmt not in {"markdown", "json"}:
        raise ValueError(f"Unsupported export format: {fmt}")

    workflow, _ = integrity._load_workflow_from_dir(workflow_id, workflow_dir)
    verification = integrity.verify_workflow(
        workflow_id,
        workflow_dir=workflow_dir,
        project_root=project_root,
        result_dir=result_dir,
    )

    agent_results = {}
    for agent_id, agent_state in workflow.get("agents", {}).items():
        ref = agent_state.get("result_file")
        if not ref:
            continue
        path = integrity._resolve_artifact_path(ref, project_root, result_dir)
        if path and path.is_file():
            try:
                agent_results[agent_id] = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                agent_results[agent_id] = None

    report_content = None
    if workflow.get("final_report"):
        report_path = integrity._resolve_artifact_path(
            workflow["final_report"],
            project_root,
            result_dir,
        )
        if report_path and report_path.is_file():
            try:
                report_content = report_path.read_text(encoding="utf-8")
            except OSError:
                report_content = None

    if fmt == "json":
        payload = {
            "workflow": workflow,
            "verification": verification,
            "agent_results": agent_results,
            "final_report_content": report_content,
        }
        return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"

    lines = [
        f"# Workflow Audit Report: {workflow_id}",
        "",
        f"- **Status:** `{workflow.get('status', 'UNKNOWN')}`",
        f"- **Execution Mode:** `{workflow.get('execution_mode', 'sequential')}`",
        f"- **Integrity Verification:** `{verification['status']}` (`SHA-256`)",
        f"- **Created:** `{workflow.get('created_at', '-')}`",
        f"- **Updated:** `{workflow.get('updated_at', '-')}`",
        f"- **Estimated Cost:** `${workflow_cost_usd(workflow):.6f}`",
        "",
        "## Task",
        "",
        workflow.get("task", ""),
        "",
        "## Agent Executions",
        "",
        "| Agent | Status | Attempts | Duration (s) | Cost (USD) |",
        "| :--- | :--- | ---: | ---: | ---: |",
    ]
    for agent_id, agent_state in workflow.get("agents", {}).items():
        metrics = agent_state.get("metrics") or {}
        dur = metrics.get("duration_seconds")
        cost = metrics.get("cost_usd")
        lines.append(
            f"| `{agent_id}` | `{agent_state.get('status', 'UNKNOWN')}` | "
            f"{metrics.get('attempts', 0)} | "
            f"{f'{dur:.3f}' if isinstance(dur, (int, float)) else '-'} | "
            f"{f'${cost:.6f}' if isinstance(cost, (int, float)) else '-'} |"
        )

    lines.extend([
        "",
        "## 3-Layer SHA-256 Integrity Check",
        "",
        f"- **Layer 1 (State Manifest):** `{verification['layers']['state_manifest']['status']}`",
        f"- **Layer 2 (Agent Results):** `{verification['layers']['agent_results']['status']}`",
        f"- **Layer 3 (Final Report):** `{verification['layers']['final_report']['status']}`",
    ])
    for layer_name, layer_data in verification["layers"].items():
        for issue in layer_data.get("issues", []):
            lines.append(f"  - [{layer_name}] {issue}")

    for agent_id, result in agent_results.items():
        if not isinstance(result, dict):
            continue
        lines.extend(["", f"## Agent Output: `{agent_id}`", "", result.get("summary", "")])
        if result.get("findings"):
            lines.extend(["", "### Findings", "", *[f"- {x}" for x in result["findings"]]])
        if result.get("risks"):
            lines.extend(["", "### Risks", "", *[f"- {x}" for x in result["risks"]]])
        if result.get("recommendations"):
            lines.extend(["", "### Recommendations", "", *[f"- {x}" for x in result["recommendations"]]])

    if report_content:
        lines.extend(["", "---", "", report_content.strip()])

    return "\n".join(lines).rstrip() + "\n"
