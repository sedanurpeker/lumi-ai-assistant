from unittest.mock import patch

import pytest

from app.tools.browser import BrowserTool
from app.tools.models import ToolValidationError


@pytest.fixture
def tool():
    return BrowserTool()


def test_valid_https_url(tool):
    with patch("app.tools.browser.webbrowser.open", return_value=True) as mock_open:
        args = tool.validate_arguments({"url": "https://github.com"})
        result = tool.execute(args)

    assert result.success is True
    assert result.data["url"] == "https://github.com"
    mock_open.assert_called_once_with("https://github.com")


def test_valid_http_url(tool):
    with patch("app.tools.browser.webbrowser.open", return_value=True):
        args = tool.validate_arguments({"url": "http://example.com"})
        result = tool.execute(args)
    assert result.success is True


def test_invalid_scheme_rejected(tool):
    with patch("app.tools.browser.webbrowser.open") as mock_open:
        args = tool.validate_arguments({"url": "javascript:alert(1)"})
        result = tool.execute(args)

    assert result.success is False
    assert "http" in result.error.lower()
    mock_open.assert_not_called()


def test_file_scheme_rejected(tool):
    args = tool.validate_arguments({"url": "file:///etc/passwd"})
    result = tool.execute(args)
    assert result.success is False


def test_malformed_url_rejected(tool):
    args = tool.validate_arguments({"url": "https://"})
    result = tool.execute(args)
    assert result.success is False


def test_missing_url_fails_schema_validation(tool):
    with pytest.raises(ToolValidationError):
        tool.validate_arguments({})


def test_no_browser_available_reports_failure_not_crash(tool):
    with patch("app.tools.browser.webbrowser.open", return_value=False):
        args = tool.validate_arguments({"url": "https://github.com"})
        result = tool.execute(args)
    assert result.success is False


def test_browser_exception_is_caught(tool):
    with patch("app.tools.browser.webbrowser.open", side_effect=RuntimeError("no display")):
        args = tool.validate_arguments({"url": "https://github.com"})
        result = tool.execute(args)
    assert result.success is False
    assert "no display" in result.error


def test_tool_metadata():
    tool = BrowserTool()
    assert tool.name == "browser.open_url"
    assert tool.risk_level.value == "low"
    assert tool.risk_level.requires_confirmation is False
