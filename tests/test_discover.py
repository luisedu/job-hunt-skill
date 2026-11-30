"""discover.py: search strings, link parsing, board checks (offline, mocked APIs).
Run: python3 -m unittest discover -s tests -v
"""
import io, os, shutil, subprocess, sys, tempfile, unittest
from contextlib import redirect_stdout
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "skill", "job-hunt", "scripts")
sys.path.insert(0, SCRIPTS)
os.environ["JOB_HUNT_OFFLINE"] = "1"
import config  # noqa: E402
import discover as D  # noqa: E402

EXAMPLE = os.path.join(ROOT, "examples", "answers-frontend-portugal.json")


def init():
    ws = os.path.join(tempfile.mkdtemp(prefix="jh-disc-"), "ws")
    r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "init_workspace.py"), "--workspace", ws, "--answers", EXAMPLE],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return ws


class Parse(unittest.TestCase):
    def test_links(self):
        cases = {
            "https://job-boards.greenhouse.io/toast/jobs/8368740": ("greenhouse", "toast"),
            "https://boards.greenhouse.io/Acme/jobs/1?gh_src=x": ("greenhouse", "acme"),
            "boards.greenhouse.io/embed/job_app?for=samsung&token=1": ("greenhouse", "samsung"),
            "https://jobs.ashbyhq.com/roboflow/0b1c": ("ashby", "roboflow"),
            "https://jobs.lever.co/mapbox/abc-123/apply": ("lever", "mapbox"),
            "https://apply.workable.com/huggingface/j/ABC123/": ("workable", "huggingface"),
            "https://job-boards.eu.greenhouse.io/foo/jobs/1": ("greenhouse", "foo"),  # served by the main Greenhouse API
            "https://jobs.eu.lever.co/bar/1": ("lever_eu", "bar"),
            "https://example.com/jobs/1": None,
            "https://evil.greenhouse.io.example.com/acme": None,
            "https://apply.workable.com/j/ABC123": None,
        }
        for url, want in cases.items():
            with self.subTest(url=url):
                self.assertEqual(D.parse_board(url), want)


class Workspace(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ws = init()
        cls.cfg = config.load_config(cls.ws)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(os.path.dirname(cls.ws))

    def test_queries_cover_each_platform_with_time_filter(self):
        qs = D.queries(self.cfg, days=1)
        self.assertEqual({q["kind"] for q in qs}, {"greenhouse", "ashby", "lever", "lever_eu", "workable"})
        self.assertTrue(any("job-boards.eu.greenhouse.io" in q["query"] for q in qs))
        self.assertTrue(all("tbs=qdr%3Ad" in q["google"] and '"remote"' in q["query"] for q in qs))
        self.assertIn(self.cfg["queries"][0], qs[0]["query"])
        self.assertTrue(all("qdr%3Aw" in q["google"] for q in D.queries(self.cfg, days=7)))

    def test_board_check_counts_only_target_roles_and_skips_watched(self):
        board = {"jobs": [
            {"id": 1, "title": "Senior Frontend Engineer", "content": "React, TypeScript and Next.js for our product UI. " * 3,
             "absolute_url": "https://x/1", "location": {"name": "Remote"}},
            {"id": 2, "title": "Account Executive", "content": "Sales quota.", "absolute_url": "https://x/2", "location": {"name": "Remote"}},
        ]}
        cfg = dict(self.cfg, atsBoards={"greenhouse": ["known"], "ashby": [], "lever": [], "workable": []})
        with mock.patch.object(D.scan, "getj", side_effect=lambda url, **k: None if "/dead/" in url else board):
            rows, skipped = D.check_boards(cfg, ["https://job-boards.greenhouse.io/newco/jobs/1", "https://job-boards.greenhouse.io/newco/jobs/2",
                                                 "https://job-boards.greenhouse.io/known/jobs/3", "https://job-boards.greenhouse.io/dead/jobs/4"])
        by = {r["slug"]: r for r in rows}
        self.assertEqual((by["newco"]["jobs"], by["newco"]["relevant"]), (2, 1))  # the sales job isn't the target role
        self.assertEqual(by["dead"]["jobs"], 0)
        self.assertEqual(len(rows), 2)  # newco checked once
        self.assertTrue(any("already watched" in why for _, why in skipped))

    def test_add_writes_only_live_relevant_boards(self):
        ws = init()
        try:
            board = {"jobs": [{"id": 1, "title": "Senior Frontend Engineer", "content": "React and TypeScript UI work. " * 3,
                               "absolute_url": "https://x/1", "location": {"name": "Remote"}}]}
            argv = ["discover.py", "--workspace", ws, "boards", "https://job-boards.greenhouse.io/newco/jobs/1",
                    "https://jobs.lever.co/empty/1", "--add"]
            with mock.patch.object(D.scan, "getj", side_effect=lambda url, **k: board if "newco" in url else []), \
                    mock.patch.object(sys, "argv", argv), redirect_stdout(io.StringIO()):
                D.main()
            boards = config.load_config(ws)["atsBoards"]
            self.assertIn("newco", boards["greenhouse"])
            self.assertNotIn("empty", boards.get("lever", []))
            with open(os.path.join(ws, "search", "filters.md"), encoding="utf-8") as fh:
                self.assertIn("```json", fh.read())  # the rest of the file is kept
        finally:
            shutil.rmtree(os.path.dirname(ws))


if __name__ == "__main__":
    unittest.main()
