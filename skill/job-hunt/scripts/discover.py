#!/usr/bin/env python3
"""Find companies that hire your role on Greenhouse, Ashby, Lever or Workable, so the daily scan can watch their boards.

    python3 discover.py --workspace WS queries [--days 1|7]       # search strings + ready Google links, one per platform and role
    python3 discover.py --workspace WS boards URL [URL ...]       # job or board links -> which companies are new, live and relevant
    python3 discover.py --workspace WS boards --file links.txt [--add]

Searching is done by a person (Google: Tools -> "Past 24 hours"/"Past week") or by the assistant's own web-search tool
with a date filter. This script never queries a search engine: automated Google scraping breaks its terms.
`boards` checks each company through the same public job-board APIs the scan uses. `--add` writes the new boards
into filters.md -> atsBoards; run it only after the user agrees.
"""
import argparse, os, re, sys, urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import load_config  # noqa: E402
import scan  # noqa: E402
from filter import irrelevant_reason, role_patterns  # noqa: E402
from insights import add_ats, tracked_slugs  # noqa: E402

# Public job-page hosts of each system. EU-hosted boards (job-boards.eu.greenhouse.io, jobs.eu.lever.co) use other APIs: not watched yet.
SITES = {"greenhouse": "job-boards.greenhouse.io", "ashby": "jobs.ashbyhq.com", "lever": "jobs.lever.co", "workable": "apply.workable.com"}
URL_RE = [
    ("greenhouse", re.compile(r"^(?:job-boards|boards)\.greenhouse\.io$"), re.compile(r"^/(?:embed/job_app)?([A-Za-z0-9_-]+)")),
    ("ashby", re.compile(r"^jobs\.ashbyhq\.com$"), re.compile(r"^/([A-Za-z0-9._-]+)")),
    ("lever", re.compile(r"^jobs\.lever\.co$"), re.compile(r"^/([A-Za-z0-9._-]+)")),
    ("workable", re.compile(r"^apply\.workable\.com$"), re.compile(r"^/([A-Za-z0-9_-]+)")),
]
EU_HOSTS = re.compile(r"^(?:job-boards|boards)\.eu\.greenhouse\.io$|^jobs\.eu\.lever\.co$")
NOT_SLUGS = {"embed", "jobs", "j", "api", "v1", "careers"}


def role_terms(cfg, limit=4):
    """The user's main role phrases: the first queries from filters.md (broad terms the scan already uses)."""
    terms = [q.strip() for q in cfg.get("queries", []) if q.strip()]
    return terms[:limit] or cfg["roles"]["titleKeywords"][:limit]


def queries(cfg, days=1):
    """One search string per platform and role term, plus a Google link with the time filter set."""
    tbs = {1: "qdr:d", 7: "qdr:w", 30: "qdr:m"}.get(days, "qdr:w")
    remote = "" if cfg.get("location", {}).get("remoteOnly") is False else ' "remote"'
    out = []
    for term in role_terms(cfg):
        for kind, site in SITES.items():
            q = f'site:{site} "{term}"{remote}'
            out.append({"kind": kind, "term": term, "query": q,
                        "google": "https://www.google.com/search?" + urllib.parse.urlencode({"q": q, "tbs": tbs})})
    return out


def parse_board(url):
    """(kind, slug) from a job or board link on one of the four systems; ("eu", host) for EU-hosted boards; None otherwise."""
    u = urllib.parse.urlparse(url.strip() if "://" in url else "https://" + url.strip())
    host = (u.hostname or "").lower()
    if EU_HOSTS.match(host):
        return ("eu", host)
    for kind, hre, pre in URL_RE:
        if hre.match(host):
            if kind == "greenhouse" and u.path.startswith("/embed/job_app"):
                slug = urllib.parse.parse_qs(u.query).get("for", [""])[0]
            else:
                m = pre.match(u.path or "/")
                slug = m.group(1) if m else ""
            slug = slug.lower()
            return (kind, slug) if slug and slug not in NOT_SLUGS else None
    return None


def check_boards(cfg, urls):
    """For each distinct new board: does it answer, how many jobs, how many match the role keywords."""
    have, seen, rows, skipped = tracked_slugs(cfg), set(), [], []
    title_re, R = scan.ats_title_re(cfg), role_patterns(cfg)
    for url in urls:
        p = parse_board(url)
        if not p:
            skipped.append((url, "not a Greenhouse/Ashby/Lever/Workable link"))
            continue
        if p[0] == "eu":
            skipped.append((url, f"EU-hosted board ({p[1]}): not supported by the scan yet"))
            continue
        if p in seen:
            continue
        seen.add(p)
        kind, slug = p
        if slug in have:
            skipped.append((url, f"already watched ({kind}/{slug})"))
            continue
        d = scan.getj(scan.ATS_APIS[kind].format(slug), timeout=20)
        total = len(d) if isinstance(d, list) else len((d or {}).get("jobs") or []) if isinstance(d, dict) else 0
        jobs = scan.ats_board(kind, slug, title_re) if total else []
        hits = [j for j in jobs if not irrelevant_reason(j["title"] or "", j["text"] or "", cfg["roles"], R)]
        relevant = len(hits)
        rows.append({"kind": kind, "slug": slug, "jobs": total, "relevant": relevant, "url": url, "examples": [j["title"] for j in hits[:3]]})
    return rows, skipped


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workspace", required=True)
    sub = ap.add_subparsers(dest="cmd", required=True)
    q = sub.add_parser("queries")
    q.add_argument("--days", type=int, default=1, help="1 = past 24 hours, 7 = past week, 30 = past month")
    b = sub.add_parser("boards")
    b.add_argument("urls", nargs="*")
    b.add_argument("--file", help="text file with one link per line")
    b.add_argument("--add", action="store_true", help="write live, relevant new boards into filters.md -> atsBoards (ask the user first)")
    a = ap.parse_args()
    ws = os.path.abspath(os.path.expanduser(a.workspace))
    cfg = load_config(ws, require_queries=False)

    if a.cmd == "queries":
        for r in queries(cfg, a.days):
            print(f"{r['kind']:10} {r['query']}\n{'':10} {r['google']}")
        print("\nRun these by hand (Google: Tools -> time filter) or with the assistant's web search and a date filter. "
              "Then pass the job links you find to: discover.py --workspace WS boards <links>")
        return
    urls = list(a.urls)
    if a.file:
        with open(a.file, encoding="utf-8") as fh:
            urls += [x.strip() for x in fh if x.strip() and not x.startswith("#")]
    if not urls:
        raise SystemExit("give job links as arguments or with --file")
    rows, skipped = check_boards(cfg, urls)
    for r in sorted(rows, key=lambda r: (-r["relevant"], -r["jobs"])):
        state = ("not answering (wrong slug, or the company moved)" if not r["jobs"] else
                 f"{r['jobs']} jobs, {r['relevant']} in your target role" + (f": {'; '.join(r['examples'])}" if r["examples"] else ""))
        print(f"  {r['kind']}/{r['slug']}: {state}")
    for url, why in skipped:
        print(f"  skipped {url[:80]}: {why}")
    new = [r for r in rows if r["jobs"] and r["relevant"]]
    if not new:
        print("No new live boards with matching jobs.")
    elif a.add:
        print("added to filters.md -> atsBoards:", ", ".join(f"{r['kind']}/{r['slug']}" for r in new))
        add_ats(ws, new)
    else:
        print(f"{len(new)} new board(s) with matching jobs. To watch them daily, re-run with --add after the user agrees.")


if __name__ == "__main__":
    main()
