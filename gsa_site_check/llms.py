"""Best-practice llms.txt shape checks (not a formal standard validator)."""

from __future__ import annotations

import re
import urllib.error
import urllib.request
from urllib.parse import urlparse, urlunparse

MAX_BYTES = 2 * 1024 * 1024
HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*$", re.M)
BLOCKQUOTE_RE = re.compile(r"^\s{0,3}>\s+\S", re.M)
LINK_RE = re.compile(r"\[([^\]\n]+)\]\(([^)\s]+)\)")


def parse_llms_txt(text: str) -> dict:
    """Basic Markdown shape check for an llms.txt body."""
    body = text or ""
    headings = [(len(match.group(1)), match.group(2)) for match in HEADING_RE.finditer(body)]
    h1_count = sum(1 for level, _ in headings if level == 1)
    h2_count = sum(1 for level, _ in headings if level == 2)
    blockquote_present = bool(BLOCKQUOTE_RE.search(body))
    links = [match.group(2) for match in LINK_RE.finditer(body)]
    valid_links = 0
    mailto_links = 0
    relative_links = 0
    for url in links:
        lower = url.lower()
        if lower.startswith("mailto:"):
            mailto_links += 1
        elif lower.startswith("http://") or lower.startswith("https://"):
            valid_links += 1
        else:
            relative_links += 1

    heading_count = len(headings)
    link_count = len(links)
    non_empty = bool(body.strip())
    prose_only = link_count == 0

    warnings: list[str] = []
    if h1_count == 0:
        warnings.append("Missing H1 heading.")
    elif h1_count > 1:
        warnings.append("Multiple H1 headings found.")
    if not blockquote_present:
        warnings.append("Missing blockquote summary.")
    if h2_count == 0:
        warnings.append("No H2 sections found.")
    if prose_only:
        warnings.append("Prose-only file: no Markdown links found.")
    if mailto_links:
        warnings.append("Contains mailto: link(s).")
    if relative_links:
        warnings.append("Contains relative link(s).")

    format_ok = non_empty and heading_count >= 1 and link_count >= 1
    shape_ok = non_empty and not warnings
    return {
        "non_empty": non_empty,
        "heading_count": heading_count,
        "link_count": link_count,
        "valid_link_count": valid_links,
        "mailto_link_count": mailto_links,
        "relative_link_count": relative_links,
        "h1_count": h1_count,
        "h2_section_count": h2_count,
        "blockquote_present": blockquote_present,
        "prose_only": prose_only,
        "warnings": warnings,
        "format_ok": format_ok,
        "shape_ok": shape_ok,
    }


def _fetch_text(url: str, timeout: float, user_agent: str) -> tuple[int | None, str, str, str | None]:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": user_agent, "Accept": "text/plain,text/markdown,*/*"},
    )
    try:
        response = urllib.request.urlopen(request, timeout=timeout)
        status = int(getattr(response, "status", 200) or 200)
        content_type = response.headers.get("Content-Type", "") if response.headers else ""
        charset = response.headers.get_content_charset() if response.headers else None
        body = response.read(MAX_BYTES).decode(charset or "utf-8", "replace")
        response.close()
        return status, content_type, body, None
    except urllib.error.HTTPError as error:
        content_type = error.headers.get("Content-Type", "") if error.headers else ""
        status = int(error.code)
        try:
            error.close()
        except Exception:
            pass
        return status, content_type, "", f"HTTP {status}"
    except Exception as error:  # noqa: BLE001
        return None, "", "", str(error)[:200]


def check_llms_txt(base_url: str, timeout: float, user_agent: str) -> dict:
    """Fetch /llms.txt and optionally probe /llms-full.txt once."""
    parsed = urlparse(base_url)
    llms_url = urlunparse((parsed.scheme, parsed.netloc, "/llms.txt", "", "", ""))
    status, content_type, body, error = _fetch_text(llms_url, timeout, user_agent)
    if status != 200:
        detail = f"GET {llms_url} returned {('HTTP ' + str(status)) if status is not None else (error or 'no response')}."
        return {
            "status": "fail",
            "detail": detail,
            "check_kind": "best-practice shape check (not a formal standard)",
            "url": llms_url,
            "http_status": status,
            "content_type": content_type,
            "heading_count": 0,
            "link_count": 0,
            "valid_link_count": 0,
            "warnings": [],
            "shape_ok": False,
            "llms_full": _probe_llms_full(parsed, timeout, user_agent),
        }

    shape = parse_llms_txt(body)
    check_status = "warn" if shape["warnings"] else "pass"
    detail = (
        f"HTTP {status}; {shape['heading_count']} heading(s), "
        f"{shape['valid_link_count']} valid link(s), {shape['h2_section_count']} H2 section(s)"
        + (f"; warnings: {'; '.join(shape['warnings'])}" if shape["warnings"] else "")
        + "."
    )
    return {
        "status": check_status,
        "detail": detail,
        "check_kind": "best-practice shape check (not a formal standard)",
        "url": llms_url,
        "http_status": status,
        "content_type": content_type,
        "shape_ok": shape["shape_ok"],
        "warnings": shape["warnings"],
        "llms_full": _probe_llms_full(parsed, timeout, user_agent),
        **shape,
    }


def _probe_llms_full(parsed, timeout: float, user_agent: str) -> dict:
    full_url = urlunparse((parsed.scheme, parsed.netloc, "/llms-full.txt", "", "", ""))
    status, content_type, body, error = _fetch_text(full_url, timeout, user_agent)
    return {
        "url": full_url,
        "http_status": status,
        "content_type": content_type,
        "available": status == 200,
        "error": error,
    }
