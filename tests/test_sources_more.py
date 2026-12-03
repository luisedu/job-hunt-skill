"""SmartRecruiters, Breezy and Recruitee boards; 4dayweek and Workable job-search sources (network mocked)."""
import os, re, sys, unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "skill", "job-hunt", "scripts"))
import scan as S  # noqa: E402

ANY = re.compile("vision", re.I)


def with_fake(fake):
    """Run S.getj against a function of the URL; return the URLs requested."""
    calls = []

    def f(url, **kw):
        calls.append(url)
        return fake(url)
    return f, calls


class MoreBoardsTest(unittest.TestCase):
    def run_board(self, kind, slug, fake):
        f, calls = with_fake(fake)
        old, S.getj = S.getj, f
        try:
            return S.ats_board(kind, slug, ANY), calls
        finally:
            S.getj = old

    def test_smartrecruiters_remote_and_description(self):
        lst = {"content": [{"id": "77", "name": "Computer Vision Engineer", "company": {"name": "Acme"}, "releasedDate": "2026-11-20T10:00:00Z",
                            "location": {"remote": True, "fullLocation": "Brazil"}},
                           {"id": "78", "name": "Sales Manager", "location": {}}]}
        detail = {"jobAd": {"sections": {"jobDescription": {"text": "<p>Build <b>detection</b> models</p>"}}}}
        jobs, calls = self.run_board("smartrecruiters", "acme", lambda u: detail if u.endswith("/postings/77") else lst)
        self.assertEqual(len(jobs), 1)
        j = jobs[0]
        self.assertTrue(j["loc"].startswith("remote"))
        self.assertIn("detection", j["text"])
        self.assertEqual(j["url"], "https://jobs.smartrecruiters.com/acme/77")
        self.assertTrue(j["posted"].startswith("2026-11-20"))
        self.assertEqual(len(calls), 2)  # list + one detail, only for the matching title

    def test_breezy_remote_locations(self):
        lst = [{"id": "ab", "name": "Computer Vision Engineer (Europe)", "url": "https://x.breezy.hr/p/ab", "published_date": "2026-08-13T20:36:14Z",
                "company": {"name": "X"}, "type": {"name": "Full-Time"},
                "locations": [{"name": "United Kingdom", "is_remote": True, "remote_details": {"label": "Fully remote, within chosen location(s)"}}]}]
        jobs, calls = self.run_board("breezy", "x", lambda u: lst)
        self.assertEqual(calls, ["https://x.breezy.hr/json"])
        self.assertIn("remote United Kingdom", jobs[0]["loc"])
        self.assertIn("within chosen location", jobs[0]["loc"])

    def test_recruitee_hybrid_and_salary(self):
        d = {"offers": [{"id": 5, "title": "Vision Researcher", "company_name": "Y", "remote": False, "hybrid": True, "location": "Lisbon",
                         "careers_url": "https://y.recruitee.com/o/v", "description": "<p>3D</p>", "requirements": "",
                         "published_at": "2026-11-04 04:30:58 UTC", "salary": {"min": 3000, "max": 4000, "currency": "EUR", "period": "month"}}]}
        j = self.run_board("recruitee", "y", lambda u: d)[0][0]
        self.assertTrue(j["loc"].startswith("hybrid"))
        self.assertEqual(j["sal"]["max"], 4000)
        self.assertTrue(j["posted"].startswith("2026-11-04"))

    def test_bad_slugs_never_requested(self):
        for kind, slug in [("breezy", "evil.com/x"), ("breezy", "a.b"), ("recruitee", "x@evil"), ("greenhouse", "../admin"), ("lever", "")]:
            jobs, calls = self.run_board(kind, slug, lambda u: {})
            self.assertEqual((jobs, calls), ([], []), (kind, slug))


class NewSourcesTest(unittest.TestCase):
    def run_src(self, fn, fake):
        f, calls = with_fake(fake)
        old, S.getj = S.getj, f
        try:
            return fn({"queries": ["computer vision", "machine learning"]}), calls
        finally:
            S.getj = old

    def test_fourdayweek_salary_cents_and_location(self):
        d = {"data": [{"id": "u1", "title": "CV Engineer", "url": "https://4dayweek.io/job/cv", "work_arrangement": "remote",
                       "locations": [{"country": "Portugal", "work_arrangement": "remote"}], "salary_min": 8000000, "salary_max": 12000000,
                       "salary_currency": "USD", "salary_period": "year", "posted_at": "2026-11-30T00:00:00Z", "company": {"name": "Z"},
                       "description": "edge AI", "schedule_type": "4_day_week"}]}
        jobs, calls = self.run_src(S.src_fourdayweek, lambda u: d)
        self.assertEqual(len(calls), 2)
        self.assertTrue(all("work_arrangement=remote" in c and "q=" in c for c in calls))
        self.assertEqual(jobs[0]["sal"], {"min": 80000.0, "max": 120000.0, "cur": "USD", "per": "year"})
        self.assertIn("Portugal", jobs[0]["loc"])

    def test_workablejobs_pages_and_dedup(self):
        page1 = {"jobs": [{"id": "j1", "title": "CV Engineer", "workplace": "remote", "location": {"countryName": "Brazil"},
                           "company": {"title": "W"}, "url": "https://jobs.workable.com/view/j1", "created": "2026-11-27T05:30:03Z"}],
                 "nextPageToken": "t2"}
        page2 = {"jobs": [{"id": "j2", "title": "ML Engineer", "workplace": "remote", "location": {}, "company": {"title": "W"}, "url": "u"}]}
        jobs, calls = self.run_src(S.src_workablejobs, lambda u: page2 if "pageToken=t2" in u else page1)
        self.assertEqual(sorted(j["sid"] for j in jobs), ["j1", "j2"])  # the second query returns the same jobs: kept once
        self.assertIn("remote Brazil", next(j for j in jobs if j["sid"] == "j1")["loc"])
        self.assertTrue(all("workplace=remote" in c for c in calls))

    def test_defaults(self):
        from config import DEFAULTS
        self.assertTrue(DEFAULTS["sources"]["fourdayweek"])
        self.assertFalse(DEFAULTS["sources"]["workablejobs"])
        for k in ("smartrecruiters", "breezy", "recruitee"):
            self.assertIn(k, DEFAULTS["atsBoards"])
            self.assertIn(k, S.ATS_APIS)


if __name__ == "__main__":
    unittest.main()


class PartialScanFileTest(unittest.TestCase):
    def test_only_scan_never_replaces_main_file(self):
        import datetime as dt, json, shutil, tempfile
        from unittest import mock
        ws = tempfile.mkdtemp()
        try:
            os.makedirs(os.path.join(ws, "search", "scans"))
            with open(os.path.join(ws, "search", "filters.md"), "w") as fh:
                fh.write('```json\n{"queries": ["vision"]}\n```\n')
            main = os.path.join(ws, "search", "scans", f"raw-{dt.date.today().isoformat()}.json")
            with open(main, "w") as fh:
                json.dump([{"sid": str(i)} for i in range(10)], fh)
            fake = {"remoteok": lambda cfg: [{"sid": str(i)} for i in range(8)]}
            with mock.patch.object(S, "SOURCES", fake), mock.patch.object(sys, "argv", ["scan.py", "--workspace", ws, "--only", "remoteok"]):
                S.main()
            with open(main) as fh:
                self.assertEqual(len(json.load(fh)), 10)  # 8 > 10/2, but a partial scan still goes to its own file
            self.assertTrue(any(f.endswith("-only.json") for f in os.listdir(os.path.dirname(main))))
        finally:
            shutil.rmtree(ws)
