import os
import pytest

from app.tools.file_search import FileSearchTool, AllowedRoot
from app.tools.models import ToolValidationError


@pytest.fixture
def sandbox(tmp_path):
    """A fake 'downloads' folder plus a sibling directory that must never
    be reachable, to prove the allowlist actually holds."""
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    (downloads / "portfolio.pdf").write_text("fake pdf content")
    (downloads / "notes.txt").write_text("some notes")
    (downloads / "photo.png").write_bytes(b"\x89PNG")

    subdir = downloads / "archive"
    subdir.mkdir()
    (subdir / "old_resume.pdf").write_text("old")

    outside = tmp_path / "secret_outside"
    outside.mkdir()
    (outside / "passwords.txt").write_text("do not find me")

    return {"downloads": downloads, "outside": outside, "tmp_path": tmp_path}


@pytest.fixture
def tool(sandbox):
    return FileSearchTool(allowed_roots=[AllowedRoot("downloads", sandbox["downloads"])])


# ---------------------------------------------------------------- allowed root search

def test_search_within_allowed_root(tool):
    args = tool.validate_arguments({"root": "downloads"})
    result = tool.execute(args)
    assert result.success is True
    names = {m["name"] for m in result.data["matches"]}
    assert "portfolio.pdf" in names
    assert "notes.txt" in names


def test_search_includes_subdirectories(tool):
    args = tool.validate_arguments({"root": "downloads"})
    result = tool.execute(args)
    names = {m["name"] for m in result.data["matches"]}
    assert "old_resume.pdf" in names


def test_result_metadata_shape(tool):
    args = tool.validate_arguments({"root": "downloads", "query": "portfolio"})
    result = tool.execute(args)
    match = result.data["matches"][0]
    assert set(match.keys()) == {"name", "path", "size", "modified"}
    assert match["size"] > 0


# ---------------------------------------------------------------- filtering

def test_filename_query_matching(tool):
    args = tool.validate_arguments({"root": "downloads", "query": "portfolio"})
    result = tool.execute(args)
    names = {m["name"] for m in result.data["matches"]}
    assert names == {"portfolio.pdf"}


def test_query_is_case_insensitive(tool):
    args = tool.validate_arguments({"root": "downloads", "query": "PORTFOLIO"})
    result = tool.execute(args)
    assert len(result.data["matches"]) == 1


def test_extension_filtering(tool):
    args = tool.validate_arguments({"root": "downloads", "extension": "pdf"})
    result = tool.execute(args)
    names = {m["name"] for m in result.data["matches"]}
    assert names == {"portfolio.pdf", "old_resume.pdf"}


def test_extension_filtering_with_leading_dot(tool):
    args = tool.validate_arguments({"root": "downloads", "extension": ".pdf"})
    result = tool.execute(args)
    assert len(result.data["matches"]) == 2


def test_combined_query_and_extension(tool):
    args = tool.validate_arguments({"root": "downloads", "query": "resume", "extension": "pdf"})
    result = tool.execute(args)
    names = {m["name"] for m in result.data["matches"]}
    assert names == {"old_resume.pdf"}


def test_no_matches_returns_empty_list_not_error(tool):
    args = tool.validate_arguments({"root": "downloads", "query": "nonexistent_xyz"})
    result = tool.execute(args)
    assert result.success is True
    assert result.data["matches"] == []


# ---------------------------------------------------------------- security: allowlisting

def test_outside_allowed_root_never_returned(tool, sandbox):
    """The 'outside' directory has no root key at all — the AI can never
    even name it, since root must be one of the configured enum values."""
    with pytest.raises(ToolValidationError):
        tool.validate_arguments({"root": "outside"})


def test_unconfigured_root_key_rejected(tool):
    with pytest.raises(ToolValidationError):
        tool.validate_arguments({"root": "system32"})


def test_path_traversal_in_query_does_not_escape_root(tool, sandbox):
    """A query is a filename substring match, never a path — '..' has no
    special meaning and can't be used to climb out of the allowed root."""
    args = tool.validate_arguments({"root": "downloads", "query": "../secret_outside"})
    result = tool.execute(args)
    assert result.success is True
    assert result.data["matches"] == []  # no filename contains that literal substring


def test_symlink_escape_is_blocked(tool, sandbox):
    """Even a symlink placed inside the allowed root that points outside
    it must not have its target returned — the real (resolved) path must
    stay inside the real (resolved) root."""
    symlink_path = sandbox["downloads"] / "escape_link"
    try:
        os.symlink(sandbox["outside"], symlink_path)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not supported in this environment")

    args = tool.validate_arguments({"root": "downloads", "query": "passwords"})
    result = tool.execute(args)
    assert result.success is True
    assert result.data["matches"] == []  # passwords.txt must never surface


def test_nonexistent_root_directory_handled_gracefully(sandbox):
    missing = sandbox["tmp_path"] / "does_not_exist"
    tool = FileSearchTool(allowed_roots=[AllowedRoot("downloads", missing)])
    args = tool.validate_arguments({"root": "downloads"})
    result = tool.execute(args)
    # os.walk on a nonexistent directory yields nothing — success with no matches
    assert result.success is True
    assert result.data["matches"] == []


def test_default_allowed_roots_only_includes_existing_directories():
    from app.tools.file_search import default_allowed_roots

    roots = default_allowed_roots()
    for root in roots:
        assert root.path.is_dir()


# ---------------------------------------------------------------- result caps

def test_results_are_capped(sandbox):
    downloads = sandbox["downloads"]
    for i in range(60):
        (downloads / f"file_{i}.txt").write_text("x")

    tool = FileSearchTool(allowed_roots=[AllowedRoot("downloads", downloads)])
    args = tool.validate_arguments({"root": "downloads", "extension": "txt"})
    result = tool.execute(args)
    assert len(result.data["matches"]) <= 50
