from unittest.mock import patch, MagicMock

import pytest

from app.tools.application_launcher import ApplicationLauncherTool
from app.tools.application_registry import allowed_application_keys, resolve_application_path
from app.tools.models import ToolValidationError, RiskLevel


@pytest.fixture
def tool():
    return ApplicationLauncherTool()


def test_tool_metadata():
    tool = ApplicationLauncherTool()
    assert tool.name == "application.open"
    assert tool.risk_level == RiskLevel.LOW


def test_allowed_application_opens(tool):
    args = tool.validate_arguments({"application": "notepad"})
    with patch("app.tools.application_launcher.resolve_application_path", return_value="/usr/bin/fake-notepad"):
        with patch("app.tools.application_launcher.subprocess.Popen") as mock_popen:
            result = tool.execute(args)

    assert result.success is True
    assert result.data["application"] == "notepad"
    mock_popen.assert_called_once()
    call_args = mock_popen.call_args
    assert call_args[0][0] == ["/usr/bin/fake-notepad"]
    assert call_args[1]["shell"] is False


def test_unknown_application_rejected_at_schema_level(tool):
    with pytest.raises(ToolValidationError):
        tool.validate_arguments({"application": "totally_unknown_app"})


def test_arbitrary_executable_path_rejected(tool):
    """The AI cannot supply a path at all — only a key from the enum.
    Attempting to pass a path-shaped string as 'application' fails
    schema validation because it isn't one of the allowed enum values."""
    with pytest.raises(ToolValidationError):
        tool.validate_arguments({"application": "C:\\whatever\\malware.exe"})


def test_malicious_application_key_rejected(tool):
    with pytest.raises(ToolValidationError):
        tool.validate_arguments({"application": "; rm -rf / #"})


def test_missing_executable_handled_gracefully(tool):
    args = tool.validate_arguments({"application": "vscode"})
    with patch("app.tools.application_launcher.resolve_application_path", return_value=None):
        result = tool.execute(args)

    assert result.success is False
    assert "couldn't find" in result.error.lower()


def test_no_shell_execution_ever(tool):
    """Explicit assertion that Popen is never called with shell=True,
    and os.system/os.popen are never touched."""
    args = tool.validate_arguments({"application": "chrome"})
    with patch("app.tools.application_launcher.resolve_application_path", return_value="/usr/bin/fake-chrome"):
        with patch("app.tools.application_launcher.subprocess.Popen") as mock_popen:
            with patch("app.tools.application_launcher.os.system") as mock_system:
                tool.execute(args)

    mock_popen.assert_called_once()
    assert mock_popen.call_args[1].get("shell") is False
    mock_system.assert_not_called()


def test_launch_exception_reported_gracefully_not_crashed(tool):
    args = tool.validate_arguments({"application": "notepad"})
    with patch("app.tools.application_launcher.resolve_application_path", return_value="/usr/bin/fake-notepad"):
        with patch("app.tools.application_launcher.subprocess.Popen", side_effect=OSError("simulated failure")):
            result = tool.execute(args)

    assert result.success is False
    assert "couldn't open" in result.error.lower()


def test_missing_required_argument_rejected(tool):
    with pytest.raises(ToolValidationError):
        tool.validate_arguments({})


# ---------------------------------------------------------------- application_registry

def test_allowed_keys_is_small_and_fixed():
    keys = allowed_application_keys()
    assert "vscode" in keys
    assert "chrome" in keys
    assert "notepad" in keys
    assert len(keys) < 15  # deliberately a small set, not dozens


def test_resolve_unknown_key_returns_none():
    assert resolve_application_path("does_not_exist_at_all") is None


def test_env_override_used_when_file_exists(tmp_path):
    fake_exe = tmp_path / "fake_code.exe"
    fake_exe.write_text("not a real binary")

    with patch.dict("os.environ", {"APP_PATH_VSCODE": str(fake_exe)}):
        resolved = resolve_application_path("vscode")

    assert resolved == str(fake_exe)


def test_env_override_ignored_when_file_does_not_exist():
    with patch.dict("os.environ", {"APP_PATH_VSCODE": "/nonexistent/path/to/code.exe"}):
        resolved = resolve_application_path("vscode")
    # Falls through to normal resolution (likely None in this sandbox) —
    # the point is it does NOT return the nonexistent override path.
    assert resolved != "/nonexistent/path/to/code.exe"
