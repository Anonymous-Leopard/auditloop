from __future__ import annotations

from pydantic import BaseModel, Field


class ImplementationStrategy(BaseModel):
    """Implementation strategy for a specific recommendation."""

    primary_action: str = Field(description="Main action required for this path")
    specific_steps: list[str] = Field(description="Detailed step-by-step process")
    responsible_parties: list[str] = Field(
        description="Who should execute each component"
    )


class ProblemResolution(BaseModel):
    """Analysis of how this recommendation resolves specific problems."""

    issues_solved: list[str] = Field(
        description="Specific issues from path discussion (mapped from ethical_flags)"
    )
    expected_benefits: list[str] = Field(
        description="Benefits from path implementation"
    )
    risk_reduction: str = Field(
        description="Explanation of risk reduction achieved by this recommendation"
    )


class ExecutionPlan(BaseModel):
    """Detailed execution timeline and milestones."""

    immediate_actions_30_days: list[str] = Field(
        description="Urgent actions based on path priority (0-30 days)"
    )
    short_term_actions_3_6_months: list[str] = Field(
        description="Implementation roadmap (3-6 months)"
    )
    key_milestones: list[str] = Field(description="Important milestones")


class CostAnalysis(BaseModel):
    """Cost analysis for implementation."""

    time_investment: str = Field(description="Time estimate with breakdown")
    man_hours: str = Field(description="Man hours estimate for implementation")


class TradeOffAnalysis(BaseModel):
    """Comprehensive trade-off analysis."""

    benefits: list[str] = Field(description="Comprehensive benefits")
    costs: CostAnalysis = Field(description="Resource investment analysis")
    risks: list[str] = Field(description="Potential negative consequences")
    opportunity_costs: list[str] = Field(
        description="Analysis of alternative paths not chosen"
    )


class ImplementationChallenges(BaseModel):
    """Challenges and mitigation strategies."""

    main_obstacles: list[str] = Field(
        description="Challenges based on path complexity"
    )
    strategies_to_overcome: list[str] = Field(description="Mitigation strategies")
    warning_signs: list[str] = Field(description="Indicators to monitor")


class RecommendationItem(BaseModel):
    """Individual recommendation for path implementation."""

    id: str = Field(description="Unique identifier for the recommendation, e.g. REC-001")
    title: str = Field(description="Clear, descriptive title")
    implementation_strategy: ImplementationStrategy
    problem_resolution: ProblemResolution
    execution_plan: ExecutionPlan
    trade_off_analysis: TradeOffAnalysis
    implementation_challenges: ImplementationChallenges


class RegularMonitoring(BaseModel):
    """Regular monitoring requirements."""

    monthly_checks: list[str] = Field(description="Monthly monitoring requirements")
    quarterly_reviews: list[str] = Field(
        description="Quarterly assessment framework"
    )
    key_performance_indicators: list[str] = Field(
        description="KPIs and metrics"
    )


class OngoingActivities(BaseModel):
    """Ongoing maintenance activities."""

    training_needs: list[str] = Field(description="Training requirements")
    documentation_updates: list[str] = Field(description="Documentation needs")
    compliance_checks: list[str] = Field(description="Compliance monitoring")


class MaintenancePlan(BaseModel):
    """Comprehensive maintenance plan."""

    regular_monitoring: RegularMonitoring
    ongoing_activities: OngoingActivities


class PrimaryRisk(BaseModel):
    """Individual risk analysis."""

    risk_description: str = Field(description="Description of the primary risk")
    early_warning_signs: list[str] = Field(description="Warning indicators")
    quick_response_actions: list[str] = Field(description="Response procedures")


class ContingencyPlanning(BaseModel):
    """Contingency planning strategies."""

    alternative_approaches: list[str] = Field(description="Backup strategies")
    emergency_procedures: list[str] = Field(
        description="Emergency response procedures"
    )
    key_contacts: list[str] = Field(
        description="Important contacts for implementation"
    )


class RiskManagement(BaseModel):
    """Comprehensive risk management plan."""

    primary_risks: list[PrimaryRisk]
    contingency_planning: ContingencyPlanning


class RecommendationResult(BaseModel):
    """Complete Z-Inspection recommendations result with structured implementation guidance."""

    executive_summary: str = Field(
        description="Comprehensive overview of the recommendations"
    )
    key_findings: str = Field(
        description="Summary of key findings from workflow analysis"
    )
    recommendations: list[RecommendationItem] = Field(
        description="All implementation recommendations (one per path)"
    )
    maintenance_plan: MaintenancePlan = Field(
        description="Comprehensive maintenance strategy"
    )
    risk_management: RiskManagement = Field(description="Risk management plan")
    implementation_strategy: str = Field(
        description="Overall implementation approach across all recommendations"
    )

    model_config = {
        "json_schema_extra": {
            "example": {
                "executive_summary": "This report outlines recommendations to enhance the copilot's response accuracy, data privacy, and scalability, tailored for a two-person team with limited resources.",
                "key_findings": "The Z-Inspection revealed: 1) Inaccurate responses, 2) Privacy risks, 3) Scalability limitations.",
                "recommendations": [
                    {
                        "id": "REC-001",
                        "title": "Add User Feedback System for Response Accuracy",
                        "implementation_strategy": {
                            "primary_action": "Integrate a thumbs up/down feedback feature into the copilot interface.",
                            "specific_steps": [
                                "Add feedback buttons to the chat UI.",
                                "Store feedback in a lightweight database like SQLite.",
                                "Review feedback weekly to refine responses.",
                            ],
                            "responsible_parties": [
                                "Developer A (Frontend)",
                                "Developer B (Backend)",
                            ],
                        },
                        "problem_resolution": {
                            "issues_solved": ["Inaccurate copilot responses"],
                            "expected_benefits": [
                                "Higher accuracy",
                                "Improved user trust",
                            ],
                            "risk_reduction": "Reduces user dissatisfaction and abandonment by iteratively improving responses.",
                        },
                        "execution_plan": {
                            "immediate_actions_30_days": [
                                "Design feedback UI",
                                "Set up SQLite database",
                            ],
                            "short_term_actions_3_6_months": [
                                "Analyze feedback and update response logic"
                            ],
                            "key_milestones": [
                                "Feedback system live in 25 days",
                                "First response update in 60 days",
                            ],
                        },
                        "trade_off_analysis": {
                            "benefits": [
                                "Low effort, high impact",
                                "Direct user-driven improvements",
                            ],
                            "costs": {
                                "time_investment": "10 days initial setup, 2 hours/week ongoing",
                                "man_hours": "20 hours setup, 8 hours/month maintenance",
                            },
                            "risks": ["Low user participation in feedback"],
                            "opportunity_costs": [
                                "Delays feature development, but critical for quality"
                            ],
                        },
                        "implementation_challenges": {
                            "main_obstacles": ["Low feedback engagement"],
                            "strategies_to_overcome": [
                                "Prompt users to rate responses post-interaction"
                            ],
                            "warning_signs": [
                                "Few feedback submissions",
                                "Persistent accuracy complaints",
                            ],
                        },
                    }
                ],
                "maintenance_plan": {
                    "regular_monitoring": {
                        "monthly_checks": [
                            "Review feedback data",
                            "Monitor system performance",
                        ],
                        "quarterly_reviews": [
                            "Audit security measures",
                            "Evaluate scalability",
                        ],
                        "key_performance_indicators": [
                            "Accuracy rate",
                            "Uptime",
                            "User satisfaction",
                        ],
                    },
                    "ongoing_activities": {
                        "training_needs": ["Monthly best practices review"],
                        "documentation_updates": ["Update docs quarterly"],
                        "compliance_checks": ["Bi-annual privacy review"],
                    },
                },
                "risk_management": {
                    "primary_risks": [
                        {
                            "risk_description": "Downtime from user overload",
                            "early_warning_signs": [
                                "Slow responses",
                                "High error rates",
                            ],
                            "quick_response_actions": [
                                "Optimize code",
                                "Limit concurrent users",
                            ],
                        }
                    ],
                    "contingency_planning": {
                        "alternative_approaches": [
                            "Switch to cloud hosting if load spikes"
                        ],
                        "emergency_procedures": [
                            "Backup deployment ready",
                            "User notification plan",
                        ],
                        "key_contacts": ["Developer A", "Developer B"],
                    },
                },
                "implementation_strategy": "Use a phased approach: begin with the feedback system (REC-001) for quick wins, followed by data privacy (REC-002), and conclude with scalability (REC-003).",
            }
        }
    }
