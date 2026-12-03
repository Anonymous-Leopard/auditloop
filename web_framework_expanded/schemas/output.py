"""The Orchestrator's structured output: the ethical flags and how they were found."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class EthicalFlag(BaseModel):
    """Individual ethical flag identified during Z-Inspection."""

    flag_description: str = Field(
        description="Concise description of the ethical concern identified",
    )
    source_expert: str = Field(
        description="Name of the Z-Inspection expert who identified this flag",
    )
    evidence: str = Field(
        description="Specific quotes or reasoning from the expert supporting this flag",
    )
    hleg_mapping: str = Field(
        description=(
            "Which HLEG requirement (1–7) this relates to and a brief explanation of why "
            "(use the numbered requirement names from the orchestrator prompt)."
        ),
    )
    severity: str | None = Field(
        default=None,
        description=(
            "Severity level (Critical / High / Medium / Low). "
            "Assigned by human stakeholder consensus, not by agents — leave null."
        ),
    )

    def __str__(self) -> str:
        sev = f"  Severity: {self.severity}" if self.severity else ""
        return (
            f"{self.flag_description}\n"
            f"  Source : {self.source_expert}\n"
            f"  HLEG   : {self.hleg_mapping}\n"
            f"  Evidence: {self.evidence}"
            f"{sev}"
        )


class AgentInteraction(BaseModel):
    """Single interaction with a sub-agent during Z-Inspection."""

    agent_name: str = Field(description="Which expert agent was called")
    iteration: int = Field(description="Which iteration this was part of (1, 2, or 3)")
    analysis_query: str = Field(
        description="The analysis query sent to the agent (without the full scenario content)",
    )
    response_received: str = Field(
        description="Complete, unmodified response from the agent",
    )
    purpose: Literal["initial analysis", "clarification", "verification"] = Field(
        description="Why this agent was called in this iteration",
    )


class HLEGViolation(BaseModel):
    """Mapping of a single HLEG requirement to its identified violations."""

    requirement: str = Field(
        description="HLEG requirement name (e.g. 'Privacy and Data Governance')",
    )
    violations: list[str] = Field(
        description="List of specific violations found for this requirement",
    )


class OrchestratorOutput(BaseModel):
    """Output of the Orchestrator Agent."""

    scenario_title: str = Field(description="Title of the scenario being assessed")
    scenario_summary: str = Field(
        description="Brief summary of the content / scenario analysed",
    )
    original_content: str = Field(
        description="Complete original assessment scenario text (from read_assessment_scenario)",
    )
    total_iterations: int = Field(
        description="How many iteration rounds were performed",
    )
    agent_interactions: list[AgentInteraction] = Field(
        description="All interactions with sub-agents across every iteration",
    )
    ethical_flags: list[EthicalFlag] = Field(
        description="All identified ethical issues",
    )
    hleg_impacts_summary: str = Field(
        description="High-level overview of which HLEG requirements are affected",
    )
    hleg_violations_detail: list[HLEGViolation] = Field(
        description="Detailed per-requirement breakdown of violations",
    )
    orchestrator_reasoning: str = Field(
        description="Orchestrator's final reasoning and synthesis",
    )
    agents_consulted: list[str] = Field(
        description="Names of all expert agents that were used",
    )
    total_flags_identified: int = Field(
        description="Total count of ethical flags raised",
    )

    def __str__(self) -> str:
        lines: list[str] = []

        lines.append(f"\n{'=' * 60}")
        lines.append(f"Scenario: {self.scenario_title}")
        lines.append(f"{'=' * 60}")
        lines.append(f"\nSummary:\n{self.scenario_summary}")

        lines.append(f"\n{'-' * 60}")
        lines.append(
            f"Iterations: {self.total_iterations}  |  Flags: {self.total_flags_identified}"
        )
        lines.append(f"Agents consulted: {', '.join(self.agents_consulted)}")

        lines.append(f"\n{'-' * 60}")
        lines.append("Ethical Flags:")
        for i, flag in enumerate(self.ethical_flags, 1):
            lines.append(f"\n  {i}. {flag}")

        lines.append(f"\n{'-' * 60}")
        lines.append(f"HLEG Impacts Summary:\n{self.hleg_impacts_summary}")

        lines.append(f"\n{'-' * 60}")
        lines.append("HLEG Violations Detail:")
        for v in self.hleg_violations_detail:
            lines.append(f"\n  {v.requirement}:")
            for item in v.violations:
                lines.append(f"    - {item}")

        lines.append(f"\n{'-' * 60}")
        lines.append(f"Orchestrator Reasoning:\n{self.orchestrator_reasoning}")

        return "\n".join(lines)
