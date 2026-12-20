"""Rebuild the "Tools I use every week" list in README.md from the public GitHub repos.

Any public repo with a description shows up on the next run, unless it is a fork, archived,
in SKIP below, or already linked somewhere else in the README (the hand-written sections win).
Standard library only. Run: python scripts/build_profile.py [--check]
"""
import json
import os
import re
import sys
import urllib.request

USER = "Dinusanth12"
START, END = "<!-- tools:start -->", "<!-- tools:end -->"
SKIP = {"dinusanth12", "dinusanth12.github.io", "portfolio-website", "code-sync", "inbox-to-insights", "spotify"}
README = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "README.md")


def fetch_repos(token):
    url = f"https://api.github.com/users/{USER}/repos?per_page=100&type=owner&sort=pushed"
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "profile-builder"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
        return json.load(r)


def linked_elsewhere(readme):
    outside = re.sub(re.escape(START) + r".*?" + re.escape(END), "", readme, flags=re.S)
    return {m.lower() for m in re.findall(rf"github\.com/{USER}/([A-Za-z0-9_.-]+)", outside)}


def bullets(repos, taken):
    out = []
    for r in repos:
        name = r["name"]
        if r.get("fork") or r.get("archived") or r.get("private") or not r.get("description"):
            continue
        if name.lower() in SKIP or name.lower() in taken:
            continue
        desc = r["description"].strip()
        if not desc.endswith("."):
            desc += "."
        home = (r.get("homepage") or "").strip()
        live = f" [Live]({home})" if home.startswith("https://") else ""
        out.append(f"- **[{name}]({r['html_url']})**: {desc}{live}")
    return out


def build(readme, repos):
    if START not in readme or END not in readme:
        raise SystemExit("README.md is missing the tools markers")
    lines = bullets(repos, linked_elsewhere(readme)) or ["- Nothing new yet."]
    block = START + "\n" + "\n".join(lines) + "\n" + END
    return re.sub(re.escape(START) + r".*?" + re.escape(END), lambda _: block, readme, flags=re.S)


def main():
    readme = open(README, encoding="utf-8").read()
    new = build(readme, fetch_repos(os.environ.get("GITHUB_TOKEN")))
    if "--check" in sys.argv:
        print("up to date" if new == readme else "would change")
        return
    if new != readme:
        open(README, "w", encoding="utf-8", newline="\n").write(new)
        print("README.md updated")
    else:
        print("no change")


if __name__ == "__main__":
    main()
