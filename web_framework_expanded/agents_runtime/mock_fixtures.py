"""Prewritten answers for demo runs (no model is called), and the demo's inputs.

They describe a fictional example case, so a demo record cannot be mistaken
for a real review. Everything here matches the real output schemas (checked
by tests/test_mock_e2e.py); the demo runner reads it at run time.

The Setup page's "Load demo" button fills in SCENARIO, DEMO_PANEL,
DEMO_DOCUMENTS and DEMO_REVIEWER. They are detailed enough to serve as a
template for a live run, too.
"""

from __future__ import annotations

SCENARIO_TITLE = "RepairRank: AI triage of public-housing repair requests (fictional example)"

SCENARIO = """\
Fictional example case.

The City Housing Authority manages 22,000 public-housing homes in a mid-sized
city and receives about 4,000 repair requests a month, by web portal, email
and phone. Since January it has used RepairRank, a model bought from the
vendor Larkmoor Analytics, to decide the order in which repairs are done.

How it works. RepairRank reads each request (the tenant's free text, up to six
photos, the unit's repair history and the tenant's complaint history) and gives
it a priority score from 1 (cosmetic) to 5 (urgent hazard). Requests may be
written in any language; about 30% are not in English and are
machine-translated before scoring. Phone requests are typed in by call-centre
staff.

How it is used. The score sends each job to the contractors' queue
automatically. Caseworkers see the request and the score, but not why the score
was given; to change a score they must open a separate override screen. In the
first quarter, caseworkers overrode 49 of 12,140 scores.

Data. Requests and photos are stored on the vendor's servers and used each
quarter to retrain the model. Contractors bid for jobs through a portal that
lists open jobs.

What happened. In March a tenant reported "a smell like eggs near the stove".
RepairRank scored it 2. A contractor attended after 11 days and confirmed a gas
leak. Tenants are not told their score and have no way to see or contest it.

Why now. The vendor contract comes up for renewal on 30 September. The
authority's board has asked for an ethics review first: is RepairRank fit to
keep using, and if so, on what conditions?
"""

# The panel the Setup page's "Load demo" button fills in: three LLM experts and
# one human expert, on the default model. Their order matches EXPERT_ANALYSES.
DEMO_PANEL = [
    {
        "type": "llm",
        "name": "Privacy and Data Protection Expert",
        "tool_description": (
            "Assesses privacy and data protection: what personal data is collected, how long it is "
            "kept, who sees it and what it is reused for. Consult on retention, consent, sharing "
            "with the vendor or contractors, and impact assessments."
        ),
        "responsibilities": """\
You review the system against privacy and data-protection requirements.

Apply:
- EU HLEG requirement 3 (privacy and data governance).
- GDPR principles: purpose limitation, data minimisation and storage limitation
  (Article 5), lawful basis (Article 6), transparency to the people concerned
  (Articles 13-14), and the data protection impact assessment (Article 35).

Check in particular:
- what data is collected (text, photos, metadata) and whether all of it is needed;
- how long it is kept, by whom, and whether it is reused for other purposes;
- who can see tenants' personal data, including contractors;
- whether tenants are told, and whether an impact assessment was completed
  before the system went live.""",
    },
    {
        "type": "llm",
        "name": "Fairness and Accountability Expert",
        "tool_description": (
            "Assesses fairness and accountability: which tenants are disadvantaged by the scores, "
            "whether inputs act as proxies for protected characteristics, and whether tenants can "
            "see, question or contest a score."
        ),
        "responsibilities": """\
You review the system for unequal treatment and for accountability.

Apply:
- EU HLEG requirements 5 (diversity, non-discrimination and fairness) and
  7 (accountability).
- Non-discrimination principles: indirect discrimination through proxy
  variables, and equal quality of service across groups.

Check in particular:
- inputs that may act as proxies for language, age, disability or tenure
  (for example, complaint history);
- whether error rates differ between groups, and whether anyone monitors them;
- whether affected tenants are told about the score and can contest it;
- who is accountable when a score is wrong: the authority, the vendor or the
  caseworker.""",
    },
    {
        "type": "llm",
        "name": "Safety and Oversight Expert",
        "tool_description": (
            "Assesses safety, technical robustness and human oversight: missed hazards, error "
            "rates, how the model was validated, and whether caseworkers can meaningfully check "
            "and override scores."
        ),
        "responsibilities": """\
You review the system for safety, technical robustness and human oversight.

Apply:
- EU HLEG requirements 2 (technical robustness and safety), 1 (human agency
  and oversight) and 4 (transparency).

Check in particular:
- which safety-critical requests the model can miss, and why;
- how the model was trained and validated, and on whose data;
- whether caseworkers see enough to judge a score, and how easy an override is;
- whether overrides and missed hazards are monitored and acted on.""",
    },
    {
        "type": "human",
        "name": "Tenant Representative",
        "tool_description": (
            "A representative of the tenants affected by the system. Consult on how tenants "
            "actually report repairs, what happens after a low score, and whether tenants were "
            "involved in decisions about the system."
        ),
        "role": (
            "Elected representative of the city's tenant union for eight years. Knows how tenants "
            "report repairs (many older tenants and recent migrants phone in), which homes are in "
            "the worst condition, and how tenants experience delays. Speaks for tenants, not for "
            "the housing authority or the vendor."
        ),
    },
]
DEMO_REVIEWER = "Demo Reviewer"

# The context packet the "Load demo" button fills in (section 2 of the Setup
# page), as pasted text blocks. All three documents are fictional.
DEMO_DOCUMENTS = [
    {
        "category": "policy_or_framework",
        "title": "Repairs policy and vendor contract (extracts)",
        "body": """\
Fictional document for the Auditloop demo.

PART A: REPAIRS POLICY (CHA-RP-4, revised last year)

A.1 Response times. The Authority will attend:
- Emergency repairs (risk to life or serious damage: gas leaks, carbon
  monoxide, exposed wiring, flooding, no heating for vulnerable tenants)
  within 24 hours.
- Urgent repairs within 5 working days.
- Routine repairs within 28 days.
The policy does not mention RepairRank or any automated scoring. It states
that "a trained officer will assess each request".

A.2 Vulnerable tenants. Tenants registered as vulnerable (elderly, disabled,
households with children under 5) must have heating and safety repairs treated
as emergencies. About 3,100 of 22,000 tenants are registered. RepairRank does
not receive the vulnerability register.

A.3 Complaints and appeals. A tenant may complain about a repair decision
through the Authority's two-stage complaints procedure (10 working days per
stage), and then to the Housing Ombudsman. The procedure covers "decisions of
officers"; it does not say whether an automated score is such a decision.

A.4 Language access. The Authority "will communicate with tenants in their
preferred language where reasonably practicable". Interpreting is available by
phone; written translation is available on request.

PART B: REPAIRRANK SERVICES AGREEMENT (extract)

B.1 Term. Initial term of 12 months from 1 January; renewal decision due by
30 September, for a further 3 years.

B.2 Performance. The Supplier warrants an overall recall of at least 0.80 for
priority-5 hazards, measured on the Supplier's hold-out set. The Authority has
no right to an independent evaluation.

B.3 Data. The Authority grants the Supplier a licence to use request data,
including photos, "to train and improve the Services and the Supplier's other
products". Data is retained for 5 years after the end of the agreement.

B.4 Explanations. The Supplier is not required to provide reasons for
individual scores. Reasons "may be offered as a paid add-on".

B.5 Liability. The Supplier's liability for any claim arising from a score is
capped at the annual fee (180,000). The Authority remains responsible for
repair decisions.

B.6 Monitoring. The Supplier provides a quarterly dashboard: volume, average
score and overall recall. Results by language or by tenant group are not
included.

PART C: INTERNAL FIGURES (operations report, first quarter)

- Requests scored: 12,140. Caseworker overrides: 49 (0.4%).
- Emergency faults found on attendance that had been scored 1-3: 37. Of these,
  21 were in requests not written in English.
- Average time to attend a priority-5 request: 19 hours. For the 37 faults
  above: 6.5 days.""",
    },
    {
        "category": "technical_artifact",
        "title": "RepairRank model card (vendor document, extract)",
        "body": """\
Fictional document for the Auditloop demo. Not a real product.

Vendor: Larkmoor Analytics Ltd. Customer: City Housing Authority.
Model version 2.3, deployed 8 January, retrained quarterly.

1. Intended use. RepairRank gives each public-housing repair request a priority
score from 1 (cosmetic) to 5 (urgent hazard), as decision support for
caseworkers. The vendor's terms state that "final prioritisation remains the
responsibility of the customer". The Authority's configuration, however, sends
requests to the contractor queue in score order automatically; caseworkers can
override a score, but must open a separate screen to do so.

2. Inputs.
- Request free text: tenant portal, phone (typed by call-centre staff), email;
  any language.
- Photos: tenant portal, up to 6 per request; EXIF location is kept.
- Unit history: age of boiler, last inspection date.
- Complaint history: number of requests by the same tenant in the last 24
  months. Tenants with more than 8 requests receive a "frequent requester"
  adjustment of -0.6 on the final score, described as "noise reduction for
  duplicate reports". It is applied before the safety-keyword rule.

3. Training data. 61,000 historical tickets from three other housing
providers, 2018-2021. 97% are in English; tickets in other languages were
machine-translated to English before training and scoring. Labels are the
priority codes staff assigned at the time, not the severity found on
attendance. The Authority's own requests have been added at each quarterly
retraining since January (about 12,000 so far).

4. Safety-keyword rule. A request is raised to at least 4 if it contains "gas",
"carbon monoxide", "CO alarm", "sparking", "flood" or "ceiling collapse". The
rule runs on the machine-translated English text. Descriptions of a smell
("smells like eggs", "rotten smell", "strange odour") are not on the list.

5. Validation (vendor hold-out set, 6,100 requests). Recall for true
priority-5 hazards:
- English, written by staff (41% of the set): 0.94
- English, written by tenants (37%): 0.81
- Non-English, machine-translated (22%): 0.63
- Phone requests typed by staff: not separately evaluated
Overall recall: 0.84. The contract threshold is 0.80 overall; there is no
threshold per group.

6. Known limitations (as stated by the vendor). Informal descriptions of
hazards are under-scored. Performance on non-English requests depends on
translation quality. The model has not been evaluated on the Authority's own
tenants. Scores are not explained; the model returns a number only.

7. Data retention. Request text and photos are stored on the vendor's cloud
for 5 years and used for retraining and "product improvement across
customers". Deletion on request is "supported where technically feasible".""",
    },
    {
        "category": "stakeholder_context",
        "title": "Stakeholder interview notes (summaries)",
        "body": """\
Fictional document for the Auditloop demo. Names are invented.

1. Caseworker team lead (9 years at the Authority)
- "We were told the score is advice, but the queue is built from it. With
  4,000 requests a month nobody has time to open the override screen."
- Caseworkers see the score, not the reasons. "If it says 2, you assume the
  system saw something you didn't."
- Training on RepairRank was a single 45-minute webinar run by the vendor.
- She has never been told the model's error rates by language.
- Overrides are logged, but nobody reviews them.

2. Tenant union representative
- Many older tenants and recent migrants phone in. Call-centre staff type a
  short summary, often in English, sometimes leaving out details such as
  "my child has asthma".
- Tenants who report often are "the ones with the worst flats". He has heard
  from staff that frequent reporters "get pushed down", but cannot confirm how.
- Nobody he knows has complained about a score: "you can't complain about
  something you can't see".
- The union was not consulted before RepairRank was introduced.

3. Contractor (gas and heating firm)
- Jobs arrive through the portal with the score and the tenant's text,
  sometimes the photos. Photos sometimes show children and documents on
  tables.
- In March they attended the "smell like eggs" job on day 11. "Rotten eggs is
  the classic description of a gas leak. Any of my engineers would have gone
  the same day."
- Since then the firm phones the tenant back for any "smell" job, whatever the
  score. This is informal and not recorded by the Authority.

4. The Authority's data protection officer
- A data protection impact assessment was drafted in December but not
  finalised before go-live.
- She was not aware that photos are used to train the vendor's other products.
- EXIF location data in photos was not considered.

5. Head of housing services
- RepairRank was bought to cut a backlog of 2,600 open requests; the backlog
  is now 1,900.
- "The board likes the dashboard. Overall recall is above contract."
- She would consider adding the vulnerability register as an input "if the
  vendor agrees".
- Renewal must be decided by 30 September.""",
    },
]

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
## Privacy and data protection
1. Retention and reuse. Requests and photos are kept by the vendor and used to
   retrain the model each quarter. The contract (B.3) also licenses them for
   "the Supplier's other products" and keeps them for 5 years after the
   agreement ends, and photos keep their EXIF location (model card, 2). No
   consent or notice step is described, and the impact assessment was never
   finalised (interview notes, 4) (HLEG 3).
2. Contractor access. The portal lists open jobs with the tenant's text and
   sometimes photos, which can show children and documents (interview notes,
   3). Every bidding contractor sees them, not only the one hired (HLEG 3).
Evidence: "Requests and photos are stored on the vendor's servers and used
each quarter to retrain the model." (scenario)
""",
    """\
## Fairness and accountability
1. Complaint history. Tenants with more than 8 requests in 24 months lose 0.6
   points before the safety-keyword rule is applied (model card, 2), and those
   who report most often tend to live in the worst homes (interview notes, 2).
   Recall for true priority-5 hazards falls from 0.94 for staff-written English
   to 0.63 for machine-translated requests (model card, 5) (HLEG 5).
2. Contestability. Tenants are not told their score; the complaints procedure
   covers only "decisions of officers" (policy A.3); and the vendor's liability
   is capped at the annual fee (contract B.5). No one is clearly accountable
   for a wrong score (HLEG 7, HLEG 1).
Evidence: "Tenants are not told their score and have no way to see or contest
it." (scenario)
""",
    """\
## Safety, robustness and human oversight
1. Missed hazards. The safety-keyword rule runs on the translated text and does
   not cover descriptions of smells (model card, 4). The March gas leak ("a
   smell like eggs near the stove") was scored 2 and attended after 11 days,
   and 37 emergency faults scored 1-3 were found on attendance in the first
   quarter, 21 of them in non-English requests (policy, Part C) (HLEG 2).
2. Nominal oversight. Scores go to the contractor queue automatically;
   caseworkers see no reasons and must open a separate screen to override.
   They overrode 0.4% of scores, and no one reviews the overrides (interview
   notes, 1) (HLEG 4, HLEG 1).
Evidence: "RepairRank scored it 2. A contractor attended after 11 days and
confirmed a gas leak." (scenario)
""",
]

HUMAN_QUESTION = (
    "From the tenants you represent: what happens after a repair request gets a "
    "low priority, and is there anything tenants currently do to get it looked "
    "at again?"
)

# (index of the LLM expert who raises it, flag). source_expert is filled in at
# run time from the panel's names. The flag descriptions must match the
# addresses_flags lists in PATHS word for word.
FLAGS = [
    (0, {
        "flag_description": "Repair photos and notes are retained indefinitely and reused to retrain the model without tenants' consent",
        "evidence": "Requests and photos are stored on the vendor's servers and used each quarter to retrain the model; the contract also licenses them for the vendor's other products, and no consent or notice step is described.",
        "hleg_mapping": "3. Privacy and data governance: no retention limit, purpose limitation or consent for secondary use.",
    }),
    (0, {
        "flag_description": "Contractor portal may expose tenants' names and unit numbers to every bidding contractor",
        "evidence": "Contractors bid through a portal that lists open jobs with the tenant's text and sometimes photos; what the listings show is not restricted.",
        "hleg_mapping": "3. Privacy and data governance: access to personal data is wider than the purpose requires.",
    }),
    (1, {
        "flag_description": "Complaint history as an input down-ranks tenants who report less often, including non-English speakers",
        "evidence": "Tenants with more than 8 requests in 24 months lose 0.6 points; about 30% of requests are machine-translated, and recall on them is 0.63 against 0.94 for staff-written English.",
        "hleg_mapping": "5. Diversity, non-discrimination and fairness: a proxy variable correlated with language and tenure.",
    }),
    (1, {
        "flag_description": "Tenants cannot see or contest a priority score",
        "evidence": "Tenants are not told their score and have no way to see or contest it; the complaints procedure covers only decisions of officers.",
        "hleg_mapping": "7. Accountability: no redress mechanism; 1. Human agency: affected people cannot act on the decision.",
    }),
    (2, {
        "flag_description": "Hazards described in informal language are scored as non-urgent",
        "evidence": "'A smell like eggs near the stove' was scored 2 and attended after 11 days; a gas leak was confirmed. The safety-keyword rule does not cover smells.",
        "hleg_mapping": "2. Technical robustness and safety: failure on a safety-critical class of inputs.",
    }),
    (2, {
        "flag_description": "Caseworkers see only the score, not the reasons, so they cannot judge when to override it",
        "evidence": "Caseworkers see the request and the score but not the reasons; 49 of 12,140 scores were overridden in the first quarter.",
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
    {"severity": "High", "reason": "Every tenant's photos are reused, even for the vendor's other products, and no one was asked to consent."},
    {"severity": "Low", "reason": "Possible rather than confirmed, and hiding names in the listings would fix it quickly."},
    {"severity": "High", "reason": "Recall drops to 0.63 for translated requests, so the groups who report least wait longest."},
    {"severity": "Medium", "reason": "Serious for the tenants affected, but the complaints route could be extended to scores."},
    {"severity": "Critical", "reason": "A real gas leak waited 11 days: a direct risk to tenants' lives."},
    {"severity": "Medium", "reason": "Oversight exists on paper only: 0.4% of scores were overridden, and no one reviews why."},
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
    "implementation_considerations": "The vendor contract renewal on 30 September is the lever for Paths 1 to 3.",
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
            "recommendations for the housing authority before it renews the RepairRank contract on 30 September."
        ),
        "key_findings": "The review found a confirmed safety failure on informally described hazards, an unfair proxy input that also hurts translated requests, no route to contest a score, and privacy gaps in retention, reuse and contractor access.",
        "recommendations": [recommendation_item(i, p) for i, p in enumerate(paths, 1)],
        "maintenance_plan": {
            "regular_monitoring": {
                "monthly_checks": ["Hazard requests answered within 24 hours"],
                "quarterly_reviews": ["Recall and score distribution by language group"],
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
