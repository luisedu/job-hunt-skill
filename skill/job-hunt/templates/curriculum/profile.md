# Candidate profile: facts allowed in CVs, letters and answers

Source: _(CV file + extraction date, filled by Claude)_
Refresh whenever a newer CV lands in `curriculum/` (see SKILL.md → Curriculum updates).

## Identity
- {{name}}. {{homeCity}}, {{homeCountry}}.
- Contact: _(from CV)_
- Languages: {{languages}}

## Headline
{{headline}}

## Experience
_(one block per role: company, title, dates, location/remote, 2–4 factual bullets)_

## Education

## Skills

## Publications / projects

## References (keep in CVs only with each referee's consent)
_For each referee, note the consent: "agreed YYYY-MM-DD". Without it, the CV says "References available on request"._

## Confirmed in conversation (usable)
_(facts the candidate confirmed that are not in the CV: metrics, tools, stories)_

## Confidential (never in documents or answers)
_(employer internals the candidate shared for context only: hardware, client names, internal figures. One per bullet; quote exact strings, e.g. `- "4.2 TOPS" (say only: 8 MB of memory)`. Everything in quotes counts as confidential, so write the safe wording without quotes. `ats_check.py` fails a document that contains them.)_

## Claim wording
_(how strongly a topic may be claimed, one per bullet as `topic: verb`, e.g. `backend: helped`, `image models: led`. Levels: helped/contributed < built/developed < led/owned. `ats_check.py` warns when a document uses a stronger verb near the topic.)_

## Do NOT claim
_(tools or experience the candidate does not have; keeps documents and answers honest)_
