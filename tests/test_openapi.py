import json
from pathlib import Path
import unittest

from orchestrator.openapi_spec import build_openapi_spec


class TestOpenApiSpec(unittest.TestCase):

    def test_exported_openapi_matches_live_spec_and_covers_all_routes(self):
        repo_root = Path(__file__).resolve().parents[1]
        spec_path = repo_root / "docs" / "openapi.json"
        self.assertTrue(spec_path.is_file(), "docs/openapi.json is missing; run tools/export_openapi.py")

        exported = json.loads(spec_path.read_text(encoding="utf-8"))
        live = build_openapi_spec()
        self.assertEqual(exported["openapi"], "3.1.0")
        self.assertEqual(exported, live)

        expected_paths = {
            "/api/health",
            "/api/config",
            "/api/stats",
            "/api/workflows",
            "/api/workflows/{workflow_id}",
            "/api/workflows/{workflow_id}/verify",
            "/api/workflows/{workflow_id}/report",
            "/api/openapi.json",
        }
        self.assertTrue(expected_paths.issubset(set(exported["paths"].keys())))


if __name__ == "__main__":
    unittest.main(verbosity=2)
