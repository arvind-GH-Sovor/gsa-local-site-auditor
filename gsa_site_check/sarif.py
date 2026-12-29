"""SARIF 2.1.0 rendering with repo-relative artifact locations."""

from __future__ import annotations

import os
from pathlib import Path

from . import __version__

SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"
TOOL_URI = "https://github.com/arvind-GH-Sovor/gsa-local-site-auditor"


def _safe_relative_uri(value: str) -> str:
    raw = str(value or "").strip().replace("\\", "/")
    if not raw:
        return "remote-page"
    lower = raw.lower()
    if lower.startswith("http://") or lower.startswith("https://"):
        return "remote-page"
    path = Path(raw)
    if path.is_absolute():
        try:
            raw = os.path.relpath(path, Path.cwd())
        except Exception:
            raw = path.name
    raw = raw.replace(os.sep, "/")
    while raw.startswith("./"):
        raw = raw[2:]
    if raw.startswith("../") or raw in ("", "."):
        raw = Path(raw).name or "remote-page"
    return raw


def artifact_uri_for(result: dict, diff_path: str | None = None) -> str:
    """Return a repo-relative SARIF artifact URI (never a raw http(s) URL)."""
    if diff_path:
        return _safe_relative_uri(diff_path)
    if result.get("source") == "local_file":
        return _safe_relative_uri(str(result.get("target") or ""))
    return "remote-page"


def render_sarif(result: dict, findings: list[dict], *, diff_path: str | None = None) -> dict:
    uri = artifact_uri_for(result, diff_path)
    target_url = str(result.get("target") or "")
    sorted_findings = sorted(
        findings or [],
        key=lambda item: (
            0 if item.get("severity") == "error" else 1,
            str(item.get("code") or ""),
            str(item.get("message") or ""),
        ),
    )
    rule_ids = sorted({str(item.get("code") or "finding") for item in sorted_findings})
    rules = [
        {
            "id": rule_id,
            "name": rule_id.replace(".", "_").replace("-", "_"),
            "shortDescription": {"text": rule_id},
            "fullDescription": {"text": f"gsa-site-check finding rule: {rule_id}"},
        }
        for rule_id in rule_ids
    ]
    rule_index = {rule["id"]: index for index, rule in enumerate(rules)}
    results = []
    for item in sorted_findings:
        code = str(item.get("code") or "finding")
        severity = item.get("severity") or "warn"
        level = "error" if severity == "error" else "warning"
        message = str(item.get("message") or "")
        result_entry = {
            "ruleId": code,
            "ruleIndex": rule_index[code],
            "level": level,
            "message": {"text": f"{target_url}: {message}"},
            "locations": [
                {
                    "physicalLocation": {
                        "artifactLocation": {"uri": uri},
                        "region": {"startLine": 1},
                    }
                }
            ],
            "properties": {
                "targetUrl": target_url,
                "severity": severity,
                "field": item.get("field", ""),
            },
        }
        results.append(result_entry)
    return {
        "$schema": SARIF_SCHEMA,
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "gsa-site-check",
                        "version": __version__,
                        "informationUri": TOOL_URI,
                        "rules": rules,
                    }
                },
                "results": results,
            }
        ],
    }
