import os

import pytest

from app.tools.file_move import FileMoveTool
from app.tools.filesystem_safety import AllowedRoot
from app.tools.models import ToolValidationError, RiskLevel


@pytest.fixture
def sandbox(tmp_path):
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    (downloads / "report.pdf").write_text("fake pdf")

    documents = tmp_path / "Documents"
    documents.mkdir()
    (documents / "existing.pdf").write_text("already here")

    outside = tmp_path / "outside"
    outside.mkdir()

    return {"downloads": downloads, "documents": documents, "outside": outside}


@pytest.fixture
def tool(sandbox):
    return FileMoveTool(allowed_roots=[
        AllowedRoot("downloads", sandbox["downloads"]),
        AllowedRoot("documents", sandbox["documents"]),
    ])


def test_tool_metadata():
    tool = FileMoveTool()
    assert tool.name == "file.move"
    assert tool.risk_level == RiskLevel.MEDIUM


def test_valid_move(tool, sandbox):
    args = tool.validate_arguments({"root": "downloads", "path": "report.pdf", "destination_root": "documents"})
    result = tool.execute(args)

    assert result.success is True
    assert not (sandbox["downloads"] / "report.pdf").exists()
    assert (sandbox["documents"] / "report.pdf").exists()


def test_move_with_custom_destination_name(tool, sandbox):
    args = tool.validate_arguments({
        "root": "downloads", "path": "report.pdf",
        "destination_root": "documents", "destination_name": "renamed.pdf",
    })
    result = tool.execute(args)

    assert result.success is True
    assert (sandbox["documents"] / "renamed.pdf").exists()


def test_invalid_source_missing_file(tool):
    args = tool.validate_arguments({"root": "downloads", "path": "nonexistent.pdf", "destination_root": "documents"})
    result = tool.execute(args)
    assert result.success is False
    assert "couldn't find" in result.error.lower()


def test_invalid_destination_root_rejected_at_schema(tool):
    with pytest.raises(ToolValidationError):
        tool.validate_arguments({"root": "downloads", "path": "report.pdf", "destination_root": "system32"})


def test_source_traversal_rejected(tool):
    args = tool.validate_arguments({"root": "downloads", "path": "../outside/whatever", "destination_root": "documents"})
    result = tool.execute(args)
    assert result.success is False


def test_destination_name_with_traversal_rejected(tool):
    args = tool.validate_arguments({
        "root": "downloads", "path": "report.pdf",
        "destination_root": "documents", "destination_name": "../../etc/passwd",
    })
    result = tool.execute(args)
    assert result.success is False


def test_symlink_escape_on_source_rejected(tool, sandbox):
    link = sandbox["downloads"] / "escape.pdf"
    try:
        os.symlink(sandbox["outside"], link)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not supported in this environment")

    args = tool.validate_arguments({"root": "downloads", "path": "escape.pdf", "destination_root": "documents"})
    result = tool.execute(args)
    # Either "not a file" (symlink to a dir) or rejected — either way, must not succeed as a real move
    assert result.success is False


def test_overwrite_prevented_by_default(tool, sandbox):
    args = tool.validate_arguments({
        "root": "downloads", "path": "report.pdf",
        "destination_root": "documents", "destination_name": "existing.pdf",
    })
    result = tool.execute(args)

    assert result.success is False
    assert "already exists" in result.error.lower()
    # original file must be untouched
    assert (sandbox["downloads"] / "report.pdf").exists()
    assert (sandbox["documents"] / "existing.pdf").read_text() == "already here"


def test_permission_required_by_default():
    """The load-bearing security property for this tool: it is MEDIUM
    risk, which app/tools/models.py defines as requiring confirmation."""
    tool = FileMoveTool()
    assert tool.risk_level.requires_confirmation is True
