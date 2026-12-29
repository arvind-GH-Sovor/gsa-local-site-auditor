"""Command-line entry point for gsa-site-check."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import __version__
from .ai_bots import AUTHORIZED_USE_WARNING, CAVEAT
from .contract import (
    BaselineError,
    build_contract,
    diff_contract,
    exit_code_for,
    load_baseline,
    save_baseline,
)
from .inspect import DEFAULT_USER_AGENT, TargetError, inspect_target, render_markdown
from .sarif import render_sarif


def _finding(code: str, severity: str, message: str, field: str = "") -> dict:
    return {"code": code, "severity": severity, "message": message, "field": field}


def _schema_and_bot_findings(result: dict) -> list[dict]:
    findings: list[dict] = []
    schema = result.get("schema_consistency") or {}
    for warning in schema.get("warnings") or []:
        findings.append(_finding(
            f"schema.{warning.get('code', 'warning')}", "warn",
            str(warning.get("message") or ""), field="schema_consistency",
        ))
    ai_bots = result.get("ai_bots") or {}
    for bot in ai_bots.get("bots") or []:
        if bot.get("edge_trap"):
            findings.append(_finding(
                f"ai_bots.edge_trap.{bot.get('bot')}", "warn",
                f"AI bot {bot.get('bot')} was allowed by robots.txt but showed an edge/HTTP block or difference.",
                field="ai_bots",
            ))
    return findings


def _current_findings(result: dict) -> list[dict]:
    findings: list[dict] = []
    checks = result.get("checks") or {}
    for key, code in (
        ("h1", "check.h1_failed"),
        ("meta_description", "check.meta_description_failed"),
        ("json_ld_schema", "check.json_ld_schema_failed"),
        ("canonical", "check.canonical_failed"),
    ):
        item = checks.get(key)
        if item and item.get("status") == "fail":
            findings.append(_finding(code, "error", str(item.get("detail") or ""), field=key))
    response = checks.get("response_time")
    if response and response.get("status") == "warn":
        findings.append(_finding("check.response_time_warn", "warn",
                                 str(response.get("detail") or ""), field="response_time"))
    llms = checks.get("llms_txt")
    if llms:
        if llms.get("status") == "fail":
            findings.append(_finding("llms_txt.unavailable", "error",
                                     str(llms.get("detail") or ""), field="llms_txt"))
        elif llms.get("status") == "warn":
            for warning in llms.get("warnings") or []:
                findings.append(_finding("llms_txt.shape_warning", "warn",
                                         f"llms.txt best-practice warning: {warning}", field="llms_txt"))
    if (result.get("spa_shell") or {}).get("warning"):
        spa = result["spa_shell"]
        findings.append(_finding(
            "spa_shell_warning", "warn",
            f"Empty SPA-shell warning (script/visible-text ratio {spa.get('ratio')}).",
            field="spa_shell",
        ))
    findings.extend(_schema_and_bot_findings(result))
    findings.sort(key=lambda item: (0 if item["severity"] == "error" else 1, item["code"], item["message"]))
    return findings


def _build_parser() -> argparse.ArgumentParser:
    epilog = (
        "Exit codes:\n"
        "  0 = pass (no findings meeting --fail-on)\n"
        "  1 = finding threshold met (--fail-on error or warn)\n"
        "  2 = usage, IO, network or invalid-baseline error\n\n"
        f"AI bot probe: {AUTHORIZED_USE_WARNING}\n"
        f"Caveat: {CAVEAT}"
    )
    parser = argparse.ArgumentParser(
        prog="gsa-site-check",
        description=(
            "Zero-dependency single-page SEO and AI-readiness CI linter. "
            "Checks H1, meta description, JSON-LD schema, canonical, response time, "
            "optional llms.txt, deploy-contract drift and opt-in probes."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=epilog,
    )
    parser.add_argument("targets", nargs="+", metavar="TARGET", help="http(s) URL or local HTML file")
    parser.add_argument("--llms-txt", action="store_true",
                        help="best-practice shape check for /llms.txt and optional /llms-full.txt probe")
    parser.add_argument("--check-schema-consistency", action="store_true",
                        help="warn when JSON-LD telephone/address/FAQ/rating/@id claims do not match visible text")
    parser.add_argument("--check-sameas", action="store_true",
                        help="with schema consistency, probe up to 5 sameAs URLs (HEAD, GET fallback on 403/405)")
    parser.add_argument("--check-ai-bots", action="store_true",
                        help=f"opt-in edge/WAF AI-bot probe. {AUTHORIZED_USE_WARNING}")
    parser.add_argument("--bot-delay-ms", type=int, default=250,
                        help="delay between AI-bot HTTP probes in milliseconds (default: 250)")
    parser.add_argument("--save-baseline", metavar="PATH",
                        help="write a deterministic sorted-key seo-contract.json baseline")
    parser.add_argument("--diff", metavar="PATH", help="compare current run against a baseline contract")
    parser.add_argument("--fail-on", choices=("error", "warn", "none"), default=None,
                        help="finding threshold (default: error when --diff is set, else none)")
    parser.add_argument("--format", choices=("json", "markdown", "sarif"), default="json",
                        help="output format (default: json)")
    parser.add_argument("--summary-out", metavar="PATH", help="write Markdown report to PATH")
    parser.add_argument("--github-step-summary", action="store_true",
                        help="append Markdown report to $GITHUB_STEP_SUMMARY")
    parser.add_argument("--slow-response-ms", type=int, default=2000,
                        help="legacy response-time WARN threshold in ms (default: 2000)")
    parser.add_argument("--max-time-ms", type=int, default=None,
                        help="absolute total/TTFB response-time threshold in ms for current check and diff")
    parser.add_argument("--max-time-regression-pct", type=float, default=None,
                        help="maximum allowed TTFB/total regression percentage versus baseline")
    parser.add_argument("--timeout", type=float, default=15.0, help="HTTP timeout in seconds (default: 15)")
    parser.add_argument("--user-agent", default=DEFAULT_USER_AGENT, help="HTTP User-Agent header")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def _write_text(path: str, content: str) -> None:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(content, encoding="utf-8")


def _append_step_summary(content: str) -> None:
    step_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not step_path:
        raise BaselineError("GITHUB_STEP_SUMMARY is not set")
    try:
        with open(step_path, "a", encoding="utf-8") as handle:
            handle.write(content)
            if content and not content.endswith("\n"):
                handle.write("\n")
    except OSError as error:
        raise BaselineError(f"could not append GitHub step summary: {error}") from error


def _inspect_kwargs(args) -> dict:
    return {
        "check_llms_txt_flag": args.llms_txt,
        "check_schema_consistency_flag": args.check_schema_consistency,
        "check_sameas": args.check_sameas,
        "check_ai_bots_flag": args.check_ai_bots,
        "bot_delay_ms": args.bot_delay_ms,
        "timeout": args.timeout,
        "slow_response_ms": args.slow_response_ms,
        "max_time_ms": args.max_time_ms,
        "user_agent": args.user_agent,
    }


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.bot_delay_ms < 0:
        print("error: --bot-delay-ms must be >= 0", file=sys.stderr)
        return 2
    if args.max_time_ms is not None and args.max_time_ms < 0:
        print("error: --max-time-ms must be >= 0", file=sys.stderr)
        return 2
    if args.max_time_regression_pct is not None and args.max_time_regression_pct < 0:
        print("error: --max-time-regression-pct must be >= 0", file=sys.stderr)
        return 2

    fail_on = args.fail_on if args.fail_on is not None else ("error" if args.diff else "none")

    if len(args.targets) > 1:
        if args.save_baseline or args.diff or args.summary_out or args.github_step_summary or args.format == "sarif":
            print("error: multiple targets only support --format json|markdown and per-file checks", file=sys.stderr)
            return 2
        results = []
        all_findings = []
        try:
            for target in args.targets:
                result = inspect_target(target, **_inspect_kwargs(args))
                findings = _current_findings(result)
                result["findings"] = findings
                all_findings.extend(findings)
                results.append(result)
        except TargetError as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        if args.format == "markdown":
            print("\n".join(render_markdown(item) for item in results), end="")
        else:
            print(json.dumps(results, indent=2, ensure_ascii=False))
        return exit_code_for(all_findings, fail_on)

    target = args.targets[0]
    baseline = None
    if args.diff:
        try:
            baseline = load_baseline(args.diff)
        except BaselineError as error:
            print(f"error: {error}", file=sys.stderr)
            return 2

    try:
        result = inspect_target(target, **_inspect_kwargs(args))
    except TargetError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    if args.diff:
        diff = diff_contract(
            baseline,
            result,
            max_time_ms=args.max_time_ms,
            max_time_regression_pct=args.max_time_regression_pct,
        )
        diff["baseline_path"] = args.diff
        result["diff"] = diff
        findings = list(diff["findings"]) + _schema_and_bot_findings(result)
        findings.sort(key=lambda item: (0 if item["severity"] == "error" else 1, item["code"], item["message"]))
    else:
        findings = _current_findings(result)

    result["findings"] = findings
    result["fail_on"] = fail_on
    exit_code = exit_code_for(findings, fail_on)
    result["exit_code"] = exit_code

    if args.save_baseline:
        try:
            save_baseline(args.save_baseline, build_contract(result))
        except BaselineError as error:
            print(f"error: {error}", file=sys.stderr)
            return 2

    summary_markdown = render_markdown(result)
    if args.summary_out:
        try:
            _write_text(args.summary_out, summary_markdown)
        except OSError as error:
            print(f"error: could not write summary: {error}", file=sys.stderr)
            return 2
    if args.github_step_summary:
        try:
            _append_step_summary(summary_markdown)
        except BaselineError as error:
            print(f"error: {error}", file=sys.stderr)
            return 2

    if args.format == "markdown":
        print(summary_markdown, end="")
    elif args.format == "sarif":
        print(json.dumps(render_sarif(result, findings, diff_path=args.diff), indent=2, ensure_ascii=False))
    else:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    return exit_code
