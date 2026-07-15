from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional


@dataclass
class ParsedNode:
    node_key: str
    heading: str
    level: int
    body_text: str
    parent_key: Optional[str]
    path: str
    content_hash: str


@dataclass
class ParsedDocument:
    version_label: str
    file_name: str
    nodes: List[ParsedNode] = field(default_factory=list)


class ManualParser:
    def __init__(self, source_path: Path):
        self.source_path = source_path

    def parse(self, version_label: str) -> ParsedDocument:
        text = self.source_path.read_text(encoding="utf-8")
        lines = text.splitlines()
        nodes: List[ParsedNode] = []
        stack: List[tuple[int, str]] = []
        saw_heading = False

        for index, raw_line in enumerate(lines):
            line = raw_line.rstrip()
            heading_match = re.match(r"^(#{1,6})\s+(.*)$", line)
            if not heading_match:
                continue

            if not saw_heading:
                saw_heading = True
                if len(heading_match.group(1)) == 1:
                    continue

            level = len(heading_match.group(1))
            heading = heading_match.group(2).strip()
            while stack and stack[-1][0] >= level:
                stack.pop()
            parent_key = None
            if len(stack) > 0:
                parent_key = stack[-1][1]
            if level <= 2:
                parent_key = None
            node_key = self._make_key(heading, len(nodes))
            body_lines: List[str] = []
            for next_line in lines[index + 1:]:
                if re.match(r"^#{1,6}\s+", next_line):
                    break
                if next_line.strip():
                    body_lines.append(next_line.strip())
            body_text = "\n".join(body_lines).strip()
            node = ParsedNode(
                node_key=node_key,
                heading=heading,
                level=level,
                body_text=body_text,
                parent_key=parent_key,
                path=self._build_path(parent_key, heading, len(nodes)),
                content_hash=self._hash_text(body_text or heading),
            )
            nodes.append(node)
            stack.append((level, node_key))

        if not nodes:
            nodes.append(
                ParsedNode(
                    node_key="root",
                    heading="Root",
                    level=1,
                    body_text=text.strip(),
                    parent_key=None,
                    path="root",
                    content_hash=self._hash_text(text.strip()),
                )
            )

        return ParsedDocument(version_label=version_label, file_name=self.source_path.name, nodes=nodes)

    def _make_key(self, heading: str, index: int) -> str:
        slug = re.sub(r"[^a-z0-9]+", "-", heading.lower()).strip("-")
        return f"{slug}-{index}"

    def _build_path(self, parent_key: Optional[str], heading: str, index: int) -> str:
        if parent_key:
            return f"{parent_key}/{self._make_key(heading, index)}"
        return self._make_key(heading, index)

    def _hash_text(self, value: str) -> str:
        return hashlib.sha256(value.encode("utf-8")).hexdigest()
