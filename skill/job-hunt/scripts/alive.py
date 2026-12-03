#!/usr/bin/env python3
"""Is each kept job still open? Checks the posting link before a job is reported, so stale posts don't reach the user.

Usage:
  python3 alive.py --workspace WS [--results search/scans/results-DATE.json]   # every kept job of the newest results
  python3 alive.py --workspace WS --url URL [URL ...]                         # specific links

Verdicts: open, closed (404/410, a "no longer accepting" page, or a redirect to the board's front page),
unknown (the page needs JavaScript or did not answer: open it by hand). Read-only; every hop is checked
against private addresses (scan.fetch_public).
"""
import argparse, glob, os, re, sys
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import read_json  # noqa: E402
import scan  # noqa: E402

CLOSED = re.compile(r"no longer (?:accepting|available|open|active)|position (?:has been|is) (?:filled|closed)|job (?:is )?(?:closed|expired|not found)|"
                    r"this (?:job|position|role|posting) (?:has )?(?:expired|closed|been removed)|vaga (?:encerrada|expirada|finalizada)|"
                    r"page (?:not found|you requested could not be found)|\?error=true", re.I)


def check(url, fetch=None):
    fetch = fetch or scan.fetch_public
    if not url:
        return "unknown", "no link"
    code, final, body = fetch(url)
    if code in (404, 410):
        return "closed", f"HTTP {code}"
    if not code:
        return "unknown", "no answer (or a private address refused)"
    if code >= 400:
        return "unknown", f"HTTP {code}"
    m = CLOSED.search(final) or CLOSED.search(body[:200000])
    if m:
        return "closed", f'"{m.group(0)[:50]}"'
    a, b = urlparse(url), urlparse(final)
    if (a.netloc, a.path.rstrip("/")) != (b.netloc, b.path.rstrip("/")) and len([x for x in b.path.split("/") if x]) <= 1:
        return "closed", f"redirected to {final[:80]}"
    if len(re.sub(r"<[^>]+>|\s+", " ", body)) < 1500:
        return "unknown", "page needs JavaScript: open it by hand"
    return "open", f"HTTP {code}"


def newest_results(ws):
    files = sorted(glob.glob(os.path.join(ws, "search", "scans", "results-????-??-??.json")))
    if not files:
        raise SystemExit("no results file: run scan.py and filter.py first")
    return files[-1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workspace", required=True)
    ap.add_argument("--results")
    ap.add_argument("--url", nargs="+")
    a = ap.parse_args()
    ws = os.path.abspath(os.path.expanduser(a.workspace))
    if a.url:
        items = [(u, u) for u in a.url]
    else:
        path = a.results or newest_results(ws)
        items = [(f"{j['title']} — {j['company']}", (j.get("urls") or [j.get("url")])[0]) for j in read_json(path).get("keep", [])]
        print(f"{len(items)} kept jobs in {os.path.basename(path)}")
    with ThreadPoolExecutor(6) as ex:
        results = list(ex.map(lambda it: check(it[1]), items))
    for (label, url), (verdict, why) in zip(items, results):
        print(f"  {verdict:7} {label[:70]}  ({why})  {url or ''}")
    closed = sum(v == "closed" for v, _ in results)
    if closed:
        print(f"{closed} closed: leave them out of the report (or mention them as closed).")


if __name__ == "__main__":
    main()
