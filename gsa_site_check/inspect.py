"""Single-page inspection logic for URLs and local HTML files."""

from __future__ import annotations

import codecs
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse, urlunparse

from . import __version__
from .ai_bots import check_ai_bots
from .llms import check_llms_txt, parse_llms_txt  # noqa: F401
from .parser import analyze_json_ld, parse_html, parse_json_ld_blocks
from .schema_checks import check_schema_consistency

MAX_BYTES = 5 * 1024 * 1024
DEFAULT_USER_AGENT = f"gsa-site-check/{__version__}"

CHECK_LABELS = {
    "h1": "H1",
    "meta_description": "Meta description",
    "json_ld_schema": "JSON-LD schema",
    "canonical": "Canonical",
    "response_time": "Response time",
    "llms_txt": "llms.txt",
}
REDIRECT_CODES = {301, 302, 303, 307, 308}


class TargetError(ValueError):
    """Raised when a target cannot be read or fetched."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        return None


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _meta_charset(raw: bytes) -> str | None:
    head = raw[:4096].decode("ascii", "ignore")
    match = re.search(r"<meta[^>]+charset\s*=\s*[\"']?\s*([A-Za-z0-9._-]+)", head, re.I)
    if not match:
        match = re.search(
            r"<meta[^>]+content\s*=\s*[\"'][^\"']*charset=([A-Za-z0-9._-]+)",
            head, re.I,
        )
    if not match:
        return None
    charset = match.group(1)
    try:
        codecs.lookup(charset)
        return charset
    except LookupError:
        return None


def _decode(raw: bytes, charset: str | None = None) -> str:
    chosen = charset
    if chosen:
        try:
            codecs.lookup(chosen)
        except LookupError:
            chosen = None
    if not chosen:
        chosen = _meta_charset(raw)
    return raw.decode(chosen or "utf-8", "replace")


def _header_values(headers, name: str) -> list[str]:
    if headers is None:
        return []
    values: list[str] = []
    try:
        get_all = getattr(headers, "get_all", None)
        if callable(get_all):
            values = [str(item) for item in (get_all(name) or [])]
        else:
            value = headers.get(name)
            if value:
                values = [str(value)]
    except Exception:
        values = []
    return values


def _single_request(url: str, timeout: float, user_agent: str):
    req = urllib.request.Request(
        url,
        headers={"User-Agent": user_agent, "Accept": "text/html,application/xhtml+xml"},
    )
    opener = urllib.request.build_opener(_NoRedirect())
    start = time.perf_counter()
    try:
        response = opener.open(req, timeout=timeout)
        ttfb_ms = (time.perf_counter() - start) * 1000.0
        status = int(getattr(response, "status", 200) or 200)
        headers = response.headers
        raw = response.read(MAX_BYTES)
        response.close()
        return status, headers, raw, None, ttfb_ms
    except urllib.error.HTTPError as error:
        ttfb_ms = (time.perf_counter() - start) * 1000.0
        status = int(error.code)
        headers = error.headers
        raw = b""
        if status not in REDIRECT_CODES:
            try:
                raw = error.read(MAX_BYTES)
            except Exception:
                raw = b""
        try:
            error.close()
        except Exception:
            pass
        return status, headers, raw, None, ttfb_ms
    except Exception as error:  # noqa: BLE001
        return None, None, b"", str(error)[:200], None


def _fetch_url(url: str, timeout: float, user_agent: str) -> dict:
    current = url
    chain: list[dict] = []
    seen: set[str] = set()
    start = time.perf_counter()
    ttfb_ms = None
    final_status = None
    final_headers = None
    final_raw = b""
    for _ in range(11):
        if current in seen:
            raise TargetError("redirect loop detected")
        seen.add(current)
        status, headers, raw, error, first_ttfb = _single_request(current, timeout, user_agent)
        if error is not None or status is None:
            raise TargetError(f"could not fetch URL: {error or 'no response'}")
        if ttfb_ms is None and first_ttfb is not None:
            ttfb_ms = first_ttfb
        location = headers.get("Location") if headers is not None else None
        if status in REDIRECT_CODES and location:
            next_url = urljoin(current, str(location))
            chain.append({"url": current, "status": status, "location": next_url})
            current = next_url
            continue
        final_status = status
        final_headers = headers
        final_raw = raw
        break
    else:
        raise TargetError("too many redirects")
    total_ms = (time.perf_counter() - start) * 1000.0
    charset = final_headers.get_content_charset() if final_headers is not None else None
    return {
        "source": "url",
        "target": url,
        "final_url": current,
        "http_status": final_status,
        "headers": final_headers,
        "x_robots_tag": _header_values(final_headers, "X-Robots-Tag"),
        "html": _decode(final_raw, charset),
        "ttfb_ms": ttfb_ms,
        "total_ms": total_ms,
        "redirect_chain": chain,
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
        "headers": None,
        "x_robots_tag": [],
        "html": _decode(raw),
        "ttfb_ms": None,
        "total_ms": None,
        "redirect_chain": [],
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


def normalize_link(href: str, base_url: str | None = None) -> str:
    raw = str(href or "").strip()
    if not raw:
        return ""
    if base_url and not urlparse(raw).scheme:
        raw = urljoin(base_url, raw)
    parsed = urlparse(raw)
    if parsed.scheme.lower() in {"http", "https"} and parsed.netloc:
        path = parsed.path or "/"
        if len(path) > 1:
            path = path.rstrip("/")
        return urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), path, "", parsed.query, ""))
    return raw


def _robots_state(meta_values: list[str], header_values: list[str]) -> dict:
    directives: set[str] = set()
    for value in meta_values + header_values:
        for token in re.findall(r"[a-z-]+", str(value or "").lower()):
            if token:
                directives.add(token)
    return {
        "meta": list(meta_values),
        "x_robots_tag": list(header_values),
        "directives": sorted(directives),
        "noindex": "noindex" in directives or "none" in directives,
        "nofollow": "nofollow" in directives or "none" in directives,
        "nosnippet": "nosnippet" in directives,
    }


def _spa_shell_state(parsed_page) -> dict:
    visible_chars = len(parsed_page.visible_text or "")
    script_weight = (
        parsed_page.inline_script_chars
        + parsed_page.external_script_count * 300
        + parsed_page.script_count * 100
    )
    ratio = round(script_weight / max(visible_chars, 1), 2)
    warning = bool(
        parsed_page.script_count > 0
        and visible_chars < 250
        and (
            (parsed_page.script_count >= 2 and script_weight >= max(300, visible_chars * 2))
            or (parsed_page.inline_script_chars >= 1000 and script_weight >= max(1000, visible_chars * 2))
            or (visible_chars < 40 and script_weight >= 300)
        )
    )
    return {
        "warning": warning,
        "script_count": parsed_page.script_count,
        "inline_script_chars": parsed_page.inline_script_chars,
        "external_script_count": parsed_page.external_script_count,
        "visible_text_chars": visible_chars,
        "ratio": ratio,
    }


def inspect_target(
    target: str,
    *,
    check_llms_txt_flag: bool = False,
    check_schema_consistency_flag: bool = False,
    check_sameas: bool = False,
    check_ai_bots_flag: bool = False,
    bot_delay_ms: int = 250,
    timeout: float = 15.0,
    slow_response_ms: int = 2000,
    max_time_ms: int | None = None,
    user_agent: str = DEFAULT_USER_AGENT,
) -> dict:
    """Fetch or read target HTML and return check results."""
    fetched = load_target(target, timeout=timeout, user_agent=user_agent)
    parsed_page = parse_html(fetched["html"])
    schema = analyze_json_ld(parsed_page.json_ld_blocks)
    json_ld_values = parse_json_ld_blocks(parsed_page.json_ld_blocks)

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

    base_for_links = fetched["final_url"] if fetched["source"] == "url" else None
    canonical_hrefs = [normalize_link(href, base_for_links) for href in parsed_page.canonicals]
    primary_canonical = canonical_hrefs[0] if canonical_hrefs else None
    if fetched["source"] == "url" and primary_canonical:
        self_canonical = normalize_link(primary_canonical) == normalize_link(fetched["final_url"])
    elif fetched["source"] == "local_file" and primary_canonical:
        self_canonical = None
    else:
        self_canonical = False if fetched["source"] == "url" else None

    if parsed_page.canonicals:
        checks["canonical"] = {
            "status": "pass",
            "detail": "; ".join(parsed_page.canonicals[:3]),
            "hrefs": canonical_hrefs,
        }
    else:
        checks["canonical"] = {
            "status": "fail",
            "detail": "No canonical link tag found.",
            "hrefs": [],
        }

    threshold_ms = int(max_time_ms if max_time_ms is not None else slow_response_ms)
    if fetched["source"] == "url" and fetched["total_ms"] is not None:
        total_ms = float(fetched["total_ms"])
        ttfb_ms = float(fetched["ttfb_ms"] or 0.0)
        slow = total_ms > float(threshold_ms)
        checks["response_time"] = {
            "status": "warn" if slow else "pass",
            "detail": (
                f"TTFB {ttfb_ms:.1f} ms; total {total_ms:.1f} ms "
                f"(threshold {threshold_ms} ms)."
            ),
            "ttfb_ms": round(ttfb_ms, 1),
            "total_ms": round(total_ms, 1),
            "threshold_ms": threshold_ms,
        }
    else:
        checks["response_time"] = {
            "status": "not_applicable",
            "detail": "Response time applies only to HTTP(S) targets.",
            "ttfb_ms": None,
            "total_ms": None,
            "threshold_ms": threshold_ms,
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

    robots = _robots_state(parsed_page.meta_robots, fetched["x_robots_tag"])
    spa_shell = _spa_shell_state(parsed_page)
    result = {
        "tool": "gsa-site-check",
        "version": __version__,
        "target": target,
        "source": fetched["source"],
        "http_status": fetched["http_status"],
        "final_url": fetched["final_url"],
        "fetched_at_utc": fetched["fetched_at_utc"],
        "redirect_chain": fetched["redirect_chain"],
        "title": parsed_page.title,
        "meta_robots": parsed_page.meta_robots,
        "x_robots_tag": fetched["x_robots_tag"],
        "robots": robots,
        "canonical": {
            "present": bool(primary_canonical),
            "href": primary_canonical,
            "hrefs": canonical_hrefs,
            "self_canonical": self_canonical,
        },
        "h1": {
            "count": h1_count,
            "first": parsed_page.h1_texts[0][:200] if parsed_page.h1_texts else "",
        },
        "meta_description": {
            "present": bool(description),
            "content": description,
            "length": len(description),
        },
        "json_ld": {
            "block_count": schema["block_count"],
            "valid_blocks": schema["valid_blocks"],
            "invalid_blocks": len(schema["invalid_blocks"]),
            "invalid_messages": schema["invalid_blocks"],
            "types": schema["types"],
        },
        "spa_shell": spa_shell,
        "timings": {
            "ttfb_ms": round(fetched["ttfb_ms"], 1) if fetched["ttfb_ms"] is not None else None,
            "total_ms": round(fetched["total_ms"], 1) if fetched["total_ms"] is not None else None,
        },
        "checks": checks,
        "summary": {
            "passed": sum(1 for item in checks.values() if item["status"] == "pass"),
            "failed": sum(1 for item in checks.values() if item["status"] == "fail"),
            "warnings": sum(1 for item in checks.values() if item["status"] == "warn"),
            "not_applicable": sum(1 for item in checks.values() if item["status"] == "not_applicable"),
        },
    }

    schema_enabled = bool(check_schema_consistency_flag or check_sameas)
    if schema_enabled:
        result["schema_consistency"] = check_schema_consistency(
            parsed_page,
            json_ld_values,
            check_sameas=check_sameas,
            timeout=timeout,
            user_agent=user_agent,
        )

    if check_ai_bots_flag:
        if fetched["source"] == "url":
            result["ai_bots"] = check_ai_bots(
                fetched["final_url"] or target,
                timeout=timeout,
                user_agent=user_agent,
                bot_delay_ms=bot_delay_ms,
            )
        else:
            from .ai_bots import AUTHORIZED_USE_WARNING, CAVEAT
            result["ai_bots"] = {
                "enabled": True,
                "authorized_use_warning": AUTHORIZED_USE_WARNING,
                "caveat": CAVEAT,
                "status": "not_applicable",
                "detail": "The AI-bot edge probe requires an HTTP(S) URL.",
            }

    return result


def render_markdown(result: dict) -> str:
    lines = [
        f"# Site check: {result['target']}",
        "",
        f"- Source: {result['source']}",
        f"- Final URL: {result['final_url']}",
        f"- HTTP status: {result['http_status'] if result['http_status'] is not None else 'n/a'}",
        f"- Fetched at UTC: {result['fetched_at_utc']}",
    ]
    if result.get("title"):
        lines.append(f"- Title: {result['title']}")
    if result.get("redirect_chain"):
        lines.append("- Redirect chain: " + " -> ".join(
            f"{item.get('status')} {item.get('url')} -> {item.get('location')}"
            for item in result["redirect_chain"]
        ))
    robots = result.get("robots") or {}
    lines.append(
        "- Robots: "
        + (", ".join(robots.get("directives") or []) or "no indexing directives")
    )
    lines.append(
        "- Canonical: "
        + str(result.get("canonical", {}).get("href") or "none")
        + (
            f" (self: {result.get('canonical', {}).get('self_canonical')})"
            if result.get("canonical", {}).get("present")
            else ""
        )
    )
    lines += [
        "",
        "| Check | Status | Detail |",
        "|---|---|---|",
    ]
    for key, item in result["checks"].items():
        label = CHECK_LABELS.get(key, key)
        detail = str(item.get("detail", "")).replace("|", "\\|").replace("\n", " ")
        lines.append(f"| {label} | {item.get('status', '').upper()} | {detail} |")

    if result.get("spa_shell", {}).get("warning"):
        lines += [
            "",
            f"**SPA-shell warning:** script/visible-text ratio {result['spa_shell']['ratio']} "
            f"({result['spa_shell']['script_count']} script tag(s), "
            f"{result['spa_shell']['visible_text_chars']} visible text chars).",
        ]

    schema = result.get("schema_consistency")
    if schema:
        lines += ["", "## Schema consistency", ""]
        if schema.get("warnings"):
            for warning in schema["warnings"]:
                lines.append(f"- WARN: {warning['message']}")
        else:
            lines.append("No schema consistency warnings.")
        same_as = schema.get("same_as") or {}
        if same_as.get("enabled"):
            lines += ["", "| sameAs URL | Method | HTTP | Redirects | Block codes |", "|---|---|---:|---|---|"]
            for item in same_as.get("checked") or []:
                redirects = len(item.get("redirects") or [])
                lines.append(
                    f"| {item.get('url')} | {item.get('method')} | {item.get('http_status')} | "
                    f"{redirects} | {', '.join(item.get('block_codes') or []) or '-'} |"
                )
            if same_as.get("skipped"):
                lines.append(f"\n{same_as['skipped']} sameAs URL(s) skipped by the 5-URL cap.")

    ai_bots = result.get("ai_bots")
    if ai_bots and ai_bots.get("enabled"):
        lines += [
            "",
            "## AI bot edge probe",
            "",
            f"**{ai_bots.get('authorized_use_warning', '')}**",
            "",
            f"Caveat: {ai_bots.get('caveat', '')}",
            "",
        ]
        if ai_bots.get("status") == "not_applicable":
            lines.append(ai_bots.get("detail", "Not applicable."))
        else:
            lines += [
                "| Group | Bot | robots.txt | HTTP | Edge trap | Note |",
                "|---|---|---|---|---|---|",
            ]
            for bot in ai_bots.get("bots") or []:
                robots_info = bot.get("robots") or {}
                http_info = bot.get("http") or {}
                robots_text = "Allow" if robots_info.get("allowed") else "Disallow"
                http_text = (
                    str(http_info.get("status"))
                    if bot.get("sent_http")
                    else "not sent (robots-only)"
                )
                if bot.get("sent_http") and http_info.get("block_codes"):
                    http_text += " " + ",".join(http_info["block_codes"])
                lines.append(
                    f"| {bot.get('group')} | {bot.get('bot')} | {robots_text} | {http_text} | "
                    f"{bot.get('edge_trap')} | {bot.get('note', '')} |"
                )

    if result.get("findings") and not result.get("diff"):
        lines += [
            "",
            "## Findings",
            "",
            "| Severity | Code | Message |",
            "|---|---|---|",
        ]
        for finding in result["findings"]:
            message = str(finding.get("message", "")).replace("|", "\\|").replace("\n", " ")
            lines.append(f"| {finding.get('severity', '').upper()} | {finding.get('code', '')} | {message} |")

    if result.get("diff"):
        diff = result["diff"]
        lines += ["", "## Deploy contract diff", ""]
        if not diff.get("findings"):
            lines.append("No regressions detected.")
        else:
            lines += ["| Severity | Code | Message |", "|---|---|---|"]
            for finding in diff.get("findings") or []:
                message = str(finding.get("message", "")).replace("|", "\\|").replace("\n", " ")
                lines.append(f"| {finding.get('severity', '').upper()} | {finding.get('code', '')} | {message} |")
    lines.append("")
    return "\n".join(lines)
