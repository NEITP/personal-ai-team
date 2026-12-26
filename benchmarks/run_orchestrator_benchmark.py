"""Reproducible local performance benchmark for Personal AI Team."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import platform
import sys
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from orchestrator import integrity, state_manager, validator  # noqa: E402


def _percentile(values, pct):
    ordered = sorted(values)
    idx = (pct / 100.0) * (len(ordered) - 1)
    lo = int(idx)
    hi = min(lo + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (idx - lo)


def bench_state_persistence(count):
    with TemporaryDirectory(prefix="pat-bench-state-") as tmp:
        wf_dir = Path(tmp) / "state" / "workflows"
        with patch.object(state_manager, "WORKFLOW_DIR", wf_dir), \
             patch.object(state_manager, "PROJECT_ROOT", Path(tmp)):
            t0 = time.perf_counter()
            ids = []
            for i in range(count):
                wf = state_manager.create_workflow(f"bench task {i}", ["alpha", "beta"], execution_mode="sequential")
                state_manager.update_workflow_status(wf["workflow_id"], "RUNNING")
                state_manager.update_workflow_status(wf["workflow_id"], "SUCCESS")
                ids.append(wf["workflow_id"])
            elapsed = time.perf_counter() - t0
            return {
                "workflows": count,
                "total_ms": round(elapsed * 1000, 2),
                "workflows_per_sec": round(count / elapsed, 2),
                "avg_ms_per_workflow": round((elapsed * 1000) / count, 2),
            }


def bench_schema_validation(iterations=500):
    task = {
        "schema_version": "1.0",
        "task_id": "TASK-202612260001",
        "assigned_to": "planner",
        "task_type": "general",
        "objective": "Validate benchmark schema speed",
        "context": {"summary": "bench", "files": []},
        "constraints": ["Read-only"],
        "acceptance_criteria": ["Return valid JSON"],
        "output_format": "json",
    }
    result = {
        "schema_version": "1.0",
        "task_id": "TASK-202612260001",
        "agent": "planner",
        "status": "SUCCESS",
        "summary": "Completed validation benchmark",
        "findings": ["ok"],
        "risks": [],
        "recommendations": [],
        "files_changed": [],
        "next_steps": [],
    }
    latencies_ms = []
    t0 = time.perf_counter()
    for _ in range(iterations):
        s = time.perf_counter()
        ok1, _ = validator.validate_task(task)
        ok2, _ = validator.validate_result(result)
        assert ok1 and ok2
        latencies_ms.append((time.perf_counter() - s) * 1000)
    total = time.perf_counter() - t0
    return {
        "iterations": iterations,
        "ops_per_sec": round(iterations / total, 1),
        "p50_ms": round(_percentile(latencies_ms, 50), 3),
        "p95_ms": round(_percentile(latencies_ms, 95), 3),
    }


def bench_parallel_vs_sequential(num_agents, work_ms=150):
    def do_work(_idx):
        time.sleep(work_ms / 1000.0)
        return True

    t0 = time.perf_counter()
    for i in range(num_agents):
        do_work(i)
    seq_ms = (time.perf_counter() - t0) * 1000

    t1 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=num_agents) as pool:
        list(pool.map(do_work, range(num_agents)))
    par_ms = (time.perf_counter() - t1) * 1000

    return {
        "agents": num_agents,
        "work_ms_each": work_ms,
        "sequential_ms": round(seq_ms, 2),
        "parallel_ms": round(par_ms, 2),
        "speedup_x": round(seq_ms / par_ms, 2),
    }


def bench_recovery_and_integrity(count):
    with TemporaryDirectory(prefix="pat-bench-ig-") as tmp:
        root = Path(tmp)
        wf_dir = root / "state" / "workflows"
        res_dir = root / "results"
        wf_dir.mkdir(parents=True, exist_ok=True)
        res_dir.mkdir(parents=True, exist_ok=True)

        with patch.object(state_manager, "WORKFLOW_DIR", wf_dir), \
             patch.object(state_manager, "PROJECT_ROOT", root):
            for i in range(count):
                wf = state_manager.create_workflow(f"ig task {i}", ["planner"], execution_mode="sequential")
                wf_id = wf["workflow_id"]
                task_id = f"TASK-20261226{i:04d}"
                res_file = res_dir / f"{task_id}_planner.json"
                res_file.write_text(json.dumps({
                    "schema_version": "1.0",
                    "task_id": task_id,
                    "agent": "planner",
                    "status": "SUCCESS",
                    "summary": "ok",
                    "findings": [],
                    "risks": [],
                    "recommendations": [],
                    "files_changed": [],
                    "next_steps": [],
                }), encoding="utf-8")
                state_manager.update_agent_status(wf_id, "planner", "RUNNING", task_id=task_id, result_file=str(res_file.relative_to(root)))
                state_manager.update_agent_status(wf_id, "planner", "SUCCESS", task_id=task_id, result_file=str(res_file.relative_to(root)))
                rep_file = res_dir / f"FINAL-WORKFLOW-{wf_id}.md"
                rep_file.write_text("# Report\n\nBench ok.\n", encoding="utf-8")
                state_manager.set_final_report(wf_id, rep_file)
                state_manager.update_workflow_status(wf_id, "SUCCESS")
                integrity.seal_workflow_integrity(wf_id, project_root=root, result_dir=res_dir)

            t_rec = time.perf_counter()
            incomplete = state_manager.get_incomplete_workflows()
            rec_ms = (time.perf_counter() - t_rec) * 1000
            assert incomplete == []

            t_ver = time.perf_counter()
            report = integrity.verify_all_workflows(workflow_dir=wf_dir, project_root=root, result_dir=res_dir)
            ver_ms = (time.perf_counter() - t_ver) * 1000
            assert report["ok"] and report["counts"]["VERIFIED"] == count

            return {
                "workflows": count,
                "recovery_scan_ms": round(rec_ms, 2),
                "verify_all_ms": round(ver_ms, 2),
                "verify_avg_ms_per_workflow": round(ver_ms / count, 2),
            }


def main():
    results = {
        "environment": {
            "python": platform.python_version(),
            "os": platform.platform(),
            "processor": platform.processor() or platform.machine(),
        },
        "state_persistence": [
            bench_state_persistence(50),
            bench_state_persistence(200),
        ],
        "schema_validation": bench_schema_validation(500),
        "execution_mode": [
            bench_parallel_vs_sequential(2, 150),
            bench_parallel_vs_sequential(3, 150),
        ],
        "recovery_and_integrity": [
            bench_recovery_and_integrity(50),
            bench_recovery_and_integrity(200),
        ],
    }
    print(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
