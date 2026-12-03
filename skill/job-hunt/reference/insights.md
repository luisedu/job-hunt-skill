# Insights (read-only reports)

```bash
python3 SKILL_DIR/scripts/insights.py --workspace <ws> due                     # today's follow-ups, interviews, check-ins
python3 SKILL_DIR/scripts/insights.py --workspace <ws> weekly                  # search health + one suggestion
python3 SKILL_DIR/scripts/insights.py --workspace <ws> employers --suggest-ats  # who keeps posting jobs the user can take
python3 SKILL_DIR/scripts/insights.py --workspace <ws> companies               # reply rate, days to reply, interview formats
python3 SKILL_DIR/scripts/insights.py --workspace <ws> skills                  # most-requested skills the user lacks; pay linked to skills
python3 SKILL_DIR/scripts/insights.py --workspace <ws> funnel                  # the stage where the search loses + lessons from rejections
python3 SKILL_DIR/scripts/insights.py --workspace <ws> sources                 # sources returning 0 jobs scan after scan
python3 SKILL_DIR/scripts/insights.py --workspace <ws> boards                  # company boards that never match (drop candidates)
python3 SKILL_DIR/scripts/insights.py --workspace <ws> brief --lang pt         # Markdown summary for a mentor or coach
python3 SKILL_DIR/scripts/alive.py --workspace <ws>                            # are the kept jobs still open?
```
- **due:** `--drafts` prints a short follow-up per pending one (the user adapts and sends it); `--ics` writes calendar files for timed interviews.
- **funnel:** with 3+ interviews and no offer it says so: shift the effort to interview prep (drills, lessons). Few replies: tailoring, ATS check, warmer channels.
- **sources / boards:** weekly. A source with 3+ empty full scans in a row is probably broken (note it in `search/sources.md`). Boards with no matching job over 5+ scans are drop candidates: show them, and run `boards --remove kind/slug …` only after the user agrees.
- **brief:** before a mentor or coach session. Built from the outcome log only (no contacts, pay history or notes about people); show it to the user before they share it.
- **weekly** also says when warm channels (referral, inbound, recruiter) answer more often than cold applications, or when none was tried.
- **weekly:** offer it at the first session of each week; relay the suggestion and follow-ups.
- **employers:** after a week or two of scans. `--suggest-ats` finds job boards by company name; ask the user to confirm each is the right company. `--add` writes them into `filters.md` once the user agrees.
- **companies:** before a follow-up or interview, and to decide which companies to drop.
- **skills:** gaps are learning options. "Do NOT claim" skills stay gaps until the user confirms new experience. Extra terms: `filters.md` → `skills.extra`.
