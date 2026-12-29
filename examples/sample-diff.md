# Site check: https://example.test/

- Source: url
- Final URL: https://example.test/
- HTTP status: 200
- Fetched at UTC: 2026-12-29T13:29:46.399666+00:00
- Title: Example Local Bakery
- Robots: nofollow, noindex
- Canonical: https://example.test/ (self: True)

| Check | Status | Detail |
|---|---|---|
| H1 | PASS | 1 H1 found; first: Example Local Bakery |
| Meta description | PASS | 56 characters; Synthetic demo page used to test the local site auditor. |
| JSON-LD schema | PASS | 1 valid JSON-LD block(s); types: Bakery |
| Canonical | PASS | https://example.test/ |
| Response time | PASS | TTFB 122.0 ms; total 250.0 ms (threshold 2000 ms). |

## Deploy contract diff

| Severity | Code | Message |
|---|---|---|
| ERROR | noindex_introduced | New noindex directive introduced (meta robots or X-Robots-Tag). |
| WARN | nofollow_introduced | New nofollow directive introduced. |
