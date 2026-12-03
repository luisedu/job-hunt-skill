#!/usr/bin/env python3
"""Timed answer drill for interviews: pick questions, then check each spoken answer (pasted as text) for length and clarity.

AI-scored and human interviews both punish long, repetitive answers. Target: 60-90 seconds, one story, one number, a clear result.

Usage:
  python3 drill.py --workspace WS pick [--n 3] [--seed N]       # questions, each mapped to a story in interview/stories.md
  python3 drill.py time --text answer.txt [--wpm 140]           # length, fillers, repeats, numbers, ending (or --text - for stdin)

No model calls: Claude asks the questions, the user answers out loud (or types the transcript), and this script measures it.
"""
import argparse, collections, os, random, re, sys

GENERIC = [
    "Tell me about yourself in 90 seconds.",
    "Walk me through one project end to end: problem, your part, result.",
    "Tell me about a time a model failed in production. What did you do?",
    "How do you deal with bad or noisy labels?",
    "Tell me about the least glamorous work you did to ship something.",
    "How do you take a model from a notebook to production and keep it healthy?",
    "Tell me about a disagreement with a teammate or manager and how it ended.",
    "Why are you leaving, and why this company?",
    "What is a hard trade-off you made between accuracy and speed?",
    "What are you looking for in pay and contract? (redirect once, then give the range in interview/salary.md)",
]
FILLERS = ["um", "uh", "erm", "like", "you know", "basically", "actually", "i mean", "kind of", "sort of", "so yeah", "right",
           "né", "tipo", "então", "assim", "bueno", "o sea", "pues"]
RESULT = re.compile(r"\d|result|so we|in the end|which (?:cut|raised|saved|improved)|improv|reduc|increas|saved|shipped|launched|"
                    r"resultado|reduzi|aument|melhor", re.I)


def stories(ws):
    p = os.path.join(ws or "", "interview", "stories.md")
    if not ws or not os.path.exists(p):
        return []
    with open(p, encoding="utf-8") as fh:
        return [m.group(1).strip() for m in re.finditer(r"^#{2,3}\s+(.+)$", fh.read(), re.M)]


def pick(ws, n=3, seed=None):
    # practice-question order only, not security
    rnd = random.Random(seed)  # nosec B311
    st = stories(ws)
    qs = rnd.sample(GENERIC, min(n, len(GENERIC)))
    out = []
    for q in qs:
        words = {w for w in re.findall(r"[a-z]{5,}", q.lower())}
        best = max(st, key=lambda s: len(words & set(re.findall(r"[a-z]{5,}", s.lower()))), default=None) if st else None
        out.append({"question": q, "story": best})
    return out


def measure(text, wpm=140):
    words = re.findall(r"[\w'’-]+", text.lower())
    n = len(words)
    secs = round(n / wpm * 60)
    joined = " " + " ".join(words) + " "
    fillers = {f: joined.count(f" {f} ") for f in FILLERS if joined.count(f" {f} ")}
    grams = collections.Counter(tuple(words[i:i + 3]) for i in range(max(0, n - 2)))
    repeats = [" ".join(g) for g, c in grams.most_common(5) if c >= 2 and not set(g) <= {"the", "a", "and", "to", "of", "i", "we", "it", "in"}]
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s]
    notes = []
    if secs > 120:
        notes.append(f"too long (~{secs}s): cut to one story and one result; aim for 60-90s")
    elif secs > 90:
        notes.append(f"a bit long (~{secs}s): drop background, start with your part")
    elif secs < 30:
        notes.append(f"short (~{secs}s): add what you did and one number")
    if sum(fillers.values()) >= 4:
        notes.append("many filler words: pause instead")
    if repeats:
        notes.append("repeated phrases: " + ", ".join(repeats[:3]))
    if not re.search(r"\d", text):
        notes.append("no number: add one confirmed figure (baseline → result)")
    if sentences and not RESULT.search(sentences[-1]):
        notes.append("the last sentence is not a result: end with what changed")
    return {"words": n, "seconds": secs, "fillers": fillers, "repeats": repeats, "notes": notes or ["good length and shape"]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workspace")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pick")
    p.add_argument("--n", type=int, default=3)
    p.add_argument("--seed", type=int)
    t = sub.add_parser("time")
    t.add_argument("--text", required=True, help="file with the answer transcript, or - for stdin")
    t.add_argument("--wpm", type=int, default=140, help="speaking speed (words per minute); non-native speakers often 110-130")
    a = ap.parse_args()
    ws = os.path.abspath(os.path.expanduser(a.workspace)) if a.workspace else None
    if a.cmd == "pick":
        for i, q in enumerate(pick(ws, a.n, a.seed), 1):
            print(f"{i}. {q['question']}")
            print(f"   story to use: {q['story'] or '(none matched: pick one from interview/stories.md or draft a new one)'}")
        print("\nAnswer out loud, 60-90 s each. Paste the transcript to drill.py time --text - for a check.")
        return
    text = sys.stdin.read() if a.text == "-" else open(a.text, encoding="utf-8").read()
    r = measure(text, a.wpm)
    print(f"{r['words']} words ≈ {r['seconds']} s at {a.wpm} wpm")
    if r["fillers"]:
        print("fillers:", ", ".join(f"{k} ×{v}" for k, v in r["fillers"].items()))
    for n in r["notes"]:
        print(" -", n)


if __name__ == "__main__":
    main()
