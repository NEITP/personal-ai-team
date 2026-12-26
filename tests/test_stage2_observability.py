from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from orchestrator import analytics, demo_runner, integrity, main, state_manager


class TestStage2Observability(unittest.TestCase):

    def _create_verified_workflow(self, root):
        workflows_dir = root / "state" / "workflows"
        results_dir = root / "results"
        workflows_dir.mkdir(parents=True, exist_ok=True)
        results_dir.mkdir(parents=True, exist_ok=True)

        with patch.object(state_manager, "WORKFLOW_DIR", workflows_dir), \
             patch.object(state_manager, "PROJECT_ROOT", root):
            wf = state_manager.create_workflow("Audit API security", ["planner", "reviewer"], execution_mode="sequential")
            wf_id = wf["workflow_id"]
            for idx, agent in enumerate(("planner", "reviewer"), start=1):
                task_id = f"TASK-202612260000{idx}"
                result_file = results_dir / f"{task_id}_{agent}.json"
                payload = {
                    "schema_version": "1.0",
                    "task_id": task_id,
                    "agent": agent,
                    "status": "SUCCESS",
                    "summary": f"{agent} completed.",
                    "findings": [f"{agent} finding"],
                    "risks": [],
                    "recommendations": [f"{agent} rec"],
                    "files_changed": [],
                    "next_steps": [],
                }
                result_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")
                state_manager.update_agent_status(
                    wf_id, agent, "RUNNING", task_id=task_id, result_file=str(result_file.relative_to(root))
                )
                state_manager.update_agent_status(
                    wf_id, agent, "SUCCESS", task_id=task_id, result_file=str(result_file.relative_to(root))
                )
                state_manager.record_agent_metrics(
                    wf_id, agent, 1.2 * idx, usage={"total_tokens": 500 * idx}, cost_usd=0.002 * idx
                )
            report_file = results_dir / f"FINAL-WORKFLOW-{wf_id}.md"
            report_file.write_text("# Final Report\n\nAll checks passed.\n", encoding="utf-8")
            state_manager.set_final_report(wf_id, report_file)
            state_manager.record_synthesis_metrics(wf_id, 0.5, usage={"total_tokens": 200}, cost_usd=0.001)
            state_manager.update_workflow_status(wf_id, "SUCCESS")
            manifest = integrity.seal_workflow_integrity(wf_id, project_root=root, result_dir=results_dir)
        return wf_id, workflows_dir, results_dir, manifest

    def test_seal_and_verify_passes_all_three_layers(self):
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            wf_id, wf_dir, res_dir, _ = self._create_verified_workflow(root)
            result = integrity.verify_workflow(wf_id, workflow_dir=wf_dir, project_root=root, result_dir=res_dir)

        self.assertEqual(result["status"], "VERIFIED")
        self.assertTrue(result["sealed"])
        self.assertEqual(result["layers"]["state_manifest"]["status"], "PASS")
        self.assertEqual(result["layers"]["agent_results"]["status"], "PASS")
        self.assertEqual(result["layers"]["final_report"]["status"], "PASS")

    def test_detects_tampered_agent_result_and_report(self):
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            wf_id, wf_dir, res_dir, _ = self._create_verified_workflow(root)
            agent_file = res_dir / "TASK-2026122600001_planner.json"
            data = json.loads(agent_file.read_text(encoding="utf-8"))
            data["summary"] = "tampered summary"
            agent_file.write_text(json.dumps(data), encoding="utf-8")

            r1 = integrity.verify_workflow(wf_id, workflow_dir=wf_dir, project_root=root, result_dir=res_dir)
            self.assertEqual(r1["status"], "TAMPERED")
            self.assertEqual(r1["layers"]["agent_results"]["status"], "FAIL")

            report_file = res_dir / f"FINAL-WORKFLOW-{wf_id}.md"
            report_file.write_text("# Tampered\n", encoding="utf-8")
            r2 = integrity.verify_workflow(wf_id, workflow_dir=wf_dir, project_root=root, result_dir=res_dir)
            self.assertEqual(r2["status"], "TAMPERED")
            self.assertEqual(r2["layers"]["final_report"]["status"], "FAIL")

    def test_detects_tampered_manifest_status(self):
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            wf_id, wf_dir, res_dir, _ = self._create_verified_workflow(root)
            wf_path = wf_dir / f"{wf_id}.json"
            wf = json.loads(wf_path.read_text(encoding="utf-8"))
            wf["status"] = "FAILED"
            wf_path.write_text(json.dumps(wf), encoding="utf-8")

            res = integrity.verify_workflow(wf_id, workflow_dir=wf_dir, project_root=root, result_dir=res_dir)
            self.assertEqual(res["status"], "TAMPERED")
            self.assertEqual(res["layers"]["state_manifest"]["status"], "FAIL")

    def test_legacy_unsealed_workflow_reports_legacy_valid(self):
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            wf_id, wf_dir, res_dir, _ = self._create_verified_workflow(root)
            wf_path = wf_dir / f"{wf_id}.json"
            wf = json.loads(wf_path.read_text(encoding="utf-8"))
            wf.pop("integrity", None)
            wf_path.write_text(json.dumps(wf), encoding="utf-8")

            res = integrity.verify_workflow(wf_id, workflow_dir=wf_dir, project_root=root, result_dir=res_dir)
            self.assertEqual(res["status"], "LEGACY_VALID")
            self.assertFalse(res["sealed"])

    def test_analytics_and_export_markdown_and_json(self):
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            wf_id, wf_dir, res_dir, _ = self._create_verified_workflow(root)
            stats = analytics.compute_analytics(workflow_dir=wf_dir, project_root=root, result_dir=res_dir)
            self.assertEqual(stats["total_workflows"], 1)
            self.assertEqual(stats["success_rate_pct"], 100.0)
            self.assertEqual(stats["integrity"]["verified"], 1)
            self.assertEqual(stats["total_tokens"], 1700)
            self.assertAlmostEqual(stats["total_cost_usd"], 0.007, places=6)
            self.assertIn("planner", stats["agents"])
            self.assertIn("reviewer", stats["agents"])

            md = analytics.export_workflow(wf_id, fmt="markdown", workflow_dir=wf_dir, project_root=root, result_dir=res_dir)
            self.assertIn(f"# Workflow Audit Report: {wf_id}", md)
            self.assertIn("VERIFIED", md)

            js = analytics.export_workflow(wf_id, fmt="json", workflow_dir=wf_dir, project_root=root, result_dir=res_dir)
            parsed = json.loads(js)
            self.assertEqual(parsed["verification"]["status"], "VERIFIED")
            self.assertEqual(parsed["workflow"]["workflow_id"], wf_id)

    def test_cli_config_check_doctor_stats_status_verify_json(self):
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            wf_id, wf_dir, res_dir, _ = self._create_verified_workflow(root)

            out = StringIO()
            with redirect_stdout(out):
                rc = main.main(["config-check", "--json"])
            self.assertEqual(rc, 0)
            cfg_report = json.loads(out.getvalue())
            self.assertTrue(cfg_report["ok"])

            out = StringIO()
            with redirect_stdout(out):
                rc = main.main(["doctor", "--json"])
            self.assertEqual(rc, 0)
            doc = json.loads(out.getvalue())
            self.assertTrue(doc["ok"])

            with patch.object(state_manager, "WORKFLOW_DIR", wf_dir), \
                 patch.object(state_manager, "PROJECT_ROOT", root), \
                 patch.object(main, "RESULT_DIR", res_dir):
                out = StringIO()
                with redirect_stdout(out):
                    rc = main.main(["status", wf_id, "--json"])
                self.assertEqual(rc, 0)
                st = json.loads(out.getvalue())
                self.assertEqual(st["workflows"][0]["task"], "[hidden; use --show-task to display]")

                out = StringIO()
                with redirect_stdout(out):
                    rc = main.main(["stats", "--json"])
                self.assertEqual(rc, 0)
                stats_json = json.loads(out.getvalue())
                self.assertEqual(stats_json["total_workflows"], 1)

                out = StringIO()
                with redirect_stdout(out):
                    rc = main.main(["verify", wf_id, "--json"])
                self.assertEqual(rc, 0)
                ver = json.loads(out.getvalue())
                self.assertEqual(ver["status"], "VERIFIED")

                # Tamper and confirm exit code 1
                (res_dir / "TASK-2026122600001_planner.json").write_text('{"bad": true}', encoding="utf-8")
                out = StringIO()
                with redirect_stdout(out):
                    rc = main.main(["verify", wf_id, "--json"])
                self.assertEqual(rc, 1)

    def test_demo_suite_runs_end_to_end_including_tamper_demo(self):
        with TemporaryDirectory() as temp_dir:
            report = demo_runner.run_demo_suite(temp_dir, include_tamper_demo=True)
            self.assertEqual(len(report["workflow_ids"]), 4)
            self.assertIsNotNone(report["tampered_workflow_id"])
            counts = report["verification"]["counts"]
            self.assertEqual(counts["VERIFIED"], 3)
            self.assertEqual(counts["TAMPERED"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
