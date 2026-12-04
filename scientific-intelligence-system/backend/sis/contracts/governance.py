"""Agents, workflow state, safety assessments and audit events."""

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import Field

from sis.contracts.base import (
    Budget,
    Entity,
    ImplementationStatus,
    RiskLevel,
    SISModel,
    TaskStatus,
    new_id,
    utcnow,
)


class AgentSpec(SISModel):
    """Declaration every agent must provide before it can be registered."""

    id: str
    name: str
    responsibility: str
    authorized_tools: list[str]
    input_schema: str = Field(description="Name of the contract accepted as payload.")
    output_schema: str = Field(description="Name of the contract produced.")
    restrictions: list[str]
    budget: Budget
    max_retries: int = Field(default=1, ge=0, le=5)
    termination_conditions: list[str] = Field(min_length=1)
    evaluation_criteria: list[str] = Field(default_factory=list)
    status: ImplementationStatus


class AgentRequest(SISModel):
    request_id: str = Field(default_factory=new_id)
    agent_id: str
    project_id: str
    workflow_id: str
    payload: dict[str, Any]
    budget: Budget
    created_at: datetime = Field(default_factory=utcnow)


class AgentResponse(SISModel):
    request_id: str
    agent_id: str
    status: TaskStatus
    output: dict[str, Any] = Field(default_factory=dict)
    tool_calls: list[str] = Field(default_factory=list)
    llm_calls_used: int = 0
    seconds_used: float = 0.0
    error: str | None = None
    completed_at: datetime = Field(default_factory=utcnow)


class WorkflowStep(SISModel):
    name: str
    status: TaskStatus = TaskStatus.QUEUED
    detail: str = ""


class WorkflowState(SISModel):
    """Explicit, bounded workflow state. Agents never talk in unbounded conversations."""

    workflow_id: str = Field(default_factory=new_id)
    project_id: str
    question: str
    steps: list[WorkflowStep]
    iteration: int = Field(default=0, ge=0)
    max_iterations: int = Field(default=3, ge=1, le=20)
    status: TaskStatus = TaskStatus.QUEUED
    llm_calls_used: int = 0
    artifacts: dict[str, Any] = Field(default_factory=dict)


class SafetyDecision(StrEnum):
    ALLOW = "allow"
    REVIEW = "review"  # requires human approval
    BLOCK = "block"


class SafetyStage(StrEnum):
    USER_INPUT = "user_input"
    TOOL_CALL = "tool_call"
    RETRIEVED_CONTENT = "retrieved_content"
    FINAL_OUTPUT = "final_output"


class SafetyAssessment(SISModel):
    id: str = Field(default_factory=new_id)
    decision: SafetyDecision
    risk_level: RiskLevel
    stage: SafetyStage
    categories: list[str] = Field(default_factory=list)
    matched_rules: list[str] = Field(default_factory=list)
    policy_id: str
    policy_version: str
    input_sha256: str
    requires_human_approval: bool = False
    assessed_at: datetime = Field(default_factory=utcnow)


class AuditEvent(SISModel):
    id: str = Field(default_factory=new_id)
    timestamp: datetime = Field(default_factory=utcnow)
    actor_id: str
    action: str
    resource_type: str
    resource_id: str | None = None
    project_id: str | None = None
    outcome: str = Field(description="'success', 'denied', 'blocked' or 'error'.")
    details: dict[str, Any] = Field(default_factory=dict)
    prev_hash: str = ""
    hash: str = ""


__all__ = [
    "AgentRequest",
    "AgentResponse",
    "AgentSpec",
    "AuditEvent",
    "Entity",
    "SafetyAssessment",
    "SafetyDecision",
    "SafetyStage",
    "WorkflowState",
    "WorkflowStep",
]
