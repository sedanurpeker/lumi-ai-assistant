"""
Builds a ToolRegistry with all Phase 6 tools registered. Called per
request (same pattern as MemoryService/ConversationService/LumiService)
because TimerTool needs a request-scoped, session-bound TimerService —
constructing tools is cheap, so there's no reason to make this a
singleton and complicate session lifetime management for one tool.
"""

from __future__ import annotations

from app.services.timer_service import TimerService
from app.tools.application_launcher import ApplicationLauncherTool
from app.tools.browser import BrowserTool
from app.tools.file_move import FileMoveTool
from app.tools.file_open import FileOpenTool
from app.tools.file_rename import FileRenameTool
from app.tools.file_search import FileSearchTool
from app.tools.registry import ToolRegistry
from app.tools.timer import TimerTool


def build_tool_registry(session) -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(BrowserTool())
    registry.register(TimerTool(TimerService(session)))
    registry.register(FileSearchTool())
    registry.register(ApplicationLauncherTool())
    registry.register(FileOpenTool())
    registry.register(FileMoveTool())
    registry.register(FileRenameTool())
    return registry
