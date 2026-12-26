from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import subprocess
import unittest
from unittest.mock import patch

from orchestrator import cli, main, state_manager


class TestStage1Hardening(unittest.TestCase):

    def test_interactive_cli_prints_real_newline_before_configured_agents(self):
        runtime = type("Runtime", (), {
            "AGENTS": {},
            "CONFIGURATION": {"agents": {}, "routes": {}, "max_agents": 3, "allow_parallel_execution": True, "parallel_execution": False},
            "select_recovery_workflow": staticmethod(lambda: None),
        })()
        output = StringIO()
        with patch("builtins.input", return_value="s"), redirect_stdout(output):
            cli._run_interactive(runtime)
        text = output.getvalue()
        self.assertNotIn("\\nConfigured agents:", text)
        self.assertIn("\nConfigured agents:", text)

    def test_synthesizer_failure_uses_configured_agent_id(self):
        config = dict(main.CONFIGURATION)
        config["agents"] = {"custom_synth": {"command": "mock-cli", "adapter": "command"}}
        config["synthesis_agent"] = "custom_synth"
        failed = subprocess.CompletedProcess(["mock-cli"], 7, "", "boom")
        output = StringIO()
        with patch.object(main, "CONFIGURATION", config), \
             patch.object(main.agent_adapters, "is_available", return_value=True), \
             patch.object(main.agent_adapters, "run", return_value=failed), \
             redirect_stdout(output):
            result = main._run_final_synthesizer(
                "task",
                [{"agent": "a1", "status": "SUCCESS"}],
                "WF-SYNTH-001",
            )
        self.assertFalse(result)
        self.assertIn("[SYNTHESIZER] custom_synth execution failed: 7", output.getvalue())
        self.assertNotIn("Codex execution failed", output.getvalue())

    def test_parallel_summary_counts_only_truthy_successful_agents(self):
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            workflows_dir = root / "state" / "workflows"
            results_dir = root / "results"
            with patch.object(state_manager, "WORKFLOW_DIR", workflows_dir), \
                 patch.object(state_manager, "PROJECT_ROOT", root), \
                 patch.object(main, "RESULT_DIR", results_dir), \
                 patch.object(main, "PROJECT_ROOT", root):
                wf = state_manager.create_workflow(
                    "parallel summary task",
                    ["alpha", "beta"],
                    execution_mode="parallel",
                )
                wf_id = wf["workflow_id"]
                state_manager.update_workflow_status(wf_id, "RUNNING")

                ok_result = {
                    "schema_version": "1.0",
                    "task_id": "TASK-ALPHA-1",
                    "agent": "alpha",
                    "status": "SUCCESS",
                    "summary": "ok",
                    "findings": [],
                    "risks": [],
                    "recommendations": [],
                    "files_changed": [],
                    "next_steps": [],
                }
                output = StringIO()
                with patch.object(main, "run_parallel_agents", return_value=[ok_result, False]), \
                     redirect_stdout(output):
                    exit_code = main._execute_workflow(
                        "parallel summary task",
                        ["alpha", "beta"],
                        True,
                        wf_id,
                    )
        self.assertEqual(exit_code, 1)
        self.assertIn("Successful agents: 1/2", output.getvalue())

    def test_extract_json_object_prefers_agent_result_over_debug_json(self):
        noisy_output = (
            'Starting agent...\n'
            '{"debug": true, "step": "init"}\n'
            '```json\n'
            '{\n'
            '  "schema_version": "1.0",\n'
            '  "task_id": "TASK-123",\n'
            '  "agent": "planner",\n'
            '  "status": "SUCCESS",\n'
            '  "summary": "Real result",\n'
            '  "findings": ["f1"],\n'
            '  "risks": [],\n'
            '  "recommendations": [],\n'
            '  "files_changed": [],\n'
            '  "next_steps": []\n'
            '}\n'
            '```\n'
        )
        extracted = main.extract_json_object(noisy_output)
        self.assertEqual(extracted["task_id"], "TASK-123")
        self.assertEqual(extracted["agent"], "planner")
        self.assertEqual(extracted["summary"], "Real result")

    def test_extract_json_object_falls_back_to_first_valid_dict(self):
        self.assertEqual(main.extract_json_object('log {"a": 1} end'), {"a": 1})

    def test_context_loader_blocks_sensitive_directory_segments(self):
        config = dict(main.CONFIGURATION)
        config["context"] = {
            **main.CONFIGURATION["context"],
            "show_loaded_files": False,
            "restrict_workspace": True,
            "scan_secret_content": True,
        }
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "safe.md").write_text("public documentation", encoding="utf-8")
            (root / "secrets").mkdir()
            (root / "secrets" / "notes.txt").write_text("hidden secret", encoding="utf-8")
            (root / ".aws").mkdir()
            (root / ".aws" / "config.txt").write_text("aws profile info", encoding="utf-8")
            (root / ".ssh").mkdir()
            (root / ".ssh" / "known.txt").write_text("ssh host info", encoding="utf-8")
            with patch.object(main, "PROJECT_ROOT", root), \
                 patch.object(main, "CONFIGURATION", config), \
                 patch.object(main, "BLOCKED_FILE_PATTERNS", ("*secret*", ".env", ".env.*")):
                enhanced, loaded = main.read_task_files(
                    "Read safe.md secrets/notes.txt .aws/config.txt .ssh/known.txt"
                )
        self.assertEqual(loaded, ["safe.md"])
        self.assertIn("public documentation", enhanced)
        self.assertNotIn("hidden secret", enhanced)
        self.assertNotIn("aws profile info", enhanced)
        self.assertNotIn("ssh host info", enhanced)

    def test_context_loader_blocks_expanded_secret_patterns(self):
        config = dict(main.CONFIGURATION)
        config["context"] = {
            **main.CONFIGURATION["context"],
            "show_loaded_files": False,
            "restrict_workspace": True,
            "scan_secret_content": True,
        }
        samples = {
            "gh_pat.md": "token=github_pat_" + "A" * 24,
            "google.md": "key=" + "AIza" + "B" * 35,
            "slack.md": "hook=xoxb-" + "123456-abcdef-xyz",
            "bearer.md": "Authorization: Bearer " + "a.b.c_" * 5,
            "pgp.md": "-----BEGIN PGP PRIVATE KEY BLOCK-----",
        }
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            for name, content in samples.items():
                (root / name).write_text(content, encoding="utf-8")
            (root / "clean.md").write_text("def hello():\n    return 'world'\n", encoding="utf-8")
            with patch.object(main, "PROJECT_ROOT", root), \
                 patch.object(main, "CONFIGURATION", config):
                enhanced, loaded = main.read_task_files(
                    "Check " + " ".join([*samples.keys(), "clean.md"])
                )
        self.assertEqual(loaded, ["clean.md"])
        self.assertIn("hello", enhanced)

    def test_get_workflow_path_rejects_invalid_ids(self):
        invalid_ids = [
            "TASK-123",
            "WF-../escape",
            "WF-a/b",
            "WF-a\\b",
            "WF-bad space",
            "WF-bad:colon",
            "WF-bad*star",
            "WF-bad\nline",
            "",
            None,
        ]
        for bad_id in invalid_ids:
            with self.subTest(bad_id=bad_id):
                with self.assertRaises(ValueError):
                    state_manager.get_workflow_path(bad_id)

        valid_path = state_manager.get_workflow_path("WF-TEST_001-abc")
        self.assertEqual(valid_path.name, "WF-TEST_001-abc.json")

    def test_atomic_write_leaves_no_temp_files_and_supports_reload(self):
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            workflows_dir = root / "state" / "workflows"
            results_dir = root / "results"
            with patch.object(state_manager, "WORKFLOW_DIR", workflows_dir), \
                 patch.object(main, "RESULT_DIR", results_dir):
                wf = state_manager.create_workflow("atomic test", ["alpha"])
                saved_path = state_manager.save_workflow(wf)
                self.assertTrue(saved_path.is_file())
                self.assertEqual(list(workflows_dir.glob("*.tmp")), [])

                result_path = main.save_structured_result("alpha", "TASK-1", {"ok": True})
                self.assertTrue(result_path.is_file())
                self.assertEqual(json.loads(result_path.read_text(encoding="utf-8")), {"ok": True})
                self.assertEqual(list(results_dir.glob("*.tmp")), [])

        self.assertTrue(callable(state_manager.reload_configuration))
        self.assertTrue(callable(main.reload_configuration))

    def test_generated_workflow_and_task_ids_are_unique_and_digits_only(self):
        import re
        wf_ids = [state_manager.generate_workflow_id() for _ in range(100)]
        task_ids = [main.build_task_spec("alpha", "prompt")["task_id"] for _ in range(100)]
        self.assertEqual(len(set(wf_ids)), 100)
        self.assertEqual(len(set(task_ids)), 100)
        self.assertTrue(all(re.fullmatch(r"WF-[0-9]{20,}", x) for x in wf_ids))
        self.assertTrue(all(re.fullmatch(r"TASK-[0-9]{20,}", x) for x in task_ids))


if __name__ == "__main__":
    unittest.main(verbosity=2)
