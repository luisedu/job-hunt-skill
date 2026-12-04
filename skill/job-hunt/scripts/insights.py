#!/usr/bin/env python3
"""Reports that turn the scans and the outcome log into decisions. Read-only unless you pass --add.

Usage:
  python3 insights.py --workspace WS employers [--days 90] [--suggest-ats] [--add]   # who keeps hiring people like you
  python3 insights.py --workspace WS companies [--company NAME]                     # each company's track record
  python3 insights.py --workspace WS skills [--top 25]                              # market skill gaps
  python3 insights.py --workspace WS weekly [--days 7]                              # search health + one suggestion
  python3 insights.py --workspace WS due [--ics] [--drafts]                         # what needs attention today (run at session start)
  python3 insights.py --workspace WS funnel                                         # the stage where the search loses + lessons
  python3 insights.py --workspace WS sources [--runs 14]                            # sources returning 0 jobs scan after scan
  python3 insights.py --workspace WS boards [--runs 14] [--remove kind/slug ...]    # company boards that never match
  python3 insights.py --workspace WS brief [--lang en|pt] [--out FILE]              # Markdown summary for a mentor or coach

Small numbers (n < MIN_N) are reported as counts "k/n", never as percentages; each report says so once.
"""
import argparse, collections, datetime as dt, glob, json, os, re, statistics, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import load_config, write_atomic, read_json  # noqa: E402
import eligibility as EL  # noqa: E402
from outcomes import FUNNEL, MIN_N, Log, job_id, rate, reached_by_job  # noqa: E402

NOT_HIRING_HERE = re.compile(r"onsite|not remote|restricted|company excluded|role excluded|hybrid", re.I)  # stale/repost still count as "they hire"
REPLY = {"screening", "interview", "offer", "hired", "rejected"}
ENDED = {"rejected", "ghosted", "withdrawn", "offer", "hired"}
VOCAB = {  # generic tech vocabulary; users add their own via filters.md -> skills.extra
    "languages": ["python", "c++", "c#", "java", "kotlin", "swift", "go", "r", "rust", "javascript", "typescript", "scala", "matlab", "sql", "bash", "cuda"],
    "ml": ["pytorch", "tensorflow", "keras", "jax", "scikit-learn", "xgboost", "hugging face", "transformers", "onnx", "tensorrt", "openvino", "tflite",
           "quantization", "distillation", "mlflow", "weights & biases", "kubeflow", "dvc", "ray", "triton", "vllm", "llm", "rag", "langchain",
           "reinforcement learning", "diffusion", "vlm", "multimodal", "foundation model", "fine-tuning", "mlops"],
    "vision": ["computer vision", "opencv", "yolo", "detectron", "mmdetection", "object detection", "segmentation", "tracking", "ocr", "pose estimation",
               "slam", "point cloud", "lidar", "depth estimation", "3d", "stereo", "camera calibration", "nerf", "gaussian splatting", "video", "image processing",
               "anomaly detection", "edge", "embedded", "jetson", "sensor fusion", "kalman"],
    "data": ["pandas", "numpy", "spark", "airflow", "dbt", "kafka", "postgresql", "mysql", "mongodb", "redis", "elasticsearch", "bigquery", "snowflake", "databricks"],
    "cloud": ["aws", "gcp", "azure", "sagemaker", "lambda", "s3", "docker", "kubernetes", "terraform", "ci/cd", "linux", "git", "grpc", "rest api", "fastapi", "flask"],
    "systems": ["backend", "microservices", "distributed systems", "data pipelines", "real-time", "streaming", "low latency", "signal processing",
                "state estimation", "numerical methods", "robotics", "ros", "depth camera", "pose estimation", "ml infrastructure", "model deployment",
                "inference", "profiling", "multithreading", "concurrency", "embedded linux", "fpga"],
    "web_mobile": ["react", "next.js", "vue", "angular", "node.js", "django", "ios", "android", "flutter", "react native", "graphql"],
}


# ------------------------------------------------------------------ data
def scan_date(path):
    m = re.search(r"(\d{4}-\d{2}-\d{2})", os.path.basename(path))
    return m.group(1) if m else None


def gross(j):
    p = j.get("pay_monthly") or j.get("brl")
    return (p[0] + p[1]) / 2 if p else None


def load_results(ws, cfg, days=None, today=None):
    """Relevant jobs from every results file, one per job id (newest copy), with first/last seen dates."""
    today = today or dt.date.today()
    jobs = {}
    for path in sorted(glob.glob(os.path.join(ws, "search", "scans", "results-????-??-??.json"))):
        d = scan_date(path)
        if days and (today - dt.date.fromisoformat(d)).days > days:
            continue
        res = read_json(path)
        for j in res.get("keep", []) + res.get("excluded", []):
            jid = job_id(j["company"], j["title"])
            first = jobs[jid]["first_seen"] if jid in jobs else d
            j = dict(j, first_seen=first, last_seen=d, job=jid)
            if not j.get("eligibility") and cfg["person"].get("residence"):
                j["eligibility"] = EL.eligibility(j, cfg["person"])["verdict"]
            jobs[jid] = j
    return list(jobs.values())


def company_key(name):
    return job_id(name, "x").split("/")[0]


# ------------------------------------------------------------------ employers
def employers(ws, cfg, days=90, today=None):
    rows = collections.defaultdict(lambda: {"eligible": 0, "relevant": 0, "titles": set(), "sources": set(), "first": None, "last": None, "names": collections.Counter()})
    for j in load_results(ws, cfg, days, today):
        if not j.get("company", "").strip():
            continue
        r = rows[company_key(j["company"])]
        r["names"][j["company"]] += 1
        r["relevant"] += 1
        if j.get("eligibility") in ("eligible", "likely") and not any(NOT_HIRING_HERE.search(x) for x in j.get("reasons", [])):
            r["eligible"] += 1
            r["titles"].add(j["title"])
            r["sources"].update(j.get("sources") or [j.get("source")])
            r["first"] = min(filter(None, [r["first"], j["first_seen"]]))
            r["last"] = max(filter(None, [r["last"], j["last_seen"]]))
    out = [dict(company=r["names"].most_common(1)[0][0], key=k, eligible=r["eligible"], relevant=r["relevant"], titles=sorted(r["titles"]),
                sources=sorted(s for s in r["sources"] if s), first=r["first"], last=r["last"]) for k, r in rows.items() if r["eligible"]]
    out.sort(key=lambda x: x["last"] or "", reverse=True)  # most recent first among equals
    return sorted(out, key=lambda x: -x["eligible"])


def tracked_slugs(cfg):
    return {s.lower() for slugs in cfg.get("atsBoards", {}).values() for s in slugs}


def suggest_ats(cfg, rows, limit=15):
    import verify_company as V
    have, out = tracked_slugs(cfg), []
    for r in rows[:limit]:
        if any(s in have for s in V.slugs(r["company"])):
            continue
        hit = V.ats_board(r["company"])  # "kind/slug (n jobs)"
        if hit:
            kind, slug = hit.split(" ")[0].split("/", 1)
            out.append({"company": r["company"], "kind": kind, "slug": slug, "board": hit})
    return out


def add_ats(ws, found):
    """Write slugs into filters.md -> atsBoards (rewrites the JSON block; the rest of the file is kept)."""
    path = os.path.join(ws, "search", "filters.md")
    md = open(path, encoding="utf-8").read()
    m = re.search(r"```json\s*(\{.*?\})\s*```", md, re.S)
    cfg = json.loads(m.group(1))
    boards = cfg.setdefault("atsBoards", {})
    for f in found:
        lst = boards.setdefault(f["kind"], [])
        if f["slug"] not in lst:
            lst.append(f["slug"])
    new = md[:m.start(1)] + json.dumps(cfg, indent=2, ensure_ascii=False) + md[m.end(1):]
    write_atomic(path, new)
    return boards


# ------------------------------------------------------------------ companies
def companies(ws, only=None, show_all=False):
    rows = Log(ws).load()
    by_job = collections.defaultdict(list)
    for r in rows:
        by_job[r["job"]].append(r)
    comp = collections.defaultdict(lambda: {"names": collections.Counter(), "applied": 0, "replied": 0, "days": [], "ghosted": 0, "rejected": 0,
                                            "offers": 0, "formats": collections.Counter(), "reposts": set(), "checkins": [], "postings": []})
    for jid, evs in by_job.items():
        c = comp[jid.split("/")[0]]
        for e in evs:
            c["names"][e.get("company") or jid] += 1
        if any(e["event"] == "filter" and "repost" in (e.get("reason") or []) for e in evs):
            c["reposts"].add(jid)
        st = [e for e in evs if e["event"] == "stage"]
        sub = sorted(e["date"] for e in evs if (e["event"] == "stage" and e["value"] == "submitted") or (e["event"] == "decision" and e["value"] == "applied"))
        if not sub:
            continue
        c["applied"] += 1
        replies = sorted(e["date"] for e in st if e["value"] in REPLY)
        if replies:
            c["replied"] += 1
            c["days"].append((dt.date.fromisoformat(replies[0]) - dt.date.fromisoformat(sub[0])).days)
        vals = {e["value"] for e in st}
        c["ghosted"] += "ghosted" in vals
        c["rejected"] += "rejected" in vals
        c["offers"] += bool(vals & {"offer", "hired"})
        for e in st:
            d = e.get("data") or {}
            if d.get("format"):
                c["formats"][d["format"] + (f" ({d['vendor']})" if d.get("vendor") else "")] += 1
        c["checkins"] += [e.get("data") or {} for e in evs if e["event"] == "checkin"]
        c["postings"] += [e["posting"] for e in evs if e.get("posting")]
    out = []
    for k, c in comp.items():
        name = c["names"].most_common(1)[0][0]
        if only and company_key(only) != k:
            continue
        if not only and not c["applied"] and not (show_all and c["reposts"]):
            continue
        out.append(dict(company=name, applied=c["applied"], replied=c["replied"], reply_rate=rate(c["replied"], c["applied"]) if c["applied"] else "-",
                        median_days_to_reply=statistics.median(c["days"]) if c["days"] else None, ghosted=c["ghosted"], rejected=c["rejected"],
                        offers=c["offers"], formats=dict(c["formats"]), reposts=len(c["reposts"]), checkins=c["checkins"], postings=c["postings"]))
    return sorted(out, key=lambda x: (-x["applied"], x["company"]))


# ------------------------------------------------------------------ skills
LANG_CONTEXT = re.compile(r"python|java\b|rust|c\+\+|c#|kotlin|typescript|javascript|scala|ruby|php|elixir|swift|node|sql|"
                          r"matlab|julia|sas\b|stata|pandas|statistic|tidyverse|ggplot|shiny|programming|language", re.I)


class InContext:
    """Case-sensitive match of a short language name, accepted only near other languages/tools.
    Avoids "R$ 20.000", "R&D", "go live", "go-to-market", "ready to go"."""

    def __init__(self, pattern, alias=None, window=40):
        self.rx, self.alias, self.window = re.compile(pattern), re.compile(alias, re.I) if alias else None, window

    def search(self, text):
        if self.alias and self.alias.search(text):
            return True
        for m in self.rx.finditer(text):
            context = text[max(0, m.start() - self.window):m.start()] + " " + text[m.end():m.end() + self.window]
            if LANG_CONTEXT.search(context):
                return True
        return False


SPECIAL = {
    "go": InContext(r"(?<![\w-])Go(?![\w-]|\s+(?:live|to|ahead|beyond|back)\b)", alias=r"\bgolang\b|\bgo (?:lang|programming)\b"),
    "r": InContext(r"(?<![\w$&-])R(?![\w$&\-.]|\s*\$|\s*&)", alias=r"\bR (?:language|programming|studio)\b|\bRStudio\b|\btidyverse\b"),
}


def term_re(t):
    t = t.lower()
    return SPECIAL.get(t) or re.compile(r"(?<![a-z0-9+#])" + re.escape(t) + r"(?![a-z0-9+#])", re.I)


def profile_terms(ws):
    """(have_text, do_not_claim_text) from curriculum/profile.md."""
    p = os.path.join(ws, "curriculum", "profile.md")
    if not os.path.exists(p):
        return "", ""
    md = open(p, encoding="utf-8").read()
    m = re.search(r"^#+\s*do not claim.*?$(.*?)(?=^#+\s|\Z)", md, re.M | re.S | re.I)
    if not m:
        return md, ""
    return md[:m.start()] + md[m.end():], m.group(1)


def skills(ws, cfg, top=25):
    jobs = load_results(ws, cfg)
    vocab = sorted({t.lower() for ts in VOCAB.values() for t in ts} | {t.lower() for t in cfg["roles"]["textKeywords"] + cfg["roles"]["titleKeywords"]}
                   | {t.lower() for t in (cfg.get("skills") or {}).get("extra", [])} | {k.lower() for k in cfg["fit"] if re.fullmatch(r"[\w .+#-]+", k)})
    have, dnc = profile_terms(ws)
    texts = [(j["title"] + " " + j.get("text", ""), gross(j)) for j in jobs]
    n = len(texts)
    out = []
    for t in vocab:
        rx = term_re(t)
        with_pay, without_pay, hits = [], [], 0
        for txt, g in texts:
            if rx.search(txt):
                hits += 1
                if g:
                    with_pay.append(g)
            elif g:
                without_pay.append(g)
        if not hits:
            continue
        status = "gap (listed in Do NOT claim)" if dnc and rx.search(dnc) else "have" if rx.search(have) else "gap"
        pay = None
        if len(with_pay) >= MIN_N and len(without_pay) >= MIN_N:
            pay = round(statistics.median(with_pay) / statistics.median(without_pay) - 1, 2)
        out.append(dict(skill=t, jobs=hits, share=hits / n if n else 0, status=status, pay_vs_without=pay, n_pay=(len(with_pay), len(without_pay))))
    out.sort(key=lambda x: -x["jobs"])
    return {"jobs": n, "gaps": [x for x in out if x["status"] != "have"][:top], "strengths": [x for x in out if x["status"] == "have"][:top],
            "pay_linked": sorted([x for x in out if x["pay_vs_without"] is not None], key=lambda x: -x["pay_vs_without"])[:10]}


# ------------------------------------------------------------------ weekly
def weekly(ws, days=7, today=None):
    today = today or dt.date.today()
    rows = Log(ws).load()
    start, prev = today - dt.timedelta(days=days), today - dt.timedelta(days=2 * days)

    def in_win(r, a, b):
        return a < dt.date.fromisoformat(r["date"]) <= b

    def summary(a, b):
        w = [r for r in rows if in_win(r, a, b)]
        return {"scans": len({r["date"] for r in w if r["event"] == "filter"}),
                "kept": len({r["job"] for r in w if r["event"] == "filter" and r["value"] == "keep"}),
                "applied": len({r["job"] for r in w if (r["event"] == "decision" and r["value"] == "applied") or (r["event"] == "stage" and r["value"] == "submitted")}),
                "skipped": len({r["job"] for r in w if r["event"] == "decision" and r["value"] == "skipped"}),
                "replies": len({r["job"] for r in w if r["event"] == "stage" and r["value"] in REPLY}),
                "interviews": len({r["job"] for r in w if r["event"] == "stage" and r["value"] == "interview"})}

    by_job = collections.defaultdict(list)
    for r in rows:
        if r["event"] in ("stage", "decision"):
            by_job[r["job"]].append(r)
    channels = collections.defaultdict(lambda: [0, 0])
    ghost, follow = [], []
    for jid, evs in by_job.items():
        sub = sorted([e for e in evs if (e["event"] == "stage" and e["value"] == "submitted") or (e["event"] == "decision" and e["value"] == "applied")],
                     key=lambda e: e["date"])
        if not sub:
            continue
        ch = next(((e.get("data") or {}).get("channel") for e in evs if (e.get("data") or {}).get("channel")), "unknown")
        vals = {e["value"] for e in evs if e["event"] == "stage"}
        channels[ch][0] += 1
        channels[ch][1] += bool(vals & REPLY)
        age = (today - dt.date.fromisoformat(sub[0]["date"])).days
        name = sub[0].get("company") or jid
        if not vals & (REPLY | ENDED):
            if age >= 21:
                ghost.append((name, age))
            elif age >= 5:
                follow.append((name, age))
    cur, before = summary(start, today), summary(prev, start)
    tips = []
    for ch, (a, rp) in channels.items():
        if a >= MIN_N and rp == 0:
            tips.append(f"{a} applications via {ch} and no reply: spend less time on that channel")
    kept_open = len({r["job"] for r in rows if r["event"] == "filter" and r["value"] == "keep" and in_win(r, start, today)} - set(by_job))
    if kept_open and not cur["applied"]:
        tips.append(f"{kept_open} kept jobs this week with no decision: apply or skip (and log why)")
    if ghost:
        tips.append("no reply for 3+ weeks: " + ", ".join(f"{n} ({a}d)" for n, a in ghost) + ". Follow up once or close as ghosted")
    pending = due(ws, today)["checkins"]
    if pending:
        tips.insert(0, "retention check-in due: " + ", ".join(f"{n} ({lab})" for n, lab, _ in pending))
    fv = funnel(ws)["verdict"]
    if fv.startswith("you lose"):
        tips.append(fv)
    ct = channel_tip(rows)
    if ct:
        tips.append(ct)
    if follow:
        tips.append("follow-up due (5-20 days, no reply): " + ", ".join(f"{n} ({a}d)" for n, a in follow) + ". One short polite message each")
    if not tips:
        total = sum(a for a, _ in channels.values())
        tips.append("too few applications to compare channels yet" if total < 10 else "no warning signs this week")
    return {"window": f"{start + dt.timedelta(days=1)}..{today}", "this": cur, "previous": before,
            "channels": {c: {"applied": a, "replied": rp, "reply_rate": rate(rp, a)} for c, (a, rp) in channels.items()},
            "follow_up": follow, "ghost_risk": ghost, "suggestion": tips[0], "other_tips": tips[1:]}


# ------------------------------------------------------------------ due
CHECKINS = [("30d", 30), ("90d", 90), ("180d", 180), ("365d", 365)]


def due(ws, today=None):
    """Follow-ups, ghost risk, upcoming interviews and retention check-ins that are due."""
    today = today or dt.date.today()
    rows = Log(ws).load()
    by_job = collections.defaultdict(list)
    for r in rows:
        by_job[r["job"]].append(r)
    out = {"follow_up": [], "ghost_risk": [], "interviews": [], "checkins": [], "interview_times": [], "drafts": []}
    try:
        home_tz = load_config(ws, require_queries=False)["person"].get("timezone") or ""
    except (OSError, SystemExit, ValueError):
        home_tz = ""
    for jid, evs in by_job.items():
        name = next((e.get("company") for e in evs if e.get("company")), jid)
        st = {e["value"]: e["date"] for e in sorted(evs, key=lambda e: e["date"]) if e["event"] == "stage"}
        sub = min([e["date"] for e in evs if (e["event"] == "stage" and e["value"] == "submitted") or (e["event"] == "decision" and e["value"] == "applied")] or [None], key=lambda x: x or "9")
        if sub and not set(st) & (REPLY | ENDED):
            age = (today - dt.date.fromisoformat(sub)).days
            nudged = st.get("followed_up")
            if age >= 21:
                out["ghost_risk"].append((name, age))
            elif age >= 5 and not (nudged and (today - dt.date.fromisoformat(nudged)).days < 7):
                out["follow_up"].append((name, age))
                title = next((e.get("title") for e in evs if e.get("title")), "the role")
                out["drafts"].append((name, followup_draft(name, title, sub, bool(nudged))))
        # Only the newest booking counts: an older "scheduled" was moved or cancelled, and a later
        # event marked done/cancelled means the interview is no longer ahead.
        booked = [i for i, e in enumerate(evs) if e["event"] == "stage" and (e.get("data") or {}).get("scheduled")]
        latest = []
        if booked:
            i = booked[-1]
            if not any((e.get("data") or {}).get("done") or (e.get("data") or {}).get("cancelled") for e in evs[i + 1:]):
                latest = [evs[i]]
        for e in latest:
            when = (e.get("data") or {}).get("scheduled")
            if e["event"] == "stage" and when and re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(when)):
                d = (dt.date.fromisoformat(when) - today).days
                if 0 <= d <= 7 and not set(st) & ENDED:
                    out["interviews"].append((name, when))
        for e in latest:
            d = e.get("data") or {}
            when = str(d.get("scheduled") or "")
            if e["event"] == "stage" and re.fullmatch(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}", when) and not set(st) & ENDED:
                if 0 <= (dt.date.fromisoformat(when[:10]) - today).days <= 7:
                    out["interview_times"].append(interview_time(name, when, d.get("tz"), home_tz, e.get("title")))
        if "hired" in st:
            done = {e["value"] for e in evs if e["event"] == "checkin"}
            if "left" not in done:
                hired = dt.date.fromisoformat(st["hired"])
                for label, days in CHECKINS:
                    if label not in done and (today - hired).days >= days:
                        out["checkins"].append((name, label, str(hired + dt.timedelta(days=days))))
                        break  # one pending check-in per job: the earliest
    out["interviews"] = sorted(set(out["interviews"]), key=lambda x: x[1])
    uniq = {(x["company"], x["utc"]): x for x in out["interview_times"]}
    out["interview_times"] = sorted(uniq.values(), key=lambda x: x["utc"])
    return out


def zone(name):
    """IANA name ("Europe/Dublin") or a fixed offset ("UTC-3", "GMT+5:30"). None if unknown."""
    from zoneinfo import ZoneInfo
    name = (name or "").strip()
    m = re.fullmatch(r"(?:UTC|GMT)?\s*([+-])(\d{1,2})(?::?(\d{2}))?", name, re.I)
    if m:
        delta = dt.timedelta(hours=int(m.group(2)), minutes=int(m.group(3) or 0))
        return dt.timezone(delta if m.group(1) == "+" else -delta, name)
    if name.upper() in ("UTC", "GMT", "Z"):
        return dt.timezone.utc
    try:
        return ZoneInfo(name) if name else None
    except (KeyError, ValueError, OSError):
        return None


def interview_time(company, when, their_tz, home_tz, title=None):
    """The interview in both time zones. Without the company's zone, the time is taken as the user's own (and says so)."""
    home, there = zone(home_tz), zone(their_tz)
    naive = dt.datetime.fromisoformat(when.replace(" ", "T"))
    start = naive.replace(tzinfo=there or home or dt.timezone.utc)
    local = start.astimezone(home) if home else start
    note = "" if there else " (no company time zone given: assumed yours; confirm it)"
    text = f"{local:%a %d %b %H:%M} your time ({home_tz or 'zone unknown: set filters.md -> person.timezone'})"
    if there and home:
        text += f" = {start:%H:%M} {their_tz}"
    return {"company": company, "title": title, "utc": start.astimezone(dt.timezone.utc).isoformat(), "text": text + note}


def write_ics(ws, it, minutes=60):
    """A calendar file for one interview in interview/<company>-<date>.ics (import it in any calendar app)."""
    start = dt.datetime.fromisoformat(it["utc"])
    stamp = lambda d: d.strftime("%Y%m%dT%H%M%SZ")  # noqa: E731
    clean = lambda s: re.sub(r"[\r\n;,\\]", " ", s or "")  # noqa: E731
    slugc = re.sub(r"[^a-z0-9]+", "-", it["company"].lower()).strip("-") or "company"
    body = "\r\n".join(["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//job-hunt-skill//EN", "BEGIN:VEVENT",
                        f"UID:{stamp(start)}-{slugc}@job-hunt", f"DTSTAMP:{stamp(dt.datetime.now(dt.timezone.utc))}",
                        f"DTSTART:{stamp(start)}", f"DTEND:{stamp(start + dt.timedelta(minutes=minutes))}",
                        f"SUMMARY:Interview: {clean(it['company'])}{' - ' + clean(it['title']) if it.get('title') else ''}",
                        "BEGIN:VALARM", "TRIGGER:-PT30M", "ACTION:DISPLAY", "DESCRIPTION:Interview in 30 minutes", "END:VALARM",
                        "END:VEVENT", "END:VCALENDAR", ""])
    path = os.path.join(ws, "interview", f"{slugc}-{it['utc'][:10]}.ics")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    write_atomic(path, body)
    return path


def followup_draft(company, title, applied, second=False):
    """A short, polite follow-up the user can adapt and send themselves."""
    if second:
        return (f"Hi, I'm checking in once more about the {title} role at {company} (applied {applied}). "
                "If the position is filled or on hold, a short note would help me plan. Thank you for your time.")
    return (f"Hi, I applied for the {title} role at {company} on {applied} and I'm still very interested. "
            "Is there any update on the process, or anything else I can send? Thank you.")


# ------------------------------------------------------------------ funnel (where the search loses)
def funnel(ws):
    """Reached counts per stage, the stage where most is lost, and lessons from rejections."""
    rows = Log(ws).load()
    stages, top = reached_by_job(rows)
    applied = {r["job"] for r in rows if (r["event"] == "decision" and r["value"] == "applied") or (r["event"] == "stage" and r["value"] == "submitted")}
    for j in applied:
        top[j] = max(top.get(j, -1), 0)
    reached = {s: sum(1 for t in top.values() if t >= i) for i, s in enumerate(FUNNEL)}
    n, replied, iv, offers = reached["submitted"], reached["screening"], reached["interview"], reached["offer"]
    ended = collections.Counter(x for s in stages.values() for x in s if x in ("rejected", "ghosted", "withdrawn"))
    lessons, codes = [], collections.Counter()
    for r in rows:
        if r["event"] == "stage" and r["value"] in ("rejected", "withdrawn"):
            d = r.get("data") or {}
            codes.update(r.get("reason") or [])
            text = d.get("lesson") or d.get("feedback") or re.sub(r"\[backfilled[^\]]*\]", "", r.get("note") or "").strip(" ;.")
            if text:
                lessons.append((r.get("company") or r["job"], text))
    if n < MIN_N:
        verdict = f"too few applications to judge the funnel ({n}); keep logging stages"
    elif iv >= 3 and offers == 0:
        verdict = (f"you lose at the interview stage ({iv} interviews, 0 offers): move time from applying to interview prep "
                   "(timed drills, the lessons below, company prep)")
    elif replied / n < 0.1:
        verdict = (f"you lose before any reply ({replied}/{n} replied): tailor CVs to each posting, run the ATS check, "
                   "and try warmer channels (referrals, recruiters, hiring managers)")
    elif iv and replied and iv / replied < 0.5:
        verdict = f"you lose at screening calls ({iv}/{replied} went on to interviews): prepare the pitch, pay and availability answers"
    else:
        verdict = "no single weak stage yet: keep the volume up"
    return {"reached": reached, "ended": dict(ended), "verdict": verdict, "lessons": lessons, "reasons": codes.most_common()}


# ------------------------------------------------------------------ source and board health
def health_rows(ws, runs=None):
    """Full scans from search/scans/health.jsonl (scan.py writes one line per run), oldest first."""
    p = os.path.join(ws, "search", "scans", "health.jsonl")
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8") as fh:
        rows = [json.loads(line) for line in fh if line.strip()]
    rows = [r for r in rows if not r.get("partial")]
    return rows[-runs:] if runs else rows


def sources_health(ws, runs=14):
    """Per source over the last full scans: runs, runs with 0 jobs, zeros in a row up to now, average."""
    rows = health_rows(ws, runs)
    out = []
    for s in sorted({k for r in rows for k in r.get("sources", {})}):
        vals = [r["sources"][s] for r in rows if s in r.get("sources", {})]
        streak = 0
        for v in reversed(vals):
            if v:
                break
            streak += 1
        out.append({"source": s, "runs": len(vals), "zero_runs": sum(v == 0 for v in vals), "zero_streak": streak,
                    "avg": round(sum(vals) / len(vals), 1) if vals else 0, "broken": streak >= 3})
    return sorted(out, key=lambda x: (-x["zero_streak"], x["source"]))


def board_kept(ws, kind, slug, days, today):
    """Kept jobs from this company board in the results files of the window."""
    label, s = kind.split("_")[0], slug.lower()
    n = 0
    for path in glob.glob(os.path.join(ws, "search", "scans", "results-????-??-??.json")):
        if days is not None and (today - dt.date.fromisoformat(scan_date(path))).days > days:
            continue
        for j in read_json(path).get("keep", []):
            if f"ATS:{label}" not in (j.get("sources") or [j.get("source")]):
                continue
            urls = " ".join(j.get("urls") or [j.get("url") or ""]).lower()
            if str(j.get("sid", "")).lower().startswith(s + "-") or f"/{s}/" in urls + "/" or f"//{s}." in urls:
                n += 1
    return n


def boards(ws, cfg, runs=14, min_runs=5, today=None):
    """Each company board in atsBoards: matching jobs over the last full scans and jobs kept. None over min_runs = drop candidate."""
    today = today or dt.date.today()
    rows = health_rows(ws, runs)
    days = (today - dt.date.fromisoformat(rows[0]["date"])).days if rows else 30
    out = []
    for kind, slugs in cfg.get("atsBoards", {}).items():
        for slug in slugs:
            key = f"{kind}/{slug}"
            seen = [r["boards"][key] for r in rows if key in r.get("boards", {})]
            matched, kept = sum(seen), board_kept(ws, kind, slug, days, today)
            verdict = ("new: wait" if len(seen) < min_runs else "drop candidate (no matching job)" if not matched
                       else "watch (matching jobs, none kept)" if not kept else "useful")
            out.append({"board": key, "runs": len(seen), "matched": matched, "kept": kept, "verdict": verdict})
    order = {"drop candidate (no matching job)": 0, "watch (matching jobs, none kept)": 1, "new: wait": 2, "useful": 3}
    return sorted(out, key=lambda x: (order[x["verdict"]], x["board"]))


def remove_boards(ws, keys):
    """Remove "kind/slug" entries from filters.md -> atsBoards (the rest of the file is kept)."""
    path = os.path.join(ws, "search", "filters.md")
    md = open(path, encoding="utf-8").read()
    m = re.search(r"```json\s*(\{.*?\})\s*```", md, re.S)
    cfg = json.loads(m.group(1))
    gone = []
    for key in keys:
        kind, _, slug = key.partition("/")
        if slug in cfg.get("atsBoards", {}).get(kind, []):
            cfg["atsBoards"][kind].remove(slug)
            gone.append(key)
    write_atomic(path, md[:m.start(1)] + json.dumps(cfg, indent=2, ensure_ascii=False) + md[m.end(1):])
    return gone


# ------------------------------------------------------------------ channels
WARM = re.compile(r"referr|inbound|recruiter|hiring.manager|network|direct|intro", re.I)


def channel_stats(rows):
    """channel -> [applied, replied] over every application in the log."""
    by_job = collections.defaultdict(list)
    for r in rows:
        if r["event"] in ("stage", "decision"):
            by_job[r["job"]].append(r)
    ch = collections.defaultdict(lambda: [0, 0])
    for evs in by_job.values():
        if not any((e["event"] == "stage" and e["value"] == "submitted") or (e["event"] == "decision" and e["value"] == "applied") for e in evs):
            continue
        c = next(((e.get("data") or {}).get("channel") for e in evs if (e.get("data") or {}).get("channel")), "unknown")
        ch[c][0] += 1
        ch[c][1] += bool({e["value"] for e in evs if e["event"] == "stage"} & REPLY)
    return dict(ch)


def channel_tip(rows):
    """When warm channels (referral, inbound, recruiter) answer more often than cold ones, or none was tried, say so."""
    warm, cold = [0, 0], [0, 0]
    for c, (a, rp) in channel_stats(rows).items():
        t = warm if WARM.search(c) else cold
        t[0] += a
        t[1] += rp
    if cold[0] >= MIN_N and warm[0] and warm[1] / warm[0] > cold[1] / cold[0]:
        return (f"warm channels answered {warm[1]}/{warm[0]}, cold applications {cold[1]}/{cold[0]}: ask for referrals, "
                "answer recruiters and write to hiring managers (the user sends every message)")
    if cold[0] >= 10 and not warm[0]:
        return f"all {cold[0]} applications were cold: try one referral, recruiter or hiring-manager message per week"
    return None


# ------------------------------------------------------------------ brief (for a mentor or coach)
BRIEF_LABELS = {
    "en": {"title": "Job search brief", "scans": "Scans", "funnel": "Funnel", "why": "Why jobs were dropped (filter events)",
           "reason": "Reason", "events": "Events", "jobs": "unique jobs", "apps": "Applications and interviews",
           "company": "Company", "role": "Role", "channel": "Channel", "stages": "Stages", "result": "Result", "lesson": "Lesson",
           "verdict": "Where the search loses", "channels": "Replies by channel (replied/applied)",
           "per_day": "jobs collected per full scan (median)", "kept": "kept per scan day (median)", "since": "tracked since", "waiting": "waiting"},
    "pt": {"title": "Resumo da busca", "scans": "Varreduras", "funnel": "Funil", "why": "Por que as vagas caem (eventos de filtro)",
           "reason": "Motivo", "events": "Eventos", "jobs": "vagas únicas", "apps": "Candidaturas e entrevistas",
           "company": "Empresa", "role": "Vaga", "channel": "Canal", "stages": "Etapas", "result": "Resultado", "lesson": "Lição",
           "verdict": "Onde a busca perde", "channels": "Respostas por canal (respostas/candidaturas)",
           "per_day": "vagas coletadas por varredura completa (mediana)", "kept": "mantidas por dia de varredura (mediana)",
           "since": "rastreio desde", "waiting": "aguardando"},
}


def brief(ws, lang="en", today=None):
    """Markdown summary for a mentor or coach: volume, funnel, drop reasons, applications, channels.
    Built from the outcome log only: no contacts, notes about people or pay history."""
    L = BRIEF_LABELS.get(lang, BRIEF_LABELS["en"])
    rows = Log(ws).load()
    out = [f"# {L['title']} ({today or dt.date.today()})", ""]
    hr = health_rows(ws)
    kept_per_day = collections.Counter(r["date"] for r in rows if r["event"] == "filter" and r["value"] == "keep")
    if hr or rows:
        parts = [f"{L['since']} {min([r['date'] for r in rows] + [r['date'] for r in hr])}"]
        if hr:
            parts.append(f"{statistics.median(sum(r['sources'].values()) for r in hr):.0f} {L['per_day']}")
        if kept_per_day:
            parts.append(f"{statistics.median(kept_per_day.values()):.0f} {L['kept']}")
        out += [f"**{L['scans']}:** " + "; ".join(parts), ""]
    f = funnel(ws)
    out += [f"**{L['funnel']}:** " + " → ".join(f"{s} {f['reached'][s]}" for s in FUNNEL) + (f" | {f['ended']}" if f["ended"] else ""),
            "", f"**{L['verdict']}:** {f['verdict']}", ""]
    filt = [r for r in rows if r["event"] == "filter" and r["value"] != "keep"]
    if filt:
        out += [f"## {L['why']}: {len({r['job'] for r in filt})} {L['jobs']}", "", f"| {L['reason']} | {L['events']} |", "|---|---|"]
        out += [f"| {c} | {n} |" for c, n in collections.Counter(c for r in filt for c in r.get("reason") or ["-"]).most_common(8)]
        out.append("")
    by_job = collections.defaultdict(list)
    for r in rows:
        if r["event"] in ("decision", "stage"):
            by_job[r["job"]].append(r)
    cell = lambda s: str(s or "").replace("|", "/").replace("\n", " ")[:120]  # noqa: E731
    table = []
    for jid, evs in by_job.items():
        evs.sort(key=lambda e: e["date"])
        if not any(e["value"] in ("applied", "submitted") for e in evs):
            continue
        st = list(dict.fromkeys(e["value"] for e in evs if e["event"] == "stage" and e["value"] not in ("submitted", "followed_up")))
        ch = next(((e.get("data") or {}).get("channel") for e in evs if (e.get("data") or {}).get("channel")), "-")
        les = next(((e.get("data") or {}).get("lesson") or (e.get("data") or {}).get("feedback") for e in reversed(evs)
                    if (e.get("data") or {}).get("lesson") or (e.get("data") or {}).get("feedback")), "")
        result = st[-1] if st and st[-1] in ENDED else L["waiting"]
        table.append((evs[0]["date"], f"| {cell(evs[0].get('company') or jid)} | {cell(evs[0].get('title'))} | {cell(ch)} | "
                                      f"{cell(' → '.join(st) or '-')} | {cell(result)} | {cell(les)} |"))
    if table:
        out += [f"## {L['apps']}", "", f"| {L['company']} | {L['role']} | {L['channel']} | {L['stages']} | {L['result']} | {L['lesson']} |",
                "|---|---|---|---|---|---|"] + [line for _, line in sorted(table)] + [""]
    ch = channel_stats(rows)
    if ch:
        out += [f"**{L['channels']}:** " + ", ".join(f"{c} {rp}/{a}" for c, (a, rp) in sorted(ch.items(), key=lambda x: -x[1][0])), ""]
    return "\n".join(out)


# ------------------------------------------------------------------ cli
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workspace", required=True)
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("employers")
    e.add_argument("--days", type=int, default=90)
    e.add_argument("--suggest-ats", action="store_true")
    e.add_argument("--add", action="store_true", help="write the found slugs into filters.md (ask the user first)")
    c = sub.add_parser("companies")
    c.add_argument("--company")
    c.add_argument("--all", action="store_true", help="also companies you never applied to (repost history)")
    s = sub.add_parser("skills")
    s.add_argument("--top", type=int, default=25)
    w = sub.add_parser("weekly")
    w.add_argument("--days", type=int, default=7)
    d = sub.add_parser("due")
    d.add_argument("--ics", action="store_true", help="write a calendar file per timed interview into interview/")
    d.add_argument("--drafts", action="store_true", help="print a short follow-up draft per follow-up (the user sends it)")
    sub.add_parser("funnel")
    so = sub.add_parser("sources")
    so.add_argument("--runs", type=int, default=14)
    b = sub.add_parser("boards")
    b.add_argument("--runs", type=int, default=14)
    b.add_argument("--min-runs", type=int, default=5)
    b.add_argument("--remove", nargs="+", metavar="KIND/SLUG", help="remove these boards from filters.md (ask the user first)")
    br = sub.add_parser("brief")
    br.add_argument("--lang", default="en", choices=sorted(BRIEF_LABELS))
    br.add_argument("--out", help="also write the Markdown here")
    a = ap.parse_args()
    ws = os.path.abspath(os.path.expanduser(a.workspace))
    cfg = load_config(ws, require_queries=False)

    if a.cmd == "employers":
        rows = employers(ws, cfg, a.days)
        if not cfg["person"].get("residence"):
            print("note: set filters.md -> person.residence for eligibility-based results")
        print(f"Employers with jobs you can take (last {a.days} days): {len(rows)}")
        for r in rows[:30]:
            print(f"  {r['eligible']:3d} eligible / {r['relevant']:3d} relevant  {r['company'][:30]:30} last {r['last']}  {'; '.join(r['titles'][:3])[:80]}")
        if a.suggest_ats or a.add:
            found = suggest_ats(cfg, rows)
            print("\nJob boards found for companies you don't watch yet:" if found else "\nNo new job boards found.")
            for f in found:
                print(f"  {f['company']}: {f['board']}  (found by name: open it and check it is the same company)")
            if found and a.add:
                print("added to filters.md -> atsBoards:", json.dumps(add_ats(ws, found)))
            elif found:
                print("To watch them, add to filters.md -> atsBoards (or re-run with --add after the user agrees).")
    elif a.cmd == "companies":
        rows = companies(ws, a.company, a.all)
        print(f"Companies in your log: {len(rows)} (rates need ≥ {MIN_N} applications; below that, counts)")
        for r in rows:
            d = f"{r['median_days_to_reply']}d" if r["median_days_to_reply"] is not None else "-"
            print(f"  {r['company'][:28]:28} applied {r['applied']} | replied {r['reply_rate']} | median reply {d} | ghosted {r['ghosted']} | "
                  f"rejected {r['rejected']} | offers {r['offers']} | reposted jobs {r['reposts']}")
            if r["formats"]:
                print("       interviews:", ", ".join(f"{k} ×{v}" for k, v in r["formats"].items()))
            for ck in r["checkins"]:
                print("       check-in:", json.dumps(ck, ensure_ascii=False))
            for p in r["postings"][:1]:
                print("       posting saved:", p)
    elif a.cmd == "skills":
        r = skills(ws, cfg, a.top)
        print(f"Skills across {r['jobs']} relevant jobs (all scans). 'have' = found in curriculum/profile.md outside 'Do NOT claim'.")
        print("\nMost requested skills you don't show:")
        for x in r["gaps"]:
            print(f"  {x['skill']:24} {x['jobs']:4d} jobs ({x['share']:.0%})  {x['status']}")
        print("\nMost requested skills you have:")
        for x in r["strengths"][:15]:
            print(f"  {x['skill']:24} {x['jobs']:4d} jobs ({x['share']:.0%})")
        print("\nPay of jobs with vs without the skill (median gross; only where both groups have ≥ %d jobs with pay):" % MIN_N)
        for x in r["pay_linked"] or []:
            print(f"  {x['skill']:24} {x['pay_vs_without']:+.0%}  (n {x['n_pay'][0]} vs {x['n_pay'][1]})  {x['status']}")
        if not r["pay_linked"]:
            print("  too few jobs with listed pay yet")
    elif a.cmd == "due":
        r = due(ws)
        if not any(r.values()):
            print("Nothing due today.")
        timed = {x["company"] for x in r["interview_times"]}
        for n, when in r["interviews"]:
            if n not in timed:
                print(f"interview: {n} on {when}: offer prep (add data.scheduled with the time and data.tz for a time-zone check)")
        for it in r["interview_times"]:
            print(f"interview: {it['company']}: {it['text']}: offer prep")
            if a.ics:
                print("   calendar file:", write_ics(ws, it))
        for n, label, since in r["checkins"]:
            print(f"retention check-in {label} due for {n} (since {since}): satisfaction 1-5, did the job match the posting 1-5, would you stay? -> outcomes.py event --event checkin --value {label}")
        for n, age in r["follow_up"]:
            print(f"follow-up: {n}, applied {age} days ago, no reply")
        for n, age in r["ghost_risk"]:
            print(f"ghost risk: {n}, {age} days without reply: follow up once or close as ghosted")
        if a.drafts:
            for n, text in r["drafts"]:
                print(f"\ndraft for {n} (adapt it; the user sends it):\n  {text}")
    elif a.cmd == "funnel":
        r = funnel(ws)
        print("Reached:", " → ".join(f"{s} {r['reached'][s]}" for s in FUNNEL), "| ended:", r["ended"] or "-")
        print("Verdict:", r["verdict"])
        if r["reasons"]:
            print("Rejection reason codes:", ", ".join(f"{c} {n}" for c, n in r["reasons"]))
        for c, text in r["lessons"]:
            print(f"  lesson ({c}): {text}")
    elif a.cmd == "sources":
        rows = sources_health(ws, a.runs)
        if not rows:
            print("No scan health yet: scan.py records it from now on.")
        for x in rows:
            mark = "BROKEN? " if x["broken"] else ""
            print(f"  {mark}{x['source']:18} runs {x['runs']:3d} | zero {x['zero_runs']:3d} | zero in a row {x['zero_streak']:3d} | avg {x['avg']}")
        if any(x["broken"] for x in rows):
            print("Sources with 3+ empty scans in a row: check search/sources.md, fix scan.py or turn them off in filters.md.")
    elif a.cmd == "boards":
        if a.remove:
            print("removed from filters.md -> atsBoards:", ", ".join(remove_boards(ws, a.remove)) or "none")
            return
        rows = boards(ws, cfg, a.runs, a.min_runs)
        if not rows:
            print("No company boards in filters.md -> atsBoards.")
        for x in rows:
            print(f"  {x['board']:40} scans {x['runs']:3d} | matching jobs {x['matched']:3d} | kept {x['kept']:3d} | {x['verdict']}")
        drop = [x["board"] for x in rows if x["verdict"].startswith("drop")]
        if drop:
            print("To drop them (after the user agrees): insights.py --workspace WS boards --remove " + " ".join(drop))
    elif a.cmd == "brief":
        text = brief(ws, a.lang)
        print(text)
        if a.out:
            write_atomic(os.path.abspath(os.path.expanduser(a.out)), text + "\n")
    else:
        r = weekly(ws, a.days)
        t, p = r["this"], r["previous"]
        print(f"Week {r['window']}  (previous window in brackets)")
        for k in ("scans", "kept", "applied", "skipped", "replies", "interviews"):
            print(f"  {k:10} {t[k]:3d}  [{p[k]}]")
        print(f"  by channel (all time; % only from {MIN_N} applications):", ", ".join(f"{c}: {v['reply_rate']} replied" for c, v in r["channels"].items()) or "-")
        if r["follow_up"]:
            print("  follow-up due (5-20 days, no reply):", ", ".join(f"{n} ({a}d)" for n, a in r["follow_up"]))
        print("\nSuggestion:", r["suggestion"])
        for tip in r["other_tips"]:
            print("  also:", tip)


if __name__ == "__main__":
    main()
