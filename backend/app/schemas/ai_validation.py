"""Pydantic validation schemas for AI agent outputs."""

from typing import Optional
from pydantic import BaseModel, ConfigDict, Field


class TicketAnalysisOutput(BaseModel):
    """Validated output from ticket analysis agent."""
    category: str = Field(default="Other", min_length=1)
    subcategory: str = Field(default="General", min_length=1)
    keywords: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)

    model_config = ConfigDict(extra="forbid")


class PriorityOutput(BaseModel):
    """Validated output from priority agent."""
    priority: str = Field(default="Medium")
    priority_reason: str = Field(default="Default priority assigned.")

    model_config = ConfigDict(extra="forbid")


class AssignmentOutput(BaseModel):
    """Validated output from assignment agent."""
    assigned_to: Optional[int] = None
    assigned_name: Optional[str] = None
    assignment_reason: str = Field(default="")

    model_config = ConfigDict(extra="forbid")