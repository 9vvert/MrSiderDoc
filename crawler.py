from __future__ import annotations

from html import unescape
from pathlib import Path
from urllib.parse import urldefrag, urljoin, urlparse
import re

import requests

from dom import DomNode, collapse_ws, find_by_xpath, parse_html_document
from models import NavItem, PageRecord, ToolError


def sanitize_name(name: str, default: str = "untitled") -> str:
    cleaned = collapse_ws(unescape(name))
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", cleaned)
    cleaned = cleaned.rstrip(". ")
    return cleaned or default


def ensure_unique_path(base_dir: Path, stem: str, suffix: str, used: set[str]) -> str:
    candidate = sanitize_name(stem)
    key = f"{candidate}{suffix}" if suffix else candidate
    index = 2
    while key.lower() in used or (base_dir / key).exists():
        candidate = f"{sanitize_name(stem)} ({index})"
        key = f"{candidate}{suffix}" if suffix else candidate
        index += 1
    used.add(key.lower())
    return candidate


def select_sidebar_node(root: DomNode, xpath: str) -> DomNode:
    nodes = find_by_xpath(root, xpath)
    if not nodes:
        raise ToolError(f"No element matched the XPath: {xpath}")
    return nodes[0]


def remove_nodes_by_xpath(root: DomNode, xpath: str) -> int:
    removed = 0
    for node in find_by_xpath(root, xpath):
        if node.parent is None:
            continue
        try:
            node.parent.children.remove(node)
        except ValueError:
            continue
        node.parent = None
        removed += 1
    return removed


def extract_nav_tree(sidebar: DomNode) -> list[NavItem]:
    items = collect_top_level_items(sidebar)
    if not items:
        raise ToolError("No navigation items were found under the selected sidebar element.")
    return items


def collect_top_level_items(node: DomNode) -> list[NavItem]:
    direct_li = [child for child in node.child_elements() if child.tag == "li"]
    if direct_li:
        items: list[NavItem] = []
        for li in direct_li:
            nav_item = build_nav_item(li)
            if nav_item is not None:
                items.append(nav_item)
        return items

    items: list[NavItem] = []
    for child in node.child_elements():
        if child.tag in {"ul", "ol"}:
            items.extend(collect_top_level_items(child))
        else:
            found = collect_top_level_items(child)
            if found:
                items.extend(found)
    return items


def build_nav_item(li_node: DomNode) -> NavItem | None:
    link = find_primary_link(li_node)
    title = ""
    href: str | None = None
    if link is not None:
        title = link.text_content()
        href = link.get_attr("href") or None

    if not title:
        title = extract_label_from_li(li_node)
    title = sanitize_name(title)
    if not title:
        return None

    children: list[NavItem] = []
    for child in li_node.child_elements():
        if child.tag in {"ul", "ol"}:
            for item in child.child_elements("li"):
                nav_item = build_nav_item(item)
                if nav_item is not None:
                    children.append(nav_item)
    return NavItem(title=title, href=href, children=children)


def find_primary_link(node: DomNode) -> DomNode | None:
    for child in node.child_elements():
        if child.tag == "a":
            return child
        if child.tag not in {"ul", "ol"}:
            nested = find_primary_link(child)
            if nested is not None:
                return nested
    return None


def extract_label_from_li(node: DomNode) -> str:
    texts: list[str] = []
    for child in node.children:
        if isinstance(child, str):
            text = collapse_ws(child)
            if text:
                texts.append(text)
        elif child.tag not in {"ul", "ol"} and child.tag != "a":
            text = child.text_content()
            if text:
                texts.append(text)
    return collapse_ws(" ".join(texts))


class Downloader:
    def __init__(self, session: requests.Session, base_url: str) -> None:
        self.session = session
        self.base_url = base_url
        self.cache: dict[str, str] = {}

    def fetch_text(self, url: str) -> str:
        clean_url = normalize_url(url)
        if clean_url in self.cache:
            return self.cache[clean_url]

        response = self.session.get(clean_url, timeout=30)
        response.raise_for_status()
        if not response.encoding:
            response.encoding = response.apparent_encoding or "utf-8"
        text = response.text
        self.cache[clean_url] = text
        return text

    def fetch_sidebar(self, xpath: str) -> DomNode:
        html_text = self.fetch_text(self.base_url)
        root = parse_html_document(html_text)
        return select_sidebar_node(root, xpath)


def normalize_url(url: str) -> str:
    cleaned, _ = urldefrag(url.strip())
    return cleaned


def should_skip_href(href: str | None) -> bool:
    if not href:
        return True
    href = href.strip()
    return href.startswith("#") or href.lower().startswith(("javascript:", "mailto:", "tel:"))


def is_same_site(base_url: str, resolved_url: str) -> bool:
    base = urlparse(base_url)
    target = urlparse(resolved_url)
    if not target.netloc:
        return True
    return (base.scheme, base.netloc) == (target.scheme, target.netloc)


def plan_output_tree(items: list[NavItem], root_dir: Path) -> list[PageRecord]:
    used_names: dict[Path, set[str]] = {}

    def next_name(parent: Path, stem: str, suffix: str = "") -> str:
        used = used_names.setdefault(parent, set())
        return ensure_unique_path(parent, stem, suffix, used)

    def build_records(nav_items: list[NavItem], html_parent: Path, md_parent: Path) -> list[PageRecord]:
        records: list[PageRecord] = []
        for nav_item in nav_items:
            item_name = next_name(html_parent, nav_item.title)
            if nav_item.children:
                html_dir = html_parent / item_name
                md_dir = md_parent / item_name
                html_relpath = html_dir / f"{item_name}.html"
                markdown_relpath = md_dir / f"{item_name}.md"
                children = build_records(nav_item.children, html_dir, md_dir)
            else:
                html_relpath = html_parent / f"{item_name}.html"
                markdown_relpath = md_parent / f"{item_name}.md"
                children = []
            records.append(
                PageRecord(
                    title=nav_item.title,
                    url=nav_item.href,
                    html_relpath=html_relpath.relative_to(root_dir),
                    markdown_relpath=markdown_relpath.relative_to(root_dir),
                    children=children,
                )
            )
        return records

    return build_records(items, root_dir / "html", root_dir / "markdown")


def download_pages(
    downloader: Downloader,
    base_url: str,
    records: list[PageRecord],
    root_dir: Path,
) -> dict[str, Path]:
    html_root = root_dir / "html"
    markdown_root = root_dir / "markdown"
    html_root.mkdir(parents=True, exist_ok=True)
    markdown_root.mkdir(parents=True, exist_ok=True)

    downloaded: dict[str, Path] = {}

    def walk(items: list[PageRecord]) -> None:
        for item in items:
            if item.url and not should_skip_href(item.url):
                resolved_url = normalize_url(urljoin(base_url, item.url))
                if is_same_site(base_url, resolved_url):
                    print(f"Downloading {item.title}: {resolved_url}")
                    html_text = downloader.fetch_text(resolved_url)
                    target_path = root_dir / item.html_relpath
                    target_path.parent.mkdir(parents=True, exist_ok=True)
                    target_path.write_text(html_text, encoding="utf-8")
                    item.source_url = resolved_url
                    downloaded[resolved_url] = item.markdown_relpath
            walk(item.children)

    walk(records)
    return downloaded


def record_tree_to_manifest(records: list[PageRecord]) -> list[dict[str, object]]:
    manifest: list[dict[str, object]] = []
    for item in records:
        manifest.append(
            {
                "title": item.title,
                "url": item.url,
                "html": item.html_relpath.as_posix(),
                "markdown": item.markdown_relpath.as_posix(),
                "children": record_tree_to_manifest(item.children),
            }
        )
    return manifest
