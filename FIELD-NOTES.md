# Field notes — 2026-12-29

Read-only single-page smoke checks run on 2026-12-29 UTC with `gsa-site-check` 0.2.0 plus the local maintenance pass.

## Scope and authorization

- Target #1 is the owned domain `https://guidedsuccessacademy.com/`, so the opt-in `--check-ai-bots` probe was authorized there.
- Six additional public single-page targets were checked **without** `--check-ai-bots`.
- No site crawling, paid APIs, accounts, Playwright/Chrome, private analytics, client data or locked research data were used.
- Results are single observations, not rankings, performance grades, AI-visibility guarantees or legal/security verification.

## Owned target #1: https://guidedsuccessacademy.com/

Command:

```bash
gsa-site-check https://guidedsuccessacademy.com/ \
  --llms-txt --check-schema-consistency --check-ai-bots --format json
```

Observed:

- HTTP 200, no redirects.
- H1, meta description, JSON-LD schema, canonical and response time: **PASS**.
- `/llms.txt`: HTTP 200, best-practice shape check **PASS**, no shape warnings; `/llms-full.txt` probe returned HTTP 200.
- Schema consistency: **0 warnings**.
- SPA-shell warning: **false**.
- Authorized AI-bot edge probe:
  - `robots.txt`: HTTP 200.
  - 10 HTTP-capable bots probed once each with a polite 250 ms delay.
  - Edge traps observed: **0**.
  - `Google-Extended` was **not** sent as an HTTP User-Agent (robots token only).
  - Output included the authorized-use warning and the full UA-declared probe caveat.

Single observation: TTFB 1218.6 ms, total 1381.2 ms.

## Public-safe single-page checks (no AI-bot probe)

Command pattern:

```bash
gsa-site-check <URL> --llms-txt --check-schema-consistency --format json --timeout 12
```

| URL | HTTP | H1 | Meta description | JSON-LD | Canonical | Response time | `/llms.txt` | Schema warnings |
|---|---:|---|---|---|---|---|---|---:|
| `https://example.com/` | 200 | fail | fail | fail | fail | pass | HTTP 404 | 0 |
| `https://www.iana.org/domains/reserved` | 200 | pass | fail | fail | fail | warn (2470.2 ms) | HTTP 404 | 0 |
| `https://www.python.org/` | 200 | pass | pass | pass | fail | pass | HTTP 404 | 0 |
| `https://www.w3.org/` | 200 | pass | pass | fail | fail | warn (2008.3 ms) | HTTP 404 | 0 |
| `https://schema.org/` | 200 | pass | pass | pass | fail | pass | HTTP 404 | 0 |
| `https://llmstxt.org/` | 200 | pass | pass | fail | fail | pass | HTTP 200, shape pass | 0 |

No ghost-schema warnings were observed on these six single pages.

## Real-world catch during this pass

The first smoke pass flagged an SPA-shell warning on a minimal static page with one external script (`https://example.com/`). That was a heuristic false positive. The SPA-shell rule was tightened to require either multiple/large executable scripts or near-empty visible text, and a synthetic regression test was added. A rerun on `https://example.com/` cleared the warning.

## Notes and limits

- The public pages above were selected as safe, generic single-page checks; absence of `llms.txt` or JSON-LD there is an observation about the checked page only.
- Response-time warnings use the default 2,000 ms total threshold; single request timings vary with network conditions.
- `--llms-txt` is a best-practice shape check, not a formal standard validator.
- The AI-bot probe is authorized-use-only and UA-declared only; it does not verify IP allowlists or server-log behavior.
- This file contains no Phase 1 data, locked business/sample records, emails or private analytics.
