# Changelog

## 0.2.0 - 2026-12-29

- Added deploy-contract baselines: `--save-baseline` writes deterministic sorted-key `seo-contract.json`.
- Added `--diff` with deterministic findings, error/warn defaults and stable exit codes (`0`, `1`, `2`).
- Added SARIF 2.1.0 output (`--format sarif`) with repo-relative artifact locations and target URL properties.
- Added Markdown summary output (`--summary-out` and `--github-step-summary`).
- Added timing thresholds: `--max-time-ms` and `--max-time-regression-pct`.
- Captured HTTP status, redirect chain/final URL, title, meta robots and `X-Robots-Tag`, canonical/self-canonical drift, H1, meta description, JSON-LD block/type state, TTFB/total timings, SPA-shell warning and optional `llms.txt` state.
- Added opt-in warn-only ghost-schema consistency checks (`--check-schema-consistency`, `--check-sameas`).
- Added opt-in authorized-use-only AI-bot edge/WAF probe (`--check-ai-bots`) with robots.txt parsing, Google-Extended robots-only handling and explicit probe caveats.
- Upgraded `--llms-txt` to a best-practice shape check with `/llms-full.txt` probe.
- Added composite GitHub Action (`action.yml`), pre-commit hook, `SKILL.md`, synthetic examples and expanded adversarial tests.
- Zero runtime dependencies; Python standard library only; MIT license.

## 0.1.0 - 2026-12-29

- Initial release: zero-dependency single-page technical inspection CLI for H1, meta description, JSON-LD schema presence, canonical tag, response time and optional basic `llms.txt` check; JSON and Markdown output.
