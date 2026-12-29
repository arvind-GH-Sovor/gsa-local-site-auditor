from __future__ import annotations

import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from gsa_site_check.ai_bots import _parse_robots_text, check_ai_bots, robots_rule_for
from gsa_site_check.inspect import inspect_target

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"


def _start_server(routes: dict):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _handle(self, method: str) -> None:
            route = routes.get(self.path)
            if route is None:
                status, headers, body = 404, {"Content-Type": "text/plain"}, b"not found"
            elif callable(route):
                status, headers, body = route(method, self.headers)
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

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


class EdgeCaseTests(unittest.TestCase):
    def test_meta_charset_decoding_local_and_http(self) -> None:
        # The fixture is encoded as windows-1252 and declares meta charset only.
        local = inspect_target(str(FIXTURES / "weird_encoding.html"))
        self.assertIn("Café", local["title"])
        self.assertEqual(local["h1"]["first"], "Café Demo")
        self.assertNotIn("\ufffd", local["checks"]["meta_description"]["detail"])

        raw = (FIXTURES / "weird_encoding.html").read_bytes()
        server = _start_server({
            "/encoded": (200, {"Content-Type": "text/html"}, raw),
        })
        try:
            base = f"http://127.0.0.1:{server.server_address[1]}"
            remote = inspect_target(base + "/encoded", timeout=5)
            self.assertIn("Café", remote["title"])
            self.assertEqual(remote["h1"]["first"], "Café Demo")
        finally:
            server.shutdown()
            server.server_close()

    def test_nested_and_reversed_jsonld_graph(self) -> None:
        result = inspect_target(
            str(FIXTURES / "nested_graph.html"),
            check_schema_consistency_flag=True,
        )
        self.assertEqual(result["checks"]["json_ld_schema"]["status"], "pass")
        self.assertEqual(sorted(result["json_ld"]["types"]), ["AggregateRating", "Answer", "FAQPage", "LocalBusiness", "PostalAddress", "Question"])
        self.assertEqual(result["schema_consistency"]["status"], "pass")
        self.assertEqual(result["schema_consistency"]["warnings"], [])

    def test_relative_canonical_resolves_against_final_url(self) -> None:
        body = (FIXTURES / "good.html").read_bytes().replace(
            b"https://example.test/", b"/relative-canonical"
        )
        server = _start_server({
            "/relative-canonical": (200, {"Content-Type": "text/html"}, body),
        })
        try:
            base = f"http://127.0.0.1:{server.server_address[1]}"
            url = base + "/relative-canonical"
            result = inspect_target(url, timeout=5)
            self.assertTrue(result["canonical"]["present"])
            self.assertEqual(result["canonical"]["href"], url)
            self.assertTrue(result["canonical"]["self_canonical"])
        finally:
            server.shutdown()
            server.server_close()

    def test_robots_wildcard_and_longest_match_precedence(self) -> None:
        groups = _parse_robots_text(
            "User-agent: *\n"
            "Disallow: /private/\n"
            "Allow: /private/public\n"
            "Disallow: /private/*.pdf$\n"
            "Allow: /same\n"
            "Disallow: /same\n\n"
            "User-agent: OAI-SearchBot\n"
            "Disallow: /only-oai\n"
            "Allow: /\n"
        )
        fallback = robots_rule_for(groups, "UnknownBot", "/private/secret")
        self.assertFalse(fallback["allowed"])
        self.assertEqual(fallback["source"], "*")
        self.assertTrue(robots_rule_for(groups, "UnknownBot", "/private/public/page")["allowed"])
        self.assertFalse(robots_rule_for(groups, "UnknownBot", "/private/report.pdf")["allowed"])
        self.assertTrue(robots_rule_for(groups, "UnknownBot", "/same")["allowed"])
        self.assertFalse(robots_rule_for(groups, "OAI-SearchBot", "/only-oai/x")["allowed"])
        self.assertTrue(robots_rule_for(groups, "OAI-SearchBot", "/public")["allowed"])
        self.assertEqual(robots_rule_for(groups, "OAI-SearchBot", "/public")["source"], "specific")

    def test_small_static_page_with_single_external_script_not_spa_warning(self) -> None:
        html = (
            "<!doctype html><html><head><title>Small Static</title></head><body>"
            "<h1>Small Static</h1><p>This static page has enough visible prose to be readable "
            "for people and should not be treated as an empty SPA shell despite one script tag.</p>"
            '<script src="/analytics.js"></script></body></html>'
        )
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False, encoding="utf-8") as handle:
            handle.write(html)
            path = handle.name
        try:
            result = inspect_target(path)
            self.assertFalse(result["spa_shell"]["warning"])
        finally:
            Path(path).unlink(missing_ok=True)

    def test_cdn_challenge_body_markers_via_bot_probe(self) -> None:
        def page_route(method, headers):
            ua = headers.get("User-Agent", "")
            if ua.startswith("PerplexityBot"):
                return (403, {"Content-Type": "text/html"}, b"<html>geo.captcha-delivery.com</html>")
            return (200, {"Content-Type": "text/html"}, b"<html><body><h1>OK</h1></body></html>")

        server = _start_server({
            "/robots.txt": (404, {"Content-Type": "text/plain"}, b"not found"),
            "/page": page_route,
        })
        try:
            base = f"http://127.0.0.1:{server.server_address[1]}"
            result = check_ai_bots(base + "/page", timeout=5, bot_delay_ms=0)
            bot = next(item for item in result["bots"] if item["bot"] == "PerplexityBot")
            self.assertIn("datadome_captcha", bot["http"]["block_codes"])
            self.assertTrue(bot["edge_trap"])
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
