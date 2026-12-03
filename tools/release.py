#!/usr/bin/env python3
"""Prepare a release: bump the version in the plugin files, date the CHANGELOG's "Unreleased" section, print the next commands.

Usage (from the repo root, on a release branch):
  python3 tools/release.py 0.4.0 [--date YYYY-MM-DD] [--dry-run]

It edits files only; it never commits, tags, pushes or publishes. Run the printed commands yourself after review.
"""
import argparse, datetime as dt, json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MARKET = os.path.join(ROOT, ".claude-plugin", "marketplace.json")
PLUGIN = os.path.join(ROOT, ".claude-plugin", "plugin.json")
CHANGELOG = os.path.join(ROOT, "CHANGELOG.md")


def bump_json(path, version, dry):
    text = open(path, encoding="utf-8").read()
    new, n = re.subn(r'("version"\s*:\s*")[^"]+(")', rf"\g<1>{version}\g<2>", text)
    json.loads(new)  # still valid JSON
    if not dry:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(new)
    return n


def date_changelog(version, date, dry):
    text = open(CHANGELOG, encoding="utf-8").read()
    if not re.search(r"^## Unreleased\s*$", text, re.M):
        raise SystemExit('CHANGELOG.md has no "## Unreleased" section: nothing to release')
    if re.search(rf"^## {re.escape(version)}\b", text, re.M):
        raise SystemExit(f"CHANGELOG.md already has a {version} section")
    body = re.search(r"^## Unreleased\s*$(.*?)(?=^## |\Z)", text, re.M | re.S).group(1)
    if not body.strip():
        raise SystemExit('the "Unreleased" section is empty')
    if not dry:
        with open(CHANGELOG, "w", encoding="utf-8") as fh:
            fh.write(re.sub(r"^## Unreleased\s*$", f"## {version} ({date})", text, count=1, flags=re.M))
    return body.strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("version")
    ap.add_argument("--date", default=dt.date.today().isoformat())
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    if not re.fullmatch(r"\d+\.\d+\.\d+", a.version):
        raise SystemExit("version must look like 0.4.0")
    notes = date_changelog(a.version, a.date, a.dry_run)
    n = bump_json(MARKET, a.version, a.dry_run) + bump_json(PLUGIN, a.version, a.dry_run)
    if n != 3:
        print(f"warning: expected 3 version fields, changed {n}", file=sys.stderr)
    tag = f"job-hunt--v{a.version}"
    print(("[dry run] " if a.dry_run else "") + f"version {a.version}: {n} fields, CHANGELOG dated {a.date}")
    print("\nNext (after review):")
    print(f"  git checkout -b release/{a.version} && git commit -am 'release: job-hunt {a.version}' && gh pr create --fill")
    print("  # after the PR is merged:")
    print(f"  git checkout main && git pull && git tag -a {tag} -m 'job-hunt {a.version} (beta)' && git push origin {tag}")
    print(f"  gh release create {tag} --prerelease --title 'job-hunt {a.version} (beta)' --notes-file <notes.md>")
    print("\nRelease notes (from the CHANGELOG):\n" + notes)


if __name__ == "__main__":
    main()
