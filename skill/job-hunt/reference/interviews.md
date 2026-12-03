# Interviews

- **AI-scored or async interviews** (audio bots, one-way video): follow the workspace's `interview/ai-interviews.md`. Offer a mock first: ask the likely questions one at a time and score each answer against its rules.
- **`interview/stories.md`:** reusable stories and a numbers bank (confirmed baseline → result figures; interviewers, and especially bots, ask for comparisons). Every fact and number comes from the user; record what they confirm in `profile.md` → "Confirmed in conversation".
- **Timed drill:** `drill.py --workspace <ws> pick` gives questions mapped to stories; the user answers out loud (or types the transcript); `drill.py time --text -` checks length (target 60-90 s), fillers, repeats, a number and a result at the end. Use it whenever `insights.py funnel` says the search loses at interviews.
- **Times:** log interviews with `--data '{"scheduled": "2026-07-01T15:00", "tz": "Europe/Dublin"}'` (the company's zone). `insights.py due` shows the time in both zones; `--ics` writes a calendar file with a 30-minute reminder. Always confirm the zone with the company.
- **After a rejection:** log `stage rejected` with `data.lesson` (and `data.feedback` when they gave some); `funnel` and `brief` collect them.
- **Company prep:** create `interview/<company>.md` from `templates/interview/_company-template.md`: company facts with sources, role → evidence map, gaps and honest answers, questions to ask, pay plan.
- Before an interview, `insights.py companies --company X` shows the company's track record and known interview formats.
