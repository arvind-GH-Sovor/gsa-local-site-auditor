"""Standard-library HTML parsing for the single-page checks."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any


@dataclass
class ParsedPage:
    title: str = ""
    h1_texts: list[str] = field(default_factory=list)
    meta_description: str = ""
    meta_robots: list[str] = field(default_factory=list)
    canonicals: list[str] = field(default_factory=list)
    json_ld_blocks: list[str] = field(default_factory=list)
    visible_text: str = ""
    script_count: int = 0
    inline_script_chars: int = 0
    external_script_count: int = 0


class _PageHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.page = ParsedPage()
        self._in_title = False
        self._title_parts: list[str] = []
        self._in_h1 = False
        self._h1_parts: list[str] = []
        self._script_mode: str | None = None
        self._jsonld_parts: list[str] = []
        self._inline_script_chars = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_name = tag.lower()
        attributes = {key.lower(): (value or "") for key, value in attrs}
        if tag_name == "title":
            self._in_title = True
            self._title_parts = []
        elif tag_name == "h1":
            self._in_h1 = True
            self._h1_parts = []
        elif tag_name == "meta":
            name = attributes.get("name", "").strip().lower()
            content = attributes.get("content", "").strip()
            if name == "description" and content and not self.page.meta_description:
                self.page.meta_description = content
            elif name == "robots" and content:
                self.page.meta_robots.append(content)
        elif tag_name == "link":
            rels = attributes.get("rel", "").lower().split()
            href = attributes.get("href", "").strip()
            if "canonical" in rels and href and href not in self.page.canonicals:
                self.page.canonicals.append(href)
        elif tag_name == "script":
            script_type = attributes.get("type", "").strip().lower()
            if script_type == "application/ld+json":
                self._script_mode = "jsonld"
                self._jsonld_parts = []
            else:
                self._script_mode = "exec"
                self.page.script_count += 1
                if attributes.get("src", "").strip():
                    self.page.external_script_count += 1
                self._inline_script_chars = 0

    def handle_endtag(self, tag: str) -> None:
        tag_name = tag.lower()
        if tag_name == "title" and self._in_title:
            self.page.title = " ".join("".join(self._title_parts).split())
            self._in_title = False
        elif tag_name == "h1" and self._in_h1:
            self.page.h1_texts.append(" ".join("".join(self._h1_parts).split()))
            self._in_h1 = False
        elif tag_name == "script" and self._script_mode:
            if self._script_mode == "jsonld":
                self.page.json_ld_blocks.append("".join(self._jsonld_parts))
                self._jsonld_parts = []
            elif self._script_mode == "exec":
                self.page.inline_script_chars += self._inline_script_chars
            self._script_mode = None

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._title_parts.append(data)
        if self._in_h1:
            self._h1_parts.append(data)
        if self._script_mode == "jsonld":
            self._jsonld_parts.append(data)
        elif self._script_mode == "exec":
            self._inline_script_chars += len(data)

    def finish(self) -> ParsedPage:
        if self._in_title and self._title_parts:
            self.page.title = " ".join("".join(self._title_parts).split())
        if self._in_h1 and self._h1_parts:
            self.page.h1_texts.append(" ".join("".join(self._h1_parts).split()))
        if self._script_mode == "jsonld" and self._jsonld_parts:
            self.page.json_ld_blocks.append("".join(self._jsonld_parts))
        elif self._script_mode == "exec":
            self.page.inline_script_chars += self._inline_script_chars
        return self.page


def parse_html(html_text: str) -> ParsedPage:
    """Parse one synthetic or live HTML document with no third-party deps."""
    parser = _PageHTMLParser()
    parser.feed(html_text or "")
    parser.close()
    page = parser.finish()
    page.visible_text = visible_text(html_text or "")
    return page


class _VisibleTextParser(HTMLParser):
    """Strip scripts/styles/noscript/comments and decode entities into prose."""

    SKIP_TAGS = {"script", "style", "noscript"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() in self.SKIP_TAGS:
            self._skip_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in self.SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1

    def handle_comment(self, data: str) -> None:
        return

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            self._parts.append(data)

    def text(self) -> str:
        return " ".join(" ".join(self._parts).split())


def visible_text(html_text: str) -> str:
    parser = _VisibleTextParser()
    parser.feed(html_text or "")
    parser.close()
    return parser.text()


def parse_json_ld_blocks(blocks: list[str]) -> list[Any]:
    """Return parsed JSON values for valid blocks only."""
    values: list[Any] = []
    for block in blocks:
        if not block.strip():
            continue
        try:
            values.append(json.loads(block))
        except json.JSONDecodeError:
            continue
    return values


def analyze_json_ld(blocks: list[str]) -> dict[str, Any]:
    """Validate JSON-LD blocks and collect @type values."""
    valid_blocks = 0
    invalid_messages: list[str] = []
    types: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            value = node.get("@type")
            if isinstance(value, str):
                types.add(value)
            elif isinstance(value, list):
                types.update(str(item) for item in value if isinstance(item, str))
            for child in node.values():
                walk(child)
        elif isinstance(node, list):
            for child in node:
                walk(child)

    for index, block in enumerate(blocks, start=1):
        if not block.strip():
            invalid_messages.append(f"block {index}: empty")
            continue
        try:
            data = json.loads(block)
        except json.JSONDecodeError as error:
            invalid_messages.append(f"block {index}: {error.msg}")
            continue
        valid_blocks += 1
        walk(data)

    return {
        "block_count": len(blocks),
        "valid_blocks": valid_blocks,
        "invalid_blocks": invalid_messages,
        "types": sorted(types),
    }
