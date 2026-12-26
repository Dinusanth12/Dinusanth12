"""Propose the profile bio and pinned repos, test the proposal, then ask the owner for a yes.

profile.json holds the bio and the pin order. Every night the workflow runs
    python scripts/profile_plan.py --propose
which builds the plan (the first six listed pins that are public, live and described, topped up
with the newest public repos if fewer than six survive), runs the checks, and compares the plan
with the live profile. When they differ and every check passes, it opens one issue labelled
profile-update that mentions the owner. A "yes" there is picked up by ARC on the owner's laptop,
which applies it in a signed-in browser (GitHub has no API for pins) and closes the issue. A "no"
closes it, and the same plan is never proposed again.

Checks: the bio is 1 to 160 characters with no dash used as punctuation and no @ (an @ links an
organisation); one to six pins, each public, not archived, not a fork, with a clean description;
every pinned repo's homepage answers below HTTP 400.

    python scripts/profile_plan.py            # print the plan and the checks
    python scripts/profile_plan.py --propose  # also open, update or close the issue
Standard library only.
"""
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.request

USER = "Dinusanth12"
REPO = f"{USER}/{USER}"
LABEL = "profile-update"
MAX_PINS = 6
SKIP = {"dinusanth12", "dinusanth12.github.io", "code-sync", "inbox-to-insights", "spotify"}
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REV_MARK = "<!-- profile-rev -->"
# Words that read as filler on a profile. A hit fails the check, so the bio stays plain.
FILLER = ("passionate", "leverag", "cutting-edge", "innovative", "seamless", "delve", "synerg", "rockstar", "ninja", "guru")


def api(method, path, body=None, token=None):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "profile-plan", "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request("https://api.github.com" + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, None


def load_config(path=os.path.join(ROOT, "profile.json")):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def eligible(r):
    return bool(r) and not r.get("private") and not r.get("fork") and not r.get("archived") and bool((r.get("description") or "").strip()) and r["name"].lower() not in SKIP


def build_plan(cfg, repos):
    by = {r["name"].lower(): r for r in repos}
    pins = []
    for name in cfg.get("pins", []):
        r = by.get(name.lower())
        if eligible(r) and r["name"] not in pins:
            pins.append(r["name"])
        if len(pins) == MAX_PINS:
            break
    for r in sorted(repos, key=lambda r: r.get("pushed_at") or "", reverse=True):
        if len(pins) >= MAX_PINS:
            break
        if eligible(r) and r["name"] not in pins and r["name"].lower() != USER.lower():
            pins.append(r["name"])
    return {"bio": " ".join(cfg.get("bio", "").split()), "pins": pins}


def text_problems(text, what):
    out = []
    if "—" in text or "–" in text:
        out.append(f"{what} has a long dash")
    if re.search(r"\s-\s", text):
        out.append(f"{what} uses a hyphen as a dash")
    if "  " in text:
        out.append(f"{what} has a double space")
    low = text.lower()
    out += [f"{what} uses the filler word '{w}'" for w in FILLER if w in low]
    return out


def http_status(url):
    req = urllib.request.Request(url, headers={"User-Agent": "profile-plan"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return 0


def check(plan, repos, cfg, status=http_status):
    """Returns (problems, passed): problems block the proposal, passed lines go in the issue."""
    by = {r["name"]: r for r in repos}
    passed = []
    bio = plan["bio"]
    bio_problems = []
    if not 1 <= len(bio) <= 160:
        bio_problems.append(f"bio is {len(bio)} characters (GitHub allows 160)")
    if "@" in bio:
        bio_problems.append("bio has an @, which GitHub turns into an organisation link")
    bio_problems += text_problems(bio, "bio")
    if not bio_problems:
        passed.append(f"Bio is {len(bio)} characters of 160, with no dashes as punctuation and no @.")

    pin_problems = []
    if not 1 <= len(plan["pins"]) <= MAX_PINS:
        pin_problems.append(f"{len(plan['pins'])} pins (GitHub shows one to six)")
    for name in plan["pins"]:
        r = by.get(name)
        if not eligible(r):
            pin_problems.append(f"{name} is not a public, active repo with a description")
        else:
            pin_problems += text_problems(r["description"], f"{name}'s description")
    if not pin_problems:
        passed.append(f"{len(plan['pins'])} pins, all public with clean descriptions.")

    home_problems, codes = [], []
    for name in plan["pins"]:
        home = ((by.get(name) or {}).get("homepage") or "").strip()
        if home.startswith("http"):
            code = status(home)
            codes.append(f"{name} {code}")
            if not 0 < code < 400:
                home_problems.append(f"{name}'s homepage {home} answered {code or 'nothing'}")
    if codes and not home_problems:
        passed.append("Homepages answer: " + ", ".join(codes) + ".")

    dropped = [n for n in cfg.get("pins", []) if n not in plan["pins"]]
    if dropped:
        passed.append("Left out of profile.json's list (private, archived, undescribed or past six): " + ", ".join(dropped) + ".")
    listed = {n.lower() for n in cfg.get("pins", [])}
    extra = [n for n in plan["pins"] if n.lower() not in listed]
    if extra:
        passed.append("Topped up with the newest public repos: " + ", ".join(extra) + ".")
    return bio_problems + pin_problems + home_problems, passed


def live_profile(token):
    _, user = api("GET", f"/users/{USER}", token=token)
    q = {"query": f'{{ user(login: "{USER}") {{ pinnedItems(first: 6, types: REPOSITORY) {{ nodes {{ ... on Repository {{ name }} }} }} }} }}'}
    st, d = api("POST", "/graphql", q, token=token)
    if st != 200 or not d or "data" not in d:
        raise SystemExit(f"could not read the pinned repos ({st})")
    bio = (user or {}).get("bio") or ""
    return {"bio": " ".join(bio.split()), "pins": [n["name"] for n in d["data"]["user"]["pinnedItems"]["nodes"]]}


def plan_key(plan):
    blob = json.dumps({"bio": plan["bio"], "pins": sorted(p.lower() for p in plan["pins"])}, sort_keys=True)
    return hashlib.sha1(blob.encode()).hexdigest()[:12]


def same(a, b):
    return plan_key(a) == plan_key(b)


def encode(plan):
    return "<!-- profile " + json.dumps({**plan, "key": plan_key(plan)}) + " -->"


def decode(body):
    m = re.search(r"<!-- profile (\{.*?\}) -->", body or "", re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except ValueError:
        return None


def cell(s):
    return (s or "(empty)").replace("|", "\\|")


def render(plan, live, passed):
    return "\n".join([
        f"@{USER} a profile update passed its checks. Reply **yes** to apply it or **no** to skip it.",
        "",
        "| | Now | Proposed |",
        "|---|---|---|",
        f"| Bio | {cell(live['bio'])} | {cell(plan['bio'])} |",
        f"| Pinned repos | {cell(', '.join(live['pins']))} | {cell(', '.join(plan['pins']))} |",
        "",
        "**Checks passed**",
        "",
        *[f"- {p}" for p in passed],
        "",
        "ARC applies it from your laptop within about 20 minutes of a yes, checks the live profile, and closes this issue. "
        "To change the bio or the pin order, edit [profile.json](../blob/main/profile.json); the next nightly run proposes the new version.",
        "",
        encode(plan),
    ])


def ensure_labels(token):
    for name, color, desc in [(LABEL, "0072b2", "A profile change waiting for a yes"), ("applied", "009e73", "Applied to the live profile"), ("skipped", "999999", "Declined")]:
        api("POST", f"/repos/{REPO}/labels", {"name": name, "color": color, "description": desc}, token=token)


def propose(plan, live, passed, token, log=print):
    ensure_labels(token)
    _, open_issues = api("GET", f"/repos/{REPO}/issues?labels={LABEL}&state=open&per_page=10", token=token)
    open_issues = open_issues if isinstance(open_issues, list) else []
    if same(plan, live):
        for i in open_issues:
            api("POST", f"/repos/{REPO}/issues/{i['number']}/comments", {"body": "The live profile already matches this, so there is nothing to apply."}, token=token)
            api("PATCH", f"/repos/{REPO}/issues/{i['number']}", {"state": "closed", "state_reason": "completed"}, token=token)
        log("The live profile matches the plan.")
        return "live"
    _, skipped = api("GET", f"/repos/{REPO}/issues?labels={LABEL},skipped&state=closed&per_page=30", token=token)
    skipped = skipped if isinstance(skipped, list) else []
    if any((decode(i.get("body")) or {}).get("key") == plan_key(plan) for i in skipped):
        log("This exact plan was declined before; not proposing it again.")
        return "declined"
    body = render(plan, live, passed)
    if open_issues:
        issue = open_issues[0]
        if (decode(issue.get("body")) or {}).get("key") == plan_key(plan):
            log(f"Still waiting for an answer on #{issue['number']}.")
            return "waiting"
        api("PATCH", f"/repos/{REPO}/issues/{issue['number']}", {"body": body}, token=token)
        api("POST", f"/repos/{REPO}/issues/{issue['number']}/comments", {"body": f"The proposal changed, so an earlier yes no longer counts. Reply yes again to apply the new one.\n{REV_MARK}"}, token=token)
        log(f"Updated the proposal on #{issue['number']}.")
        return "updated"
    st, made = api("POST", f"/repos/{REPO}/issues", {"title": "Profile update: reply yes to apply", "body": body, "labels": [LABEL]}, token=token)
    if st >= 300:
        raise SystemExit(f"could not open the proposal issue ({st})")
    log(f"Opened #{made['number']}: {made['html_url']}")
    return "opened"


def main():
    token = os.environ.get("GITHUB_TOKEN")
    cfg = load_config()
    st, repos = api("GET", f"/users/{USER}/repos?per_page=100&type=owner", token=token)
    if st != 200:
        raise SystemExit(f"could not list repos ({st})")
    plan = build_plan(cfg, repos)
    problems, passed = check(plan, repos, cfg)
    print("Bio:", plan["bio"])
    print("Pins:", ", ".join(plan["pins"]))
    for p in passed:
        print("  ok:", p)
    for p in problems:
        print("  FAIL:", p)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write("### Profile plan\n\n" + "\n".join([f"- ok: {p}" for p in passed] + [f"- FAIL: {p}" for p in problems]) + "\n")
    if problems:
        raise SystemExit("checks failed, nothing proposed")
    if "--propose" in sys.argv:
        if not token:
            raise SystemExit("--propose needs GITHUB_TOKEN")
        propose(plan, live_profile(token), passed, token)


if __name__ == "__main__":
    main()
