"""Validation gates for source-derived RAIB previews.

This module validates source before a native renderer is launched. Rendering still
runs in the factory sandbox with no network and bounded resources.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

from .reference_bank import ReferenceBankError

_EXTERNAL = re.compile(r"(?i)(?:https?:|file:|data:text/html|javascript:)")
_CSS_URL = re.compile(r"(?i)url\s*\(\s*['\"]?(?:https?:|file:|javascript:)")
_CSS_IMPORT = re.compile(r"(?i)@import\s+(?:url\s*\()?\s*['\"]?(?:https?:|file:|javascript:)")


def _reject_external_css(value: str, context: str) -> None:
    if _CSS_URL.search(value) or _CSS_IMPORT.search(value):
        raise ReferenceBankError(f"{context} external CSS reference refused")


def validate_svg_source(data: bytes) -> dict:
    text = data.decode("utf-8", errors="strict")
    lowered = text.lower()
    if "<!doctype" in lowered or "<!entity" in lowered:
        raise ReferenceBankError("SVG DTD and entities are refused")
    root = ET.fromstring(text)
    if not root.tag.lower().endswith("svg"):
        raise ReferenceBankError("not an SVG root")
    elements = 0
    for element in root.iter():
        elements += 1
        tag = element.tag.lower()
        if tag.endswith(("script", "foreignobject")):
            raise ReferenceBankError("active SVG content refused")
        if tag.endswith("style") and element.text:
            _reject_external_css(element.text, "SVG")
        for key, value in element.attrib.items():
            name = key.lower()
            value = str(value).strip()
            if name.startswith("on"):
                raise ReferenceBankError("SVG event handler refused")
            if (
                (name.endswith("href") and value and not value.startswith("#"))
                or _EXTERNAL.search(value)
                or _CSS_URL.search(value)
            ):
                raise ReferenceBankError("SVG external reference refused")
    return {"elements": elements, "source_grounded": elements > 1}


class _StaticHTMLGate(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.elements = 0
        self.text_chars = 0
        self.style_depth = 0

    def handle_starttag(self, tag, attrs):
        self.elements += 1
        if tag.lower() in {"script", "iframe", "object", "embed", "base"}:
            raise ReferenceBankError("active HTML content refused")
        if tag.lower() == "style":
            self.style_depth += 1
        for key, value in attrs:
            key = key.lower()
            value = value or ""
            if (
                key.startswith("on")
                or _EXTERNAL.search(value)
                or _CSS_URL.search(value)
            ):
                raise ReferenceBankError("HTML external or active reference refused")

    def handle_endtag(self, tag):
        if tag.lower() == "style" and self.style_depth:
            self.style_depth -= 1

    def handle_data(self, data):
        if self.style_depth:
            _reject_external_css(data, "HTML")
        self.text_chars += len(data.strip())


def validate_static_html(data: bytes) -> dict:
    parser = _StaticHTMLGate()
    parser.feed(data.decode("utf-8", errors="strict"))
    return {
        "elements": parser.elements,
        "text_chars": parser.text_chars,
        "source_grounded": parser.text_chars > 0,
    }
