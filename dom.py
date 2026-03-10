from __future__ import annotations

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Iterable

from models import ToolError


VOID_TAGS = {
    "area",
    "base",
    "br",
    "col",
    "embed",
    "hr",
    "img",
    "input",
    "link",
    "meta",
    "param",
    "source",
    "track",
    "wbr",
}


@dataclass
class DomNode:
    tag: str
    attrs: dict[str, str]
    parent: "DomNode | None" = None
    children: list["DomNode | str"] = field(default_factory=list)

    def add_child(self, child: "DomNode | str") -> None:
        self.children.append(child)
        if isinstance(child, DomNode):
            child.parent = self

    def child_elements(self, tag: str | None = None) -> list["DomNode"]:
        result = [child for child in self.children if isinstance(child, DomNode)]
        if tag is None:
            return result
        return [child for child in result if child.tag == tag]

    def iter_descendants(self, include_self: bool = False) -> Iterable["DomNode"]:
        if include_self:
            yield self
        for child in self.children:
            if isinstance(child, DomNode):
                yield child
                yield from child.iter_descendants()

    def get_attr(self, name: str, default: str = "") -> str:
        return self.attrs.get(name, default)

    def class_tokens(self) -> set[str]:
        return {part for part in self.get_attr("class").split() if part}

    def text_content(self) -> str:
        parts: list[str] = []
        for child in self.children:
            if isinstance(child, DomNode):
                parts.append(child.text_content())
            else:
                parts.append(child)
        return collapse_ws("".join(parts))


class DOMBuilder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = DomNode("document", {})
        self.stack = [self.root]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = DomNode(tag.lower(), {name.lower(): value or "" for name, value in attrs})
        self.stack[-1].add_child(node)
        if tag.lower() not in VOID_TAGS:
            self.stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = DomNode(tag.lower(), {name.lower(): value or "" for name, value in attrs})
        self.stack[-1].add_child(node)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                self.stack = self.stack[:index]
                return

    def handle_data(self, data: str) -> None:
        if data:
            self.stack[-1].add_child(data)


@dataclass
class XPathStep:
    axis: str
    tag: str
    predicates: list[str]


def collapse_ws(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def parse_html_document(html_text: str) -> DomNode:
    parser = DOMBuilder()
    parser.feed(html_text)
    parser.close()
    return parser.root


def tokenize_xpath(xpath: str) -> list[XPathStep]:
    xpath = xpath.strip()
    if not xpath:
        raise ToolError("XPath cannot be empty.")

    tokens: list[XPathStep] = []
    index = 0
    axis = "child"
    if xpath.startswith("."):
        index = 1
    elif xpath.startswith("//"):
        axis = "descendant"
        index = 2
    elif xpath.startswith("/"):
        axis = "child"
        index = 1

    while index < len(xpath):
        if xpath.startswith("//", index):
            axis = "descendant"
            index += 2
            continue
        if xpath[index] == "/":
            axis = "child"
            index += 1
            continue

        start = index
        bracket_depth = 0
        while index < len(xpath):
            char = xpath[index]
            if char == "[":
                bracket_depth += 1
            elif char == "]":
                bracket_depth -= 1
            elif char == "/" and bracket_depth == 0:
                break
            index += 1

        raw_step = xpath[start:index].strip()
        if not raw_step:
            continue
        tokens.append(parse_xpath_step(raw_step, axis))
        axis = "child"

    return tokens


def parse_xpath_step(step: str, axis: str) -> XPathStep:
    predicates: list[str] = []
    tag_chars: list[str] = []
    index = 0
    while index < len(step):
        if step[index] == "[":
            end = find_matching_bracket(step, index)
            predicates.append(step[index + 1 : end].strip())
            index = end + 1
            continue
        tag_chars.append(step[index])
        index += 1

    tag = "".join(tag_chars).strip() or "*"
    return XPathStep(axis=axis, tag=tag.lower(), predicates=predicates)


def find_matching_bracket(value: str, start: int) -> int:
    depth = 0
    for index in range(start, len(value)):
        if value[index] == "[":
            depth += 1
        elif value[index] == "]":
            depth -= 1
            if depth == 0:
                return index
    raise ToolError(f"Invalid XPath predicate in: {value}")


def find_by_xpath(root: DomNode, xpath: str) -> list[DomNode]:
    steps = tokenize_xpath(xpath)
    current = [root]
    for step in steps:
        next_nodes: list[DomNode] = []
        for node in current:
            if step.axis == "child":
                candidates = node.child_elements()
            else:
                candidates = list(node.iter_descendants())

            matched = [candidate for candidate in candidates if matches_xpath_tag(candidate, step.tag)]
            matched = apply_predicates(matched, step.predicates)
            next_nodes.extend(matched)
        current = next_nodes
    return current


def matches_xpath_tag(node: DomNode, tag: str) -> bool:
    return tag == "*" or node.tag == tag


def apply_predicates(nodes: list[DomNode], predicates: list[str]) -> list[DomNode]:
    current = nodes
    for predicate in predicates:
        if not predicate:
            continue

        if predicate.isdigit():
            position = int(predicate)
            current = [current[position - 1]] if 0 < position <= len(current) else []
            continue

        attr_match = re.fullmatch(r'@([\w:-]+)\s*=\s*["\'](.*?)["\']', predicate)
        if attr_match:
            attr_name, expected = attr_match.groups()
            current = [node for node in current if node.get_attr(attr_name.lower()) == expected]
            continue

        contains_match = re.fullmatch(
            r'contains\(\s*@([\w:-]+)\s*,\s*["\'](.*?)["\']\s*\)', predicate
        )
        if contains_match:
            attr_name, expected = contains_match.groups()
            current = [node for node in current if expected in node.get_attr(attr_name.lower())]
            continue

        text_match = re.fullmatch(r'text\(\)\s*=\s*["\'](.*?)["\']', predicate)
        if text_match:
            expected = collapse_ws(text_match.group(1))
            current = [node for node in current if node.text_content() == expected]
            continue

        raise ToolError(
            "Unsupported XPath predicate. Supported forms: [n], [@attr='value'], "
            "[contains(@attr, 'value')], [text()='value']"
        )

    return current


def first_element(nodes: Iterable[DomNode], tag: str) -> DomNode | None:
    for node in nodes:
        if node.tag == tag:
            return node
    return None
