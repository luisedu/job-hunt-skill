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

    def test_freehire_scopes_location_and_dedup(self):
        page = {"data": [
            {"public_slug": "cv-a", "title": "CV Engineer", "company": "A", "location": "", "regions": ["latam"],
             "apply_url": "https://freehire.me/api/v1/go/cv-a", "url": "", "description": "<p>detection</p>", "posted_at": "2026-12-01T00:00:00Z"},
            {"public_slug": "cv-b", "title": "CV Engineer", "company": "B", "location": "", "regions": ["global"], "url": "https://b/jobs/1"},
            {"public_slug": "cv-c", "title": "CV Engineer", "company": "C", "location": "United States", "regions": ["latam", "north_america"]},
            {"public_slug": "cv-d", "title": "Old", "company": "D", "closed_at": "2026-11-01"}]}
        f, calls = with_fake(lambda u: page)
        old, S.getj = S.getj, f
        try:
            jobs = S.src_freehire({"queries": ["computer vision"], "person": {"residence": "BR"}})
        finally:
            S.getj = old
        self.assertEqual(len(calls), 2)                                  # worldwide + country of residence
        self.assertTrue(any("regions=global" in c for c in calls) and any("countries=br" in c for c in calls))
        self.assertTrue(all("work_mode=remote" in c for c in calls))
        by = {j["sid"]: j for j in jobs}
        self.assertEqual(sorted(by), ["cv-a", "cv-b", "cv-c"])           # closed dropped, repeats kept once
        self.assertEqual(by["cv-a"]["loc"], "remote LATAM")
        self.assertEqual(by["cv-b"]["loc"], "remote Worldwide")
        self.assertEqual(by["cv-c"]["loc"], "remote United States")      # the posting's own location beats region tags
        self.assertEqual(by["cv-a"]["url"], "https://freehire.me/api/v1/go/cv-a")

    def test_freehire_tags_residence_country(self):
        glob_page = {"data": []}
        home_page = {"data": [
            {"public_slug": "h-1", "title": "Perception Engineer", "company": "Y", "location": "São Carlos, SP"},
            {"public_slug": "h-2", "title": "CV Engineer", "company": "M", "location": "Remote (BR)"},
            {"public_slug": "h-3", "title": "CV Engineer", "company": "U", "location": "United States"}]}
        f, _ = with_fake(lambda u: home_page if "countries=" in u else glob_page)
        old, S.getj = S.getj, f
        try:
            by = {j["sid"]: j["loc"] for j in S.src_freehire({"queries": ["computer vision"], "person": {"residence": "BR"}})}
        finally:
            S.getj = old
        self.assertEqual(by["h-1"], "remote São Carlos, SP (BR)")      # no other country named: tagged
        self.assertEqual(by["h-2"], "remote Remote (BR)")              # already tagged once
        self.assertEqual(by["h-3"], "remote United States")            # another country: left alone

    def test_freehire_salary(self):
        self.assertEqual(S.fh_salary({"enrichment": {"salary_min": 12000, "salary_max": 16000, "salary_period": "year"},
                                      "description": "Salary: $12.000 - $16.000/year"}),
                         {"min": 12000, "max": 16000, "cur": None, "per": "year"})        # no currency: filter assumes USD
        self.assertEqual(S.fh_salary({"enrichment": {"salary_min": 65, "salary_max": 70, "salary_currency": "USD", "salary_period": "hour"}}),
                         {"min": 65, "max": 70, "cur": "USD", "per": "hour"})
        self.assertEqual(S.fh_salary({"salary": {"min": 4000, "max": 5000, "period": "month"}, "description": "€4.000"})["cur"], "EUR")
        self.assertIsNone(S.fh_salary({"enrichment": {}}))

    def test_jobgether_locations_salary_pages(self):
        p1 = {"jobs": [{"id": "g1", "title": "Computer Vision Engineer", "company": "G", "url": "https://jobgether.com/offer/g1",
                        "location": "Brazil", "remote": "Full Remote", "salaryRange": "90000-120000 USD", "postedAt": "2026-12-01T10:00:00Z"}],
              "pagination": {"hasMore": True}}
        p2 = {"jobs": [{"id": "g2", "title": "ML Engineer", "company": "G", "location": "Anywhere", "salaryRange": "5000-7000 USD"}],
              "pagination": {"hasMore": False}}
        f, calls = with_fake(lambda u: p2 if "page=2" in u else p1)
        old, S.getj = S.getj, f
        try:
            jobs = S.src_jobgether({"queries": ["computer vision"], "jobgether": {"locations": ["brazil", "anywhere"]}})
        finally:
            S.getj = old
        self.assertEqual(len(calls), 2)
        self.assertIn("locations=brazil%2Canywhere", calls[0])
        by = {j["sid"]: j for j in jobs}
        self.assertEqual(by["g1"]["sal"], {"min": 90000.0, "max": 120000.0, "cur": "USD", "per": "year"})
        self.assertEqual(by["g2"]["sal"]["per"], "month")
        self.assertIn("Full Remote Brazil", by["g1"]["loc"])

    def test_defaults(self):
        from config import DEFAULTS
        self.assertTrue(DEFAULTS["sources"]["fourdayweek"])
        self.assertFalse(DEFAULTS["sources"]["workablejobs"])
        self.assertTrue(DEFAULTS["sources"]["freehire"] and DEFAULTS["sources"]["jobgether"])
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
