"""
BrowserTool: opens a URL in the machine's default browser. This is a
local, personal-companion action — Lumi runs on the person's own machine,
so `webbrowser.open()` (stdlib) opening a browser is opening *their*
browser, not some remote server's. It never fetches or renders the page
itself — no requests, no HTML parsing, nothing that could be tricked by
page content. Scheme is restricted to http/https; anything else
(file://, javascript:, data:, etc.) is rejected before webbrowser ever
sees it.
"""

from __future__ import annotations

import webbrowser
from typing import Any, Dict
from urllib.parse import urlparse

from app.tools.models import RiskLevel, ToolResult
from app.tools.protocol import validate_against_schema

ALLOWED_SCHEMES = {"http", "https"}


class BrowserTool:
    name = "browser.open_url"
    description = "Open a URL in the person's default web browser. Use when they ask to open a website."
    risk_level = RiskLevel.LOW
    input_schema = {
        "url": {"type": "string", "required": True},
    }

    def validate_arguments(self, arguments: Dict[str, Any]) -> Dict[str, Any]:
        return validate_against_schema(self.input_schema, arguments, self.name)

    def execute(self, arguments: Dict[str, Any]) -> ToolResult:
        url = arguments["url"].strip()

        parsed = urlparse(url)
        if parsed.scheme.lower() not in ALLOWED_SCHEMES:
            return ToolResult(
                success=False,
                tool=self.name,
                error=f"Only http/https URLs can be opened (got scheme '{parsed.scheme or 'none'}').",
            )
        if not parsed.netloc:
            return ToolResult(success=False, tool=self.name, error="That doesn't look like a valid URL.")

        try:
            opened = webbrowser.open(url)
        except Exception as e:  # pragma: no cover - platform-dependent failure path
            return ToolResult(success=False, tool=self.name, error=f"Couldn't open the browser: {e}")

        if not opened:
            return ToolResult(
                success=False,
                tool=self.name,
                error="No browser was available to open the URL (this can happen in headless/server environments).",
            )

        return ToolResult(success=True, tool=self.name, data={"url": url})
