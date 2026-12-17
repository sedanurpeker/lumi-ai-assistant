import os
from unittest.mock import patch

import pytest

from app.tools.file_open import FileOpenTool
from app.tools.filesystem_safety import AllowedRoot
from app.tools.models import ToolValidationError, RiskLevel


@pytest.fixture
def sandbox(tmp_path):
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    (downloads / "portfolio.pdf").write_text("fake pdf")

    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("do not open me")

    return {"downloads": downloads, "outside": outside}


@pytest.fixture
def tool(sandbox):
    return FileOpenTool(allowed_roots=[AllowedRoot("downloads", sandbox["downloads"])])


def test_tool_metadata():
    tool = FileOpenTool()
    assert tool.name == "file.open"
    assert tool.risk_level == RiskLevel.LOW


def test_valid_allowed_file_opens(tool):
    args = tool.validate_arguments({"root": "downloads", "path": "portfolio.pdf"})
    with patch("app.tools.file_open.subprocess.Popen") as mock_popen:
        result = tool.execute(args)

    assert result.success is True
    assert result.data["name"] == "portfolio.pdf"


def test_missing_file_reported_gracefully(tool):
    args = tool.validate_arguments({"root": "downloads", "path": "does_not_exist.pdf"})
    result = tool.execute(args)
    assert result.success is False
    assert "couldn't find" in result.error.lower()


def test_path_traversal_rejected(tool, sandbox):
    args = tool.validate_arguments({"root": "downloads", "path": "../outside/secret.txt"})
    result = tool.execute(args)
    assert result.success is False


def test_symlink_escape_rejected(tool, sandbox):
    link = sandbox["downloads"] / "escape_link.txt"
    try:
        os.symlink(sandbox["outside"] / "secret.txt", link)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not supported in this environment")

    args = tool.validate_arguments({"root": "downloads", "path": "escape_link.txt"})
    result = tool.execute(args)
    assert result.success is False


def test_outside_allowlist_root_rejected(tool):
    with pytest.raises(ToolValidationError):
        tool.validate_arguments({"root": "system32", "path": "whatever"})


def test_malformed_input_missing_path(tool):
    with pytest.raises(ToolValidationError):
        tool.validate_arguments({"root": "downloads"})


def test_malformed_input_missing_root(tool):
    with pytest.raises(ToolValidationError):
        tool.validate_arguments({"path": "portfolio.pdf"})


def test_absolute_path_from_prior_search_result_works(tool, sandbox):
    """Simulates the real-world flow: file.search returns an absolute
    real path, and the AI passes that exact path back to file.open."""
    absolute_path = str((sandbox["downloads"] / "portfolio.pdf").resolve())
    args = tool.validate_arguments({"root": "downloads", "path": absolute_path})
    with patch("app.tools.file_open.subprocess.Popen"):
        result = tool.execute(args)
    assert result.success is True


def test_absolute_path_outside_root_rejected(tool, sandbox):
    absolute_path = str((sandbox["outside"] / "secret.txt").resolve())
    args = tool.validate_arguments({"root": "downloads", "path": absolute_path})
    result = tool.execute(args)
    assert result.success is False


def test_open_exception_handled_gracefully(tool):
    args = tool.validate_arguments({"root": "downloads", "path": "portfolio.pdf"})
    with patch("app.tools.file_open.subprocess.Popen", side_effect=OSError("simulated failure")):
        result = tool.execute(args)
    assert result.success is False
    assert "couldn't open" in result.error.lower()


def test_directory_cannot_be_opened_as_file(tool, sandbox):
    subdir = sandbox["downloads"] / "subdir"
    subdir.mkdir()
    args = tool.validate_arguments({"root": "downloads", "path": "subdir"})
    result = tool.execute(args)
    assert result.success is False
