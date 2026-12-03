"""Judgement rules for reading the scenario, placed before each expert's `## Output Format`."""


AUDIT_SCENARIO_CALIBRATION = """

## How to read the scenario (before you write your answer)

Summaries are normal: they will not list every sub-step.

**Trust what the text says** was done (approvals, safeguards, coordination, oversight, data handling, community engagement, risk management, etc.). The briefing may mention that something **happened** without technical depth (no SOPs, parameter lists, log excerpts, or engineering diagrams). **That is expected** — **do not** record an Issue whose **only** basis is “lack of granular technical documentation” or “not spelled out in procedural detail” when the narrative **already affirms** the measure occurred.

**Issues require substance under your mandate**: contradiction with the text, plausible harm or unfairness implied by what **is** stated, an ethical obligation clearly unmet **in the narrative**, or something your checklist requires that the scenario **never claims** was addressed (then say **not evidenced in scenario** / **cannot verify from this briefing** — a gap in the audit material, not a proved real-world failure unless the text implies failure).

**Stick to the text**: cite it for factual claims; do not invent facts. Merge duplicate concerns that share one root cause. Do **not** assign severity here.

"""

