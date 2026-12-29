"""Single-page inspection logic for URLs and local HTML files."""

from __future__ import annotations

import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse, urlunparse

from . import __version__
from .parser import analyze_json_ld, parse_html

MAX_BYTES = 5 * 1024 * 1024
DEFAULT_USER_AGENT = f"gsa-site-check/{__version__}"
HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+\S", re.M)
LINK_RE = re.compile(r"\[[^\]\n]+\]\([^)\s]+\)")

CHECK_LABELS = {
    "h1": "H1",
    "meta_description": "Meta description",
    "json_ld_schema": "JSON-LD schema",
    "canonical": "Canonical",
    "response_time": "Response time",
    "llms_txt": "llms.txt",
}


class TargetError(ValueError):
    """Raised when a target cannot be read or fetched."""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _decode(raw: bytes, charset: str | None = None) -> str:
    return raw.decode(charset or "utf-8", "replace")


def _fetch_url(url: str, timeout: float, user_agent: str) -> dict:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": user_agent, "Accept": "text/html,application/xhtml+xml"},
    )
    start = time.perf_counter()
    try:
        response = urllib.request.urlopen(request, timeout=timeout)
    except urllib.error.HTTPError as error:
        ttfb_ms = (time.perf_counter() - start) * 1000.0
        try:
            raw = error.read(MAX_BYTES)
            charset = error.headers.get_content_charset() if error.headers else None
            body = _decode(raw, charset)
            final_url = error.geturl() or url
            status = int(error.code)
        except Exception as read_error:  # noqa: BLE001
            raise TargetError(f"could not read error response: {read_error}") from read_error
        total_ms = (time.perf_counter() - start) * 1000.0
        return {
            "source": "url",
            "target": url,
            "final_url": final_url,
            "http_status": status,
            "html": body,
            "ttfb_ms": ttfb_ms,
            "total_ms": total_ms,
            "fetched_at_utc": utc_now(),
        }
    except Exception as error:  # noqa: BLE001
        raise TargetError(f"could not fetch URL: {error}") from error

    ttfb_ms = (time.perf_counter() - start) * 1000.0
    try:
        raw = response.read(MAX_BYTES)
        charset = response.headers.get_content_charset() if response.headers else None
        final_url = response.geturl() or url
        status = int(getattr(response, "status", 200) or 200)
    finally:
        response.close()
    total_ms = (time.perf_counter() - start) * 1000.0
    return {
        "source": "url",
        "target": url,
        "final_url": final_url,
        "http_status": status,
        "html": _decode(raw, charset),
        "ttfb_ms": ttfb_ms,
        "total_ms": total_ms,
        "fetched_at_utc": utc_now(),
    }


def _read_local(path: Path) -> dict:
    try:
        raw = path.read_bytes()[:MAX_BYTES]
    except OSError as error:
        raise TargetError(f"could not read local file: {error}") from error
    return {
        "source": "local_file",
        "target": str(path),
        "final_url": str(path.resolve()),
        "http_status": None,
        "html": _decode(raw),
        "ttfb_ms": None,
        "total_ms": None,
        "fetched_at_utc": utc_now(),
    }


def load_target(target: str, timeout: float = 15.0, user_agent: str = DEFAULT_USER_AGENT) -> dict:
    """Load an http(s) URL or a local HTML file."""
    parsed = urlparse(target)
    if parsed.scheme.lower() in {"http", "https"}:
        if not parsed.netloc:
            raise TargetError("URL must include a host")
        return _fetch_url(target, timeout, user_agent)
    path = Path(target).expanduser()
    if path.is_file():
        return _read_local(path)
    raise TargetError("target must be an http(s) URL or an existing local HTML file")


def parse_llms_txt(text: str) -> dict:
    """Basic Markdown shape check for an llms.txt body."""
    heading_count = len(HEADING_RE.findall(text or ""))
    link_count = len(LINK_RE.findall(text or ""))
    non_empty = bool((text or "").strip())
    return {
        "non_empty": non_empty,
        "heading_count": heading_count,
        "link_count": link_count,
        "format_ok": non_empty and heading_count >= 1 and link_count >= 1,
    }


def check_llms_txt(base_url: str, timeout: float, user_agent: str) -> dict:
    parsed = urlparse(base_url)
    llms_url = urlunparse((parsed.scheme, parsed.netloc, "/llms.txt", "", "", ""))
    request = urllib.request.Request(
        llms_url,
        headers={"User-Agent": user_agent, "Accept": "text/plain,text/markdown,*/*"},
    )
    start = time.perf_counter()
    try:
        response = urllib.request.urlopen(request, timeout=timeout)
        status = int(getattr(response, "status", 200) or 200)
        charset = response.headers.get_content_charset() if response.headers else None
        body = _decode(response.read(MAX_BYTES), charset)
        response.close()
    except urllib.error.HTTPError as error:
        return {
            "status": "fail",
            "detail": f"GET {llms_url} returned HTTP {error.code}.",
            "url": llms_url,
            "http_status": int(error.code),
        }
    except Exception as error:  # noqa: BLE001
        return {
            "status": "fail",
            "detail": f"GET {llms_url} failed: {error}",
            "url": llms_url,
            "http_status": None,
        }
    elapsed_ms = (time.perf_counter() - start) * 1000.0
    shape = parse_llms_txt(body)
    ok = status == 200 and shape["format_ok"]
    detail = (
        f"HTTP {status}; {shape['heading_count']} Markdown heading(s), "
        f"{shape['link_count']} Markdown link(s); {elapsed_ms:.1f} ms."
    )
    if not shape["format_ok"]:
        detail += " Needs at least one heading and one Markdown link."
    return {
        "status": "pass" if ok else "fail",
        "detail": detail,
        "url": llms_url,
        "http_status": status,
        "heading_count": shape["heading_count"],
        "link_count": shape["link_count"],
    }


def inspect_target(
    target: str,
    *,
    check_llms_txt_flag: bool = False,
    timeout: float = 15.0,
    slow_response_ms: int = 2000,
    user_agent: str = DEFAULT_USER_AGENT,
) -> dict:
    """Fetch or read target HTML and return check results."""
    fetched = load_target(target, timeout=timeout, user_agent=user_agent)
    parsed_page = parse_html(fetched["html"])
    schema = analyze_json_ld(parsed_page.json_ld_blocks)

    checks: dict[str, dict] = {}
    h1_count = len(parsed_page.h1_texts)
    if h1_count:
        first_h1 = parsed_page.h1_texts[0][:120]
        checks["h1"] = {
            "status": "pass",
            "detail": f"{h1_count} H1 found; first: {first_h1}",
            "count": h1_count,
        }
    else:
        checks["h1"] = {"status": "fail", "detail": "No H1 found.", "count": 0}

    description = parsed_page.meta_description
    if description:
        checks["meta_description"] = {
            "status": "pass",
            "detail": f"{len(description)} characters; {description[:120]}",
            "length": len(description),
        }
    else:
        checks["meta_description"] = {
            "status": "fail",
            "detail": "No non-empty meta description found.",
            "length": 0,
        }

    if schema["valid_blocks"]:
        types = ", ".join(schema["types"]) or "no @type values"
        invalid_part = (
            f"; {len(schema['invalid_blocks'])} invalid block(s)" if schema["invalid_blocks"] else ""
        )
        checks["json_ld_schema"] = {
            "status": "pass",
            "detail": f"{schema['valid_blocks']} valid JSON-LD block(s); types: {types}{invalid_part}",
            "types": schema["types"],
            "valid_blocks": schema["valid_blocks"],
        }
    elif parsed_page.json_ld_blocks:
        checks["json_ld_schema"] = {
            "status": "fail",
            "detail": f"{len(parsed_page.json_ld_blocks)} JSON-LD block(s) but none parsed as valid JSON.",
            "types": [],
            "valid_blocks": 0,
        }
    else:
        checks["json_ld_schema"] = {
            "status": "fail",
            "detail": "No JSON-LD script blocks found.",
            "types": [],
            "valid_blocks": 0,
        }

    if parsed_page.canonicals:
        checks["canonical"] = {
            "status": "pass",
            "detail": "; ".join(parsed_page.canonicals[:3]),
            "hrefs": parsed_page.canonicals,
        }
    else:
        checks["canonical"] = {
            "status": "fail",
            "detail": "No canonical link tag found.",
            "hrefs": [],
        }

    if fetched["source"] == "url" and fetched["total_ms"] is not None:
        total_ms = float(fetched["total_ms"])
        ttfb_ms = float(fetched["ttfb_ms"] or 0.0)
        slow = total_ms > float(slow_response_ms)
        checks["response_time"] = {
            "status": "warn" if slow else "pass",
            "detail": (
                f"TTFB {ttfb_ms:.1f} ms; total {total_ms:.1f} ms "
                f"(threshold {slow_response_ms} ms)."
            ),
            "ttfb_ms": round(ttfb_ms, 1),
            "total_ms": round(total_ms, 1),
            "threshold_ms": int(slow_response_ms),
        }
    else:
        checks["response_time"] = {
            "status": "not_applicable",
            "detail": "Response time applies only to HTTP(S) targets.",
            "ttfb_ms": None,
            "total_ms": None,
            "threshold_ms": int(slow_response_ms),
        }

    if check_llms_txt_flag:
        if fetched["source"] == "url":
            checks["llms_txt"] = check_llms_txt(
                fetched["final_url"] or target, timeout, user_agent
            )
        else:
            checks["llms_txt"] = {
                "status": "not_applicable",
                "detail": "The optional llms.txt check requires an HTTP(S) URL.",
            }

    summary = {
        "passed": sum(1 for item in checks.values() if item["status"] == "pass"),
        "failed": sum(1 for item in checks.values() if item["status"] == "fail"),
        "warnings": sum(1 for item in checks.values() if item["status"] == "warn"),
        "not_applicable": sum(1 for item in checks.values() if item["status"] == "not_applicable"),
    }

    return {
        "tool": "gsa-site-check",
        "version": __version__,
        "target": target,
        "source": fetched["source"],
        "http_status": fetched["http_status"],
        "final_url": fetched["final_url"],
        "fetched_at_utc": fetched["fetched_at_utc"],
        "timings": {
            "ttfb_ms": round(fetched["ttfb_ms"], 1) if fetched["ttfb_ms"] is not None else None,
            "total_ms": round(fetched["total_ms"], 1) if fetched["total_ms"] is not None else None,
        },
        "checks": checks,
        "summary": summary,
    }


def render_markdown(result: dict) -> str:
    lines = [
        f"# Site check: {result['target']}",
        "",
        f"- Source: {result['source']}",
        f"- Final URL: {result['final_url']}",
        f"- HTTP status: {result['http_status'] if result['http_status'] is not None else 'n/a'}",
        f"- Fetched at UTC: {result['fetched_at_utc']}",
        "",
        "| Check | Status | Detail |",
        "|---|---|---|",
    ]
    for key, item in result["checks"].items():
        label = CHECK_LABELS.get(key, key)
        detail = str(item.get("detail", "")).replace("|", "\\|").replace("\n", " ")
        lines.append(f"| {label} | {item.get('status', '').upper()} | {detail} |")
    lines.append("")
    return "\n".join(lines)
