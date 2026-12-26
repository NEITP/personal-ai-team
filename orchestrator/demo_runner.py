"""Zero-dependency built-in mock adapter and isolated demo workflow suite."""

import argparse
from contextlib import contextmanager, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import re
import sys
import time

try:
    from . import integrity, state_manager
except ImportError:
    import integrity
    import state_manager


ROLE_PROFILES = {
    "planner": {
        "summary": "Decomposed the request into explicit milestones, contracts, and acceptance checks.",
        "findings": [
            "Workflow state transitions are serialized via cross-process file locks.",
            "Schema validation enforces strict task_id and agent matching before handoff.",
            "Atomic temp-file replacement prevents partial JSON reads during crashes.",
        ],
        "risks": [
            "Unconfigured external CLIs require user setup before live execution.",
        ],
        "recommendations": [
            "Verify config/agents.yaml and routing rules via `config-check`.",
            "Run isolated `demo` workflows before presenting live system status.",
        ],
    },
    "reviewer": {
        "summary": "Independently audited the plan for security boundaries, failure recovery, and testability.",
        "findings": [
            "Secret-content scanning blocks private keys and provider tokens before prompt injection.",
            "Orphaned result recovery skips unvalidated artifacts to prevent state corruption.",
            "SHA-256 manifest sealing catches post-run edits to results and Markdown reports.",
        ],
        "risks": [
            "Legacy workflows created before sealing report LEGACY_VALID rather than VERIFIED.",
        ],
        "recommendations": [
            "Enable routine `verify` checks in CI and before finalizing audit bundles.",
        ],
    },
    "architect": {
        "summary": "Evaluated module boundaries, concurrency model, and zero-dependency portability.",
        "findings": [
            "Parallel mode executes independent agents concurrently with ThreadPoolExecutor.",
            "Core orchestrator uses only Python stdlib, PyYAML, and jsonschema across OSes.",
            "Local read-only dashboard exposes REST telemetry over loopback HTTP.",
        ],
        "risks": [
            "High parallel concurrency increases disk lock contention on slow filesystems.",
        ],
        "recommendations": [
            "Cap max_agents_per_task appropriately and monitor p95 latency in `stats`.",
        ],
    },
    "security": {
        "summary": "Checked workspace confinement, CSP headers, and read-only enforcement controls.",
        "findings": [
            "Context loader rejects path traversal and sensitive directory segments.",
            "Dashboard binds strictly to loopback hosts and rejects write HTTP verbs.",
            "UI renders DOM and SVG safely via createElement/textContent with zero innerHTML.",
        ],
        "risks": [
            "Operators must avoid exposing local state directories on shared machines.",
        ],
        "recommendations": [
            "Keep logging policies redacting prompts and raw outputs by default.",
        ],
    },
}


def _extract_task_field(prompt, field_name, default):
    match = re.search(rf'"{field_name}"\s*:\s*"([^"]+)"', prompt)
    if match:
        return match.group(1)
    return default


def _build_mock_result(role, prompt, force_fail=False):
    profile = ROLE_PROFILES.get(role, ROLE_PROFILES["planner"])
    task_id = _extract_task_field(prompt, "task_id", f"TASK-DEMO-{role.upper()}")
    agent = _extract_task_field(prompt, "assigned_to", role)
    if force_fail:
        return {
            "schema_version": "1.0",
            "task_id": task_id,
            "agent": agent,
            "status": "FAILED",
            "summary": f"Simulated failure for demo role '{role}'.",
            "findings": [],
            "risks": ["Simulated timeout or upstream provider error."],
            "recommendations": ["Inspect retry policy and rerun workflow."],
            "files_changed": [],
            "next_steps": ["Verify agent availability via doctor."],
        }
    return {
        "schema_version": "1.0",
        "task_id": task_id,
        "agent": agent,
        "status": "SUCCESS",
        "summary": profile["summary"],
        "findings": profile["findings"],
        "risks": profile["risks"],
        "recommendations": profile["recommendations"],
        "files_changed": [],
        "next_steps": ["Review synthesized report and run integrity verification."],
    }


def _build_mock_synthesis(prompt):
    return (
        "# Final Report\n\n"
        "## 1. Executive Summary\n\n"
        "Multi-agent orchestration completed cleanly using isolated demo adapters. "
        "All validated agent findings have been consolidated below and sealed with SHA-256 checksums.\n\n"
        "## 2. Findings\n\n"
        "- Cross-process file leases prevent concurrent recovery races.\n"
        "- Secret-content scanning and directory segment guards protect prompt context.\n"
        "- 3-layer SHA-256 verification detects tampering across state, results, and report files.\n\n"
        "## 3. Agreement and Disagreement\n\n"
        "Agents agree on the core reliability guarantees; no blocking disagreements were reported.\n\n"
        "## 4. Risks\n\n"
        "- Legacy unsealed workflows require manual inspection when SHA-256 manifests are absent.\n\n"
        "## 5. Consolidated Recommendations\n\n"
        "1. Run `config-check` and `doctor` prior to live multi-agent execution.\n"
        "2. Monitor per-agent p95 latency and retry rates in the local dashboard.\n"
        "3. Execute `verify` after workflow completion to detect unauthorized edits.\n\n"
        "## 6. Action Plan\n\n"
        "- Review the workflow timeline and integrity panel in the Web Dashboard.\n"
        "- Export audit reports in Markdown or JSON for documentation.\n\n"
        "## 7. Agent Contributions\n\n"
        "- Structured JSON outputs were validated against `schemas/agent_result.schema.json`.\n"
    )


def _mock_cli_main(argv=None):
    parser = argparse.ArgumentParser(description="Built-in mock agent for demo runs.")
    parser.add_argument("--mock-agent", required=True)
    parser.add_argument("--delay-ms", type=int, default=0)
    parser.add_argument("--fail", action="store_true")
    args = parser.parse_args(argv)

    prompt = sys.stdin.read()
    if args.delay_ms > 0:
        time.sleep(args.delay_ms / 1000.0)

    if args.mock_agent == "synthesizer":
        if args.fail:
            sys.stderr.write("Simulated synthesizer failure.\n")
            return 1
        sys.stdout.write(_build_mock_synthesis(prompt))
        return 0

    payload = _build_mock_result(args.mock_agent, prompt, force_fail=args.fail)
    sys.stdout.write(json.dumps(payload, ensure_ascii=False))
    return 0


@contextmanager
def _isolated_runtime(base_dir):
    """Temporarily point orchestrator storage at an isolated directory."""
    try:
        from . import main as runtime
    except ImportError:
        import main as runtime

    base = Path(base_dir).resolve()
    state_dir = base / "state"
    workflows_dir = state_dir / "workflows"
    results_dir = base / "results"
    logs_dir = base / "logs"
    workflows_dir.mkdir(parents=True, exist_ok=True)
    results_dir.mkdir(parents=True, exist_ok=True)
    logs_dir.mkdir(parents=True, exist_ok=True)

    saved = (
        state_manager.PROJECT_ROOT,
        state_manager.STATE_DIR,
        state_manager.WORKFLOW_DIR,
        state_manager.MAX_AGENTS_PER_WORKFLOW,
        runtime.PROJECT_ROOT,
        runtime.RESULT_DIR,
        runtime.LOG_DIR,
        runtime.LOG_FILE,
        runtime.CONFIGURATION,
    )

    demo_script = str(Path(__file__).resolve())
    demo_agents = {}
    for role in ("planner", "reviewer", "architect", "security", "synthesizer"):
        demo_agents[role] = {
            "name": role,
            "adapter": "command",
            "command": sys.executable,
            "args": [demo_script, "--mock-agent", role, "--delay-ms", "60"],
            "prompt_mode": "stdin",
            "enabled": True,
        }

    demo_config = {
        **runtime.CONFIGURATION,
        "agents": demo_agents,
        "synthesis_agent": "synthesizer",
        "max_agents": 4,
        "allow_parallel_execution": True,
        "parallel_execution": False,
        "max_retries": 0,
        "preserve_logs": False,
        "timeout_seconds": 30,
    }

    state_manager.PROJECT_ROOT = base
    state_manager.STATE_DIR = state_dir
    state_manager.WORKFLOW_DIR = workflows_dir
    state_manager.MAX_AGENTS_PER_WORKFLOW = 4
    runtime.PROJECT_ROOT = base
    runtime.RESULT_DIR = results_dir
    runtime.LOG_DIR = logs_dir
    runtime.LOG_FILE = logs_dir / "agent_runs.log"
    runtime.CONFIGURATION = demo_config
    try:
        yield runtime, base, workflows_dir, results_dir
    finally:
        (
            state_manager.PROJECT_ROOT,
            state_manager.STATE_DIR,
            state_manager.WORKFLOW_DIR,
            state_manager.MAX_AGENTS_PER_WORKFLOW,
            runtime.PROJECT_ROOT,
            runtime.RESULT_DIR,
            runtime.LOG_DIR,
            runtime.LOG_FILE,
            runtime.CONFIGURATION,
        ) = saved


def _attach_demo_telemetry(workflow_id, agent_stats, synthesis_stats=None):
    wf = state_manager.load_workflow(workflow_id)
    for agent_id, stats in agent_stats.items():
        if agent_id in wf["agents"]:
            m = wf["agents"][agent_id].setdefault("metrics", {})
            m["attempts"] = stats.get("attempts", 1)
            m["duration_seconds"] = stats["duration_seconds"]
            m["total_duration_seconds"] = stats.get("total_duration_seconds", stats["duration_seconds"])
            m["usage"] = stats.get("usage")
            m["cost_usd"] = stats.get("cost_usd")
    if synthesis_stats is not None:
        wf["synthesis"] = synthesis_stats
    state_manager.save_workflow(wf)


def run_demo_suite(base_dir, include_tamper_demo=False):
    """Run an isolated multi-agent demo suite through the real orchestrator pipeline."""
    created_ids = []
    tampered_id = None

    with _isolated_runtime(base_dir) as (runtime, base, workflows_dir, results_dir):
        buf = StringIO()
        with redirect_stdout(buf):
            # 1. Sequential 2-agent verified workflow
            runtime.run_workflow(
                "Audit authentication boundaries and propose hardening milestones.",
                ["planner", "reviewer"],
                parallel=False,
            )
            wfs = state_manager.list_workflows()
            wf1_id = wfs[0]["workflow_id"]
            _attach_demo_telemetry(
                wf1_id,
                {
                    "planner": {"attempts": 1, "duration_seconds": 1.24, "usage": {"total_tokens": 1180}, "cost_usd": 0.0042},
                    "reviewer": {"attempts": 1, "duration_seconds": 1.68, "usage": {"total_tokens": 1460}, "cost_usd": 0.0056},
                },
                {"duration_seconds": 0.82, "usage": {"total_tokens": 920}, "cost_usd": 0.0031},
            )
            integrity.seal_workflow_integrity(wf1_id, project_root=base, result_dir=results_dir)
            created_ids.append(wf1_id)

            # 2. Parallel 2-agent verified workflow
            time.sleep(0.01)
            runtime.run_workflow(
                "Evaluate concurrency safety and secret-scanning coverage in parallel.",
                ["architect", "security"],
                parallel=True,
            )
            wfs = state_manager.list_workflows()
            wf2_id = next(w["workflow_id"] for w in wfs if w["workflow_id"] not in created_ids)
            _attach_demo_telemetry(
                wf2_id,
                {
                    "architect": {"attempts": 1, "duration_seconds": 1.05, "usage": {"total_tokens": 980}, "cost_usd": 0.0035},
                    "security": {"attempts": 1, "duration_seconds": 1.18, "usage": {"total_tokens": 1110}, "cost_usd": 0.0039},
                },
                {"duration_seconds": 0.74, "usage": {"total_tokens": 840}, "cost_usd": 0.0028},
            )
            integrity.seal_workflow_integrity(wf2_id, project_root=base, result_dir=results_dir)
            created_ids.append(wf2_id)

            # 3. Partial workflow (second agent simulates failure)
            time.sleep(0.01)
            runtime.CONFIGURATION["agents"]["reviewer"]["args"] = [
                str(Path(__file__).resolve()), "--mock-agent", "reviewer", "--fail",
            ]
            runtime.run_workflow(
                "Review deployment rollback checklist under simulated upstream error.",
                ["planner", "reviewer"],
                parallel=False,
            )
            runtime.CONFIGURATION["agents"]["reviewer"]["args"] = [
                str(Path(__file__).resolve()), "--mock-agent", "reviewer", "--delay-ms", "60",
            ]
            wfs = state_manager.list_workflows()
            wf3_id = next(w["workflow_id"] for w in wfs if w["workflow_id"] not in created_ids)
            _attach_demo_telemetry(
                wf3_id,
                {
                    "planner": {"attempts": 1, "duration_seconds": 1.12, "usage": {"total_tokens": 1020}, "cost_usd": 0.0036},
                    "reviewer": {"attempts": 2, "duration_seconds": 0.94, "total_duration_seconds": 2.08, "usage": {"total_tokens": 310}, "cost_usd": 0.0011},
                },
            )
            integrity.seal_workflow_integrity(wf3_id, project_root=base, result_dir=results_dir)
            created_ids.append(wf3_id)

            # 4. Optional tampered workflow to demonstrate SHA-256 tamper detection
            if include_tamper_demo:
                time.sleep(0.01)
                runtime.run_workflow(
                    "Tamper-detection demo workflow (artifact intentionally modified post-seal).",
                    ["architect", "security"],
                    parallel=True,
                )
                wfs = state_manager.list_workflows()
                tampered_id = next(w["workflow_id"] for w in wfs if w["workflow_id"] not in created_ids)
                _attach_demo_telemetry(
                    tampered_id,
                    {
                        "architect": {"attempts": 1, "duration_seconds": 0.96, "usage": {"total_tokens": 890}, "cost_usd": 0.0031},
                        "security": {"attempts": 1, "duration_seconds": 1.09, "usage": {"total_tokens": 940}, "cost_usd": 0.0033},
                    },
                    {"duration_seconds": 0.65, "usage": {"total_tokens": 710}, "cost_usd": 0.0024},
                )
                integrity.seal_workflow_integrity(tampered_id, project_root=base, result_dir=results_dir)
                wf_tampered = state_manager.load_workflow(tampered_id)
                sec_file = integrity._resolve_artifact_path(
                    wf_tampered["agents"]["security"]["result_file"],
                    base,
                    results_dir,
                )
                tampered_payload = json.loads(sec_file.read_text(encoding="utf-8"))
                tampered_payload["summary"] = "UNTRUSTED EDIT: Post-seal content altered after SHA-256 sealing."
                sec_file.write_text(json.dumps(tampered_payload, ensure_ascii=False, indent=2), encoding="utf-8")
                created_ids.append(tampered_id)

        verification = integrity.verify_all_workflows(
            workflow_dir=workflows_dir,
            project_root=base,
            result_dir=results_dir,
        )

    return {
        "base_dir": str(Path(base_dir).resolve()),
        "workflow_dir": str(workflows_dir),
        "result_dir": str(results_dir),
        "workflow_ids": created_ids,
        "tampered_workflow_id": tampered_id,
        "verification": verification,
    }


if __name__ == "__main__":
    raise SystemExit(_mock_cli_main())
