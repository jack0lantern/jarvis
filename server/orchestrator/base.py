"""Base classes for agents and QA validators."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass
class AgentResult:
    """Result from an agent execution."""

    data: Any = None
    error: str | None = None
    metadata: dict = field(default_factory=dict)

    @property
    def success(self) -> bool:
        return self.error is None


@dataclass
class QAResult:
    """Result from a QA validation."""

    passed: bool
    issues: list[str] = field(default_factory=list)


class BaseAgent(ABC):
    """Base class for all implementing agents."""

    name: str = "base"
    description: str = ""

    @abstractmethod
    async def execute(self, params: dict) -> AgentResult:
        """Execute the agent's task."""
        ...


class BaseQAValidator(ABC):
    """Base class for QA validators paired with agents."""

    @abstractmethod
    async def validate(self, input_params: dict, result: AgentResult) -> QAResult:
        """Validate an agent's output."""
        ...
