from datetime import datetime, timedelta

import pytest

from app.database.db import make_session_factory, init_db
from app.permissions.manager import PermissionManager
from app.permissions.models import (
    PermissionNotFoundError,
    PermissionExpiredError,
    PermissionAlreadyResolvedError,
)
from app.permissions.store import PermissionStore
from app.tools.registry import ToolRegistry
from app.tools.models import RiskLevel, ToolResult


class _StubLowTool:
    name = "stub.low"
    description = "low risk stub"
    risk_level = RiskLevel.LOW
    input_schema = {}

    def validate_arguments(self, arguments):
        return arguments

    def execute(self, arguments):
        return ToolResult(success=True, tool=self.name, data={"ran": True})


class _StubMediumTool:
    name = "stub.medium"
    description = "medium risk stub"
    risk_level = RiskLevel.MEDIUM
    input_schema = {"target": {"type": "string", "required": True}}
    executed_with = None

    def validate_arguments(self, arguments):
        return arguments

    def execute(self, arguments):
        self.executed_with = arguments
        return ToolResult(success=True, tool=self.name, data={"target": arguments["target"]})


@pytest.fixture
def setup(tmp_path):
    db_path = tmp_path / "test_permissions.db"
    engine, session_factory = make_session_factory(f"sqlite:///{db_path}")
    init_db(engine)
    session = session_factory()

    registry = ToolRegistry()
    registry.register(_StubLowTool())
    medium_tool = _StubMediumTool()
    registry.register(medium_tool)

    store = PermissionStore(session)
    manager = PermissionManager(store, registry)

    yield {"manager": manager, "store": store, "registry": registry, "medium_tool": medium_tool}
    session_factory.remove()


def test_low_risk_does_not_require_confirmation(setup):
    assert setup["manager"].requires_confirmation(RiskLevel.LOW) is False


def test_medium_risk_requires_confirmation(setup):
    assert setup["manager"].requires_confirmation(RiskLevel.MEDIUM) is True


def test_high_risk_requires_confirmation(setup):
    assert setup["manager"].requires_confirmation(RiskLevel.HIGH) is True


def test_create_request_returns_pending_request(setup):
    request = setup["manager"].create_request(
        "stub.medium", {"target": "report.pdf"}, RiskLevel.MEDIUM, summary="Move report.pdf"
    )
    assert request.status == "pending"
    assert request.tool_name == "stub.medium"
    assert request.token


def test_approve_executes_exact_stored_request(setup):
    request = setup["manager"].create_request(
        "stub.medium", {"target": "report.pdf"}, RiskLevel.MEDIUM, summary="Move report.pdf"
    )
    approved_request, result = setup["manager"].approve(request.token)

    assert result.success is True
    assert setup["medium_tool"].executed_with == {"target": "report.pdf"}


def test_approve_modified_arguments_rejected():
    """The critical security property: there is no API surface for
    'approve this token but with different arguments' — approve() takes
    only a token, period. This test documents that the method signature
    itself prevents the attack, not runtime logic."""
    import inspect

    sig = inspect.signature(PermissionManager.approve)
    params = list(sig.parameters.keys())
    assert "arguments" not in params
    assert "tool_name" not in params


def test_denial_does_not_execute(setup):
    request = setup["manager"].create_request(
        "stub.medium", {"target": "report.pdf"}, RiskLevel.MEDIUM, summary="Move report.pdf"
    )
    setup["manager"].deny(request.token)

    assert setup["medium_tool"].executed_with is None


def test_expired_request_rejected(setup):
    store = PermissionStore(setup["store"].session, expiry_minutes=-1)  # already expired on creation
    manager = PermissionManager(store, setup["registry"])
    request = manager.create_request("stub.medium", {"target": "x"}, RiskLevel.MEDIUM, summary="x")

    with pytest.raises(PermissionExpiredError):
        manager.approve(request.token)

    assert setup["medium_tool"].executed_with is None


def test_reused_token_rejected(setup):
    request = setup["manager"].create_request(
        "stub.medium", {"target": "report.pdf"}, RiskLevel.MEDIUM, summary="Move report.pdf"
    )
    setup["manager"].approve(request.token)  # first use succeeds

    with pytest.raises(PermissionAlreadyResolvedError):
        setup["manager"].approve(request.token)  # second use must fail


def test_denied_then_approved_rejected(setup):
    request = setup["manager"].create_request(
        "stub.medium", {"target": "report.pdf"}, RiskLevel.MEDIUM, summary="Move report.pdf"
    )
    setup["manager"].deny(request.token)

    with pytest.raises(PermissionAlreadyResolvedError):
        setup["manager"].approve(request.token)


def test_approved_then_denied_rejected(setup):
    request = setup["manager"].create_request(
        "stub.medium", {"target": "report.pdf"}, RiskLevel.MEDIUM, summary="Move report.pdf"
    )
    setup["manager"].approve(request.token)

    with pytest.raises(PermissionAlreadyResolvedError):
        setup["manager"].deny(request.token)


def test_unknown_token_rejected(setup):
    with pytest.raises(PermissionNotFoundError):
        setup["manager"].approve("totally-fake-token-that-was-never-issued")


def test_wrong_user_id_rejected(setup):
    """A token issued for one user cannot be approved under a different
    user_id — defense in depth even though this app is currently
    single-user, matching the per-user-scoping pattern used everywhere
    else (MemoryService, ConversationService, etc)."""
    request = setup["manager"].create_request(
        "stub.medium", {"target": "x"}, RiskLevel.MEDIUM, summary="x", user_id="alice"
    )
    with pytest.raises(PermissionNotFoundError):
        setup["manager"].approve(request.token, user_id="bob")


def test_approving_unregistered_tool_raises(setup):
    """If somehow a request references a tool that's no longer
    registered (shouldn't normally happen, but must fail safely)."""
    request = setup["manager"].create_request(
        "stub.nonexistent", {"x": 1}, RiskLevel.MEDIUM, summary="x"
    )
    from app.tools.models import UnknownToolError

    with pytest.raises(UnknownToolError):
        setup["manager"].approve(request.token)
