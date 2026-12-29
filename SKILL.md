# gsa-site-check skill contract

Use `gsa-site-check` when you need a deterministic, zero-dependency technical check of one URL or local HTML file, or a CI deploy-contract diff for noindex/canonical/schema/timing regressions.

## Commands

```bash
# Basic inspection
gsa-site-check https://example.test/ --format json
gsa-site-check tests/fixtures/good.html --format markdown

# Save baseline, then diff for CI regressions
gsa-site-check https://example.test/ --save-baseline seo-contract.json
gsa-site-check https://example.test/ --diff seo-contract.json --fail-on error --format markdown

# Optional probes (opt-in)
gsa-site-check https://example.test/ --llms-txt --check-schema-consistency --check-sameas
gsa-site-check https://example.test/ --check-ai-bots --bot-delay-ms 250

# SARIF and summaries
gsa-site-check https://example.test/ --diff seo-contract.json --format sarif
gsa-site-check https://example.test/ --summary-out summary.md --github-step-summary

# Local checkout without installing
python3 -m gsa_site_check tests/fixtures/good.html --format json
```

Package name: `gsa-local-site-auditor`. CLI command: `gsa-site-check`. Python >=3.9, standard library only, MIT License.

## Exit codes

- `0`: pass; no findings meet `--fail-on`
- `1`: finding threshold met (`--fail-on error` or `warn`)
- `2`: usage, IO, network or invalid-baseline error

Default `--fail-on` is `error` when `--diff` is set, otherwise `none`.

## Flags

`--llms-txt`, `--check-schema-consistency`, `--check-sameas`, `--check-ai-bots`, `--bot-delay-ms`, `--save-baseline PATH`, `--diff PATH`, `--fail-on error|warn|none`, `--format json|markdown|sarif`, `--summary-out PATH`, `--github-step-summary`, `--slow-response-ms N`, `--max-time-ms N`, `--max-time-regression-pct FLOAT`, `--timeout SECONDS`, `--user-agent STRING`, `--version`.

## Output schemas

- **JSON**: top-level tool/version/target/source/http_status/final_url/redirect_chain/title/robots/canonical/h1/meta_description/json_ld/spa_shell/timings/checks/summary; optional `schema_consistency`, `ai_bots`, `diff`, `findings`, `fail_on`, `exit_code`.
- **Baseline contract** (`seo-contract.json`): deterministic sorted-key JSON with `schema: gsa-site-check-contract-v1` and stable fields only; no fetched timestamp or raw HTML.
- **SARIF 2.1.0**: `runs[0].results[]` with `ruleId`, `level`, message text containing the inspected target URL, `properties.targetUrl`, and `physicalLocation.artifactLocation.uri` as a repo-relative diff/local path (never a raw `https://` URL).
- **Markdown**: current checks table, optional schema/AI-bot sections, findings and deploy-contract diff table.

## Safety and caveats

- No paid APIs, accounts, browser, Playwright/Chrome, crawling, scoring or AI-visibility guarantees.
- No private/client/prospect data or unpublished research data in fixtures or reports; use `example.test` synthetic fixtures.
- Ghost-schema checks emit warnings only and compare conservative normalized values against visible text.
- `--check-sameas` probes at most 5 valid URLs: HEAD first, GET fallback on 403/405, no aggressive retries.
- `--check-ai-bots` is **authorized-use-only**: run only on domains you own or are explicitly authorized to test. Verbatim caveat: "UA-declared probe only. Detects user-agent-based and edge-response differences. It does not verify IP-allowlist or server-log behavior; cross-check vendor IP feeds (e.g., openai.com/gptbot.json, openai.com/searchbot.json, openai.com/chatgpt-user.json, perplexity.ai/perplexitybot.json, claude.com/.well-known/sail)."
- `Google-Extended` is a robots.txt token only; never sent as an HTTP User-Agent. It does not govern Google Search or AI Overviews.
- `--llms-txt` is a best-practice shape check, not a formal standard validator.
