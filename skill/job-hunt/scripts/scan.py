#!/usr/bin/env python3
"""Multi-source job scan driven by the workspace config.

Usage:
    python3 scan.py --workspace PATH            # all enabled sources
    python3 scan.py --workspace PATH --only remotive,himalayas
    python3 scan.py --workspace PATH --probe-ats roboflow,mapbox   # find company job-board slugs

Reads  PATH/search/filters.md  (JSON block: "queries", "sources", "gupyTerms", "remoteRocketship", "atsBoards")
Writes PATH/search/scans/raw-YYYY-MM-DD.json  (list of normalized jobs)

Normalized job: {source, sid, title, company, loc, url, text, posted (ISO-8601 UTC), sal, extra}
sal: {min, max, cur, per} | {text} | null
Only public APIs / RSS feeds are used. No login-walled sites are scraped.
"""
import argparse, datetime as dt, html, ipaddress, json, os, re, socket, stat, subprocess, sys, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote, urljoin, urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import load_config, write_atomic, read_json  # noqa: E402
import eligibility as EL  # noqa: E402

UA = "Mozilla/5.0 (X11; Linux x86_64) job-hunt-skill/1.0"


CURL_SAFE = ["--proto", "=https,http", "--proto-redir", "=https,http", "--max-redirs", "5", "--max-filesize", "20M"]


def get(url, timeout=40):
    return subprocess.run(["curl", "-s", "-L", *CURL_SAFE, "-m", str(timeout), "-A", UA, "--", url], capture_output=True, text=True).stdout


def public_ip(host):
    """The host's first address when every address it resolves to is public; None for localhost, private,
    link-local or internal names (a posting or redirect must never make us probe the local network)."""
    host = (host or "").lower().rstrip(".")
    if not host or host == "localhost" or host.endswith((".local", ".internal", ".lan", ".localhost")):
        return None
    try:
        ips = [ipaddress.ip_address(i[4][0].split("%")[0]) for i in socket.getaddrinfo(host, None)]
    except (OSError, ValueError):
        return None
    return str(ips[0]) if ips and all(ip.is_global for ip in ips) else None


def fetch_public(url, timeout=20, max_redirects=5):
    """(status, final_url, body) for an untrusted URL: http(s) only, every hop checked with public_ip and pinned
    to that address (no DNS rebinding). Status 0 when refused or unreachable."""
    for _ in range(max_redirects + 1):
        p = urlparse(url)
        ip = public_ip(p.hostname) if p.scheme in ("http", "https") else None
        if not ip:
            return 0, url, ""
        port = p.port or (443 if p.scheme == "https" else 80)
        pin = f"{p.hostname}:{port}:{'[' + ip + ']' if ':' in ip else ip}"
        r = subprocess.run(["curl", "-s", *CURL_SAFE, "--resolve", pin, "-m", str(timeout), "-A", UA, "-o", "-",
                            "-w", "\n__META__%{http_code} %{redirect_url}", "--", url], capture_output=True, text=True)
        body, _, meta = r.stdout.rpartition("\n__META__")
        code, _, nxt = meta.partition(" ")
        code = int(code) if code.isdigit() else 0
        if 300 <= code < 400 and nxt.strip():
            url = urljoin(url, nxt.strip())
            continue
        return code, url, body
    return 0, url, ""


def cached_getj(cfg, name, url, ttl_hours, max_per_day=None):
    """GET JSON once per ttl and at most max_per_day times a day (some APIs ask for that), cached in the workspace."""
    ws = cfg.get("_workspace")
    if not ws:
        return getj(url)
    d = os.path.join(ws, "search", "cache")
    os.makedirs(d, exist_ok=True)
    path, meta_path = os.path.join(d, f"{name}.json"), os.path.join(d, f"{name}.meta.json")
    meta = read_json(meta_path) if os.path.exists(meta_path) else {}
    now, today = time.time(), dt.date.today().isoformat()
    fresh = os.path.exists(path) and now - meta.get("fetched", 0) < ttl_hours * 3600
    calls = meta.get("calls", {}).get(today, 0)
    if not fresh and (max_per_day is None or calls < max_per_day):
        data = getj(url)
        if data is not None:
            write_atomic(path, json.dumps(data))
            meta = {"fetched": now, "calls": {today: calls + 1}}
            write_atomic(meta_path, json.dumps(meta))
            return data
    elif not fresh:
        print(f"{name}: daily request limit ({max_per_day}) reached, using cached data", file=sys.stderr)
    return read_json(path) if os.path.exists(path) else None


def getj(url, **kw):
    try:
        return json.loads(get(url, **kw))
    except Exception:
        return None


CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069]")  # escapes, bidi/zero-width tricks


NONTEXT = re.compile(r"<(script|style|noscript|svg|head|nav|footer)\b.*?</\1\s*>|<!--.*?-->", re.I | re.S)  # code, styling, page chrome


def strip(s):
    """HTML to plain text for untrusted fields; drops control, bidi and zero-width characters (terminal/link spoofing)."""
    s = NONTEXT.sub(" ", str(s or ""))
    return re.sub(r"\s+", " ", CONTROL.sub(" ", html.unescape(re.sub(r"<[^>]+>", " ", s)))).strip()


def pdate(s):
    if not s:
        return None
    try:
        if isinstance(s, (int, float)) or (isinstance(s, str) and s.isdigit()):
            return dt.datetime.fromtimestamp(int(s), dt.timezone.utc)
        s = str(s).replace("Z", "+00:00")
        if re.match(r"\d{4}-\d{2}-\d{2}", s):
            t = s[11:19] if len(s) > 10 else "00:00:00"
            return dt.datetime.fromisoformat(s[:10] + "T" + t).replace(tzinfo=dt.timezone.utc)
        return dt.datetime.strptime(s[:25].strip(), "%a, %d %b %Y %H:%M:%S").replace(tzinfo=dt.timezone.utc)
    except Exception:
        return None


def safe_url(u):
    """Keep only plain http(s) links from untrusted sources (no javascript:, file:, control or bidi characters)."""
    u = CONTROL.sub("", str(u or "")).strip()
    return u if re.match(r"https?://[^\s/]+", u, re.I) else ""


def job(source, sid, title, company, loc, url, text, posted, sal=None, extra=None):
    return dict(source=source, sid=str(sid), title=strip(title), company=strip(company or ""), loc=strip(loc or ""),
                url=safe_url(url), text=strip(text)[:20000], posted=posted.isoformat() if posted else None, sal=sal, extra=extra or {})


# ---------------------------------------------------------------- sources
class NoRedirect(urllib.request.HTTPRedirectHandler):
    """urllib copies every header, Authorization included, to a redirect target: refuse redirects instead."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, f"redirect to {newurl} refused (API key stays here)", headers, fp)


API = urllib.request.build_opener(NoRedirect)


def rr_post(keyf, body):
    """POST with the API key in a header, read into memory only: never in a command line, log or error message."""
    if os.stat(keyf).st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        print(f"remoterocketship: {keyf} is readable by other users; run: chmod 600 {keyf}", file=sys.stderr)
    key = open(keyf).read().strip()
    req = urllib.request.Request("https://www.remoterocketship.com/api/openclaw/jobs/", data=body, method="POST",
                                 headers={"Authorization": "Bearer " + key, "Content-Type": "application/json", "User-Agent": UA})
    with API.open(req, timeout=60) as r:  # fixed https URL above, no user-controlled scheme  # nosec B310
        return json.loads(r.read(20_000_000).decode())


def src_remoterocketship(cfg):
    rr = cfg.get("remoteRocketship") or {}
    keyf = os.path.expanduser(rr.get("apiKeyFile", "~/.config/remoterocketship/api-key"))
    if not os.path.exists(keyf):
        print("remoterocketship: no API key file, skipped", file=sys.stderr)
        return []
    out = []
    for kw in cfg["queries"]:
        for page in range(1, rr.get("maxPages", 3) + 1):
            f = {"keywordFilters": [kw], "showRemoteJobs": True, "itemsPerPage": 50, "page": page}
            if rr.get("seniority"):
                f["seniorityFilters"] = rr["seniority"]
            body = json.dumps({"filters": f, "includeJobDescription": True}).encode()
            try:
                jobs = rr_post(keyf, body).get("jobOpenings") or []
            except urllib.error.HTTPError as e:
                hint = {401: "API key rejected (check the key file)", 403: "membership inactive", 429: "daily limit reached"}.get(e.code, "")
                print(f"remoterocketship: HTTP {e.code} {hint}; stopping this source", file=sys.stderr)
                return out
            except Exception as e:
                print(f"remoterocketship: {type(e).__name__}; retrying", file=sys.stderr)
                time.sleep(3)
                continue
            for j in jobs:
                s = j.get("salaryRange")
                sal = dict(min=s.get("min"), max=s.get("max"), cur=s.get("currencyCode"),
                           per=s.get("salaryType") or s.get("salaryHumanReadableText")) if s else None
                txt = " ".join(str(j.get(k) or "") for k in ("roleDescription", "roleRequirements", "benefits"))
                # RR has no location field; the slug ends with "<location>-remote"
                out.append(job("RemoteRocketship", j["id"], j.get("roleTitle"), (j.get("company") or {}).get("name"),
                               "slug: " + (j.get("slug") or "").replace("-", " "), j.get("url"), txt, pdate(j.get("created_at")), sal))
            if len(jobs) < 50:
                break
            time.sleep(1)
    return out


def src_remoteok(cfg):
    d = getj("https://remoteok.com/api") or []
    return [job("RemoteOK", j.get("id"), j.get("position"), j.get("company"), j.get("location"), j.get("apply_url") or j.get("url"),
                (j.get("description") or "") + " tags: " + " ".join(j.get("tags") or []), pdate(j.get("date")),
                dict(min=j.get("salary_min"), max=j.get("salary_max"), cur="USD", per="year") if j.get("salary_max") else None)
            for j in d[1:] if isinstance(j, dict)]


def src_remotive(cfg):
    """Remotive asks for at most 4 API requests a day and attribution (source name + link back, shown in every report).
    One full-feed request, cached for 6 hours and capped at 4 a day; queries are matched locally."""
    words = [w.lower() for q in cfg["queries"] for w in [q] if w]
    out = []
    for j in (cached_getj(cfg, "remotive", "https://remotive.com/api/remote-jobs", 6, 4) or {}).get("jobs", []):
        hay = (j.get("title", "") + " " + j.get("description", "")[:4000]).lower()
        if words and not any(w in hay for w in words):
            continue
        out.append(job("Remotive", j["id"], j.get("title"), j.get("company_name"), j.get("candidate_required_location"), j.get("url"),
                       j.get("description"), pdate(j.get("publication_date")), {"text": j["salary"]} if j.get("salary") else None))
    return out


def src_himalayas(cfg):
    out = []
    for t in cfg["queries"]:
        for page in range(1, 4):
            jobs = (getj(f"https://himalayas.app/jobs/api/search?q={quote(t)}&page={page}") or {}).get("jobs") or []
            for j in jobs:
                loc = ", ".join(j.get("locationRestrictions") or []) or "unrestricted"
                sal = dict(min=j.get("minSalary"), max=j.get("maxSalary"), cur=j.get("currency") or "USD",
                           per=j.get("salaryPeriod") or "year") if j.get("maxSalary") else None
                out.append(job("Himalayas", j.get("guid") or j.get("applicationLink"), j.get("title"), j.get("companyName"), loc,
                               j.get("applicationLink"), (j.get("description") or "") + " " + (j.get("excerpt") or ""), pdate(j.get("pubDate")), sal))
            if len(jobs) < 20:
                break
    return out


def src_jobicy(cfg):
    out = []
    for t in cfg["queries"]:
        for j in (getj("https://jobicy.com/api/v2/remote-jobs?count=50&tag=" + quote(t)) or {}).get("jobs", []):
            mx = j.get("annualSalaryMax") or j.get("salaryMax")
            sal = dict(min=j.get("annualSalaryMin") or j.get("salaryMin"), max=mx, cur=j.get("salaryCurrency") or "USD",
                       per=j.get("salaryPeriod") or "year") if mx else None
            out.append(job("Jobicy", j["id"], j.get("jobTitle"), j.get("companyName"), j.get("jobGeo"), j.get("url"),
                           j.get("jobDescription") or j.get("jobExcerpt"), pdate(j.get("pubDate")), sal))
    return out


def src_arbeitnow(cfg):
    out = []
    for page in range(1, 8):
        d = getj(f"https://www.arbeitnow.com/api/job-board-api?page={page}") or {}
        for j in d.get("data", []):
            out.append(job("Arbeitnow", j.get("slug"), j.get("title"), j.get("company_name"),
                           (j.get("location") or "") + (" remote" if j.get("remote") else " onsite"), j.get("url"),
                           (j.get("description") or "") + " tags: " + " ".join(j.get("tags") or []), pdate(j.get("created_at"))))
        if not d.get("data"):
            break
    return out


def src_weworkremotely(cfg):
    out = []
    for feed in ["remote-jobs.rss", "categories/remote-programming-jobs.rss", "categories/remote-back-end-programming-jobs.rss",
                 "categories/remote-front-end-programming-jobs.rss", "categories/remote-full-stack-programming-jobs.rss",
                 "categories/remote-design-jobs.rss", "categories/remote-devops-sysadmin-jobs.rss", "categories/all-other-remote-jobs.rss"]:
        x = get("https://weworkremotely.com/" + feed)
        for it in re.findall(r"<item>(.*?)</item>", x, re.S):
            def g(t):
                m = re.search(rf"<{t}>(.*?)</{t}>", it, re.S)
                return (m.group(1) if m else "").replace("<![CDATA[", "").replace("]]>", "")
            comp, _, ttl = strip(g("title")).partition(":")
            out.append(job("WeWorkRemotely", strip(g("guid") or g("link")), ttl or comp, comp, strip(g("region")), strip(g("link")),
                           g("description"), pdate(strip(g("pubDate")))))
    return out


def src_workingnomads(cfg):
    d = getj("https://www.workingnomads.com/api/exposed_jobs/") or []
    return [job("WorkingNomads", j.get("url"), j.get("title"), j.get("company_name"), j.get("location"), j.get("url"),
                (j.get("description") or "") + " tags: " + str(j.get("tags")), pdate(j.get("pub_date"))) for j in d]


def src_getonbrd(cfg):
    out = []
    for t in cfg["queries"]:
        # note: adding expand=... makes this endpoint return nothing
        for j in (getj("https://www.getonbrd.com/api/v0/search/jobs?per_page=100&query=" + quote(t)) or {}).get("data", []):
            a = j.get("attributes", {})
            sal = dict(min=a.get("min_salary"), max=a.get("max_salary"), cur="USD", per="month") if a.get("max_salary") else None
            loc = ("remote " + str(a.get("remote_modality") or "")) if a.get("remote") else "onsite"
            loc += " countries: " + ",".join(a.get("countries") or [])
            out.append(job("GetOnBoard", j.get("id"), a.get("title"), "", loc,
                           (j.get("links") or {}).get("public_url") or f"https://www.getonbrd.com/jobs/{j.get('id')}",
                           " ".join(str(a.get(k) or "") for k in ("description", "functions", "desirable", "benefits")),
                           pdate(a.get("published_at")), sal))
    return out


GUPY_TERMS_WARNING = ("gupy: Gupy's terms of use for candidates forbid aggregating, copying or duplicating parts of the platform, "
                      "including job postings. This source is on because you enabled it; you are responsible for that choice. "
                      "Gupy jobs also appear via other sources (e.g. Himalayas, Remote Rocketship).")


def src_gupy(cfg):
    """Brazil only, OFF by default and never recommended: Gupy's candidate terms forbid aggregating or copying postings.
    Parses __NEXT_DATA__ from the public search page (the JSON APIs return 404)."""
    print(GUPY_TERMS_WARNING, file=sys.stderr)
    out = []
    for t in cfg.get("gupyTerms") or cfg["queries"]:
        for off in range(0, 120, 12):
            url = f"https://portal.gupy.io/job-search/term={quote(t)}" + (f"&offset={off}" if off else "")
            m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', get(url), re.S)
            if not m:
                break
            try:
                d = json.loads(m.group(1))["props"]["pageProps"]["initialJobList"]
            except Exception:
                break
            data = d.get("data") or []
            for j in data:
                out.append(job("Gupy", j["id"], j.get("name"), j.get("careerPageName"),
                               f"{j.get('workplaceType')} {j.get('city') or ''} {j.get('state') or ''} Brazil",
                               j.get("jobUrl"), j.get("description"), pdate(j.get("publishedDate")), None, {"type": j.get("type")}))
            if not data or off + 12 >= (d.get("pagination") or {}).get("total", 0):
                break
    return out


def src_hn(cfg):
    """Latest 'Ask HN: Who is hiring?' thread, found automatically."""
    s = getj("https://hn.algolia.com/api/v1/search_by_date?tags=story,author_whoishiring&query=who%20is%20hiring") or {}
    tid = next((h["objectID"] for h in s.get("hits", []) if h.get("title", "").lower().startswith("ask hn: who is hiring")), None)
    if not tid:
        return []
    out = []
    for c in (getj(f"https://hn.algolia.com/api/v1/items/{tid}") or {}).get("children", []):
        t = strip(c.get("text"))
        if not t or re.match(r"\s*(seeking|looking for|available for)\b", t, re.I):
            continue  # candidates advertising themselves, not jobs
        parts = [p.strip() for p in t.split("|")]
        out.append(job("HN WhoIsHiring", c.get("id"), " | ".join(parts[1:3])[:150] or t[:100], parts[0][:60], " | ".join(parts[:6])[:300],
                       f"https://news.ycombinator.com/item?id={c.get('id')}", t, pdate(c.get("created_at"))))
    return out


def slug_re(words):
    parts = [re.sub(r"[^a-z0-9]+", "-", w.lower()).strip("-") for w in words if w]
    return re.compile("|".join(r"(?:^|-)" + re.escape(p) + r"(?:-|$)" for p in parts if p) or r"$^", re.I)


def src_perfectrole(cfg):
    """perfectrole.app: robots.txt allows the job sitemaps and /jobs/<slug> pages (not /api/ or query URLs).
    Keep slugs that contain a target title keyword or query, then read each page's JSON-LD JobPosting (~1 request/s)."""
    keep = slug_re(cfg["roles"]["titleKeywords"] + cfg["queries"])
    drop = slug_re(cfg["roles"]["excludeTitle"])
    urls = []
    for i in range(10):
        locs = re.findall(r"<loc>([^<]+)</loc>", get(f"https://perfectrole.app/sitemaps/jobs-{i}.xml", timeout=60))
        if not locs:
            break
        urls += [u for u in locs if keep.search(u.rsplit("/", 1)[-1]) and not drop.search(u.rsplit("/", 1)[-1])]
    out = []
    for u in urls[: (cfg.get("perfectRole") or {}).get("maxPages", 400)]:
        h = get(u, timeout=30)
        time.sleep(0.8)
        for m in re.findall(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', h, re.S):
            try:
                d = json.loads(m)
            except Exception:  # skip malformed JSON-LD blocks on third-party pages  # nosec B112
                continue
            for jp in (d if isinstance(d, list) else [d]):
                if not isinstance(jp, dict) or jp.get("@type") != "JobPosting":
                    continue
                jl = jp.get("jobLocation") or []
                jl = jl if isinstance(jl, list) else [jl]
                places = []
                for l in jl:
                    a = (l or {}).get("address") or {}
                    places.append(", ".join(x for x in (a.get("addressLocality"), a.get("addressRegion"), a.get("addressCountry")) if x))
                arl = jp.get("applicantLocationRequirements") or []
                arl = arl if isinstance(arl, list) else [arl]
                req = ", ".join((r or {}).get("name", "") for r in arl if isinstance(r, dict))
                remote = jp.get("jobLocationType") == "TELECOMMUTE"
                loc = ("remote " if remote else "onsite ") + (req or "; ".join(p for p in places if p))
                bs = jp.get("baseSalary") or {}
                bv = bs.get("value") or {}
                mx = bv.get("maxValue") or bv.get("value")
                sal = dict(min=bv.get("minValue"), max=mx, cur=bs.get("currency"), per=str(bv.get("unitText") or "").lower()) if mx else None
                out.append(job("PerfectRole", u.rsplit("/", 1)[-1].split("-")[0], jp.get("title"), (jp.get("hiringOrganization") or {}).get("name"),
                               loc, u, jp.get("description"), pdate(jp.get("datePosted")), sal, {"validThrough": jp.get("validThrough")}))
    return out


def src_fourdayweek(cfg):
    """4dayweek.io public API (v2, no key; 60 requests/min). It asks for a link back: show the source and job link in reports.
    New listings can take up to 48 hours to appear."""
    out = []
    for t in cfg["queries"]:
        d = getj("https://4dayweek.io/api/v2/jobs?work_arrangement=remote&posted_after=60&limit=100&q=" + quote(t)) or {}
        for j in d.get("data") or []:
            locs = j.get("locations") or []
            where = "; ".join(f"{x.get('work_arrangement') or ''} {x.get('country') or x.get('continent') or ''}".strip() for x in locs)
            mx = j.get("salary_max")
            sal = dict(min=(j.get("salary_min") or 0) / 100 or None, max=mx / 100, cur=j.get("salary_currency") or "USD",
                       per=j.get("salary_period") or "year") if mx else None
            out.append(job("4dayweek", j.get("id") or j.get("slug"), j.get("title"), (j.get("company") or {}).get("name"),
                           f"{j.get('work_arrangement') or ''} {where}", j.get("url"),
                           f"{j.get('description') or ''} schedule: {j.get('schedule_type') or ''} level: {j.get('level') or ''}",
                           pdate(j.get("posted_at")), sal))
    return out


FH_REGION = {"global": "Worldwide", "latam": "LATAM", "north_america": "North America", "eu": "Europe", "uk": "United Kingdom",
             "mena": "Middle East", "africa": "Africa", "apac": "Asia-Pacific", "cis": "CIS"}


def fh_salary(j):
    """Pay from FreeHire's enrichment (salary_min/max/currency/period), or the job's own `salary` field. A missing
    currency is guessed from the text's symbol (EUR, GBP, BRL); otherwise the filter assumes USD."""
    e = j.get("enrichment") or {}
    lo, hi = e.get("salary_min"), e.get("salary_max")
    per, cur = e.get("salary_period"), e.get("salary_currency")
    if not hi and isinstance(j.get("salary"), dict):
        lo, hi, per, cur = j["salary"].get("min"), j["salary"].get("max"), j["salary"].get("period"), j["salary"].get("currency") or cur
    if not hi:
        return None
    if not cur:
        text = str(j.get("description") or "")
        cur = "BRL" if "R$" in text else "EUR" if "€" in text else "GBP" if "£" in text else None
    return dict(min=lo or hi, max=hi, cur=cur, per=per or "year")


def src_freehire(cfg):
    """freehire.me: open-source search over ~490 company job boards, de-duplicated, with region and freshness tags.
    Public API, no key for personal non-commercial use (300 requests/min per IP; commercial display needs a paid plan).
    Two remote searches per query: jobs open worldwide, and jobs open to the user's country of residence (person.residence).
    Region tags can be wrong, so the location is rebuilt from the posting and eligibility is still checked.
    Jobs from the residence search get the country code appended, e.g. "São Carlos, SP (BR)"."""
    res = ((cfg.get("person") or {}).get("residence") or "").lower()
    scopes = ["regions=global"] + ([f"countries={quote(res)}"] if re.fullmatch(r"[a-z]{2}", res) else [])
    out, seen = [], set()
    for t in cfg["queries"]:
        for scope in scopes:
            d = getj(f"https://freehire.me/api/v1/jobs/search?work_mode=remote&limit=100&{scope}&q=" + quote(t)) or {}
            for j in d.get("data") or []:
                sid = j.get("public_slug")
                if not sid or sid in seen or j.get("closed_at"):
                    continue
                seen.add(sid)
                regions = j.get("regions") or []
                if j.get("location"):
                    where = j["location"]
                elif "global" in regions or len(regions) >= 5:
                    where = "Worldwide"
                else:
                    where = ", ".join(FH_REGION.get(r, r) for r in regions)
                if (scope.startswith("countries=") and set(EL.countries(where)) <= {res.upper()}
                        and not re.search(rf"(?<![A-Za-z]){res.upper()}(?![A-Za-z])", where)):
                    # From the residence-country search, and the location names no other country ("São Carlos, SP",
                    # "Remote (BR)"): tag it with the country code so the filter knows it is the user's country.
                    where += f" ({res.upper()})"
                out.append(job("FreeHire", sid, j.get("title"), j.get("company"), f"remote {where}",
                               j.get("url") or j.get("apply_url"), j.get("description"), pdate(j.get("posted_at")), fh_salary(j)))
    return out


def src_jobgether(cfg):
    """jobgether.com search API, documented for AI agents (robots.txt allows it). Up to 25 results a page, 2 pages per query.
    Locations: filters.md -> "jobgether": {"locations": [...]} (country slugs like "brazil", or "anywhere"). Links are Jobgether pages."""
    locs = ",".join((cfg.get("jobgether") or {}).get("locations") or ["anywhere"])
    out, seen = [], set()
    for t in cfg["queries"]:
        for page in (1, 2):
            d = getj(f"https://jobgether.com/api/v1/jobs?limit=25&page={page}&locations={quote(locs)}&keyword=" + quote(t)) or {}
            for j in d.get("jobs") or []:
                if j.get("id") in seen:
                    continue
                seen.add(j.get("id"))
                sal = None
                m = re.fullmatch(r"\s*([\d.]+)\s*-\s*([\d.]+)\s*([A-Z]{3})\s*", str(j.get("salaryRange") or ""))
                if m:
                    lo, hi = float(m.group(1)), float(m.group(2))
                    sal = dict(min=lo, max=hi, cur=m.group(3), per="year" if hi >= 20000 else "month")
                out.append(job("Jobgether", j.get("id"), j.get("title"), j.get("company"), f"{j.get('remote') or ''} {j.get('location') or ''}",
                               j.get("url"), f"{j.get('contractType') or ''} {j.get('experience') or ''} {' '.join(j.get('jobFunctions') or [])}",
                               pdate(j.get("postedAt")), sal))
            if not (d.get("pagination") or {}).get("hasMore"):
                break
    return out


def src_workablejobs(cfg):
    """jobs.workable.com: one search across every employer that uses Workable. Remote jobs only, first 2 pages per query.
    Undocumented JSON behind the public site (its robots.txt allows it; no automation clause in its terms, checked 2026-12): off by default."""
    out, seen = [], set()
    for t in cfg["queries"]:
        cursor = None
        for _ in range(2):
            d = getj("https://jobs.workable.com/api/v1/jobs?workplace=remote&query=" + quote(t) + (f"&pageToken={quote(cursor)}" if cursor else "")) or {}
            for j in d.get("jobs") or []:
                if j.get("id") in seen:  # the same job matches several queries
                    continue
                seen.add(j.get("id"))
                lo = j.get("location") or {}
                where = ", ".join(x for x in (lo.get("city"), lo.get("subregion"), lo.get("countryName")) if x)
                out.append(job("Workable", j.get("id"), j.get("title"), (j.get("company") or {}).get("title"),
                               f"{j.get('workplace') or ''} {where}", j.get("url"),
                               " ".join(str(j.get(k) or "") for k in ("description", "requirementsSection", "benefitsSection")),
                               pdate(j.get("created"))))
            cursor = d.get("nextPageToken")
            if not cursor:
                break
    return out


ATS_APIS = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{}/jobs?content=true",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{}?includeCompensation=true",
    "lever": "https://api.lever.co/v0/postings/{}?mode=json",
    "lever_eu": "https://api.eu.lever.co/v0/postings/{}?mode=json",  # boards on jobs.eu.lever.co (Greenhouse EU boards answer on the main API)
    "workable": "https://apply.workable.com/api/v1/widget/accounts/{}?details=true",
    "smartrecruiters": "https://api.smartrecruiters.com/v1/companies/{}/postings?limit=100",
    "breezy": "https://{}.breezy.hr/json",  # the slug is a subdomain: checked against SLUG_RE first
    "recruitee": "https://{}.recruitee.com/api/offers/",
}
SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")  # a board slug from filters.md, never a host, path or query


def ats_title_re(cfg):
    words = cfg["roles"]["titleKeywords"] + [w for q in cfg["queries"] for w in q.split() if len(w) > 3]
    return re.compile("|".join(re.escape(w) for w in words if w) or r"$^", re.I)


def ats_board(kind, slug, title_re):
    """One company's public job board. Keeps titles that match the target keywords."""
    if not SLUG_RE.match(slug or "") or (kind in ("breezy", "recruitee") and "." in slug):
        return []
    d = getj(ATS_APIS[kind].format(slug))
    out = []
    if kind == "greenhouse":
        for j in (d or {}).get("jobs") or []:
            if title_re.search(j.get("title") or ""):
                out.append(job("ATS:greenhouse", f"{slug}-{j.get('id')}", j.get("title"), j.get("company_name") or slug,
                               (j.get("location") or {}).get("name"), j.get("absolute_url"), html.unescape(j.get("content") or ""),
                               pdate(j.get("first_published") or j.get("updated_at"))))
    elif kind == "ashby":
        for j in (d or {}).get("jobs") or []:
            if not title_re.search(j.get("title") or ""):
                continue
            wt = j.get("workplaceType") or ("Remote" if j.get("isRemote") else "")  # isRemote is also true for Hybrid jobs
            locs = [j.get("location") or ""] + [x.get("location", "") for x in j.get("secondaryLocations") or []]
            comp = (j.get("compensation") or {}).get("compensationTierSummary")
            out.append(job("ATS:ashby", f"{slug}-{j.get('id')}", j.get("title"), slug, f"{wt} " + "; ".join(x for x in locs if x),
                           j.get("jobUrl"), (j.get("descriptionPlain") or "") + (f" Compensation: {comp}" if comp else ""),
                           pdate(j.get("publishedAt"))))
    elif kind in ("lever", "lever_eu"):
        for j in d if isinstance(d, list) else []:
            if not title_re.search(j.get("text") or ""):
                continue
            c = j.get("categories") or {}
            sr = j.get("salaryRange") or None
            sal = dict(min=sr.get("min"), max=sr.get("max"), cur=sr.get("currency"), per=str(sr.get("interval") or "").replace("per-", "")) if sr else None
            text = " ".join(str(j.get(k) or "") for k in ("descriptionPlain", "additionalPlain")) + " " + " ".join(strip(x.get("content")) for x in j.get("lists") or [])
            out.append(job("ATS:lever", f"{slug}-{j.get('id')}", j.get("text"), slug,
                           f"{j.get('workplaceType') or ''} {c.get('location') or ''} {' '.join(c.get('allLocations') or [])}",
                           j.get("hostedUrl"), text, pdate(j["createdAt"] // 1000) if j.get("createdAt") else None, sal))
    elif kind == "workable":
        for j in (d or {}).get("jobs") or []:
            if title_re.search(j.get("title") or ""):
                loc = ("remote " if j.get("telecommuting") else "") + ", ".join(x for x in (j.get("city"), j.get("state"), j.get("country")) if x)
                out.append(job("ATS:workable", f"{slug}-{j.get('shortcode')}", j.get("title"), d.get("name") or slug, loc,
                               j.get("url") or j.get("shortlink"), j.get("description") or "", pdate(j.get("published_on") or j.get("created_at"))))
    elif kind == "smartrecruiters":
        for j in (d or {}).get("content") or []:
            if not title_re.search(j.get("name") or ""):
                continue
            lo = j.get("location") or {}
            wt = "remote" if lo.get("remote") else "hybrid" if lo.get("hybrid") else "onsite"
            jid = str(j.get("id") or "")
            detail = getj(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings/{quote(jid)}") or {}  # the list has no description
            sec = (detail.get("jobAd") or {}).get("sections") or {}
            text = " ".join(strip((sec.get(k) or {}).get("text")) for k in ("jobDescription", "qualifications", "additionalInformation"))
            out.append(job("ATS:smartrecruiters", f"{slug}-{jid}", j.get("name"), (j.get("company") or {}).get("name") or slug,
                           f"{wt} {lo.get('fullLocation') or lo.get('country') or ''}", f"https://jobs.smartrecruiters.com/{slug}/{quote(jid)}",
                           text, pdate(j.get("releasedDate"))))
    elif kind == "breezy":
        for j in d if isinstance(d, list) else []:
            if not title_re.search(j.get("name") or ""):
                continue
            locs = j.get("locations") or [j.get("location") or {}]
            remote = any(x.get("is_remote") for x in locs)
            where = "; ".join(x.get("name") or (x.get("country") or {}).get("name") or "" for x in locs)
            detail = " ".join(str((x.get("remote_details") or {}).get("label") or "") for x in locs)
            out.append(job("ATS:breezy", f"{slug}-{j.get('id')}", j.get("name"), (j.get("company") or {}).get("name") or slug,
                           f"{'remote' if remote else 'onsite'} {where} {detail}", j.get("url"),
                           f"{(j.get('type') or {}).get('name') or ''} {j.get('salary') or ''}", pdate(j.get("published_date"))))
    elif kind == "recruitee":
        for j in (d or {}).get("offers") or []:
            if not title_re.search(j.get("title") or ""):
                continue
            wt = "remote" if j.get("remote") else "hybrid" if j.get("hybrid") else "onsite"
            sal = j.get("salary") or {}
            sal = dict(min=sal.get("min"), max=sal.get("max"), cur=sal.get("currency"), per=sal.get("period")) if sal.get("max") else None
            out.append(job("ATS:recruitee", f"{slug}-{j.get('id')}", j.get("title"), j.get("company_name") or slug,
                           f"{wt} {j.get('location') or ''}", j.get("careers_url"),
                           f"{j.get('description') or ''} {j.get('requirements') or ''}", pdate(j.get("published_at") or j.get("created_at")), sal))
    return out


def src_ats(cfg):
    """Companies' own job boards (Greenhouse, Ashby, Lever, Workable, SmartRecruiters, Breezy, Recruitee) listed in filters.md -> atsBoards.
    Catches openings before the aggregators do. Find a company's slug with: scan.py --probe-ats name1,name2"""
    title_re = ats_title_re(cfg)
    pairs = [(k, s) for k, slugs in cfg["atsBoards"].items() if k in ATS_APIS for s in slugs]
    out = []
    with ThreadPoolExecutor(8) as ex:
        for r in ex.map(lambda p: ats_board(p[0], p[1], title_re), pairs):
            out += r
    return out


def probe_ats(slugs):
    """Which job-board systems answer for these company slugs, and how many jobs each lists."""
    for s in slugs:
        hits = []
        for kind, url in ATS_APIS.items():
            d = getj(url.format(s), timeout=20)
            n = len(d) if isinstance(d, list) else len((d or {}).get("jobs") or []) if isinstance(d, dict) and "jobs" in d else None
            if n:  # an empty board looks the same as a missing one on some systems
                hits.append(f"{kind} ({n} jobs)")
        print(f"{s}: {', '.join(hits) or 'not found (try another slug: name, name-ai, namehq…)'}")


SOURCES = {name[4:]: fn for name, fn in list(globals().items()) if name.startswith("src_")}


def board_counts(cfg, jobs):
    """Title-matched jobs per company board ("kind/slug" -> n), zeros included. Job ids start with "<slug>-"."""
    counts = {f"{k}/{s}": 0 for k, slugs in cfg["atsBoards"].items() if k in ATS_APIS for s in slugs}
    for j in jobs:
        if not j.get("source", "").startswith("ATS:"):
            continue
        label = j["source"][4:]  # lever_eu boards are labelled "lever"
        hits = [f"{k}/{s}" for k, slugs in cfg["atsBoards"].items() if k in ATS_APIS and k.split("_")[0] == label
                for s in slugs if j.get("sid", "").startswith(s + "-")]
        if hits:
            counts[max(hits, key=len)] += 1
    return counts


def log_health(scans_dir, stats, boards, partial):
    """One line per scan in scans/health.jsonl: jobs per source and per company board (insights.py sources / boards read it)."""
    row = {"date": dt.date.today().isoformat(), "time": f"{dt.datetime.now():%H:%M}", "partial": partial, "sources": stats, "boards": boards}
    with open(os.path.join(scans_dir, "health.jsonl"), "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workspace", required=True)
    ap.add_argument("--only", help="comma-separated source names: " + ",".join(SOURCES))
    ap.add_argument("--probe-ats", help="comma-separated company slugs: find which job-board system each uses, then exit")
    a = ap.parse_args()
    if a.probe_ats:
        return probe_ats([x.strip() for x in a.probe_ats.split(",") if x.strip()])
    ws = os.path.abspath(os.path.expanduser(a.workspace))
    cfg = load_config(ws)
    cfg["_workspace"] = ws
    enabled = [s for s, on in cfg["sources"].items() if on and s in SOURCES
               and (s != "ats" or any(cfg["atsBoards"].values()))]  # no company boards listed yet: nothing to scan
    if a.only:
        enabled = [s.strip() for s in a.only.split(",") if s.strip()]
        bad = [s for s in enabled if s not in SOURCES]
        if bad:
            raise SystemExit(f"unknown source(s): {', '.join(bad)}. Valid: {', '.join(SOURCES)}")
    allj, stats = [], {}
    with ThreadPoolExecutor(6) as ex:
        futs = {s: ex.submit(SOURCES[s], cfg) for s in enabled}
        for s, fu in futs.items():
            try:
                r = fu.result()
            except Exception as e:
                print("ERR", s, repr(e), file=sys.stderr)
                r = []
            stats[s] = len(r)
            if not r:
                print(f"{s}: 0 jobs (network problem, key, rate limit or no match?)", file=sys.stderr)
            allj += r
    out = os.path.join(ws, "search", "scans")
    os.makedirs(out, exist_ok=True)
    fn = os.path.join(out, f"raw-{dt.date.today().isoformat()}.json")
    if a.only:  # a partial scan (--only) never becomes the day's main file, which filter.py reads
        fn = fn.replace(".json", f"-{dt.datetime.now():%H%M}-only.json")
    elif os.path.exists(fn):  # never replace a good same-day scan with an empty or much smaller one
        prev = len(read_json(fn))
        if len(allj) < prev / 2:
            fn = fn.replace(".json", f"-{dt.datetime.now():%H%M}.json")
            print(f"this scan ({len(allj)} jobs) is much smaller than today's earlier one ({prev}); kept that and saved this as {os.path.basename(fn)}",
                  file=sys.stderr)
    write_atomic(fn, json.dumps(allj))
    log_health(out, stats, board_counts(cfg, allj) if "ats" in enabled else {}, bool(a.only))
    print(json.dumps(stats), "total", len(allj))
    print("saved", fn)


if __name__ == "__main__":
    main()
