import pytest

from app.tools.models import RiskLevel, ToolResult, UnknownToolError, ToolValidationError
from app.tools.protocol import validate_against_schema
from app.tools.registry import ToolRegistry


class _StubTool:
    name = "stub.echo"
    description = "Echoes back what it's given."
    risk_level = RiskLevel.LOW
    input_schema = {"text": {"type": "string", "required": True}}

    def __init__(self):
        self.executed_with = None

    def validate_arguments(self, arguments):
        return validate_against_schema(self.input_schema, arguments, self.name)

    def execute(self, arguments):
        self.executed_with = arguments
        return ToolResult(success=True, tool=self.name, data={"echo": arguments["text"]})


class _FailingTool:
    name = "stub.fail"
    description = "Always fails."
    risk_level = RiskLevel.LOW
    input_schema = {}

    def validate_arguments(self, arguments):
        return validate_against_schema(self.input_schema, arguments, self.name)

    def execute(self, arguments):
        return ToolResult(success=False, tool=self.name, error="deliberately failed")


# ---------------------------------------------------------------- registration

def test_register_and_get():
    registry = ToolRegistry()
    tool = _StubTool()
    registry.register(tool)
    assert registry.get("stub.echo") is tool


def test_duplicate_registration_raises():
    registry = ToolRegistry()
    registry.register(_StubTool())
    with pytest.raises(ValueError):
        registry.register(_StubTool())


def test_unknown_tool_raises():
    registry = ToolRegistry()
    with pytest.raises(UnknownToolError):
        registry.get("does.not_exist")


def test_list_tools():
    registry = ToolRegistry()
    registry.register(_StubTool())
    registry.register(_FailingTool())
    names = {t.name for t in registry.list_tools()}
    assert names == {"stub.echo", "stub.fail"}


def test_describe_for_prompt_includes_name_and_schema():
    registry = ToolRegistry()
    registry.register(_StubTool())
    description = registry.describe_for_prompt()
    assert "stub.echo" in description
    assert "text" in description


# ---------------------------------------------------------------- validate_and_execute

def test_validate_and_execute_success():
    registry = ToolRegistry()
    registry.register(_StubTool())
    result = registry.validate_and_execute("stub.echo", {"text": "hello"})
    assert result.success is True
    assert result.data["echo"] == "hello"


def test_validate_and_execute_unknown_tool_raises():
    registry = ToolRegistry()
    with pytest.raises(UnknownToolError):
        registry.validate_and_execute("nope.nope", {})


def test_validate_and_execute_bad_arguments_raises():
    registry = ToolRegistry()
    registry.register(_StubTool())
    with pytest.raises(ToolValidationError):
        registry.validate_and_execute("stub.echo", {})  # missing required "text"


def test_validate_and_execute_reports_tool_failure_without_raising():
    registry = ToolRegistry()
    registry.register(_FailingTool())
    result = registry.validate_and_execute("stub.fail", {})
    assert result.success is False
    assert result.error == "deliberately failed"


# ---------------------------------------------------------------- schema validation helper

def test_schema_validation_rejects_unexpected_fields():
    schema = {"text": {"type": "string", "required": True}}
    with pytest.raises(ToolValidationError):
        validate_against_schema(schema, {"text": "hi", "extra": "nope"}, "test.tool")


def test_schema_validation_rejects_wrong_type():
    schema = {"count": {"type": "integer", "required": True}}
    with pytest.raises(ToolValidationError):
        validate_against_schema(schema, {"count": "not a number"}, "test.tool")


def test_schema_validation_enforces_enum():
    schema = {"choice": {"type": "string", "required": True, "enum": ["a", "b"]}}
    with pytest.raises(ToolValidationError):
        validate_against_schema(schema, {"choice": "c"}, "test.tool")
    cleaned = validate_against_schema(schema, {"choice": "a"}, "test.tool")
    assert cleaned == {"choice": "a"}


def test_schema_validation_allows_omitted_optional_field():
    schema = {"text": {"type": "string", "required": False}}
    cleaned = validate_against_schema(schema, {}, "test.tool")
    assert cleaned == {}
