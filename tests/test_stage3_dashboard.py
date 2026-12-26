import http.client
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest

from orchestrator import dashboard, demo_runner


class TestStage3Dashboard(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls._temp = TemporaryDirectory(prefix="pat-dash-test-")
        cls.demo_info = demo_runner.run_demo_suite(cls._temp.name, include_tamper_demo=True)
        cls.server = dashboard.create_dashboard_server(
            host="127.0.0.1",
            port=0,
            workflow_dir=cls.demo_info["workflow_dir"],
            project_root=cls.demo_info["base_dir"],
            result_dir=cls.demo_info["result_dir"],
            demo_mode=True,
        )
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=3)
        cls._temp.cleanup()

    def _req(self, method, path):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request(method, path)
            res = conn.getresponse()
            body = res.read().decode("utf-8", errors="replace")
            headers = {k.lower(): v for k, v in res.getheaders()}
            return res.status, headers, body
        finally:
            conn.close()

    def test_loopback_host_enforcement(self):
        for bad_host in ("0.0.0.0", "192.168.1.5", "example.com"):
            with self.subTest(bad_host=bad_host):
                with self.assertRaises(ValueError):
                    dashboard.validate_loopback_host(bad_host)

    def test_security_headers_and_read_only_enforcement(self):
        status, headers, html = self._req("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("Personal AI Team", html)
        self.assertEqual(headers.get("x-content-type-options"), "nosniff")
        self.assertEqual(headers.get("x-frame-options"), "DENY")
        self.assertEqual(headers.get("referrer-policy"), "no-referrer")
        self.assertIn("script-src 'self'", headers.get("content-security-policy", ""))

        for method in ("POST", "PUT", "PATCH", "DELETE"):
            st, hdrs, _ = self._req(method, "/api/workflows")
            self.assertEqual(st, 405)
            self.assertEqual(hdrs.get("allow"), "GET, HEAD")

    def test_static_traversal_and_invalid_workflow_id_rejected(self):
        st, _, _ = self._req("GET", "/static/../dashboard.py")
        self.assertIn(st, (400, 404))
        st, _, _ = self._req("GET", "/api/workflows/WF-bad:id")
        self.assertEqual(st, 400)

    def test_api_endpoints_and_tamper_detection(self):
        st, hdrs, body = self._req("GET", "/api/health")
        self.assertEqual(st, 200)
        self.assertEqual(hdrs.get("cache-control"), "no-store")
        health = json.loads(body)
        self.assertEqual(health["status"], "ok")
        self.assertEqual(health["workflow_count"], 4)
        self.assertTrue(health["demo_mode"])

        st, _, body = self._req("GET", "/api/config")
        self.assertEqual(st, 200)
        cfg = json.loads(body)
        self.assertEqual(cfg["mode"], "demo")
        self.assertNotIn("api_key", body.lower())

        st, _, body = self._req("GET", "/api/stats")
        self.assertEqual(st, 200)
        stats = json.loads(body)
        self.assertEqual(stats["total_workflows"], 4)
        self.assertEqual(stats["integrity"]["verified"], 3)
        self.assertEqual(stats["integrity"]["tampered"], 1)

        st, _, body = self._req("GET", "/api/workflows?status=SUCCESS&mode=parallel")
        self.assertEqual(st, 200)
        wfs = json.loads(body)
        self.assertGreaterEqual(wfs["total"], 1)

        tampered_id = self.demo_info["tampered_workflow_id"]
        st, _, body = self._req("GET", f"/api/workflows/{tampered_id}/verify")
        self.assertEqual(st, 200)
        ver = json.loads(body)
        self.assertEqual(ver["status"], "TAMPERED")
        self.assertEqual(ver["layers"]["agent_results"]["status"], "FAIL")

        st, _, body = self._req("GET", f"/api/workflows/{tampered_id}")
        self.assertEqual(st, 200)
        detail = json.loads(body)
        self.assertEqual(detail["summary"]["integrity_status"], "TAMPERED")

        st, _, body = self._req("GET", f"/api/workflows/{tampered_id}/report")
        self.assertEqual(st, 200)
        rep = json.loads(body)
        self.assertIn("# Final Report", rep["content"])

        st, _, body = self._req("GET", "/api/openapi.json")
        self.assertEqual(st, 200)
        spec = json.loads(body)
        self.assertEqual(spec["openapi"], "3.1.0")
        self.assertIn("/api/workflows/{workflow_id}/verify", spec["paths"])

        st, hdrs, metrics_body = self._req("GET", "/metrics")
        self.assertEqual(st, 200)
        self.assertIn("text/plain", hdrs.get("content-type", ""))
        self.assertIn("pat_workflows_total 4", metrics_body)
        self.assertIn('pat_workflows_by_integrity{status="TAMPERED"} 1', metrics_body)

    def test_static_assets_have_no_unsafe_dom_sinks_or_cdns(self):
        static_dir = Path(__file__).resolve().parents[1] / "orchestrator" / "static"
        app_js = (static_dir / "app.js").read_text(encoding="utf-8")
        index_html = (static_dir / "index.html").read_text(encoding="utf-8")
        for forbidden in (".innerHTML", ".outerHTML", "insertAdjacentHTML", "document.write", "eval("):
            self.assertNotIn(forbidden, app_js)
        for forbidden in ("https://", "http://", "//cdn."):
            self.assertNotIn(forbidden, index_html)


if __name__ == "__main__":
    unittest.main(verbosity=2)
