#!/usr/bin/env python3
from __future__ import annotations

from cli import main, run
from crawler import extract_nav_tree, plan_output_tree, remove_nodes_by_xpath
from dom import find_by_xpath, parse_html_document
from markdown_converter import MarkdownRenderer, choose_content_root

__all__ = [
    "MarkdownRenderer",
    "choose_content_root",
    "extract_nav_tree",
    "find_by_xpath",
    "main",
    "parse_html_document",
    "plan_output_tree",
    "remove_nodes_by_xpath",
    "run",
]


if __name__ == "__main__":
    raise SystemExit(main())
