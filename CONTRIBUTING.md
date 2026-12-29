# Contributing

Thanks for considering a contribution. This project is a small, single-purpose technical inspection CLI.

## Scope

Please keep contributions aligned with the tool's purpose:

- One URL or local HTML file per run.
- Five core checks: H1, meta description, JSON-LD schema presence, canonical tag, and response time.
- Optional `/llms.txt` status and basic Markdown format check.
- JSON or Markdown output using the Python standard library where possible.
- Clear wording: technical inspection helper only; no authority score, ranking predictor, or AI-visibility guarantee.

Out of scope: crawling whole sites, browser automation, paid APIs, accounts, dashboards, bulk datasets, and claims about rankings, traffic, leads or AI citations.

## Data and privacy rules

- Use **synthetic fixtures only** in `tests/fixtures/` and documentation examples.
- Do not add client, contact or business records, personal data, email addresses, private analytics, scraped datasets, raw query lists, internal working notes, or links to unpublished or held research reports.
- Do not commit credentials, cookies, API keys or `.env` files.
- Keep examples generic (`example.test`, placeholder names) and small.

## Development setup

No runtime dependencies are required.

```bash
python3 -m unittest discover -s tests -v
python3 -m gsa_site_check tests/fixtures/good.html --format markdown
```

If you add a development tool, keep it optional and document it; do not add a required paid dependency.

## Code style

- Prefer small, readable functions and the standard library.
- Keep check output stable and JSON-serializable; add tests for new fields or statuses.
- Keep the CLI usable from `python3 -m gsa_site_check` and the `gsa-site-check` console script.
- Update `README.md` when behavior, flags or output change.
- Do not introduce em dashes, en dashes, tracking redirects or affiliate links in generated docs or entries.

## Pull requests

1. Open an issue or describe the problem clearly.
2. Keep each pull request focused on one change.
3. Add or update synthetic-fixture tests.
4. Run `python3 -m unittest discover -s tests -v`.
5. Confirm the change contains no private, client, contact or unpublished research data.
6. Update `README.md` if user-facing behavior changes.

By contributing, you agree that your contribution is released under the MIT License in this repository.

## Reporting issues

Include the Python version, the command you ran, expected behavior, actual behavior, and a minimal synthetic fixture where possible. Do not paste private URLs or data.
