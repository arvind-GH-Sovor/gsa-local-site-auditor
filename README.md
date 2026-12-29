# gsa-site-check

A small MIT-licensed Python CLI for inspecting one URL or local HTML file against five common single-page technical signals, with an optional `/llms.txt` check.

**Scope:** this is a technical inspection helper only. It is **not** an authority score, ranking predictor, or AI-visibility guarantee. It checks one page at a time and does not crawl a site.

## What it checks

| Check | What is reported |
|---|---|
| H1 | Number of H1 headings and the first H1 text |
| Meta description | Presence, length and excerpt |
| JSON-LD schema | Number of valid JSON-LD blocks and observed `@type` values |
| Canonical | Canonical `<link>` target(s) |
| Response time | HTTP TTFB and total request time for URL targets |
| `llms.txt` (optional) | `/llms.txt` HTTP status, Markdown heading count and Markdown link count |

For `response_time`, URL targets are marked `PASS` or `WARN` against the configurable `--slow-response-ms` threshold (default 2000 ms). Local HTML files report `NOT_APPLICABLE` because there is no network response time. The check reports measured timings; a `WARN` is not a ranking or speed grade.

## Install and run

Requires Python 3.9 or newer. There are no runtime dependencies outside the standard library.

From this directory:

```bash
python3 -m pip install .
gsa-site-check tests/fixtures/good.html --format markdown
```

Or run directly from a checkout without installing:

```bash
python3 -m gsa_site_check tests/fixtures/good.html
python3 -m gsa_site_check tests/fixtures/missing.html --format markdown
```

Inspect a public URL and optionally check `/llms.txt`:

```bash
gsa-site-check https://example.test/ --llms-txt --format json
gsa-site-check https://example.test/ --llms-txt --format markdown --slow-response-ms 1500
```

Options:

```text
--llms-txt              also check /llms.txt status and basic Markdown format (URL targets only)
--format json|markdown  output format (default: json)
--timeout SECONDS       HTTP timeout (default: 15)
--slow-response-ms MS   total response time WARN threshold (default: 2000)
--user-agent STRING     outbound User-Agent header
--version               print version
```

The command exits `0` after a completed inspection, even when checks fail, and exits `2` for an invalid or unreachable target. Use the JSON fields in scripts if you need to gate on specific checks.

## Output

JSON output includes the target, source type, HTTP status, final URL, UTC fetch timestamp, timings, individual checks and a summary count. Markdown output renders the same checks as a table. This sample was generated offline from `tests/fixtures/good.html` and `tests/fixtures/llms-good.txt` using a temporary localhost fixture server, with zero external network requests:

```text
# Site check: http://127.0.0.1:8765/good.html

- Source: url
- Final URL: http://127.0.0.1:8765/good.html
- HTTP status: 200
- Fetched at UTC: 2026-12-29T11:58:27.255174+00:00

| Check | Status | Detail |
|---|---|---|
| H1 | PASS | 1 H1 found; first: Example Local Bakery |
| Meta description | PASS | 56 characters; Synthetic demo page used to test the local site auditor. |
| JSON-LD schema | PASS | 1 valid JSON-LD block(s); types: Bakery |
| Canonical | PASS | https://example.test/ |
| Response time | PASS | TTFB 19.7 ms; total 19.7 ms (threshold 2000 ms). |
| llms.txt | PASS | HTTP 200; 2 Markdown heading(s), 2 Markdown link(s); 1.1 ms. |
```

The `llms.txt` check requires an HTTP response with at least one Markdown heading (`#` through `######`) and one Markdown link (`[label](url)`). It is a basic format check, not a full Markdown or llms.txt specification validator.

## Development and tests

```bash
python3 -m unittest discover -s tests -v
```

Tests and README examples use only synthetic fixtures in `tests/fixtures/`. The HTTP test uses a temporary localhost server and makes no external network request.

## Limitations

- Static HTML only: no JavaScript execution, browser rendering or authenticated pages.
- One URL or one local file per run; no site crawl and no bulk dataset.
- Checks presence and basic structure; they do not prove content quality, legal compliance, indexation, ranking or AI citation.
- Response time is a single request observation, not a field performance or Core Web Vitals measurement.
- Use only on URLs or files you are authorized to inspect and follow the target site's terms and robots policy.

## Background

For a public example of a single-page technical benchmark that reports these five signals alongside other checks, see [State of US Trade Websites 2026](https://guidedsuccessacademy.com/state-of-us-trade-websites-2026/). That page is background only; this tool is independent and does not publish or bundle that benchmark's data.

## Contributing and license

See [CONTRIBUTING.md](CONTRIBUTING.md). Released under the [MIT License](LICENSE).
