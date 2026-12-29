"""Deterministic deploy-contract snapshots, diffs and summary helpers."""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import urlparse

CONTRACT_SCHEMA = "gsa-site-check-contract-v1"


class BaselineError(ValueError):
    """Raised when a baseline path cannot be read or is invalid."""


def _strip_none(url: object) -> str:
    return str(url or "")


def build_contract(result: dict) -> dict:
    """Build the deterministic baseline subset of a run result."""
    checks = result.get("checks", {})
    llms_check = checks.get("llms_txt")
    llms_contract = None
    if llms_check and llms_check.get("status") != "not_applicable":
        llms_contract = {
            "present": llms_check.get("http_status") == 200,
            "http_status": llms_check.get("http_status"),
            "content_type": llms_check.get("content_type", ""),
            "shape_ok": bool(llms_check.get("shape_ok", False)),
            "warnings": list(llms_check.get("warnings") or []),
            "h1_count": llms_check.get("h1_count", 0),
            "blockquote_present": bool(llms_check.get("blockquote_present", False)),
            "h2_section_count": llms_check.get("h2_section_count", 0),
            "valid_link_count": llms_check.get("valid_link_count", 0),
            "llms_full": llms_check.get("llms_full"),
        }
    return {
        "schema": CONTRACT_SCHEMA,
        "target": result.get("target"),
        "source": result.get("source"),
        "http_status": result.get("http_status"),
        "final_url": result.get("final_url"),
        "redirect_chain": result.get("redirect_chain") or [],
        "title": result.get("title") or "",
        "robots": result.get("robots") or {
            "meta": [],
            "x_robots_tag": [],
            "directives": [],
            "noindex": False,
            "nofollow": False,
            "nosnippet": False,
        },
        "canonical": result.get("canonical") or {
            "present": False,
            "href": None,
            "hrefs": [],
            "self_canonical": None,
        },
        "h1": result.get("h1") or {"count": 0, "first": ""},
        "meta_description": result.get("meta_description") or {"present": False, "content": "", "length": 0},
        "json_ld": result.get("json_ld") or {
            "block_count": 0,
            "valid_blocks": 0,
            "invalid_blocks": 0,
            "types": [],
        },
        "timings": result.get("timings") or {"ttfb_ms": None, "total_ms": None},
        "spa_shell": result.get("spa_shell") or {
            "warning": False,
            "script_count": 0,
            "inline_script_chars": 0,
            "external_script_count": 0,
            "visible_text_chars": 0,
            "ratio": None,
        },
        "llms_txt": llms_contract,
    }


def save_baseline(path: str | Path, contract: dict) -> None:
    destination = Path(path)
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(
            json.dumps(contract, sort_keys=True, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    except OSError as error:
        raise BaselineError(f"could not write baseline {destination}: {error}") from error


def load_baseline(path: str | Path) -> dict:
    source = Path(path)
    try:
        raw = source.read_text(encoding="utf-8")
    except OSError as error:
        raise BaselineError(f"could not read baseline {source}: {error}") from error
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as error:
        raise BaselineError(f"invalid baseline JSON in {source}: {error.msg}") from error
    if not isinstance(data, dict) or not str(data.get("schema", "")).startswith("gsa-site-check-contract"):
        raise BaselineError(f"invalid baseline schema in {source}")
    return data


def _finding(code: str, severity: str, message: str, field: str = "", **extra) -> dict:
    item = {"code": code, "severity": severity, "message": message, "field": field}
    item.update(extra)
    return item


def _canonical_origin(url: str | None) -> str:
    if not url:
        return ""
    parsed = urlparse(url)
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}" if parsed.scheme and parsed.netloc else ""


def _redirects_equal(left: list, right: list) -> bool:
    def norm(chain):
        return [
            {
                "url": str(item.get("url") or ""),
                "status": item.get("status"),
                "location": str(item.get("location") or ""),
            }
            for item in (chain or [])
        ]
    return norm(left) == norm(right)


def diff_contract(
    baseline: dict,
    current_result: dict,
    *,
    max_time_ms: int | None = None,
    max_time_regression_pct: float | None = None,
) -> dict:
    """Compare a current run with a baseline contract and return deterministic findings."""
    current = build_contract(current_result)
    findings: list[dict] = []

    current_status = current.get("http_status")
    if current_status is not None and int(current_status) >= 400:
        findings.append(_finding(
            "http_status_error", "error",
            f"Inspected page returned HTTP {current_status}.",
            field="http_status",
        ))

    base_robots = baseline.get("robots") or {}
    cur_robots = current.get("robots") or {}
    if cur_robots.get("noindex") and not base_robots.get("noindex"):
        findings.append(_finding(
            "noindex_introduced", "error",
            "New noindex directive introduced (meta robots or X-Robots-Tag).",
            field="robots.noindex",
        ))
    for directive in ("nofollow", "nosnippet"):
        if cur_robots.get(directive) and not base_robots.get(directive):
            findings.append(_finding(
                f"{directive}_introduced", "warn",
                f"New {directive} directive introduced.",
                field=f"robots.{directive}",
            ))

    base_can = baseline.get("canonical") or {}
    cur_can = current.get("canonical") or {}
    if base_can.get("present") and not cur_can.get("present"):
        findings.append(_finding(
            "canonical_lost", "error",
            f"Canonical link was lost (baseline: {base_can.get('href')}).",
            field="canonical",
        ))
    elif base_can.get("present") and cur_can.get("present"):
        base_href = base_can.get("href")
        cur_href = cur_can.get("href")
        if base_href != cur_href:
            base_origin = _canonical_origin(base_href)
            cur_origin = _canonical_origin(cur_href)
            detail = f"Canonical drifted from {base_href} to {cur_href}."
            if base_origin and cur_origin and base_origin != cur_origin:
                detail = f"Cross-origin/staging canonical drift from {base_href} to {cur_href}."
            findings.append(_finding(
                "canonical_drift", "error", detail, field="canonical",
                baseline=base_href, current=cur_href,
            ))
        elif base_can.get("self_canonical") is True and cur_can.get("self_canonical") is False:
            findings.append(_finding(
                "canonical_drift", "error",
                f"Canonical is no longer self-referential: {cur_href}.",
                field="canonical.self_canonical",
                baseline=base_href, current=cur_href,
            ))

    base_title = baseline.get("title") or ""
    cur_title = current.get("title") or ""
    if base_title != cur_title:
        if base_title and not cur_title:
            findings.append(_finding("title_removed", "warn", "Title tag was removed.", field="title"))
        elif base_title:
            findings.append(_finding("title_changed", "warn",
                                     f"Title changed from {base_title!r} to {cur_title!r}.",
                                     field="title", baseline=base_title, current=cur_title))
        elif cur_title:
            findings.append(_finding("title_added", "warn",
                                     f"Title was added: {cur_title!r}.",
                                     field="title", current=cur_title))

    base_desc = (baseline.get("meta_description") or {}).get("content") or ""
    cur_desc = (current.get("meta_description") or {}).get("content") or ""
    if base_desc != cur_desc:
        if base_desc and not cur_desc:
            findings.append(_finding("meta_description_removed", "warn",
                                     "Meta description was removed.", field="meta_description"))
        elif base_desc:
            findings.append(_finding("meta_description_changed", "warn",
                                     "Meta description changed.", field="meta_description",
                                     baseline=base_desc, current=cur_desc))
        elif cur_desc:
            findings.append(_finding("meta_description_added", "warn",
                                     "Meta description was added.", field="meta_description",
                                     current=cur_desc))

    base_h1 = int((baseline.get("h1") or {}).get("count") or 0)
    cur_h1 = int((current.get("h1") or {}).get("count") or 0)
    if base_h1 > 0 and cur_h1 == 0:
        findings.append(_finding("h1_lost", "error", "H1 heading was lost.", field="h1"))
    elif base_h1 > 0 and cur_h1 > 0:
        base_first = (baseline.get("h1") or {}).get("first") or ""
        cur_first = (current.get("h1") or {}).get("first") or ""
        if base_first != cur_first:
            findings.append(_finding("h1_changed", "warn",
                                     f"First H1 changed from {base_first!r} to {cur_first!r}.",
                                     field="h1", baseline=base_first, current=cur_first))

    base_ld = baseline.get("json_ld") or {}
    cur_ld = current.get("json_ld") or {}
    base_types = set(base_ld.get("types") or [])
    cur_types = set(cur_ld.get("types") or [])
    dropped_types = sorted(base_types - cur_types)
    if dropped_types:
        findings.append(_finding(
            "json_ld_type_dropped", "error",
            f"JSON-LD @type(s) dropped: {', '.join(dropped_types)}.",
            field="json_ld.types", dropped=dropped_types,
        ))
    base_invalid = int(base_ld.get("invalid_blocks") or 0)
    cur_invalid = int(cur_ld.get("invalid_blocks") or 0)
    base_valid = int(base_ld.get("valid_blocks") or 0)
    cur_valid = int(cur_ld.get("valid_blocks") or 0)
    if cur_invalid > base_invalid or cur_valid < base_valid:
        findings.append(_finding(
            "json_ld_invalid_introduced", "error",
            f"JSON-LD validity regressed (invalid blocks {base_invalid} -> {cur_invalid}).",
            field="json_ld.invalid_blocks",
        ))

    if not _redirects_equal(baseline.get("redirect_chain") or [], current.get("redirect_chain") or []):
        findings.append(_finding("redirect_chain_changed", "warn",
                                 "Redirect chain changed.", field="redirect_chain"))

    base_t = baseline.get("timings") or {}
    cur_t = current.get("timings") or {}
    cur_total = cur_t.get("total_ms")
    cur_ttfb = cur_t.get("ttfb_ms")
    if max_time_ms is not None and cur_total is not None and float(cur_total) > float(max_time_ms):
        findings.append(_finding(
            "timing_max_exceeded", "warn",
            f"Total response time {cur_total} ms exceeds --max-time-ms {max_time_ms} ms.",
            field="timings.total_ms", current=cur_total, threshold=max_time_ms,
        ))
    if max_time_regression_pct is not None:
        factor = 1.0 + float(max_time_regression_pct) / 100.0
        base_total = base_t.get("total_ms")
        if base_total is not None and cur_total is not None and float(base_total) > 0:
            if float(cur_total) > float(base_total) * factor:
                findings.append(_finding(
                    "timing_regression_total", "warn",
                    f"Total response time regressed from {base_total} ms to {cur_total} ms "
                    f"(threshold {max_time_regression_pct}%).",
                    field="timings.total_ms", baseline=base_total, current=cur_total,
                ))
        base_ttfb = base_t.get("ttfb_ms")
        if base_ttfb is not None and cur_ttfb is not None and float(base_ttfb) > 0:
            if float(cur_ttfb) > float(base_ttfb) * factor:
                findings.append(_finding(
                    "timing_regression_ttfb", "warn",
                    f"TTFB regressed from {base_ttfb} ms to {cur_ttfb} ms "
                    f"(threshold {max_time_regression_pct}%).",
                    field="timings.ttfb_ms", baseline=base_ttfb, current=cur_ttfb,
                ))

    spa = current.get("spa_shell") or {}
    if spa.get("warning"):
        findings.append(_finding(
            "spa_shell_warning", "warn",
            f"Empty SPA-shell warning (script/visible-text ratio {spa.get('ratio')}).",
            field="spa_shell",
        ))

    base_llms = baseline.get("llms_txt") or None
    cur_llms = current.get("llms_txt") or None
    base_present = bool(base_llms and base_llms.get("http_status") == 200)
    cur_present = bool(cur_llms and cur_llms.get("http_status") == 200)
    if base_present and not cur_present:
        findings.append(_finding(
            "llms_txt_lost", "error",
            "Previously present /llms.txt is no longer available.",
            field="llms_txt",
        ))
    if cur_llms and cur_llms.get("http_status") == 200:
        for warning in sorted(cur_llms.get("warnings") or []):
            findings.append(_finding(
                "llms_txt_shape_warning", "warn",
                f"llms.txt best-practice warning: {warning}",
                field="llms_txt",
            ))

    findings.sort(key=lambda item: (0 if item["severity"] == "error" else 1, item["code"], item["message"]))
    return {
        "baseline_path": None,
        "findings": findings,
        "counts": {
            "error": sum(1 for item in findings if item["severity"] == "error"),
            "warn": sum(1 for item in findings if item["severity"] == "warn"),
        },
    }


def exit_code_for(findings: list[dict], fail_on: str) -> int:
    if fail_on == "none":
        return 0
    if fail_on == "warn":
        return 1 if any(item.get("severity") in ("error", "warn") for item in findings) else 0
    if fail_on == "error":
        return 1 if any(item.get("severity") == "error" for item in findings) else 0
    return 2
