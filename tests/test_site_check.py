from __future__ import annotations

import json
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from gsa_site_check.inspect import inspect_target, parse_llms_txt, render_markdown
from gsa_site_check.parser import analyze_json_ld, parse_html

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"


class FixtureHTTPHandler(BaseHTTPRequestHandler):
    routes = {
        "/": ("good.html", "text/html; charset=utf-8"),
        "/missing": ("missing.html", "text/html; charset=utf-8"),
        "/llms.txt": ("llms-good.txt", "text/plain; charset=utf-8"),
    }

    def do_GET(self) -> None:  # noqa: N802
        route = self.routes.get(self.path)
        if not route:
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b"not found")
            return
        filename, content_type = route
        body = (FIXTURES / filename).read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return


class SiteCheckTests(unittest.TestCase):
    def test_good_fixture_all_checks_pass(self) -> None:
        result = inspect_target(str(FIXTURES / "good.html"))
        self.assertEqual(result["source"], "local_file")
        self.assertEqual(result["summary"]["passed"], 4)
        self.assertEqual(result["summary"]["failed"], 0)
        self.assertEqual(result["summary"]["not_applicable"], 1)
        self.assertEqual(result["checks"]["h1"]["status"], "pass")
        self.assertEqual(result["checks"]["h1"]["count"], 1)
        self.assertEqual(result["checks"]["meta_description"]["status"], "pass")
        self.assertEqual(result["checks"]["json_ld_schema"]["status"], "pass")
        self.assertIn("Bakery", result["checks"]["json_ld_schema"]["types"])
        self.assertEqual(result["checks"]["canonical"]["status"], "pass")
        self.assertEqual(result["checks"]["response_time"]["status"], "not_applicable")

    def test_missing_fixture_fails_required_checks(self) -> None:
        result = inspect_target(str(FIXTURES / "missing.html"))
        for key in ("h1", "meta_description", "json_ld_schema", "canonical"):
            self.assertEqual(result["checks"][key]["status"], "fail", key)
        self.assertEqual(result["summary"]["failed"], 4)

    def test_malformed_json_ld_fails_schema(self) -> None:
        html = (FIXTURES / "bad_jsonld.html").read_text(encoding="utf-8")
        parsed = parse_html(html)
        schema = analyze_json_ld(parsed.json_ld_blocks)
        self.assertEqual(schema["block_count"], 1)
        self.assertEqual(schema["valid_blocks"], 0)
        self.assertEqual(len(schema["invalid_blocks"]), 1)
        result = inspect_target(str(FIXTURES / "bad_jsonld.html"))
        self.assertEqual(result["checks"]["json_ld_schema"]["status"], "fail")
        self.assertEqual(result["checks"]["h1"]["status"], "pass")

    def test_parse_llms_txt_shape(self) -> None:
        good = parse_llms_txt((FIXTURES / "llms-good.txt").read_text(encoding="utf-8"))
        bad = parse_llms_txt((FIXTURES / "llms-bad.txt").read_text(encoding="utf-8"))
        self.assertTrue(good["format_ok"])
        self.assertGreaterEqual(good["heading_count"], 2)
        self.assertGreaterEqual(good["link_count"], 2)
        self.assertFalse(bad["format_ok"])

    def test_render_markdown_table(self) -> None:
        result = inspect_target(str(FIXTURES / "good.html"), check_llms_txt_flag=True)
        markdown = render_markdown(result)
        self.assertIn("| H1 | PASS |", markdown)
        self.assertIn("| llms.txt | NOT_APPLICABLE |", markdown)

    def test_http_target_and_llms_txt(self) -> None:
        server = ThreadingHTTPServer(("127.0.0.1", 0), FixtureHTTPHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{server.server_address[1]}"
            result = inspect_target(base + "/", check_llms_txt_flag=True)
            self.assertEqual(result["source"], "url")
            self.assertEqual(result["http_status"], 200)
            self.assertEqual(result["checks"]["h1"]["status"], "pass")
            self.assertEqual(result["checks"]["json_ld_schema"]["status"], "pass")
            self.assertEqual(result["checks"]["response_time"]["status"], "pass")
            self.assertIsNotNone(result["timings"]["ttfb_ms"])
            self.assertIsNotNone(result["timings"]["total_ms"])
            self.assertEqual(result["checks"]["llms_txt"]["status"], "pass")
            self.assertEqual(result["checks"]["llms_txt"]["heading_count"], 2)
            self.assertEqual(result["checks"]["llms_txt"]["link_count"], 2)
        finally:
            server.shutdown()
            server.server_close()

    def test_cli_json_and_markdown(self) -> None:
        json_run = subprocess.run(
            [sys.executable, "-m", "gsa_site_check", str(FIXTURES / "good.html"), "--format", "json"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
        parsed = json.loads(json_run.stdout)
        self.assertEqual(parsed["tool"], "gsa-site-check")
        self.assertEqual(parsed["checks"]["h1"]["status"], "pass")

        md_run = subprocess.run(
            [sys.executable, "-m", "gsa_site_check", str(FIXTURES / "good.html"), "--format", "markdown"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("| Check | Status | Detail |", md_run.stdout)

    def test_invalid_target_returns_error_code(self) -> None:
        run = subprocess.run(
            [sys.executable, "-m", "gsa_site_check", "no-such-file.html"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(run.returncode, 2)
        self.assertIn("target must be", run.stderr)


if __name__ == "__main__":
    unittest.main()
