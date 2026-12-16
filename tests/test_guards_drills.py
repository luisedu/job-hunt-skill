"""Offline tests: honesty guard, funnel, interview times, follow-up drafts, source/board health, brief, channels,
video and contract-length flags, joined talent pools, drill timing, alive check, release script.
Run: python3 -m unittest discover -s tests -v
"""
import datetime as dt, json, os, shutil, subprocess, sys, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "skill", "job-hunt", "scripts")
sys.path.insert(0, SCRIPTS)
os.environ["JOB_HUNT_OFFLINE"] = "1"
import alive  # noqa: E402
import ats_check as A  # noqa: E402
import config  # noqa: E402
import drill  # noqa: E402
import filter as F  # noqa: E402
import insights as I  # noqa: E402
import scan  # noqa: E402
from outcomes import Log, log_scan  # noqa: E402

TODAY = dt.date(2026, 6, 30)


class Base(unittest.TestCase):
    def setUp(self):
        self.ws = tempfile.mkdtemp(prefix="jh-gd-")
        subprocess.run([sys.executable, os.path.join(SCRIPTS, "init_workspace.py"), "--workspace", self.ws,
                        "--answers", os.path.join(ROOT, "examples", "answers-frontend-portugal.json")], check=True, capture_output=True)
        self.cfg = config.load_config(self.ws)

    def tearDown(self):
        shutil.rmtree(self.ws)

    def write(self, rel, text):
        p = os.path.join(self.ws, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text)


class Guard(Base):
    PROFILE = ("# Profile\n## Skills\nPython\n## Confidential\n- Chip throughput figure: \"4.2 TOPS\"\n- Project Falcon (client name)\n"
               "## Claim wording\n- backend: helped\n- image models: led\n"
               "## Do NOT claim\n- Kubernetes (never used; say \"I know what it solves\")\n")

    def test_confidential_dnc_and_wording(self):
        self.write("curriculum/profile.md", self.PROFILE)
        text = ("Built detectors for Project Falcon at 4.2 TOPS. Deployed with Kubernetes.\n"
                "Owned the backend and the API. Led the image models team. Helped with the backend migration.")
        g = A.guard(text, self.ws)
        fails = " ".join(m for lvl, m in g if lvl == "fail")
        warns = [m for lvl, m in g if lvl == "warn"]
        self.assertIn("4.2 TOPS", fails)
        self.assertIn("Project Falcon", fails)
        self.assertIn("Kubernetes", fails)
        self.assertNotIn("I know what it solves", fails)          # quotes in Do NOT claim are answers, not terms
        self.assertEqual(len(warns), 1)                            # "Owned the backend"; "Led the image models" is allowed
        self.assertIn("Owned", warns[0])

    def test_clean_document_and_no_profile(self):
        self.write("curriculum/profile.md", self.PROFILE)
        self.assertEqual(A.guard("Python engineer. Helped with the backend.", self.ws), [])
        self.assertEqual(A.guard("anything", None), [])


class Funnel(Base):
    def test_interview_stage_loss_and_lessons(self):
        rows = []
        for i in range(6):
            rows.append({"date": "2026-06-01", "event": "stage", "job": f"c{i}/eng", "company": f"C{i}", "value": "submitted", "data": {"channel": "board"}})
        for i in range(3):
            rows += [{"date": "2026-06-05", "event": "stage", "job": f"c{i}/eng", "company": f"C{i}", "value": "interview"},
                     {"date": "2026-06-10", "event": "stage", "job": f"c{i}/eng", "company": f"C{i}", "value": "rejected",
                      "reason": ["work_style_signal"], "data": {"lesson": "show hands-on appetite early"}}]
        Log(self.ws).append(rows)
        f = I.funnel(self.ws)
        self.assertEqual(f["reached"]["submitted"], 6)
        self.assertEqual(f["reached"]["interview"], 3)
        self.assertTrue(f["verdict"].startswith("you lose at the interview stage"))
        self.assertEqual(len(f["lessons"]), 3)
        self.assertIn("interview stage", " ".join([I.weekly(self.ws, 7, TODAY)["suggestion"]] + I.weekly(self.ws, 7, TODAY)["other_tips"]))

    def test_small_numbers(self):
        Log(self.ws).append([{"date": "2026-06-01", "event": "stage", "job": "a/eng", "company": "A", "value": "submitted"}])
        self.assertIn("too few", I.funnel(self.ws)["verdict"])


class Due(Base):
    def test_time_zones_ics_and_drafts(self):
        Log(self.ws).append([
            {"date": "2026-06-25", "event": "stage", "job": "c/eng", "company": "Catapult", "title": "Engineer", "value": "interview",
             "data": {"scheduled": "2026-07-01T15:00", "tz": "Europe/Dublin"}},
            {"date": "2026-06-20", "event": "stage", "job": "a/eng", "company": "Acme", "title": "Vision Engineer", "value": "submitted"},
        ])
        import re
        self.write("search/filters.md", re.sub(r'"timezone": "[^"]*"', '"timezone": "America/Sao_Paulo"',
                                               open(os.path.join(self.ws, "search", "filters.md")).read()))
        r = I.due(self.ws, TODAY)
        it = r["interview_times"][0]
        self.assertEqual(it["utc"], "2026-07-01T14:00:00+00:00")     # Dublin is UTC+1 in summer
        self.assertIn("11:00 your time", it["text"])                 # São Paulo UTC-3
        self.assertIn("15:00 Europe/Dublin", it["text"])
        ics = open(I.write_ics(self.ws, it)).read()
        self.assertIn("DTSTART:20260701T140000Z", ics)
        self.assertIn("Vision Engineer", r["drafts"][0][1])
        self.assertIn("Acme", r["drafts"][0][1])

    def test_only_newest_booking_counts(self):
        # Booked for 07-03, moved to 06-29 (past), then marked done: no upcoming interview.
        Log(self.ws).append([
            {"date": "2026-06-20", "event": "stage", "job": "s/eng", "company": "S", "value": "interview", "data": {"scheduled": "2026-07-03 12:30"}},
            {"date": "2026-06-27", "event": "stage", "job": "s/eng", "company": "S", "value": "interview", "data": {"scheduled": "2026-06-29T13:00"}},
            {"date": "2026-06-29", "event": "stage", "job": "s/eng", "company": "S", "value": "interview", "data": {"done": True}},
        ])
        r = I.due(self.ws, TODAY)
        self.assertEqual(r["interview_times"], [])
        self.assertEqual(r["interviews"], [])
        # A newer booking ahead still shows.
        Log(self.ws).append([{"date": "2026-06-30", "event": "stage", "job": "s/eng", "company": "S", "value": "interview",
                              "data": {"scheduled": "2026-07-02T10:00"}}])
        self.assertEqual(len(I.due(self.ws, TODAY)["interview_times"]), 1)

    def test_offsets(self):
        self.assertEqual(I.zone("UTC-3").utcoffset(None), dt.timedelta(hours=-3))
        self.assertEqual(I.zone("GMT+5:30").utcoffset(None), dt.timedelta(hours=5, minutes=30))
        self.assertIsNone(I.zone("Mars/Base"))
        it = I.interview_time("X", "2026-07-01T10:00", None, "UTC-3")
        self.assertIn("assumed yours", it["text"])


class Health(Base):
    def health(self, rows):
        self.write("search/scans/health.jsonl", "".join(json.dumps(r) + "\n" for r in rows))

    def test_sources_streak(self):
        self.health([{"date": f"2026-06-{d:02d}", "partial": False, "sources": {"remotive": 0 if d > 2 else 5, "himalayas": 40}, "boards": {}}
                     for d in range(1, 6)] + [{"date": "2026-06-06", "partial": True, "sources": {"remotive": 9}, "boards": {}}])
        r = {x["source"]: x for x in I.sources_health(self.ws)}
        self.assertTrue(r["remotive"]["broken"])                    # partial scan ignored
        self.assertEqual(r["remotive"]["zero_streak"], 3)
        self.assertFalse(r["himalayas"]["broken"])

    def test_boards_and_remove(self):
        cfg = dict(self.cfg, atsBoards={"greenhouse": ["acme", "ghost"], "lever_eu": ["euco"]})
        self.health([{"date": f"2026-06-{d:02d}", "partial": False, "sources": {"ats": 2},
                      "boards": {"greenhouse/acme": 1, "greenhouse/ghost": 0, "lever_eu/euco": 1}} for d in range(20, 26)])
        self.write("search/scans/results-2026-06-25.json", json.dumps({"keep": [
            {"title": "CV Engineer", "company": "Acme", "sources": ["ATS:greenhouse"], "sid": "acme-1", "urls": ["https://boards.greenhouse.io/acme/jobs/1"]}],
            "excluded": []}))
        r = {x["board"]: x for x in I.boards(self.ws, cfg, today=TODAY)}
        self.assertEqual(r["greenhouse/acme"]["verdict"], "useful")
        self.assertTrue(r["greenhouse/ghost"]["verdict"].startswith("drop"))
        self.assertTrue(r["lever_eu/euco"]["verdict"].startswith("watch"))
        I.add_ats(self.ws, [{"kind": "greenhouse", "slug": "ghost"}, {"kind": "greenhouse", "slug": "acme"}])
        self.assertEqual(I.remove_boards(self.ws, ["greenhouse/ghost", "greenhouse/nope"]), ["greenhouse/ghost"])
        self.assertEqual(config.load_config(self.ws)["atsBoards"]["greenhouse"], ["acme"])

    def test_scan_board_counts(self):
        cfg = {"atsBoards": {"greenhouse": ["trm", "trm-labs"], "lever_eu": ["euco"]}}
        jobs = [{"source": "ATS:greenhouse", "sid": "trm-labs-5"}, {"source": "ATS:greenhouse", "sid": "trm-7"},
                {"source": "ATS:lever", "sid": "euco-abc"}, {"source": "RemoteOK", "sid": "trm-1"}]
        self.assertEqual(scan.board_counts(cfg, jobs), {"greenhouse/trm": 1, "greenhouse/trm-labs": 1, "lever_eu/euco": 1})


class Brief(Base):
    def test_brief_and_channels(self):
        rows = [{"date": "2026-06-01", "event": "filter", "job": f"x{i}/r", "company": "X", "value": "excluded", "reason": ["location_restricted"]}
                for i in range(4)]
        for i in range(10):
            rows.append({"date": "2026-06-02", "event": "stage", "job": f"c{i}/eng", "company": f"C{i}", "title": "CV Eng", "value": "submitted",
                         "data": {"channel": "board"}})
        rows += [{"date": "2026-06-03", "event": "stage", "job": "in/eng", "company": "Inbound Co", "title": "CV Eng", "value": "submitted",
                  "data": {"channel": "inbound recruiter"}},
                 {"date": "2026-06-04", "event": "stage", "job": "in/eng", "company": "Inbound Co", "value": "screening"},
                 {"date": "2026-06-09", "event": "stage", "job": "c1/eng", "company": "C1", "value": "rejected", "data": {"feedback": "too | long"}}]
        Log(self.ws).append(rows)
        md = I.brief(self.ws, "pt", TODAY)
        self.assertIn("# Resumo da busca", md)
        self.assertIn("| location_restricted | 4 |", md)
        self.assertIn("| Inbound Co |", md)
        self.assertIn("too / long", md)                               # table cells escaped
        self.assertIn("warm channels answered 1/1", I.channel_tip(Log(self.ws).load()))


class FilterFlags(Base):
    def job(self, text, company="Acme"):
        return {"title": "Computer Vision Engineer", "company": company, "loc": "Remote, worldwide", "source": "Himalayas",
                "text": "Computer vision, PyTorch, object detection. " + text + " x" * 300, "posted": "2026-06-28T00:00:00+00:00", "sal": None, "url": ""}

    def classify(self, j, cfg):
        R = {**F.role_patterns(cfg), "allowed": F.words_re(cfg["location"]["allowed"]), "hybrid_city": F.words_re([]), "applied": set()}
        return F.classify(j, cfg, R, F.fx_table(cfg), dt.datetime(2026, 6, 30, tzinfo=dt.timezone.utc))

    def test_video_contract_and_pools(self):
        cfg = config.load_config(self.ws)
        cfg["roles"].update(titleKeywords=["computer vision"], textKeywords=["pytorch", "object detection"])
        cfg["contract"] = {"minMonths": 6}
        cfg["talentPoolsJoined"] = ["Mercor"]
        st, reasons, flags = self.classify(self.job("This is a 3-month contract. Please record a short video introduction."), cfg)
        self.assertEqual(st, "excluded")
        self.assertIn("contract 3 months < minimum 6", reasons)
        self.assertTrue(any(f.startswith("video required") for f in flags))
        _, _, flags = self.classify(self.job("12-month contract.", company="Mercor"), cfg)
        self.assertTrue(any("talent pool already joined" in f for f in flags))
        self.assertIsNone(F.contract_months("10 years of experience in a 5-person team"))
        self.assertAlmostEqual(F.contract_months("Type: Contract Duration: 3–4 weeks Commitment: 20+ hours/week"), 0.7)
        self.assertEqual(F.contract_months("Contract length: 6 months"), 6.0)
        self.assertIsNone(F.contract_months("Shift duration is flexible; long-term role"))
        self.assertFalse(F.VIDEO.search("video analytics and video understanding"))

    def test_residence_code_and_bare_remote_locations(self):
        cfg = config.load_config(self.ws)
        cfg["roles"].update(titleKeywords=["computer vision"], textKeywords=["pytorch", "object detection"])
        cfg["location"]["allowed"] = ["brazil"]
        cfg["person"] = {"residence": "BR"}

        def loc_reasons(loc, source="FreeHire"):
            j = dict(self.job("Full-time."), loc=loc, source=source)
            return [r for r in self.classify(j, cfg)[1] if r.startswith("restricted to")]
        self.assertEqual(loc_reasons("remote Remote (BR)"), [])                 # residence code as its own token
        self.assertEqual(loc_reasons("remote São Carlos, SP (BR)"), [])         # tagged by src_freehire
        self.assertEqual(loc_reasons("remote Remote job"), [])                  # "job" names no place
        self.assertTrue(loc_reasons("remote Remote - Canada"))                  # a real lock still excludes
        self.assertTrue(loc_reasons("remote BRNO, Czechia"))                    # "BR" inside a word is not the code
        cfg["person"] = {"residence": "PT"}
        self.assertTrue(loc_reasons("remote Remote (BR)"))                      # someone else's country

    def test_reason_code(self):
        p = os.path.join(self.ws, "search", "scans", "results-2026-06-30.json")
        self.write(p, json.dumps({"keep": [], "excluded": [dict(self.job("x"), reasons=["contract 3 months < minimum 6"], status="excluded")]}))
        log_scan(self.ws, p)
        self.assertIn("contract_too_short", Log(self.ws).load()[-1]["reason"])


class Drill(Base):
    def test_measure(self):
        long = " ".join(["um so we built the detector and um like it worked"] * 30)
        r = drill.measure(long)
        self.assertGreater(r["seconds"], 120)
        self.assertTrue(any("too long" in n for n in r["notes"]))
        self.assertTrue(any("filler" in n for n in r["notes"]))
        self.assertTrue(any("no number" in n for n in r["notes"]))
        ok = drill.measure("Our retail client lost sales because shelf photos were misread. I owned the detector: I cleaned two thousand labels, "
                           "retrained it with harder negatives, and set up a weekly review of errors with the support team. Then I moved "
                           "inference to the edge box so stores got answers while the auditor was still there, and wrote a short guide so "
                           "the data team could label new products on their own without waiting for me. In the end recall went "
                           "from 80% to 90% and complaints dropped by half.")
        self.assertEqual(ok["notes"], ["good length and shape"])

    def test_pick_maps_stories(self):
        self.write("interview/stories.md", "# Stories\n## Model failed in production at night\n## Disagreement with manager\n")
        qs = drill.pick(self.ws, 10, seed=1)
        story = {q["question"]: q["story"] for q in qs}
        self.assertEqual(story["Tell me about a time a model failed in production. What did you do?"], "Model failed in production at night")


class Alive(unittest.TestCase):
    def test_verdicts(self):
        page = "<html>" + "Job description. " * 200 + "</html>"
        cases = {
            "https://x.io/a": (404, "https://x.io/a", ""),
            "https://x.io/b": (200, "https://boards.x.io/acme?error=true", page),
            "https://x.io/c": (200, "https://x.io/c", "<p>This position has been filled.</p>" + page),
            "https://x.io/d": (200, "https://x.io/d", page),
            "https://x.io/e": (200, "https://x.io/e", "<div id=root></div>"),
            "https://x.io/acme/jobs/9": (200, "https://x.io/acme", page),
        }
        got = {u: alive.check(u, fetch=lambda u: cases[u])[0] for u in cases}
        self.assertEqual(got, {"https://x.io/a": "closed", "https://x.io/b": "closed", "https://x.io/c": "closed",
                               "https://x.io/d": "open", "https://x.io/e": "unknown", "https://x.io/acme/jobs/9": "closed"})

    def test_aggregator_page_is_never_proof_of_open(self):
        # Aggregators (e.g. Himalayas) keep a job page up, with a refreshed date, after the employer closed it.
        page = "<html>" + "Job description. " * 200 + "</html>"
        cases = {
            "https://himalayas.app/companies/acme/jobs/cv": (200, "https://himalayas.app/companies/acme/jobs/cv", page),
            "https://himalayas.app/companies/acme/jobs/blocked": (403, "https://himalayas.app/companies/acme/jobs/blocked", ""),
            "https://himalayas.app/companies/acme/jobs/gone": (404, "https://himalayas.app/companies/acme/jobs/gone", ""),
            "https://go.example/r/1": (200, "https://jobs.lever.co/acme/1", page),
        }
        got = {u: alive.check(u, fetch=lambda u: cases[u]) for u in cases}
        for u in ("https://himalayas.app/companies/acme/jobs/cv", "https://himalayas.app/companies/acme/jobs/blocked"):
            self.assertEqual(got[u][0], "unknown")
            self.assertIn("company's own careers page", got[u][1])
        self.assertEqual(got["https://himalayas.app/companies/acme/jobs/gone"][0], "closed")
        self.assertEqual(got["https://go.example/r/1"][0], "open")  # a redirect that lands on the employer's board is fine


class Release(unittest.TestCase):
    def test_dry_run_and_bump(self):
        d = tempfile.mkdtemp(prefix="jh-rel-")
        try:
            shutil.copytree(os.path.join(ROOT, ".claude-plugin"), os.path.join(d, ".claude-plugin"))
            os.makedirs(os.path.join(d, "tools"))
            shutil.copy(os.path.join(ROOT, "tools", "release.py"), os.path.join(d, "tools"))
            with open(os.path.join(d, "CHANGELOG.md"), "w") as fh:
                fh.write("# Changelog\n\n## Unreleased\n- thing\n\n## 0.0.1 (2026-01-01)\n- old\n")
            run = lambda *a: subprocess.run([sys.executable, os.path.join(d, "tools", "release.py"), *a], capture_output=True, text=True)  # noqa: E731
            r = run("9.9.9", "--date", "2026-07-01", "--dry-run")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("## Unreleased", open(os.path.join(d, "CHANGELOG.md")).read())
            r = run("9.9.9", "--date", "2026-07-01")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("## 9.9.9 (2026-07-01)", open(os.path.join(d, "CHANGELOG.md")).read())
            self.assertEqual(json.load(open(os.path.join(d, ".claude-plugin", "plugin.json")))["version"], "9.9.9")
            m = json.load(open(os.path.join(d, ".claude-plugin", "marketplace.json")))
            self.assertEqual((m["metadata"]["version"], m["plugins"][0]["version"]), ("9.9.9", "9.9.9"))
            self.assertNotEqual(run("9.9.9").returncode, 0)          # no Unreleased section left
        finally:
            shutil.rmtree(d)


if __name__ == "__main__":
    unittest.main()
