"""Ghost-schema and entity honesty checks against visible page text."""

from __future__ import annotations

import re
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import urljoin, urlparse


def _normalize_text(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").lower()).strip()


def _digits(value: Any) -> str:
    return re.sub(r"\D", "", str(value or ""))


def _walk(node: Any):
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _walk(value)
    elif isinstance(node, list):
        for item in node:
            yield from _walk(item)


def _types(node: dict) -> set[str]:
    value = node.get("@type")
    if isinstance(value, str):
        return {value}
    if isinstance(value, list):
        return {str(x) for x in value if isinstance(x, str)}
    return set()


def _phrase_in_visible(phrase: str, visible_norm: str) -> bool:
    needle = _normalize_text(phrase)
    if not needle:
        return True
    return needle in visible_norm


def _phone_in_visible(phone: str, visible_digits: str) -> bool:
    digits = _digits(phone)
    if not digits:
        return False
    candidates: list[str] = []
    if len(digits) >= 7:
        for length in range(7, min(10, len(digits)) + 1):
            suffix = digits[-length:]
            if suffix not in candidates:
                candidates.append(suffix)
        if digits not in candidates:
            candidates.append(digits)
    else:
        candidates = [digits]
    return any(candidate in visible_digits for candidate in candidates)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        return None


def _probe_sameas_url(url: str, timeout: float, user_agent: str) -> dict:
    def request(method: str) -> dict:
        current = url
        redirects: list[dict] = []
        seen: set[str] = set()
        for _ in range(5):
            if current in seen:
                return {"method": method, "http_status": None, "final_url": current,
                        "redirects": redirects, "block_codes": [], "error": "redirect loop"}
            seen.add(current)
            req = urllib.request.Request(
                current, method=method,
                headers={"User-Agent": user_agent, "Accept": "*/*"},
            )
            opener = urllib.request.build_opener(_NoRedirect())
            try:
                response = opener.open(req, timeout=timeout)
                status = int(getattr(response, "status", 200) or 200)
                headers = response.headers
                body = b"" if method == "HEAD" else response.read(200_000)
                response.close()
            except urllib.error.HTTPError as error:
                status = int(error.code)
                headers = error.headers
                try:
                    body = b"" if method == "HEAD" else error.read(200_000)
                except Exception:
                    body = b""
                try:
                    error.close()
                except Exception:
                    pass
            except Exception as error:  # noqa: BLE001
                return {"method": method, "http_status": None, "final_url": current,
                        "redirects": redirects, "block_codes": [], "error": str(error)[:200]}
            location = headers.get("Location") if headers else None
            if status in (301, 302, 303, 307, 308) and location:
                redirects.append({"url": current, "status": status, "location": location})
                current = urljoin(current, location)
                continue
            block_codes: list[str] = []
            if headers and headers.get("cf-mitigated"):
                block_codes.append("cf_mitigated")
            if status in (401, 403, 429, 451, 503):
                block_codes.append(f"http_{status}")
            if body:
                low = body[:30000].decode("utf-8", "ignore").lower()
                if "just a moment" in low or "cf-chl" in low or "challenge-platform" in low:
                    block_codes.append("cloudflare_challenge")
                if "captcha-delivery.com" in low:
                    block_codes.append("datadome_captcha")
            return {"method": method, "http_status": status, "final_url": current,
                    "redirects": redirects, "block_codes": sorted(set(block_codes))}
        return {"method": method, "http_status": None, "final_url": current,
                "redirects": redirects, "block_codes": [], "error": "too many redirects"}

    head = request("HEAD")
    if head.get("http_status") in (403, 405) and not head.get("error"):
        get = request("GET")
        get["fallback_from_head_status"] = head.get("http_status")
        return get
    return head


def check_schema_consistency(
    parsed_page,
    json_ld_values: list[Any],
    *,
    check_sameas: bool = False,
    timeout: float = 15.0,
    user_agent: str = "gsa-site-check/0.2.0",
) -> dict:
    """Return warn-only schema consistency warnings and optional sameAs probes."""
    visible = parsed_page.visible_text or ""
    visible_norm = _normalize_text(visible)
    visible_digits = _digits(visible)
    warnings: list[dict] = []

    def add(code: str, message: str) -> None:
        warnings.append({"code": code, "message": message})

    nodes: list[dict] = []
    for value in json_ld_values:
        nodes.extend(_walk(value))

    for node in nodes:
        # telephone
        telephone = node.get("telephone")
        if isinstance(telephone, (str, int)):
            raw = str(telephone).strip()
            if raw and not _phone_in_visible(raw, visible_digits):
                add("schema.phone_not_visible",
                    f"JSON-LD telephone {raw} was not found in visible page text.")
        # address
        address = node.get("address")
        addresses = address if isinstance(address, list) else ([address] if isinstance(address, dict) else [])
        for addr in addresses:
            for field in ("streetAddress", "addressLocality", "postalCode"):
                value = addr.get(field)
                if not isinstance(value, (str, int)) or not str(value).strip():
                    continue
                text = str(value).strip()
                if field == "postalCode" and _digits(text) and _digits(text) in visible_digits:
                    continue
                if field != "postalCode" and _phrase_in_visible(text, visible_norm):
                    continue
                if field == "postalCode" and not _digits(text) and _phrase_in_visible(text, visible_norm):
                    continue
                add("schema.address_not_visible",
                    f"JSON-LD address {field} '{text}' was not found in visible page text.")
        # aggregateRating
        rating = node.get("aggregateRating")
        rating_nodes = [rating] if isinstance(rating, dict) else (rating if isinstance(rating, list) else [])
        for rating_node in rating_nodes:
            if not isinstance(rating_node, dict):
                continue
            for field in ("ratingValue", "reviewCount"):
                value = rating_node.get(field)
                if value is None or str(value).strip() == "":
                    continue
                text = str(value).strip()
                if text.lower() not in visible.lower() and not _phrase_in_visible(text, visible_norm):
                    add("schema.rating_not_visible",
                        f"JSON-LD aggregateRating {field} '{text}' was not found in visible page text.")

    # FAQPage questions
    for node in nodes:
        if "FAQPage" not in _types(node):
            continue
        entities = node.get("mainEntity")
        questions = entities if isinstance(entities, list) else ([entities] if isinstance(entities, dict) else [])
        for question in questions:
            if not isinstance(question, dict):
                continue
            if "Question" not in _types(question) and "name" not in question:
                continue
            name = question.get("name")
            if isinstance(name, str) and name.strip() and not _phrase_in_visible(name, visible_norm):
                add("schema.faq_question_not_visible",
                    f"JSON-LD FAQPage question '{name.strip()}' was not found in visible page text.")

    # @id integrity and dangling references
    defined_ids: set[str] = set()
    references: list[str] = []
    for node in nodes:
        if "@id" not in node:
            continue
        value = node.get("@id")
        if not isinstance(value, str) or not value.strip() or re.search(r"\s", value) or value.strip() in {"#", "://"} or value.strip().startswith("://"):
            add("schema.id_malformed", f"JSON-LD @id is empty or malformed: {value!r}.")
            continue
        clean = value.strip()
        if len(node.keys()) > 1:
            defined_ids.add(clean)
        else:
            references.append(clean)
    for ref in sorted(set(references)):
        parsed = urlparse(ref)
        is_internal = ref.startswith("#") or ref.startswith("/") or (not parsed.scheme and ":" not in ref)
        if is_internal and ref not in defined_ids:
            add("schema.id_dangling", f"JSON-LD @id reference '{ref}' is dangling.")

    # sameAs extraction / malformed warnings
    same_as_values: set[str] = set()
    for node in nodes:
        if "sameAs" not in node:
            continue
        raw = node.get("sameAs")
        items = raw if isinstance(raw, list) else [raw]
        for item in items:
            if not isinstance(item, str) or not item.strip():
                add("schema.sameas_malformed", f"JSON-LD sameAs URL is empty or not a string: {item!r}.")
                continue
            value = item.strip()
            parsed = urlparse(value)
            if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
                add("schema.sameas_malformed", f"JSON-LD sameAs URL '{value}' is not a valid http(s) URL.")
                continue
            same_as_values.add(value)

    same_as = {"enabled": bool(check_sameas), "checked": [], "skipped": 0}
    if check_sameas:
        ordered = sorted(same_as_values)
        checked = ordered[:5]
        same_as["skipped"] = max(0, len(ordered) - len(checked))
        for url in checked:
            result = _probe_sameas_url(url, timeout, user_agent)
            result["url"] = url
            same_as["checked"].append(result)
            if result.get("error"):
                add("schema.sameas_probe_error",
                    f"JSON-LD sameAs URL '{url}' could not be checked: {result['error']}.")
            elif result.get("http_status") and int(result["http_status"]) >= 400:
                add("schema.sameas_http_error",
                    f"JSON-LD sameAs URL '{url}' returned HTTP {result['http_status']}.")

    # dedupe warnings deterministically
    unique = {(item["code"], item["message"]) for item in warnings}
    ordered_warnings = [{"code": code, "message": message} for code, message in sorted(unique)]
    return {
        "enabled": True,
        "status": "warn" if ordered_warnings else "pass",
        "warnings": ordered_warnings,
        "same_as": same_as,
    }
