# Changelog

## Unreleased

### Added
- Eligibility reads visa sponsorship wording: each job gets `visa` = `offered` / `not offered` (missing when the posting doesn't say). "Offered" turns a work-rights `no` into `relocation`, never a US payroll or clearance `no`; "not offered" adds a reason. Useful for people willing to move only with a sponsored visa (e.g. EU citizens and UK jobs).

### Fixed
- `alive.py` no longer reports a job aggregator's page (Himalayas, Jobicy, RemoteOK, We Work Remotely, Working Nomads, Jobgether, FreeHire, Remotive) as proof the job is open: aggregators keep closed jobs up with refreshed dates, so these links are `unknown` until confirmed on the employer's careers page. A 404 still means closed, and a link that redirects to the employer's own board is judged normally. SKILL.md: confirm the job is open before tailoring.
- `filter.py --raw` from another workspace now writes `results-DATE.json` to the `--workspace` folder, not next to the raw file, so refiltering one scan with a second set of rules no longer overwrites the first workspace's results.
- `ats_check.py`: a term named at the head of a "Do NOT claim" bullet now wins over any other mention in `profile.md`. Before, a note such as "keep X out of this CV" made X show up as "missing but true, add it".

- `filter.py`: optional `pay.floorByContract` sets a different monthly floor per detected contract type (for example a higher floor for contractor/PJ jobs, which carry no paid leave or benefits). Falls back to `pay.floorMonthly`.
- `netpay.py`: `--contract` only accepts known contract types; an unknown name (e.g. `pj` instead of `pj_local`) now fails with the list of choices instead of printing nothing and exiting 0.
- **Fix, locations in your country:** a remote job whose location is your country code ("Remote (BR)"), a city from FreeHire's country-of-residence search ("São Carlos, SP", now tagged "(BR)"), or a bare "Remote job" is no longer excluded as "restricted to …".
- **Fix, contract length:** "Duration: 3–4 weeks" (a bare "Duration:" label and ranges) is now read, so `contract.minMonths` catches such short gigs.
- **Fix, `freehire` source:** reads the pay FreeHire extracts (`enrichment.salary_*`, or `salary`), so the pay floor applies to its jobs.
- **New sources: `freehire` and `jobgether`** (on by default). FreeHire: open-source search over company job boards, remote jobs open worldwide and in your country of residence. Jobgether: its search API for AI agents, with `"jobgether": {"locations": [...]}` in `filters.md`.
- **Eligibility, hidden fences:** US-style benefits (medical/dental/vision insurance, disability, HSA, health-insurance premiums) add a "often US hires only" reason and drop a worldwide job to `likely`; "our office in <city>" adds a reason to check. Both are notes, never an exclusion.
- **Fix, `insights.py due`:** only a job's newest booking counts. A moved or cancelled interview (an older `data.scheduled`) no longer shows as upcoming, and a later event with `data.done` or `data.cancelled` clears it.

## 0.4.0 (2026-12-03)
- **Honesty guard** in `ats_check.py` (section 0, and `--guard-only` for letters and answers): fails a document that contains a `Confidential` or `Do NOT claim` term from `profile.md`, and warns when a verb is stronger than the profile's `Claim wording` allows ("owned the backend" when the agreed wording is "helped"). New `Confidential` and `Claim wording` sections in the profile template.
- **`insights.py funnel`:** the stage where the search loses (replies, screening calls, interviews) with a plain verdict, plus lessons and reason codes from rejections. `weekly` repeats the verdict when there is one.
- **`drill.py`:** timed answer practice. `pick` maps questions to `interview/stories.md`; `time` checks a transcript for length (60-90 s), fillers, repeated phrases, a number and a result at the end.
- **Interview times:** `stage` events take `data.scheduled` with a time and `data.tz`; `insights.py due` shows each interview in the user's and the company's time zones, and `--ics` writes a calendar file with a reminder.
- **Follow-up drafts:** `insights.py due --drafts` prints a short follow-up per pending application for the user to adapt and send.
- **Source and board health:** `scan.py` records jobs per source and per company board in `search/scans/health.jsonl`. `insights.py sources` flags sources empty for 3+ full scans in a row; `insights.py boards` lists boards with no matching job (drop candidates) and `--remove` takes them out after the user agrees.
- **`alive.py`:** checks that kept jobs are still open (404/410, "no longer accepting" pages, redirects to the board's front page) before they are reported.
- **Filters:** `video required` flag; `contract.minMonths` drops contracts shorter than the user's minimum (reason code `contract_too_short`); `talentPoolsJoined` flags jobs from staffing platforms the user already joined.
- **`insights.py brief [--lang en|pt]`:** a Markdown summary for a mentor or coach (volume, funnel, drop reasons, applications table, replies by channel), from the outcome log only.
- **Channels:** `weekly` says when warm channels (referral, inbound, recruiter) answer more often than cold applications, or when none was tried.
- **`tools/release.py`** (maintainers): bumps the version in the plugin files and dates the CHANGELOG; prints the tag and release commands without running them.
- **More company job boards:** `atsBoards` now also reads SmartRecruiters, Breezy and Recruitee (public JSON APIs). `--probe-ats` checks them too. Board slugs are validated before they become part of a URL (Breezy and Recruitee put the slug in the host name).
- **New source `fourdayweek`** (4dayweek.io public API v2, on by default): remote jobs of the last 60 days per query. The site asks for a link back.
- **Fix:** a partial scan (`scan.py --only …`) is saved as `raw-<date>-<time>-only.json` and never replaces the day's full scan.
- **New source `workablejobs`** (jobs.workable.com, off by default): one search across every Workable employer, remote jobs only. Undocumented JSON behind the public site; robots.txt allows it and its terms have no automation clause (checked 2026-12).

## 0.3.1 (2026-12-03)
- **Career story (optional):** the first run offers to read the user's career story in their own words. Facts the CV misses go to `profile.md` after the user confirms conflicts and confidential items; pay history stays private in `interview/salary.md`; new interview stories and CV/LinkedIn lines are drafted for approval.

## 0.3.0 (2026-12-01)
- **Discover companies** (`discover.py`): site-restricted searches for Greenhouse, Ashby, Lever and Workable with a time filter, run by the user or the assistant's web-search tool (never scraped). Job links found are turned into company boards, checked through the public APIs (live? how many jobs in the target role?) and added to `atsBoards` with `--add` after the user agrees.
- **EU-hosted boards:** Greenhouse EU links map to the main Greenhouse API; Lever EU boards are a new `atsBoards` key, `lever_eu` (api.eu.lever.co).
- **Filter:** the role check is now a shared helper (`role_patterns`, `irrelevant_reason`) used by the filter and by `discover.py`.
- **Filter, vague titles:** a title with a field word and only a vague role word (e.g. "Visual Merchandising Specialist") is dropped when its full description has none of the field terms. Engineer, scientist and developer titles are not affected.

## 0.2.4 (2026-11-26)
- **Filter, pay in the text:** when a job has no salary field, pay stated after a pay word in the posting (e.g. "Compensation $15-$25", "Salary: USD 120,000 – 150,000 per year") now counts for the pay floor and net estimate. Budgets and stipends next to "salary" are ignored.
- **Filter, location:** "hiring for someone in <country>" in the posting text is a restriction, like "must be located in".
- **Docs:** Portuguese (Brazil) README, `README.pt-BR.md`, with a language switch at the top of both READMEs.

## 0.2.3 (2026-11-25)
Beta readiness, from a clean install of the plugin and a live first run.
- **Plugin installs:** the workspace `CLAUDE.md` names the installed skill instead of its versioned cache folder, which changes on every `/plugin update`.
- **ATS check on a URL:** script, style, navigation and footer blocks are dropped before reading, so page CSS no longer shows up as keywords or screening topics; the report notes that a saved posting text gives exact results.
- **Scan:** the company-boards source is skipped while `atsBoards` is empty, instead of a false "0 jobs" warning.
- **Wording:** `offers.py` says "local-employee gross" (not the Brazil-only "CLT"); posting-text restrictions are grouped in the exclusion summary.
- **README:** beta status and known limitations. **GitHub:** issue templates for broken sources, country net-pay modules and bugs, each with a public-data warning.

## 0.2.2 (2026-11-25)
- **Security:**
  - The Remote Rocketship API key never follows a redirect (urllib would have copied it to the new host).
  - The company check and `ats_check --posting URL` only fetch public hosts, check every redirect hop and pin it to the checked address; `--domain` goes through the same host check.
  - Job links from boards keep only http(s); downloads are capped at 20 MB.
  - Workspace files and folders are owner-only (0700/0600); caches, scans, results and `filters.md` edits are written atomically.
  - `redact` no longer keeps a backup with the erased data, and removes old ones.
  - New `render_pdf.py` refuses HTML that loads remote resources and puts PDFs in a safe company-slug folder; SKILL.md says to HTML-escape filled values.
  - CI actions are pinned to commits, with a read-only token.
- **Wrong results fixed:**
  - A bare "Remote" location no longer excludes a job (it's treated as unstated).
  - Remote-only workspaces now exclude hybrid jobs outside `hybridOkCities` (they slipped through when the city was in `allowed`).
  - "Must be located in a time zone…" with no country is a flag, not an exclusion.
  - "Works for us" no longer reads as the USA.
  - Salary text: "50-60k", "4.000" and yearly ranges with dots now parse correctly; day and week rates are recognised.
  - ATS check: "bonus" or "preferred" inside a sentence no longer turns every requirement into "nice to have".
  - "Already applied" and duplicate grouping no longer confuse "The X" with "The Y".
  - `offers.py` handles day and week rates and rejects unknown periods.
- **Usefulness:**
  - An invalid timezone warns instead of crashing, and `init` rejects it up front.
  - `scan.py --only` rejects unknown source names.
  - `stage followed_up` stops `due` repeating the same follow-up for 7 days.
  - Clean errors for missing poppler tools, unreadable posting URLs, bad `--data` JSON, and an apply event with no matching scanned posting.
  - The workspace `CLAUDE.md` holds the real skill path.
- **Less verbose:**
  - The workspace `CLAUDE.md` is a short pointer to the skill (about 1,000 fewer tokens every session).
  - Duplicated rules removed from `memory.md`, `sources.md`, the outcomes README and the reference docs.
  - `filter.py` groups "restricted to …" exclusions and drops repeated flags; small-sample notes print once per report.
- **Docs:** correct plugin install commands; the `answers.json` schema lists the `person` fields.

## 0.2.1 (2026-11-25)
- **Source terms:** Gupy's candidate terms forbid aggregating postings. The source is no longer recommended, stays off by default and warns on every scan if enabled. PerfectRole: terms not found, so check them before enabling.
- **Policy wording:** net pay is an AI-assisted estimate from a fixed formula; the tax regime and what to report are for an accountant; eligibility reads the posting, not legal advice; company verdicts are private signals, never published.
- **README:** "Disclaimer and acceptable use" (for job seekers, not for screening candidates).
- **Security (sharp-edges review):**
  - The company check only trusts domains whose name matches the company, never local or IP hosts, and keys its cache by domain.
  - `init --force` backs files up first; the workspace `.gitignore` always denies everything.
  - `redact` is value-only, backed up, atomic and covers saved postings; `export` drops free text.
  - Exchange-rate fallback warns; invalid `fit` regexes match literally; results never overwrite the input; source errors are reported; a small same-day scan no longer replaces a good one; control and bidi characters are stripped from untrusted text; saved postings are labelled untrusted.
- **CI:** bandit security lint, with the known items documented in `.bandit.yml`.

## 0.2.0 (2026-11-25)
- **Install as a plugin:** `.claude-plugin/` manifest and marketplace.
- **Sources:** companies' own job boards (Greenhouse, Ashby, Lever, Workable) with `--probe-ats`; PerfectRole (sitemaps + JSON-LD, robots-compliant); HN "Who is hiring" thread found automatically; Remotive cached and capped at 4 requests a day (their terms).
- **Filter:** `excludedRoles`; `pay.unlisted` (flag/keep/hide); `pay.floorBasis` (gross/net); salary read from the posting text in the home currency (R$, €, £); Portuguese/Spanish seniority words and "(Remote)" variants in deduplication.
- **Eligibility:** residence vs right to work, EU free movement, contract type, time-zone overlap.
- **Net pay:** country modules (Brazil 2026: CLT, PJ, export of services, dividend rules), flat rates elsewhere.
- **Company check:** domain age, mail, website, job board, recruiter email, LEI, CNPJ, with an explainable trust score.
- **ATS check:** parsing, keyword buckets (only true terms to add), title match, screening topics.
- **Insights:** `due`, `weekly`, `employers`, `companies`, `skills`; offer comparison with currency risk.
- **Outcome log:** events, posting snapshots, calibration, retention check-ins, `redact`, anonymised `export`.
- **Security and privacy:** API key only in an HTTP header, hardened curl, an untrusted-text rule, referee consent, an accurate privacy section.
- **SKILL.md** slimmed to the core steps; details moved to `reference/` (loaded on demand).
- CI: tests on 3.11/3.13 plus `ruff` (pyflakes errors).

## 0.1.0
- Initial release: multi-board scan, ghost/location/pay/scam filter, honest CV and letter tailoring, tracker and follow-ups.
