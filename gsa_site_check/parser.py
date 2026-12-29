"""Standard-library HTML parsing for the five single-page checks."""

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
    canonicals: list[str] = field(default_factory=list)
    json_ld_blocks: list[str] = field(default_factory=list)


class _PageHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.page = ParsedPage()
        self._in_title = False
        self._title_parts: list[str] = []
        self._in_h1 = False
        self._h1_parts: list[str] = []
        self._in_jsonld = False
        self._jsonld_parts: list[str] = []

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
            if attributes.get("name", "").strip().lower() == "description":
                content = attributes.get("content", "").strip()
                if content and not self.page.meta_description:
                    self.page.meta_description = content
        elif tag_name == "link":
            rels = attributes.get("rel", "").lower().split()
            href = attributes.get("href", "").strip()
            if "canonical" in rels and href and href not in self.page.canonicals:
                self.page.canonicals.append(href)
        elif tag_name == "script":
            if attributes.get("type", "").strip().lower() == "application/ld+json":
                self._in_jsonld = True
                self._jsonld_parts = []

    def handle_endtag(self, tag: str) -> None:
        tag_name = tag.lower()
        if tag_name == "title" and self._in_title:
            self.page.title = " ".join("".join(self._title_parts).split())
            self._in_title = False
        elif tag_name == "h1" and self._in_h1:
            self.page.h1_texts.append(" ".join("".join(self._h1_parts).split()))
            self._in_h1 = False
        elif tag_name == "script" and self._in_jsonld:
            self.page.json_ld_blocks.append("".join(self._jsonld_parts))
            self._in_jsonld = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._title_parts.append(data)
        if self._in_h1:
            self._h1_parts.append(data)
        if self._in_jsonld:
            self._jsonld_parts.append(data)

    def finish(self) -> ParsedPage:
        if self._in_title and self._title_parts:
            self.page.title = " ".join("".join(self._title_parts).split())
        if self._in_h1 and self._h1_parts:
            self.page.h1_texts.append(" ".join("".join(self._h1_parts).split()))
        if self._in_jsonld and self._jsonld_parts:
            self.page.json_ld_blocks.append("".join(self._jsonld_parts))
        return self.page


def parse_html(html_text: str) -> ParsedPage:
    """Parse one synthetic or live HTML document with no third-party deps."""
    parser = _PageHTMLParser()
    parser.feed(html_text or "")
    parser.close()
    return parser.finish()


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
