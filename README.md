# gsa-site-check

[![CI](https://github.com/arvind-GH-Sovor/gsa-local-site-auditor/actions/workflows/ci.yml/badge.svg)](https://github.com/arvind-GH-Sovor/gsa-local-site-auditor/actions/workflows/ci.yml)

> **Zero-dependency SEO and AI-readiness CI linter for the things that actually break in production: noindex drift, bad canonicals, ghost JSON-LD, edge-blocked AI crawlers, weak llms.txt and deploy regressions. No browser. No API keys. No fake visibility score.**

`gsa-site-check` inspects one URL or local HTML file, saves/compares a small deploy contract, and returns JSON, Markdown or SARIF 2.1.0. Python 3.9+ standard library only; MIT licensed.

Created and maintained by [Arvind Jadli](https://orcid.org/0009-0002-5555-015X) at GSA Growth.

## Quick start: deploy-contract diff

```bash
gsa-site-check https://example.test/ --save-baseline seo-contract.json
gsa-site-check https://example.test/ --diff seo-contract.json --fail-on error --format markdown
```

## GitHub Action

```yaml
- uses: arvind-GH-Sovor/gsa-local-site-auditor@v0.2.0
  with:
    url: https://example.test/
    diff: seo-contract.json
    fail-on: error
    format: markdown
```

The action uses the runner's system `python3`; no setup action or package install is required.

## Install and run

The package name is `gsa-local-site-auditor`; the CLI command is `gsa-site-check`. Python 3.9 or newer, no runtime dependencies.

```bash
# Straight from the tagged GitHub release (no PyPI needed):
uvx --from git+https://github.com/arvind-GH-Sovor/gsa-local-site-auditor.git@v0.2.0 gsa-site-check tests/fixtures/good.html --format markdown

# Once published to PyPI:
uvx --from gsa-local-site-auditor gsa-site-check https://example.test/
pipx run --spec gsa-local-site-auditor gsa-site-check https://example.test/
```

Or from a checkout:

```bash
python3 -m pip install .
gsa-site-check tests/fixtures/good.html --format markdown
python3 -m gsa_site_check tests/fixtures/good.html
```

## What it checks

| Area | What is reported |
|---|---|
| Deploy contract | HTTP status, redirect chain and final URL, title, meta robots and `X-Robots-Tag`, canonical/self-canonical/drift, H1 count and first H1, meta description and length, JSON-LD block/parse/type state, TTFB/total ms, SPA-shell warning, optional `llms.txt` state |
| Contract diff | Deterministic findings with error/warn severity, baseline/current values, stable exit codes, Markdown summary |
| SARIF | SARIF 2.1.0 with repo-relative artifact locations and inspected URL in message/properties |
| Ghost schema | Opt-in warn-only JSON-LD vs visible-text checks: telephone, address fields, FAQPage questions, aggregateRating, malformed/dangling `@id`, malformed `sameAs`; optional capped sameAs probe |
| Edge AI bots | Opt-in, authorized-use-only probe comparing robots.txt rules with live HTTP responses for search/citation, user-fetch, agentic-browser and training bots |
| `llms.txt` | Best-practice shape check (not a formal standard): status, Content-Type, H1/H2 structure, blockquote summary, link types and `/llms-full.txt` probe |
| Core signals | H1, meta description, valid JSON-LD presence/types, canonical, TTFB/total response time |

### Diff severity defaults

- **Error:** HTTP >= 400; newly introduced `noindex` (meta or header); lost canonical or cross-origin/staging canonical drift; lost H1; dropped JSON-LD `@type` or newly invalid JSON-LD; lost `/llms.txt` when baselined as present.
- **Warn:** title or meta description change/removal; redirect-chain change; timing regression over thresholds; newly introduced `nofollow`/`nosnippet`; SPA-shell warning; `llms.txt` best-practice warnings; ghost-schema warnings; AI-bot edge-trap warnings.

## Flags

| Flag | Purpose |
|---|---|
| `TARGET [TARGET ...]` | One HTTP(S) URL or local HTML file (multiple local HTML files are supported for simple checks) |
| `--save-baseline PATH` | Write deterministic sorted-key `seo-contract.json` |
| `--diff PATH` | Compare against a baseline contract; default `--fail-on` becomes `error` |
| `--fail-on error\|warn\|none` | Finding threshold; default `error` with `--diff`, else `none` |
| `--format json\|markdown\|sarif` | Output format (default `json`) |
| `--summary-out PATH` | Write Markdown report to a file |
| `--github-step-summary` | Append Markdown report to `$GITHUB_STEP_SUMMARY` |
| `--max-time-ms INT` | Absolute total/TTFB threshold in ms |
| `--max-time-regression-pct FLOAT` | Maximum TTFB/total regression percentage vs baseline |
| `--llms-txt` | Best-practice `llms.txt` shape check plus single `/llms-full.txt` probe |
| `--check-schema-consistency` | Warn-only ghost-schema / visible-text consistency checks |
| `--check-sameas` | Probe up to 5 valid `sameAs` URLs (HEAD, GET fallback on 403/405; no aggressive retries) |
| `--check-ai-bots` | Opt-in authorized-use-only AI-bot edge probe |
| `--bot-delay-ms INT` | Delay between bot probes (default 250 ms) |
| `--slow-response-ms INT` | Legacy response-time WARN threshold (default 2000 ms) |
| `--timeout SECONDS` | HTTP timeout per request (default 15) |
| `--user-agent STRING` | Outbound User-Agent header |
| `--version` | Print version |

## Exit codes

- `0` = pass: no findings meeting `--fail-on`
- `1` = finding threshold met (`--fail-on error` or `warn`)
- `2` = usage, IO, network or invalid-baseline error

## Schema consistency (opt-in)

```bash
gsa-site-check https://example.test/ --check-schema-consistency --check-sameas
```

Warnings are always warnings, never automatic errors. Visible text is built after stripping `<script>`, `<style>`, `<noscript>`, HTML comments and decoding entities. Telephone matching normalizes digits and country-code variants; FAQ, address, rating, `@id` and `sameAs` checks stay conservative and explain any mismatch in plain text.

## AI-bot edge probe (opt-in, authorized use only)

`--check-ai-bots` sends one baseline request plus one request per HTTP-capable bot (default 250 ms delay, no retries). It parses robots.txt per-group rules with longest-match precedence and reports the live status, body-size delta and challenge markers.

**Authorized-use-only probe: run only on domains you own or are explicitly authorized to test.**

**Caveat:** UA-declared probe only. Detects user-agent-based and edge-response differences. It does not verify IP-allowlist or server-log behavior; cross-check vendor IP feeds (e.g., openai.com/gptbot.json, openai.com/searchbot.json, openai.com/chatgpt-user.json, perplexity.ai/perplexitybot.json, claude.com/.well-known/sail).

Bot groups:

- Search/citation: `OAI-SearchBot`, `Claude-SearchBot`, `PerplexityBot`, `Googlebot`, `Applebot`
- User fetch: `ChatGPT-User`, `Claude-User`, `Perplexity-User` (robots.txt may not govern user-initiated fetches)
- Agentic browser: `Claude-Agent`
- Training / robots-only: `GPTBot` (robots + HTTP UA), `Google-Extended` (robots.txt token only; never sent as an HTTP User-Agent; does not govern Google Search or AI Overviews)

## `llms.txt` best-practice check

`--llms-txt` is a best-practice shape check, not a formal standard validator. It reports HTTP status, Content-Type, single H1, blockquote summary, H2 sections, valid Markdown links, warnings for `mailto:` links, relative links and prose-only files, plus one `/llms-full.txt` probe for URL targets.

## Examples and agent usage

- `examples/seo-contract.json` — synthetic baseline contract for `example.test`
- `examples/noindex-regression.html` — synthetic regression fixture
- `examples/sample-diff.md` — sample Markdown diff output
- `examples/report.sarif` — sample SARIF 2.1.0 report
- `SKILL.md` — concise contract for coding agents
- `.pre-commit-hooks.yaml` — local Python pre-commit hook
- `action.yml` — composite GitHub Action
- `FIELD-NOTES.md` — public-safe 2026-12-29 smoke observations
- `CITATION.cff` — citation metadata

SARIF artifact URIs are always repo-relative paths (the `--diff` contract path or local HTML file path), never raw `https://` URLs; the inspected remote URL appears in finding messages and `properties.targetUrl`.

## Development and tests

```bash
python3 -m unittest discover -s tests -v
```

Tests use synthetic fixtures and a temporary localhost server only; no external network requests. See `CONTRIBUTING.md` for scope and data rules.

## Limitations

- Static HTML only; no JavaScript rendering, browser automation, authentication or site crawling.
- Single-page checks; multiple local files are for simple per-file checks.
- Schema consistency and AI-bot probes are conservative heuristics, not legal, security, server-log or IP-allowlist verification.
- `llms.txt` and response-time checks are not ranking, traffic, AI-citation or performance guarantees.
- Use only on assets you are authorized to inspect and follow the target site's terms and robots policy.

## Background

For a public example of a single-page technical benchmark that reports these five signals alongside other checks, see [State of US Trade Websites 2026](https://guidedsuccessacademy.com/state-of-us-trade-websites-2026/). That page is background only; this tool is independent and does not publish or bundle that benchmark's data.

## License

MIT. See [LICENSE](LICENSE) and [CHANGELOG.md](CHANGELOG.md).
