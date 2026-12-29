from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from gsa_site_check.ai_bots import CAVEAT
from gsa_site_check.inspect import inspect_target, parse_llms_txt

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"


def _fixture_bytes(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def start_server(routes: dict):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _handle(self, method: str) -> None:
            self.__class__.requests.append((method, self.path, self.headers.get("User-Agent", "")))
            route = routes.get(self.path)
            if route is None:
                status, headers, body = 404, {"Content-Type": "text/plain"}, b"not found"
            elif callable(route):
                status, headers, body = route(method, self.headers)
            elif isinstance(route, dict) and method in route:
                status, headers, body = route[method]
            else:
                status, headers, body = route
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if method != "HEAD":
                self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            self._handle("GET")

        def do_HEAD(self) -> None:  # noqa: N802
            self._handle("HEAD")

        def log_message(self, format: str, *args) -> None:  # noqa: A002
            return

    Handler.routes = routes
    Handler.requests = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, Handler.requests


def run_cli(args: list[str], cwd: Path = ROOT, env: dict | None = None) -> subprocess.CompletedProcess:
    run_env = dict(os.environ)
    run_env["PYTHONPATH"] = str(ROOT)
    if env:
        run_env.update(env)
    return subprocess.run(
        [sys.executable, "-m", "gsa_site_check", *args],
        cwd=cwd, env=run_env, capture_output=True, text=True,
    )


class V02Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.tmp = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _save_baseline(self, target: str, name: str = "seo-contract.json", extra: list[str] | None = None) -> Path:
        path = self.tmp / name
        args = [target, "--save-baseline", str(path), "--format", "json"] + (extra or [])
        run = run_cli(args)
        self.assertEqual(run.returncode, 0, run.stderr)
        return path

    def test_noindex_meta_and_header_drift_exit_1(self) -> None:
        baseline = self._save_baseline(str(FIXTURES / "good.html"))
        contract = json.loads(baseline.read_text(encoding="utf-8"))
        self.assertEqual(contract["schema"], "gsa-site-check-contract-v1")
        self.assertEqual(list(contract.keys()), sorted(contract.keys()))

        meta_run = run_cli([
            str(FIXTURES / "noindex-regression.html"), "--diff", str(baseline),
            "--fail-on", "error", "--format", "json",
        ])
        self.assertEqual(meta_run.returncode, 1, meta_run.stderr)
        meta_data = json.loads(meta_run.stdout)
        codes = {item["code"] for item in meta_data["findings"]}
        self.assertIn("noindex_introduced", codes)
        self.assertEqual(meta_data["diff"]["counts"]["error"], 1)

        server, _ = start_server({
            "/good": (200, {"Content-Type": "text/html"}, _fixture_bytes("good.html")),
            "/noindex-header": (200, {
                "Content-Type": "text/html",
                "X-Robots-Tag": "noindex",
            }, _fixture_bytes("good.html")),
        })
        try:
            base_url = f"http://127.0.0.1:{server.server_address[1]}"
            header_base = self._save_baseline(base_url + "/good", name="header-contract.json")
            header_run = run_cli([
                base_url + "/noindex-header", "--diff", str(header_base),
                "--fail-on", "error", "--format", "json",
            ])
            self.assertEqual(header_run.returncode, 1, header_run.stderr)
            header_data = json.loads(header_run.stdout)
            self.assertIn("noindex_introduced", {item["code"] for item in header_data["findings"]})
        finally:
            server.shutdown()
            server.server_close()

    def test_redirect_and_canonical_drift_exit_1_and_summary(self) -> None:
        baseline = self._save_baseline(str(FIXTURES / "good.html"))
        landing = _fixture_bytes("good.html").replace(
            b"https://example.test/", b"https://staging.example.test/landing"
        )
        server, _ = start_server({
            "/redirect": (302, {"Location": "/landing"}, b""),
            "/landing": (200, {"Content-Type": "text/html"}, landing),
        })
        try:
            base_url = f"http://127.0.0.1:{server.server_address[1]}"
            summary_path = self.tmp / "summary.md"
            run = run_cli([
                base_url + "/redirect", "--diff", str(baseline), "--fail-on", "error",
                "--format", "json", "--summary-out", str(summary_path),
            ])
            self.assertEqual(run.returncode, 1, run.stderr)
            data = json.loads(run.stdout)
            codes = {item["code"] for item in data["findings"]}
            self.assertIn("canonical_drift", codes)
            self.assertIn("redirect_chain_changed", codes)
            self.assertTrue(any(item["severity"] == "error" and item["code"] == "canonical_drift"
                                for item in data["findings"]))
            summary = summary_path.read_text(encoding="utf-8")
            self.assertIn("## Deploy contract diff", summary)
            self.assertIn("canonical_drift", summary)

            step_path = self.tmp / "step-summary.md"
            step_run = run_cli([
                base_url + "/redirect", "--diff", str(baseline), "--fail-on", "error",
                "--github-step-summary", "--format", "json",
            ], env={"GITHUB_STEP_SUMMARY": str(step_path)})
            self.assertEqual(step_run.returncode, 1, step_run.stderr)
            self.assertIn("canonical_drift", step_path.read_text(encoding="utf-8"))
        finally:
            server.shutdown()
            server.server_close()

    def test_schema_consistency_warnings_and_phone_normalization(self) -> None:
        result = inspect_target(
            str(FIXTURES / "schema_mismatch.html"),
            check_schema_consistency_flag=True,
        )
        schema = result["schema_consistency"]
        self.assertEqual(schema["status"], "warn")
        messages = [item["message"] for item in schema["warnings"]]
        self.assertFalse(any("+1 555 010 0100" in message for message in messages))
        self.assertIn("JSON-LD telephone +1 555 0199 was not found in visible page text.", messages)
        self.assertTrue(any("FAQPage question 'Do you offer gluten-free cakes?'" in message for message in messages))
        self.assertTrue(any("@id reference '#missing' is dangling" in message for message in messages))
        self.assertTrue(any("@id is empty or malformed" in message for message in messages))
        self.assertTrue(any("streetAddress '999 Missing Way'" in message for message in messages))
        self.assertFalse(any("ratingValue '4.9'" in message for message in messages))
        self.assertFalse(any("reviewCount '42'" in message for message in messages))

        warn_only = run_cli([
            str(FIXTURES / "schema_mismatch.html"), "--check-schema-consistency",
            "--fail-on", "error", "--format", "json",
        ])
        self.assertEqual(warn_only.returncode, 0, warn_only.stderr)
        warn_gate = run_cli([
            str(FIXTURES / "schema_mismatch.html"), "--check-schema-consistency",
            "--fail-on", "warn", "--format", "json",
        ])
        self.assertEqual(warn_gate.returncode, 1, warn_gate.stderr)

    def test_sameas_cap_and_http_fallbacks(self) -> None:
        server, requests = start_server({
            "/s1": {"HEAD": (405, {}, b""), "GET": (200, {}, b"ok")},
            "/s2": {"HEAD": (403, {}, b""), "GET": (200, {}, b"ok")},
            "/s3": (302, {"Location": "/s3-target"}, b""),
            "/s3-target": (200, {}, b"ok"),
            "/s4": {
                "HEAD": (403, {"cf-mitigated": "challenge"}, b""),
                "GET": (403, {"cf-mitigated": "challenge", "Content-Type": "text/html"},
                        b"<html><title>Just a moment...</title></html>"),
            },
            "/s5": (200, {}, b"ok"),
            "/s6": (200, {}, b"ok"),
        })
        try:
            base_url = f"http://127.0.0.1:{server.server_address[1]}"
            urls = [base_url + f"/s{i}" for i in range(1, 7)]
            html = f"""<!doctype html><html><head><title>sameAs Demo</title>
            <meta name="description" content="Synthetic sameAs demo.">
            <link rel="canonical" href="https://example.test/sameas">
            <script type="application/ld+json">{{"@context":"https://schema.org","@type":"Organization","sameAs":{json.dumps(urls)}}}</script>
            </head><body><h1>sameAs Demo</h1></body></html>"""
            page = self.tmp / "sameas.html"
            page.write_text(html, encoding="utf-8")
            result = inspect_target(
                str(page), check_schema_consistency_flag=True, check_sameas=True, timeout=5,
            )
            same_as = result["schema_consistency"]["same_as"]
            self.assertEqual(len(same_as["checked"]), 5)
            self.assertEqual(same_as["skipped"], 1)
            by_url = {item["url"]: item for item in same_as["checked"]}
            self.assertNotIn(base_url + "/s6", by_url)
            self.assertEqual(by_url[base_url + "/s1"]["method"], "GET")
            self.assertEqual(by_url[base_url + "/s1"]["fallback_from_head_status"], 405)
            self.assertEqual(by_url[base_url + "/s2"]["method"], "GET")
            self.assertEqual(by_url[base_url + "/s2"]["fallback_from_head_status"], 403)
            self.assertEqual(by_url[base_url + "/s3"]["method"], "HEAD")
            self.assertGreaterEqual(len(by_url[base_url + "/s3"]["redirects"]), 1)
            self.assertEqual(by_url[base_url + "/s4"]["method"], "GET")
            self.assertIn("cf_mitigated", by_url[base_url + "/s4"]["block_codes"])
            self.assertEqual(by_url[base_url + "/s5"]["method"], "HEAD")
            self.assertFalse(any(path == "/s6" for _, path, _ in requests))
            self.assertEqual(sum(1 for _, path, _ in requests if path == "/s1"), 2)
            self.assertEqual(sum(1 for _, path, _ in requests if path == "/s2"), 2)
        finally:
            server.shutdown()
            server.server_close()

    def test_ai_bots_edge_trap_google_extended_and_caveat(self) -> None:
        good = _fixture_bytes("good.html")

        def page_route(method, headers):
            ua = headers.get("User-Agent", "")
            if ua.startswith("OAI-SearchBot"):
                return (403, {"Content-Type": "text/html", "cf-mitigated": "challenge"},
                        b"<html><title>Just a moment...</title><body>Just a moment...</body></html>")
            return (200, {"Content-Type": "text/html"}, good)

        robots = (
            "User-agent: OAI-SearchBot\nAllow: /\n\n"
            "User-agent: Google-Extended\nDisallow: /\n\n"
            "User-agent: *\nDisallow: /private\nAllow: /\n"
        )
        server, requests = start_server({
            "/robots.txt": (200, {"Content-Type": "text/plain"}, robots.encode()),
            "/page": page_route,
        })
        try:
            base_url = f"http://127.0.0.1:{server.server_address[1]}"
            run = run_cli([
                base_url + "/page", "--check-ai-bots", "--bot-delay-ms", "0",
                "--format", "json",
            ])
            self.assertEqual(run.returncode, 0, run.stderr)
            data = json.loads(run.stdout)
            ai_bots = data["ai_bots"]
            self.assertEqual(ai_bots["caveat"], CAVEAT)
            self.assertIn("Authorized-use-only", ai_bots["authorized_use_warning"])
            bots = {item["bot"]: item for item in ai_bots["bots"]}
            self.assertIn("OAI-SearchBot", bots)
            self.assertTrue(bots["OAI-SearchBot"]["robots"]["allowed"])
            self.assertEqual(bots["OAI-SearchBot"]["http"]["status"], 403)
            self.assertIn("cf_mitigated", bots["OAI-SearchBot"]["http"]["block_codes"])
            self.assertTrue(bots["OAI-SearchBot"]["edge_trap"])
            self.assertFalse(bots["Google-Extended"]["sent_http"])
            self.assertIsNone(bots["Google-Extended"]["http"])
            self.assertFalse(bots["Google-Extended"]["robots"]["allowed"])
            self.assertIn("robots.txt token only", bots["Google-Extended"]["note"])
            self.assertIn("robots.txt may not govern", bots["ChatGPT-User"]["note"])
            self.assertTrue(bots["GPTBot"]["sent_http"])
            sent_uas = [ua for _, _, ua in requests]
            self.assertFalse(any(ua.startswith("Google-Extended") for ua in sent_uas))
            self.assertTrue(any(ua.startswith("OAI-SearchBot") for ua in sent_uas))
            markdown = run_cli([
                base_url + "/page", "--check-ai-bots", "--bot-delay-ms", "0",
                "--format", "markdown",
            ])
            self.assertEqual(markdown.returncode, 0, markdown.stderr)
            self.assertIn(CAVEAT, markdown.stdout)
            self.assertIn("Authorized-use-only", markdown.stdout)
        finally:
            server.shutdown()
            server.server_close()

    def test_llms_best_practice_warnings_and_full_probe(self) -> None:
        good = _fixture_bytes("good.html")
        bad_llms = (
            "## Pages\n\n> Synthetic fixture without an H1.\n\n"
            "- [Contact](mailto:hello)\n- [About](/about/)\n"
        )
        server, _ = start_server({
            "/page": (200, {"Content-Type": "text/html"}, good),
            "/llms.txt": (200, {"Content-Type": "text/plain; charset=utf-8"}, bad_llms.encode()),
            "/llms-full.txt": (200, {"Content-Type": "text/plain; charset=utf-8"}, b"# Full\n"),
        })
        try:
            base_url = f"http://127.0.0.1:{server.server_address[1]}"
            run = run_cli([base_url + "/page", "--llms-txt", "--format", "json"])
            self.assertEqual(run.returncode, 0, run.stderr)
            data = json.loads(run.stdout)
            llms = data["checks"]["llms_txt"]
            self.assertEqual(llms["http_status"], 200)
            self.assertEqual(llms["content_type"], "text/plain; charset=utf-8")
            self.assertIn("Missing H1 heading.", llms["warnings"])
            self.assertIn("Contains mailto: link(s).", llms["warnings"])
            self.assertIn("Contains relative link(s).", llms["warnings"])
            self.assertEqual(llms["status"], "warn")
            self.assertTrue(llms["llms_full"]["available"])
            self.assertEqual(llms["llms_full"]["http_status"], 200)
        finally:
            server.shutdown()
            server.server_close()

        missing_h1 = parse_llms_txt((FIXTURES / "llms-missing-h1.txt").read_text(encoding="utf-8"))
        self.assertIn("Missing H1 heading.", missing_h1["warnings"])
        prose = parse_llms_txt((FIXTURES / "llms-prose-only.txt").read_text(encoding="utf-8"))
        self.assertIn("Prose-only file: no Markdown links found.", prose["warnings"])
        mailto_relative = parse_llms_txt((FIXTURES / "llms-mailto-relative.txt").read_text(encoding="utf-8"))
        self.assertIn("Contains mailto: link(s).", mailto_relative["warnings"])
        self.assertIn("Contains relative link(s).", mailto_relative["warnings"])

    def test_empty_spa_shell_warning(self) -> None:
        result = inspect_target(str(FIXTURES / "spa_shell.html"))
        self.assertTrue(result["spa_shell"]["warning"])
        self.assertGreaterEqual(result["spa_shell"]["ratio"], 2.0)
        good = inspect_target(str(FIXTURES / "good.html"))
        self.assertFalse(good["spa_shell"]["warning"])

    def test_sarif_structure_and_repo_relative_uri(self) -> None:
        server, _ = start_server({
            "/good": (200, {"Content-Type": "text/html"}, _fixture_bytes("good.html")),
            "/noindex": (200, {"Content-Type": "text/html", "X-Robots-Tag": "noindex"},
                         _fixture_bytes("good.html")),
        })
        try:
            base_url = f"http://127.0.0.1:{server.server_address[1]}"
            save = run_cli([
                base_url + "/good", "--save-baseline", "seo-contract.json", "--format", "json",
            ], cwd=self.tmp)
            self.assertEqual(save.returncode, 0, save.stderr)
            run = run_cli([
                base_url + "/noindex", "--diff", "seo-contract.json", "--fail-on", "error",
                "--format", "sarif",
            ], cwd=self.tmp)
            self.assertEqual(run.returncode, 1, run.stderr)
            sarif = json.loads(run.stdout)
            self.assertEqual(sarif["version"], "2.1.0")
            self.assertIn("sarif-2.1.0", sarif["$schema"])
            self.assertEqual(sarif["runs"][0]["tool"]["driver"]["name"], "gsa-site-check")
            self.assertEqual(sarif["runs"][0]["tool"]["driver"]["version"], "0.2.0")
            driver = sarif["runs"][0]["tool"]["driver"]
            self.assertTrue(driver["rules"])
            rule_ids = {rule["id"] for rule in driver["rules"]}
            results = sarif["runs"][0]["results"]
            self.assertTrue(results)
            for result in results:
                self.assertIn(result["ruleId"], rule_ids)
                location = result["locations"][0]["physicalLocation"]
                uri = location["artifactLocation"]["uri"]
                self.assertEqual(uri, "seo-contract.json")
                self.assertFalse(uri.startswith("http://"))
                self.assertFalse(uri.startswith("https://"))
                self.assertEqual(location["region"]["startLine"], 1)
                self.assertIn(base_url + "/noindex", result["message"]["text"])
                self.assertEqual(result["properties"]["targetUrl"], base_url + "/noindex")
        finally:
            server.shutdown()
            server.server_close()

    def test_help_includes_exit_codes_and_ai_bot_warning(self) -> None:
        run = run_cli(["--help"])
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("0 = pass", run.stdout)
        self.assertIn("1 = finding threshold met", run.stdout)
        self.assertIn("2 = usage, IO, network or invalid-baseline error", run.stdout)
        self.assertIn("Authorized-use-only", run.stdout)


if __name__ == "__main__":
    unittest.main()
