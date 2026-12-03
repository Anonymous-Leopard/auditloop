"""The Path Generation agent's structured output: remediation paths and strategic guidance."""

from pydantic import BaseModel, Field


class PathOption(BaseModel):
    """Individual remediation path addressing one or more ethical flags."""

    id: int = Field(description="Unique path identifier")
    name: str = Field(description="Clear, descriptive title for the path")
    description: str = Field(description="Brief explanation of what this path does")
    addresses_flags: list[str] = Field(
        description=(
            "Specific flag descriptions from the audit (verbatim from ethical_flags.flag_description) "
            "that this path resolves"
        ),
    )
    key_implementation_actions: list[str] = Field(
        description="Concrete steps to implement this path",
    )
    implementation_timeline: str = Field(
        default="TBD",
        description="Immediate (0-30 days) / Short-term (1-6 months) / Long-term (6+ months)",
    )
    complexity_assessment: str = Field(
        description="Low / Medium / High with justification",
    )
    impact_level: str = Field(
        description="Low / Medium / High based on flag severity and HLEG importance",
    )
    prerequisites: list[str] = Field(
        default_factory=list,
        description="What needs to be in place before implementing",
    )


class StrategicGuidance(BaseModel):
    """High-level guidance on how to prioritise and combine the paths."""

    priority_recommendation: str = Field(
        description="Which path(s) should be prioritised first and why",
    )
    combined_approach: str = Field(
        description="How paths could work together synergistically",
    )
    implementation_considerations: str = Field(
        description="Important factors to consider when choosing paths",
    )


class PathGenerationResult(BaseModel):
    """Complete set of remediation paths for the Z-Inspection findings."""

    final_paths: list[PathOption] = Field(description="All proposed path options")
    strategic_guidance: StrategicGuidance = Field(
        description="Strategic guidance for implementation",
    )
