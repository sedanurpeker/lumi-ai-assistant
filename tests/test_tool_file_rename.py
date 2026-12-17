import os

import pytest

from app.tools.file_rename import FileRenameTool
from app.tools.filesystem_safety import AllowedRoot
from app.tools.models import ToolValidationError, RiskLevel


@pytest.fixture
def sandbox(tmp_path):
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    (downloads / "report.pdf").write_text("fake pdf")
    (downloads / "final.pdf").write_text("already here")

    outside = tmp_path / "outside"
    outside.mkdir()

    return {"downloads": downloads, "outside": outside}


@pytest.fixture
def tool(sandbox):
    return FileRenameTool(allowed_roots=[AllowedRoot("downloads", sandbox["downloads"])])


def test_tool_metadata():
    tool = FileRenameTool()
    assert tool.name == "file.rename"
    assert tool.risk_level == RiskLevel.MEDIUM


def test_valid_rename(tool, sandbox):
    args = tool.validate_arguments({"root": "downloads", "path": "report.pdf", "new_name": "portfolio-final.pdf"})
    result = tool.execute(args)

    assert result.success is True
    assert not (sandbox["downloads"] / "report.pdf").exists()
    assert (sandbox["downloads"] / "portfolio-final.pdf").exists()


def test_traversal_in_new_name_rejected(tool):
    args = tool.validate_arguments({"root": "downloads", "path": "report.pdf", "new_name": "../outside/escaped.pdf"})
    result = tool.execute(args)
    assert result.success is False


def test_path_separator_in_new_name_rejected(tool):
    args = tool.validate_arguments({"root": "downloads", "path": "report.pdf", "new_name": "sub/dir/name.pdf"})
    result = tool.execute(args)
    assert result.success is False


def test_invalid_filename_empty(tool):
    args = tool.validate_arguments({"root": "downloads", "path": "report.pdf", "new_name": "   "})
    result = tool.execute(args)
    assert result.success is False


def test_overwrite_prevented_by_default(tool, sandbox):
    args = tool.validate_arguments({"root": "downloads", "path": "report.pdf", "new_name": "final.pdf"})
    result = tool.execute(args)

    assert result.success is False
    assert "already exists" in result.error.lower()
    assert (sandbox["downloads"] / "report.pdf").exists()  # untouched


def test_missing_source_file(tool):
    args = tool.validate_arguments({"root": "downloads", "path": "nonexistent.pdf", "new_name": "new.pdf"})
    result = tool.execute(args)
    assert result.success is False


def test_permission_required_by_default():
    tool = FileRenameTool()
    assert tool.risk_level.requires_confirmation is True


def test_malformed_missing_new_name(tool):
    with pytest.raises(ToolValidationError):
        tool.validate_arguments({"root": "downloads", "path": "report.pdf"})
