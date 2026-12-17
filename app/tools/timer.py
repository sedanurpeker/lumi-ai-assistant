"""
TimerTool: creates a local timer, persisted via TimerService so it
survives across requests and is queryable by the UI (GET /api/timers).

Honest about what this is NOT: there is no desktop notification system
yet. A completed timer is only visible if the person is looking at the
app (Home polls for active timers the same way it polls Lumi's mood).
Faking a "notification" here would be exactly the kind of dishonest
functionality this project has avoided in every phase — see README for
this limitation stated plainly rather than implied away.
"""

from __future__ import annotations

from typing import Any, Dict

from app.services.timer_service import TimerService
from app.tools.models import RiskLevel, ToolResult, ToolValidationError
from app.tools.protocol import validate_against_schema, InputSchema

MIN_DURATION_MINUTES = 1
MAX_DURATION_MINUTES = 180  # 3 hours — a sane ceiling for a "focus session" style timer


class TimerTool:
    name = "timer.create"
    description = (
        "Start a local timer for a number of minutes, optionally with a label "
        "(e.g. a focus session). Use when the person asks to be reminded after "
        "some time, or wants to time-box an activity."
    )
    risk_level = RiskLevel.LOW
    input_schema: InputSchema = {
        "duration_minutes": {"type": "integer", "required": True},
        "label": {"type": "string", "required": False},
    }

    def __init__(self, timer_service: TimerService):
        self.timer_service = timer_service

    def validate_arguments(self, arguments: Dict[str, Any]) -> Dict[str, Any]:
        cleaned = validate_against_schema(self.input_schema, arguments, self.name)
        duration = cleaned["duration_minutes"]
        if not (MIN_DURATION_MINUTES <= duration <= MAX_DURATION_MINUTES):
            raise ToolValidationError(
                f"{self.name}: duration_minutes must be between {MIN_DURATION_MINUTES} and {MAX_DURATION_MINUTES}"
            )
        return cleaned

    def execute(self, arguments: Dict[str, Any]) -> ToolResult:
        duration_minutes = arguments["duration_minutes"]
        label = arguments.get("label")

        record = self.timer_service.create_timer(duration_seconds=duration_minutes * 60, label=label)

        return ToolResult(
            success=True,
            tool=self.name,
            data={
                "timer_id": record.id,
                "duration_minutes": duration_minutes,
                "label": record.label,
                "completes_at": record.completes_at.isoformat(),
                "status": record.status,
            },
        )
