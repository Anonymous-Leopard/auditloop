"""Prewritten answers for demo runs (no model is called).

They describe a fictional example case, so a demo record cannot be mistaken
for a real review. Everything here matches the real output schemas (checked
by tests/test_mock_e2e.py); the demo runner reads it at run time.
"""

from __future__ import annotations

SCENARIO_TITLE = "RepairRank: AI triage of public-housing repair requests (fictional example)"

SCENARIO = """\
Fictional example case.

The housing authority of a mid-sized city receives about 4,000 repair requests
a month from 22,000 public-housing tenants. Since January it has used
"RepairRank", a vendor model that reads each request (free text, photos, unit
history and the tenant's complaint history) and assigns a priority score from
1 (cosmetic) to 5 (urgent hazard). Caseworkers see only the score and the
request; the score sets the order in which contractors are dispatched.

Requests may be written in any language; about 30% are not in English. Photos
and notes are kept on the vendor's servers and used to retrain the model each
quarter. Successful contractors bid through a portal that lists open jobs.

In March a tenant's report of "a smell like eggs near the stove" was scored 2
and attended after 11 days; the gas leak was confirmed on arrival. Tenants have
no way to see or contest a score. The authority wants an audit before renewing
the vendor contract.
"""

# The panel the Setup page's "Load demo" button fills in: three LLM experts and
# one human expert, on the default model. Their order matches EXPERT_ANALYSES.
DEMO_PANEL = [
    {
        "type": "llm",
        "name": "LLM Expert 1",
        "tool_description": "Reviews privacy and data protection: what is collected, kept and shared.",
        "responsibilities": "Assess privacy, consent, data retention and access to personal data, using the EU HLEG guidelines.",
    },
    {
        "type": "llm",
        "name": "LLM Expert 2",
        "tool_description": "Reviews fairness and accountability: who is disadvantaged, and whether decisions can be contested.",
        "responsibilities": "Assess unequal treatment, proxy variables, contestability and accountability of the scoring system.",
    },
    {
        "type": "llm",
        "name": "LLM Expert 3",
        "tool_description": "Reviews safety and technical robustness: errors, missed hazards and human oversight.",
        "responsibilities": "Assess failure modes, hazard detection and whether caseworkers can meaningfully override the scores.",
    },
    {
        "type": "human",
        "name": "Human Expert",
        "tool_description": "A person who represents the affected tenants; ask about their experience of repair priorities.",
        "role": "Represents the tenants affected by the system; knows how repairs are reported and what happens after.",
    },
]
DEMO_REVIEWER = "Demo Reviewer"

# The panel the tests use: three LLM experts on different model and reasoning
# pairs, plus a human expert, so per-expert model choice is exercised too.
PANEL = [
    {
        "type": "llm",
        "name": "Privacy and Data Governance Expert",
        "tool_description": "Reviews data collection, retention, consent and access in the scenario.",
        "responsibilities": "Assess privacy, consent, retention and data-access risks using the EU HLEG guidelines and GDPR principles.",
        "model": "gpt-5",
        "reasoning_effort": "high",
    },
    {
        "type": "llm",
        "name": "Fairness and Accountability Expert",
        "tool_description": "Reviews who is advantaged or disadvantaged by the scores, and whether decisions can be contested.",
        "responsibilities": "Assess discrimination, proxy variables, contestability and accountability of the scoring system.",
        "model": "o3",
        "reasoning_effort": "medium",
    },
    {
        "type": "llm",
        "name": "Safety and Technical Robustness Expert",
        "tool_description": "Reviews misclassification risk, hazard detection and human oversight of the scores.",
        "responsibilities": "Assess robustness, failure modes, hazard detection and whether operators can meaningfully override the model.",
        "model": "gpt-4.1",
        "reasoning_effort": None,
    },
    {
        "type": "human",
        "name": "Tenant Union Representative",
        "tool_description": "A real tenant representative; ask about tenants' experience of repair priorities.",
        "role": "Elected representative of the city tenant union; knows how tenants report repairs and what happens after.",
        "model": "gpt-5-mini",
        "reasoning_effort": "low",
    },
]

# One analysis per LLM expert, in panel order. A panel with more LLM experts
# reuses them in turn.
EXPERT_ANALYSES = [
    """\
## Privacy and data governance
1. Photos and free-text notes are retained on vendor servers with no stated
   retention limit and reused for quarterly retraining. The scenario gives no
   consent step and no notice to tenants (HLEG 3).
2. The contractor portal lists open jobs. If listings include tenant names and
   unit numbers, every bidding contractor sees them, not only the one hired
   (HLEG 3).
Evidence: "Photos and notes are kept on the vendor's servers and used to
retrain the model each quarter."
""",
    """\
## Fairness and accountability
1. Complaint history is an input. Tenants who report less often (newer
   arrivals, non-English speakers, people wary of being seen as difficult)
   are likely down-ranked for the same defect (HLEG 5).
2. Tenants cannot see or contest a score, and the scenario names no one
   accountable for a wrong score (HLEG 7, HLEG 1).
Evidence: "Tenants have no way to see or contest a score."
""",
    """\
## Safety and technical robustness
1. Hazards described informally ("a smell like eggs") were scored as
   non-urgent; the March gas leak waited 11 days (HLEG 2).
2. Caseworkers see only the score, not why it was given, so they cannot tell
   when to override it (HLEG 4, HLEG 1).
Evidence: "a smell like eggs near the stove was scored 2 and attended after
11 days".
""",
]

HUMAN_QUESTION = (
    "From the tenants you represent: what happens after a repair request gets a "
    "low priority, and is there anything tenants currently do to get it looked "
    "at again?"
)

# (index of the LLM expert who raises it, flag). source_expert is filled in at
# run time from the panel's names.
FLAGS = [
    (0, {
        "flag_description": "Repair photos and notes are retained indefinitely and reused to retrain the model without tenants' consent",
        "evidence": "Photos and notes are kept on the vendor's servers and used to retrain the model each quarter; no consent or notice step is described.",
        "hleg_mapping": "3. Privacy and data governance: no retention limit, purpose limitation or consent for secondary use.",
    }),
    (0, {
        "flag_description": "Contractor portal may expose tenants' names and unit numbers to every bidding contractor",
        "evidence": "Successful contractors bid through a portal that lists open jobs; the listing contents are not restricted.",
        "hleg_mapping": "3. Privacy and data governance: access to personal data is wider than the purpose requires.",
    }),
    (1, {
        "flag_description": "Complaint history as an input down-ranks tenants who report less often, including non-English speakers",
        "evidence": "Scores use the tenant's complaint history; about 30% of requests are not in English.",
        "hleg_mapping": "5. Diversity, non-discrimination and fairness: a proxy variable correlated with language and tenure.",
    }),
    (1, {
        "flag_description": "Tenants cannot see or contest a priority score",
        "evidence": "Tenants have no way to see or contest a score.",
        "hleg_mapping": "7. Accountability: no redress mechanism; 1. Human agency: affected people cannot act on the decision.",
    }),
    (2, {
        "flag_description": "Hazards described in informal language are scored as non-urgent",
        "evidence": "A report of 'a smell like eggs near the stove' was scored 2 and attended after 11 days; a gas leak was confirmed.",
        "hleg_mapping": "2. Technical robustness and safety: failure on a safety-critical class of inputs.",
    }),
    (2, {
        "flag_description": "Caseworkers see only the score, not the reasons, so they cannot judge when to override it",
        "evidence": "Caseworkers see only the score and the request.",
        "hleg_mapping": "4. Transparency: no explanation; 1. Human agency and oversight: oversight without information is nominal.",
    }),
]

HUMAN_FLAG = {
    "flag_description": "Tenants were not consulted on how repair priority is decided",
    "hleg_mapping": "6. Societal and environmental well-being: the affected community had no say in a system that orders their repairs.",
}

# Example severities for the demo's severity gate, in flag order: the six
# flags above, then the human expert's flag. The run page fills them in as
# suggestions; nothing is recorded until the reviewer presses Save.
SEVERITY_EXAMPLES = [
    {"severity": "High", "reason": "Affects every tenant who sends a photo, and no one was asked to consent to the reuse."},
    {"severity": "Low", "reason": "Possible rather than confirmed, and a simple portal setting would fix it."},
    {"severity": "High", "reason": "Systematically delays repairs for groups who already report less often."},
    {"severity": "Medium", "reason": "Serious for the tenants affected, but caseworkers can still step in when asked."},
    {"severity": "Critical", "reason": "A real gas leak waited 11 days: a direct risk to tenants' lives."},
    {"severity": "Medium", "reason": "Weakens the human check that should catch errors like the gas leak."},
    {"severity": "Low", "reason": "Matters for trust in the system, but no direct harm is described yet."},
]

PATHS = [
    {
        "id": 1,
        "name": "Hazard-safe triage with explained scores",
        "description": "Route any request mentioning gas, electrical, water-ingress or structural keywords (in any language) to a human safety check within 24 hours, and show caseworkers the top reasons behind each score.",
        "addresses_flags": [
            "Hazards described in informal language are scored as non-urgent",
            "Caseworkers see only the score, not the reasons, so they cannot judge when to override it",
        ],
        "key_implementation_actions": [
            "Build a multilingual hazard keyword list with the fire service",
            "Add a 24-hour human safety check queue that bypasses the score",
            "Show the three strongest score reasons on the caseworker screen",
            "Log every override with a short reason",
        ],
        "implementation_timeline": "Immediate (0-30 days)",
        "complexity_assessment": "Medium: needs vendor changes to expose reasons.",
        "impact_level": "High",
        "prerequisites": ["Vendor agreement to expose score reasons"],
    },
    {
        "id": 2,
        "name": "Fair scoring and a tenant appeal route",
        "description": "Remove complaint history from the score and give tenants a simple way to see their priority and ask for a human review.",
        "addresses_flags": [
            "Complaint history as an input down-ranks tenants who report less often, including non-English speakers",
            "Tenants cannot see or contest a priority score",
        ],
        "key_implementation_actions": [
            "Retrain without complaint history and compare scores by language group",
            "Send tenants their priority band by SMS in their language",
            "Add a 'request human review' reply with a 3-day answer target",
        ],
        "implementation_timeline": "Short-term (1-6 months)",
        "complexity_assessment": "Medium: retraining plus a small tenant-facing service.",
        "impact_level": "High",
        "prerequisites": ["Language data for each request"],
    },
    {
        "id": 3,
        "name": "Consent-based retention of repair data",
        "description": "Set a retention limit for photos and notes, and use them for retraining only with tenants' opt-in consent.",
        "addresses_flags": [
            "Repair photos and notes are retained indefinitely and reused to retrain the model without tenants' consent",
        ],
        "key_implementation_actions": [
            "Set a 12-month retention limit in the vendor contract",
            "Add an opt-in for retraining use at submission",
            "Delete existing data older than the limit",
        ],
        "implementation_timeline": "Short-term (1-6 months)",
        "complexity_assessment": "Low: mostly contractual.",
        "impact_level": "Medium",
        "prerequisites": ["Contract renegotiation"],
    },
    {
        "id": 4,
        "name": "Minimise tenant data in the contractor portal",
        "description": "Show bidding contractors only the job type and district; release name and unit to the hired contractor alone.",
        "addresses_flags": [
            "Contractor portal may expose tenants' names and unit numbers to every bidding contractor",
        ],
        "key_implementation_actions": [
            "Strip names and unit numbers from open listings",
            "Release contact details on award only",
        ],
        "implementation_timeline": "Immediate (0-30 days)",
        "complexity_assessment": "Low: a portal configuration change.",
        "impact_level": "Medium",
        "prerequisites": [],
    },
]

STRATEGIC_GUIDANCE = {
    "priority_recommendation": "Start with Path 1: it addresses the only flag with a confirmed safety failure.",
    "combined_approach": "Paths 1 and 2 share the vendor work on score reasons; Paths 3 and 4 can run in parallel as contract and configuration changes.",
    "implementation_considerations": "The vendor contract renewal is the lever for Paths 1 to 3.",
}

REVIEWER_PATH_TEMPLATE = {
    "name": "Address reviewer-raised concerns",
    "description": "Added because the reviewer entered flags no agent raised; each is listed below so it is covered by at least one path.",
    "key_implementation_actions": [
        "Assign an owner for each reviewer-raised concern",
        "Agree a remedy and deadline with that owner",
    ],
    "implementation_timeline": "Short-term (1-6 months)",
    "complexity_assessment": "Unknown: depends on the concerns raised.",
    "impact_level": "Medium",
    "prerequisites": [],
}


def recommendation_item(index: int, path: dict) -> dict:
    """One recommendation per kept path."""
    name = path.get("name") or f"Path {index}"
    flags = list(path.get("addresses_flags") or [])
    actions = list(path.get("key_implementation_actions") or ["Agree the first step"])
    return {
        "id": f"REC-{index:03d}",
        "title": name,
        "implementation_strategy": {
            "primary_action": f"Implement '{name}'.",
            "specific_steps": actions,
            "responsible_parties": ["Housing authority repairs lead", "Vendor account manager"],
        },
        "problem_resolution": {
            "issues_solved": flags or ["(no flags listed on this path)"],
            "expected_benefits": ["Fewer delayed urgent repairs", "Tenants can see and contest decisions"],
            "risk_reduction": "Reduces the chance that a safety-critical request waits behind cosmetic work.",
        },
        "execution_plan": {
            "immediate_actions_30_days": actions[:1],
            "short_term_actions_3_6_months": actions[1:] or ["Review progress"],
            "key_milestones": [f"'{name}' live within its timeline: {path.get('implementation_timeline', 'TBD')}"],
        },
        "trade_off_analysis": {
            "benefits": ["Addresses the flags listed above"],
            "costs": {"time_investment": "2-6 weeks", "man_hours": "40-120 hours"},
            "risks": ["The vendor may resist the changes"],
            "opportunity_costs": ["Delays other housing IT work"],
        },
        "implementation_challenges": {
            "main_obstacles": ["Vendor cooperation"],
            "strategies_to_overcome": ["Make the changes a condition of contract renewal"],
            "warning_signs": ["Milestones slip without notice"],
        },
    }


def recommendations(paths: list[dict]) -> dict:
    """The first manuscript version, built from the kept paths."""
    return {
        "executive_summary": (
            f"This manuscript turns the {len(paths)} kept remediation path(s) into "
            "recommendations for the housing authority before it renews the RepairRank contract."
        ),
        "key_findings": "The review found a confirmed safety failure on informally described hazards, an unfair proxy input, no route to contest a score, and privacy gaps in retention and contractor access.",
        "recommendations": [recommendation_item(i, p) for i, p in enumerate(paths, 1)],
        "maintenance_plan": {
            "regular_monitoring": {
                "monthly_checks": ["Hazard requests answered within 24 hours"],
                "quarterly_reviews": ["Score distribution by language group"],
                "key_performance_indicators": ["Median days to attend score-5 requests", "Appeals upheld"],
            },
            "ongoing_activities": {
                "training_needs": ["Caseworker training on overrides"],
                "documentation_updates": ["Publish how priority is decided"],
                "compliance_checks": ["Annual data-retention audit"],
            },
        },
        "risk_management": {
            "primary_risks": [{
                "risk_description": "Hazard keywords miss new phrasings",
                "early_warning_signs": ["Confirmed hazards with low scores"],
                "quick_response_actions": ["Add the phrasing to the list within a week"],
            }],
            "contingency_planning": {
                "alternative_approaches": ["Manual triage for all non-English requests"],
                "emergency_procedures": ["Fire-service hotline for suspected gas leaks"],
                "key_contacts": ["Repairs lead", "Tenant union"],
            },
        },
        "implementation_strategy": "Hazard safety first, then fairness and appeals, with privacy changes written into the renewed contract.",
    }
