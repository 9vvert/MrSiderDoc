from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


class ToolError(Exception):
    pass


@dataclass
class NavItem:
    title: str
    href: str | None
    children: list["NavItem"] = field(default_factory=list)


@dataclass
class PageRecord:
    title: str
    url: str | None
    html_relpath: Path
    markdown_relpath: Path
    source_url: str | None = None
    children: list["PageRecord"] = field(default_factory=list)
