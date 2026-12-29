"""Command-line entry point for gsa-site-check."""

from __future__ import annotations

import argparse
import json
import sys

from . import __version__
from .inspect import DEFAULT_USER_AGENT, TargetError, inspect_target, render_markdown


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gsa-site-check",
        description="Inspect one URL or local HTML file for five public on-page signals.",
    )
    parser.add_argument("target", help="http(s) URL or path to a local HTML file")
    parser.add_argument(
        "--llms-txt",
        action="store_true",
        help="also check /llms.txt status and basic Markdown heading/link format (URL targets only)",
    )
    parser.add_argument(
        "--format",
        choices=("json", "markdown"),
        default="json",
        help="output format (default: json)",
    )
    parser.add_argument("--timeout", type=float, default=15.0, help="HTTP timeout in seconds (default: 15)")
    parser.add_argument(
        "--slow-response-ms",
        type=int,
        default=2000,
        help="total response time above this is reported as a WARN (default: 2000)",
    )
    parser.add_argument("--user-agent", default=DEFAULT_USER_AGENT, help="HTTP User-Agent header")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        result = inspect_target(
            args.target,
            check_llms_txt_flag=args.llms_txt,
            timeout=args.timeout,
            slow_response_ms=args.slow_response_ms,
            user_agent=args.user_agent,
        )
    except TargetError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    if args.format == "markdown":
        print(render_markdown(result), end="")
    else:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0
