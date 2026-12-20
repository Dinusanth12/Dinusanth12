"""Draft one LinkedIn post a week from my public work, with a picture, and ask for a yes.

Two kinds of post, taken in turn:
  launch   a public repo with a description that has never been posted about. The text comes
           from the repo's description, its live page and its portfolio walkthrough; the picture
           is a screenshot of the live page, or GitHub's preview card when there is none.
  insight  one finding from Market Events Lab's auto-generated results, with its chart. Each
           study is posted at most once.

At most one draft is open at a time, and a new one waits until 6 days after the last. A draft is
saved to linkedin/drafts/<id>.json with its picture in linkedin/media/, then an issue labelled
linkedin-post shows the exact text and picture. A "yes" from the owner there (or the Yes button
ARC sends to his phone) makes scripts/linkedin_post.py publish it; a "no" drops it for good.
Nothing reaches LinkedIn without that yes.

    python scripts/linkedin_draft.py            # print what would be drafted, change nothing
    python scripts/linkedin_draft.py --propose  # save the draft, commit it, open the issue
Standard library only, plus headless Chrome for screenshots when it is installed.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from profile_plan import api  # noqa: E402

USER = "Dinusanth12"
REPO = f"{USER}/{USER}"
LABEL = "linkedin-post"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIR = os.path.join(ROOT, "linkedin")
STATE = os.path.join(DIR, "state.json")
PAUSE = os.path.join(DIR, "PAUSED")        # present = no new drafts (his "wait on the linkedin posts")
PORTFOLIO = "https://dinusanth12.github.io/"
INSIGHT_REPO = "market-events-lab"
SKIP = {"dinusanth12", "dinusanth12.github.io", "portfolio-website", "code-sync", "inbox-to-insights", "spotify"}
GAP_DAYS = 6
MAX_CHARS = 2800                     # LinkedIn allows 3,000; leave room
MARK = "<!-- linkedin-draft:{id} -->"
TOPIC_TAGS = {"github-actions": "GitHubActions", "quant": "QuantFinance", "options": "Options",
              "python": "Python", "javascript": "JavaScript", "soccer": "Football", "football": "Football",
              "data-visualization": "DataViz", "job-search": "Internships", "personal-finance": "PersonalFinance"}


def now():
    return datetime.now(timezone.utc)


def load_state(path=STATE):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"done": {}, "last": None}


TITLES = {"orderbook-lab": "Order Book Lab"}


def title_of(name):
    if name.lower() in TITLES:
        return TITLES[name.lower()]
    small = {"etf": "ETF", "api": "API", "cli": "CLI", "ai": "AI"}
    return " ".join(small.get(w.lower(), w[:1].upper() + w[1:]) for w in re.split(r"[-_]+", name) if w)


def tags_for(repo):
    out = []
    for t in repo.get("topics") or []:
        tag = TOPIC_TAGS.get(t.lower())
        if tag and tag not in out:
            out.append(tag)
    lang = TOPIC_TAGS.get(str(repo.get("language") or "").lower())
    if lang and lang not in out:
        out.append(lang)
    return ["#" + t for t in out[:3]]


def launch_text(repo, walkthrough):
    name = title_of(repo["name"])
    desc = " ".join(str(repo.get("description") or "").split()).rstrip(".")
    lines = [f"I built {name}. {desc}."]
    home = str(repo.get("homepage") or "").strip()
    if home.startswith("https://"):
        lines.append(f"It's live, so you can try it right now: {home}")
    lines.append(f"The code is on GitHub: {repo['html_url']}")
    if walkthrough:
        lines.append(f"I also wrote a short tour of how it works: {walkthrough}")
    tags = tags_for(repo)
    text = "\n\n".join(lines) + ("\n\n" + " ".join(tags) if tags else "")
    return text[:MAX_CHARS]


def results_sections(readme):
    """Market Events Lab's generated results: (heading, bullets, image path) per study."""
    m = re.search(r"<!-- RESULTS:START -->(.*?)<!-- RESULTS:END -->", readme, re.S)
    if not m:
        return []
    out = []
    for block in re.split(r"\n### ", "\n" + m.group(1))[1:]:
        heading, _, body = block.partition("\n")
        bullets = [b[2:].strip() for b in body.splitlines() if b.startswith("- ")]
        img = re.search(r"!\[[^\]]*\]\(([^)]+\.png)\)", body)
        if bullets:
            out.append((heading.strip(), bullets, img.group(1) if img else None))
    return out


def plain(s):
    return re.sub(r"\*\*|__|`", "", s)


def insight_text(heading, bullets):
    picked = [plain(b) for b in bullets[:3]]
    body = "\n\n".join(picked)
    return (f"{heading}\n\n{body}\n\nEvery sentence above is written by code from the data, and the study "
            f"reruns itself after each US close: https://dinusanth12.github.io/{INSIGHT_REPO}/\n\n"
            "#QuantFinance #EventStudy #Python")[:MAX_CHARS]


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:48]


def next_draft(state, repos, readme, walkthrough_exists, when=None):
    """The one post to draft now, or None. Pure: all inputs are passed in."""
    when = when or now()
    last = state.get("last")
    if last and when - datetime.fromisoformat(last["at"]) < timedelta(days=GAP_DAYS):
        return None
    done = state.get("done", {})
    launches = []
    for r in sorted(repos, key=lambda r: str(r.get("pushed_at") or ""), reverse=True):
        name = str(r.get("name") or "")
        if (r.get("private") or r.get("fork") or r.get("archived") or name.lower() in SKIP
                or not str(r.get("description") or "").strip() or f"launch-{name.lower()}" in done):
            continue
        launches.append(r)
    insights = [s for s in results_sections(readme) if f"insight-{slug(s[0])}" not in done]
    prefer_insight = bool(last and last.get("kind") == "launch")
    order = (["insight", "launch"] if prefer_insight else ["launch", "insight"])
    for kind in order:
        if kind == "launch" and launches:
            r = launches[0]
            walk = PORTFOLIO + f"projects/{r['name']}/" if walkthrough_exists(r["name"]) else ""
            home = str(r.get("homepage") or "").strip()
            return {"id": f"launch-{r['name'].lower()}", "kind": "launch", "title": title_of(r["name"]),
                    "text": launch_text(r, walk), "shot_url": home if home.startswith("https://") else "",
                    "card_url": f"https://opengraph.githubassets.com/1/{USER}/{r['name']}",
                    "alt": f"{title_of(r['name'])}, a project by Dinusanth Surendran"}
        if kind == "insight" and insights:
            heading, bullets, img = insights[0]
            raw = f"https://raw.githubusercontent.com/{USER}/{INSIGHT_REPO}/main/{img}" if img else ""
            return {"id": f"insight-{slug(heading)}", "kind": "insight", "title": heading,
                    "text": insight_text(heading, bullets), "shot_url": "", "card_url": raw,
                    "alt": f"Chart: {heading}"}
    return None


# ---------- side effects ----------

def http_ok(url):
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "linkedin-draft"})
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status < 400
    except Exception:
        return False


def fetch(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": "linkedin-draft"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def chrome():
    for name in ("google-chrome", "chromium", "chromium-browser", "chrome", "msedge"):
        path = shutil.which(name)
        if path:
            return path
    return None


def screenshot(url, out):
    """1200x627 is LinkedIn's preferred landscape size. Returns True on success."""
    exe = chrome()
    if not exe:
        return False
    try:
        subprocess.run([exe, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-sandbox",
                        "--window-size=1200,627", "--virtual-time-budget=6000", f"--screenshot={out}", url],
                       capture_output=True, timeout=90)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return os.path.exists(out) and os.path.getsize(out) > 5000


def picture(draft, out):
    if draft["shot_url"] and screenshot(draft["shot_url"], out):
        return "screenshot"
    if draft["card_url"]:
        data = fetch(draft["card_url"])
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            with open(out, "wb") as f:
                f.write(data)
            return "card"
    return ""


def waiting(token):
    st, issues = api("GET", f"/repos/{REPO}/issues?labels={LABEL}&state=open&per_page=10", token=token)
    return st == 200 and bool(issues)


def open_issue(draft, token):
    img = f"https://raw.githubusercontent.com/{REPO}/main/linkedin/media/{draft['id']}.png"
    quoted = "\n".join("> " + ln if ln else ">" for ln in draft["text"].splitlines())
    body = (f"@{USER} this post is ready for LinkedIn. It goes out exactly as written below, from your "
            f"account, only after you reply **yes** (or tap Yes on the ARC push). Reply **no** to drop it.\n\n"
            f"{quoted}\n\n![picture]({img})\n\n"
            f"To change the wording first, edit [`linkedin/drafts/{draft['id']}.json`]"
            f"(../blob/main/linkedin/drafts/{draft['id']}.json) and then reply yes.\n\n" + MARK.format(id=draft["id"]))
    st, issue = api("POST", f"/repos/{REPO}/issues",
                    {"title": f"LinkedIn post ready: {draft['title']}", "body": body, "labels": [LABEL]}, token=token)
    if st != 201:
        raise RuntimeError(f"GitHub refused the issue ({st})")
    return issue["html_url"]


def git(*args):
    subprocess.run(["git", *args], cwd=ROOT, check=True)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--propose", action="store_true")
    a = ap.parse_args(argv)
    token = os.environ.get("GITHUB_TOKEN")
    st, repos = api("GET", f"/users/{USER}/repos?per_page=100&type=owner&sort=pushed", token=token)
    if st != 200:
        print(f"GitHub repo list failed ({st})")
        return 1
    try:
        readme = fetch(f"https://raw.githubusercontent.com/{USER}/{INSIGHT_REPO}/main/README.md").decode("utf-8")
    except Exception as exc:
        print(f"no insight source this run: {exc}")
        readme = ""
    if os.path.exists(PAUSE):
        print("drafting is paused (linkedin/PAUSED); delete that file to resume")
        return 0
    state = load_state()
    draft = next_draft(state, repos, readme, lambda name: http_ok(PORTFOLIO + f"projects/{name}/"))
    if not draft:
        print("nothing to draft (waiting out the gap, or nothing new)")
        return 0
    print(json.dumps(draft, indent=1))
    if not a.propose:
        return 0
    if waiting(token):
        print("a draft is already waiting for an answer")
        return 0
    os.makedirs(os.path.join(DIR, "drafts"), exist_ok=True)
    os.makedirs(os.path.join(DIR, "media"), exist_ok=True)
    pic = os.path.join(DIR, "media", f"{draft['id']}.png")
    kind = picture(draft, pic)
    if not kind:
        print("no picture could be made; skipping this run")
        return 0
    record = {k: draft[k] for k in ("id", "kind", "title", "text", "alt")}
    record["image"] = f"linkedin/media/{draft['id']}.png"
    record["picture"] = kind
    with open(os.path.join(DIR, "drafts", f"{draft['id']}.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(record, f, indent=1, ensure_ascii=False)
        f.write("\n")
    state["last"] = {"id": draft["id"], "kind": draft["kind"], "at": now().isoformat(timespec="seconds")}
    with open(STATE, "w", encoding="utf-8", newline="\n") as f:
        json.dump(state, f, indent=1)
        f.write("\n")
    git("add", "linkedin")
    git("commit", "-q", "-m", f"LinkedIn draft: {draft['title']}")
    git("pull", "--rebase", "-q")
    git("push", "-q")
    time.sleep(3)      # let raw.githubusercontent.com see the picture before the issue links it
    print(open_issue(draft, token))
    return 0


if __name__ == "__main__":
    sys.exit(main())
