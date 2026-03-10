from __future__ import annotations

import os
import re
from pathlib import Path
from urllib.parse import urljoin

from crawler import normalize_url, remove_nodes_by_xpath
from dom import DomNode, first_element, parse_html_document
from models import PageRecord


BLOCK_TAGS = {
    "article",
    "aside",
    "blockquote",
    "body",
    "div",
    "dl",
    "fieldset",
    "figcaption",
    "figure",
    "footer",
    "form",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "header",
    "hr",
    "li",
    "main",
    "nav",
    "ol",
    "p",
    "pre",
    "section",
    "table",
    "tbody",
    "td",
    "tfoot",
    "th",
    "thead",
    "tr",
    "ul",
}

SKIP_CONTENT_TAGS = {"head", "nav", "script", "style", "noscript", "svg"}

CONTENT_HINTS = {
    "article",
    "body",
    "content",
    "document",
    "main",
    "markdown",
    "page",
    "post",
    "section",
    "topic",
}


def choose_content_root(root: DomNode) -> DomNode:
    candidates: list[tuple[int, DomNode]] = []
    for node in root.iter_descendants():
        if node.tag in SKIP_CONTENT_TAGS:
            continue

        text_length = len(node.text_content())
        if text_length < 40:
            continue

        score = text_length
        if node.tag in {"main", "article"}:
            score += 600
        if node.get_attr("role") == "main":
            score += 500

        id_value = node.get_attr("id").lower()
        class_tokens = {token.lower() for token in node.class_tokens()}
        if any(hint in id_value for hint in CONTENT_HINTS):
            score += 400
        if class_tokens & CONTENT_HINTS:
            score += 300
        if node.tag in {"section", "div"} and class_tokens:
            score += 100

        candidates.append((score, node))

    if not candidates:
        for tag in ("main", "article", "body", "html"):
            found = first_element(root.iter_descendants(), tag)
            if found is not None:
                return found
        return root

    candidates.sort(key=lambda pair: pair[0], reverse=True)
    return candidates[0][1]


class MarkdownRenderer:
    def __init__(self, source_url: str | None, known_pages: dict[str, Path], target_path: Path) -> None:
        self.source_url = source_url
        self.known_pages = known_pages
        self.target_path = target_path

    def render(self, node: DomNode) -> str:
        markdown = self.render_block_children(node).strip()
        markdown = re.sub(r"\n{3,}", "\n\n", markdown)
        return markdown + "\n"

    def render_block_children(self, node: DomNode) -> str:
        parts: list[str] = []
        for child in node.children:
            rendered = self.render_node(child, indent=0, list_state=None)
            if rendered:
                parts.append(rendered)
        return "".join(parts)

    def render_inline_children(self, node: DomNode) -> str:
        parts: list[str] = []
        for child in node.children:
            rendered = self.render_inline_node(child)
            if rendered:
                parts.append(rendered)
        return collapse_inline("".join(parts))

    def render_node(
        self,
        node: DomNode | str,
        indent: int,
        list_state: tuple[str, int] | None,
    ) -> str:
        if isinstance(node, str):
            return collapse_inline(node)

        if node.tag in SKIP_CONTENT_TAGS:
            return ""
        if "linenos" in node.class_tokens():
            return ""
        if "headerlink" in node.class_tokens():
            return ""

        if node.tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            level = int(node.tag[1])
            text = self.render_inline_children(node)
            return f"{'#' * level} {text}\n\n" if text else ""

        if node.tag == "p":
            text = self.render_inline_children(node)
            return f"{text}\n\n" if text else ""

        if "code-block-caption" in node.class_tokens():
            text = self.render_inline_children(node)
            return f"{text}\n\n" if text else ""

        if node.tag in {"div", "section", "article", "main", "body"}:
            return self.render_block_children(node)

        if node.tag == "blockquote":
            content = self.render_block_children(node).strip()
            if not content:
                return ""
            quoted = "\n".join(f"> {line}" if line else ">" for line in content.splitlines())
            return quoted + "\n\n"

        if node.tag == "pre":
            code = "\n".join(self.collect_pre_lines(node)).strip("\n")
            if not code:
                return ""
            return f"\n```\n{code}\n\n```\n\n"

        if node.tag in {"ul", "ol"}:
            return self.render_list(node, indent)

        if node.tag == "hr":
            return "---\n\n"

        if node.tag == "table":
            return self.render_table(node)

        if node.tag == "li":
            marker, number = list_state or ("-", 1)
            prefix = f"{number}. " if marker == "ordered" else "- "
            return self.render_list_item(node, indent, prefix)

        if node.tag in BLOCK_TAGS:
            content = self.render_inline_children(node)
            return f"{content}\n\n" if content else ""

        return self.render_inline_children(node)

    def render_inline_node(self, node: DomNode | str) -> str:
        if isinstance(node, str):
            return collapse_inline(node)

        if node.tag in SKIP_CONTENT_TAGS:
            return ""
        if "linenos" in node.class_tokens():
            return ""
        if "headerlink" in node.class_tokens():
            return ""

        if node.tag == "br":
            return "  \n"

        if node.tag in {"strong", "b"}:
            text = self.render_inline_children(node)
            return f"**{text}**" if text else ""

        if node.tag in {"em", "i"}:
            text = self.render_inline_children(node)
            return f"*{text}*" if text else ""

        if node.tag == "code":
            text = collapse_inline(node.text_content())
            if "\n" in text:
                return text
            return f"`{text}`" if text else ""

        if node.tag == "a":
            text = self.render_inline_children(node) or node.get_attr("href").strip()
            href = self.rewrite_link(node.get_attr("href"))
            return f"[{text}]({href})" if href else text

        if node.tag == "img":
            alt = node.get_attr("alt") or "image"
            src = node.get_attr("src")
            return f"![{alt}]({src})" if src else ""

        if node.tag in {"ul", "ol", "table"}:
            return "\n" + self.render_node(node, indent=0, list_state=None).strip() + "\n"

        return self.render_inline_children(node)

    def render_list(self, node: DomNode, indent: int) -> str:
        parts: list[str] = []
        item_index = 1
        ordered = node.tag == "ol"
        for child in node.child_elements("li"):
            state = ("ordered", item_index) if ordered else ("unordered", item_index)
            parts.append(self.render_node(child, indent=indent, list_state=state))
            item_index += 1
        if not parts:
            return ""
        return "".join(parts) + ("\n" if indent == 0 else "")

    def render_list_item(self, node: DomNode, indent: int, prefix: str) -> str:
        inline_parts: list[str] = []
        nested_parts: list[str] = []

        for child in node.children:
            if isinstance(child, DomNode) and child.tag in {"ul", "ol"}:
                nested = self.render_list(child, indent + 2).rstrip()
                if nested:
                    nested_parts.append(indent_lines(nested, " " * (indent + 2)))
            else:
                inline_parts.append(self.render_inline_node(child))

        line = collapse_inline("".join(inline_parts))
        content = f"{' ' * indent}{prefix}{line}".rstrip() + "\n"
        if nested_parts:
            content += "\n".join(nested_parts) + "\n"
        return content

    def collect_pre_lines(self, node: DomNode) -> list[str]:
        lines: list[str] = []
        for child in node.children:
            if isinstance(child, str):
                lines.append(child)
            else:
                lines.append(self.collect_visible_text(child))
        return "".join(lines).splitlines()

    def collect_visible_text(self, node: DomNode | str) -> str:
        if isinstance(node, str):
            return node
        if node.tag in SKIP_CONTENT_TAGS or "linenos" in node.class_tokens():
            return ""
        if "headerlink" in node.class_tokens():
            return ""

        parts: list[str] = []
        for child in node.children:
            parts.append(self.collect_visible_text(child))
        return "".join(parts)

    def render_table(self, node: DomNode) -> str:
        rows: list[list[str]] = []
        for row in node.iter_descendants():
            if row.tag != "tr":
                continue
            cells = []
            for cell in row.child_elements():
                if cell.tag in {"th", "td"}:
                    cells.append(self.render_inline_children(cell) or " ")
            if cells:
                rows.append(cells)
        if not rows:
            return ""

        width = max(len(row) for row in rows)
        rows = [row + [" "] * (width - len(row)) for row in rows]
        header = rows[0]
        separator = ["---"] * width
        table_lines = [
            "| " + " | ".join(header) + " |",
            "| " + " | ".join(separator) + " |",
        ]
        for row in rows[1:]:
            table_lines.append("| " + " | ".join(row) + " |")
        return "\n".join(table_lines) + "\n\n"

    def rewrite_link(self, href: str) -> str:
        href = href.strip()
        if not href:
            return ""
        if href.startswith("#"):
            return href
        if self.source_url:
            resolved = normalize_url(urljoin(self.source_url, href))
            if resolved in self.known_pages:
                target = self.known_pages[resolved]
                return relative_markdown_path(self.target_path, target).as_posix()
            return resolved
        return href


def collapse_inline(value: str) -> str:
    return re.sub(r"[ \t\r\f\v]+", " ", value.replace("\n", " ")).strip()


def indent_lines(value: str, prefix: str) -> str:
    return "\n".join(prefix + line if line else prefix.rstrip() for line in value.splitlines())


def relative_markdown_path(source_path: Path, target_path: Path) -> Path:
    return Path(os.path.relpath(target_path, start=source_path.parent))


def convert_html_tree(
    root_dir: Path,
    records: list[PageRecord],
    known_pages: dict[str, Path],
    sidebar_xpath: str,
) -> None:
    def walk(items: list[PageRecord]) -> None:
        for item in items:
            html_path = root_dir / item.html_relpath
            markdown_path = root_dir / item.markdown_relpath
            if html_path.exists():
                print(f"Converting {item.title} to markdown")
                document = parse_html_document(html_path.read_text(encoding="utf-8"))
                remove_nodes_by_xpath(document, sidebar_xpath)
                content_root = choose_content_root(document)
                renderer = MarkdownRenderer(item.source_url, known_pages, item.markdown_relpath)
                markdown = renderer.render(content_root)
                markdown_path.parent.mkdir(parents=True, exist_ok=True)
                markdown_path.write_text(markdown, encoding="utf-8")
            walk(item.children)

    walk(records)
