"""Opt-in, authorized-use-only AI bot edge/WAF probe."""

from __future__ import annotations

import re
import time
import urllib.error
import urllib.request
from urllib.parse import urljoin, urlparse, urlunparse

AUTHORIZED_USE_WARNING = (
    "Authorized-use-only probe: run only on domains you own or are explicitly authorized to test."
)
CAVEAT = (
    "UA-declared probe only. Detects user-agent-based and edge-response differences. "
    "It does not verify IP-allowlist or server-log behavior; cross-check vendor IP feeds "
    "(e.g., openai.com/gptbot.json, openai.com/searchbot.json, openai.com/chatgpt-user.json, "
    "perplexity.ai/perplexitybot.json, claude.com/.well-known/sail)."
)

BOT_GROUPS = [
    ("search_citation", ["OAI-SearchBot", "Claude-SearchBot", "PerplexityBot", "Googlebot", "Applebot"]),
    ("user_fetch", ["ChatGPT-User", "Claude-User", "Perplexity-User"]),
    ("agentic_browser", ["Claude-Agent"]),
    ("training_robots", ["GPTBot", "Google-Extended"]),
]
ROBOTS_ONLY_BOTS = {"Google-Extended"}
BASELINE_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
CHALLENGE_MARKERS = [
    ("just a moment", "cloudflare_challenge"),
    ("cf-chl", "cloudflare_challenge"),
    ("challenge-platform", "cloudflare_challenge"),
    ("attention required", "cloudflare_challenge"),
    ("enable javascript and cookies", "cloudflare_challenge"),
    ("captcha-delivery.com", "datadome_captcha"),
    ("geo.captcha-delivery.com", "datadome_captcha"),
]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        return None


def _fetch(url: str, user_agent: str, timeout: float, method: str = "GET") -> dict:
    req = urllib.request.Request(
        url,
        method=method,
        headers={"User-Agent": user_agent, "Accept": "*/*"},
    )
    opener = urllib.request.build_opener(_NoRedirect())
    try:
        response = opener.open(req, timeout=timeout)
        status = int(getattr(response, "status", 200) or 200)
        headers = response.headers
        body = b"" if method == "HEAD" else response.read(400_000)
        response.close()
        return {"status": status, "headers": headers, "body": body, "error": None}
    except urllib.error.HTTPError as error:
        headers = error.headers
        try:
            body = b"" if method == "HEAD" else error.read(400_000)
        except Exception:
            body = b""
        status = int(error.code)
        try:
            error.close()
        except Exception:
            pass
        return {"status": status, "headers": headers, "body": body, "error": None}
    except Exception as error:  # noqa: BLE001
        return {"status": None, "headers": None, "body": b"", "error": str(error)[:200]}


def _block_details(response: dict) -> tuple[list[str], list[str], str]:
    codes: set[str] = set()
    markers: list[str] = []
    headers = response.get("headers")
    cf_mitigated = ""
    if headers is not None:
        cf_mitigated = str(headers.get("cf-mitigated") or "")
        if cf_mitigated:
            codes.add("cf_mitigated")
            markers.append(f"cf-mitigated:{cf_mitigated}")
    status = response.get("status")
    if status in (401, 403, 429, 451, 503):
        codes.add(f"http_{status}")
    if response.get("body"):
        low = response["body"][:50000].decode("utf-8", "ignore").lower()
        for needle, label in CHALLENGE_MARKERS:
            if needle in low:
                codes.add(label)
                if label not in markers:
                    markers.append(label)
    return sorted(codes), sorted(set(markers)), cf_mitigated


def _parse_robots_text(text: str) -> list[dict]:
    groups: list[dict] = []
    current: dict | None = None
    expecting_agent = False
    for raw in (text or "").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        field, value = line.split(":", 1)
        field = field.strip().lower()
        value = value.strip()
        if field == "user-agent":
            if current is None or not expecting_agent:
                current = {"agents": [], "rules": []}
                groups.append(current)
            current["agents"].append(value.lower())
            expecting_agent = True
        elif field in ("allow", "disallow"):
            if current is None:
                current = {"agents": [], "rules": []}
                groups.append(current)
            current["rules"].append({"allow": field == "allow", "path": value})
            expecting_agent = False
    return groups


def _pattern_matches(pattern: str, path: str) -> bool:
    if pattern == "":
        return False
    end_anchored = pattern.endswith("$")
    core = pattern[:-1] if end_anchored else pattern
    regex = "^" + re.escape(core).replace(r"\*", ".*") + ("$" if end_anchored else "")
    try:
        return re.match(regex, path) is not None
    except re.error:
        return False


def robots_rule_for(groups: list[dict], agent: str, path: str) -> dict:
    token = agent.lower()
    specific_rules = [rule for group in groups if token in group["agents"] for rule in group["rules"]]
    source = "specific"
    rules = specific_rules
    if not rules:
        rules = [rule for group in groups if "*" in group["agents"] for rule in group["rules"]]
        source = "*"
    if not rules:
        return {"allowed": True, "matched_rule": None, "matched_length": 0, "source": "none"}
    matching = [rule for rule in rules if _pattern_matches(rule["path"], path)]
    if not matching:
        return {"allowed": True, "matched_rule": None, "matched_length": 0, "source": source}
    # longest-match precedence; allow wins a tie
    matching.sort(key=lambda rule: (len(rule["path"]), 1 if rule["allow"] else 0), reverse=True)
    chosen = matching[0]
    return {
        "allowed": bool(chosen["allow"]),
        "matched_rule": f"{'Allow' if chosen['allow'] else 'Disallow'}: {chosen['path']}",
        "matched_length": len(chosen["path"]),
        "source": source,
    }


def _origin(url: str) -> str:
    parsed = urlparse(url)
    return urlunparse((parsed.scheme, parsed.netloc, "", "", "", "")).rstrip("/")


def check_ai_bots(
    target_url: str,
    *,
    timeout: float = 15.0,
    user_agent: str = "gsa-site-check/0.2.0",
    bot_delay_ms: int = 250,
) -> dict:
    """One baseline fetch + single probe per HTTP-capable bot; no retries."""
    origin = _origin(target_url)
    path = urlparse(target_url).path or "/"
    if urlparse(target_url).query:
        path += "?" + urlparse(target_url).query
    robots_url = origin + "/robots.txt"
    robots_fetch = _fetch(robots_url, user_agent, timeout)
    robots_status = robots_fetch.get("status")
    robots_text = robots_fetch["body"].decode("utf-8", "ignore") if robots_fetch.get("body") else ""
    groups = _parse_robots_text(robots_text)

    baseline_resp = _fetch(target_url, BASELINE_UA, timeout)
    baseline_codes, baseline_markers, baseline_cf = _block_details(baseline_resp)
    baseline_bytes = len(baseline_resp.get("body") or b"")
    baseline = {
        "status": baseline_resp.get("status"),
        "body_bytes": baseline_bytes,
        "block_codes": baseline_codes,
        "challenge_markers": baseline_markers,
        "cf_mitigated": baseline_cf,
        "error": baseline_resp.get("error"),
    }

    bots: list[dict] = []
    did_http_probe = False
    for group, names in BOT_GROUPS:
        for bot in names:
            robot_decision = robots_rule_for(groups, bot, path)
            entry: dict = {
                "group": group,
                "bot": bot,
                "user_agent": bot,
                "sent_http": False,
                "robots": robot_decision,
                "http": None,
                "edge_trap": None,
                "note": "",
            }
            if group == "user_fetch":
                entry["note"] = "robots.txt may not govern user-initiated fetches."
            if bot in ROBOTS_ONLY_BOTS:
                entry["note"] = (
                    "Google-Extended is a robots.txt token only; it does not govern Google Search "
                    "or AI Overviews and is not sent as an HTTP User-Agent."
                )
                bots.append(entry)
                continue
            if did_http_probe and bot_delay_ms > 0:
                time.sleep(bot_delay_ms / 1000.0)
            response = _fetch(target_url, bot, timeout)
            did_http_probe = True
            codes, markers, cf_mitigated = _block_details(response)
            body_bytes = len(response.get("body") or b"")
            delta = None
            if baseline_bytes > 0:
                delta = round((body_bytes - baseline_bytes) / baseline_bytes * 100.0, 1)
            http_info = {
                "status": response.get("status"),
                "body_bytes": body_bytes,
                "body_size_delta_pct": delta,
                "block_codes": codes,
                "challenge_markers": markers,
                "cf_mitigated": cf_mitigated,
                "error": response.get("error"),
            }
            entry["sent_http"] = True
            entry["http"] = http_info
            status = response.get("status")
            edge_trap = bool(
                robot_decision["allowed"]
                and (
                    status is None
                    or status != baseline_resp.get("status")
                    or status >= 400
                    or codes
                    or (delta is not None and delta <= -50.0)
                )
            )
            entry["edge_trap"] = edge_trap
            bots.append(entry)

    return {
        "enabled": True,
        "authorized_use_warning": AUTHORIZED_USE_WARNING,
        "caveat": CAVEAT,
        "robots_txt": {
            "url": robots_url,
            "http_status": robots_status,
            "groups": len(groups),
        },
        "baseline": baseline,
        "bots": bots,
    }
