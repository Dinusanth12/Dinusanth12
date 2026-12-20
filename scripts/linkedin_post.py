"""Publish an approved LinkedIn draft through LinkedIn's official API, or drop a declined one.

Runs from the linkedin workflow when someone comments on an issue. It acts only when the
issue is labelled linkedin-post, was opened by the workflow, and the comment is the owner's,
with a first word of yes or no (ARC's phone button posts "yes (tapped Yes ...)" as the owner).

  yes  upload the draft's picture (Images API), create the post (Posts API) from the text in
       linkedin/drafts/<id>.json, reply with the link, close the issue
  no   reply, close the issue, and remember the id so it is never drafted again

Secrets: LINKEDIN_ACCESS_TOKEN (scopes openid, profile, w_member_social; it lasts 60 days).
Optional: LINKEDIN_AUTHOR_URN (urn:li:person:...; read from /v2/userinfo when unset) and
LINKEDIN_VERSION (YYYYMM; defaults to two months back, inside LinkedIn's support window).
Without the token the draft stays open and the issue says what to set up.
Standard library only.
"""
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from profile_plan import api  # noqa: E402
from linkedin_draft import DIR, LABEL, REPO, ROOT, STATE, USER, load_state  # noqa: E402

BOT = "github-actions[bot]"
YES = re.compile(r"^(yes|y|yep|yeah|approve|approved|go|do it|ok|okay)\b|^(\U0001F44D|✅)", re.I)
NO = re.compile(r"^(no|n|nope|skip|pass|reject|cancel)\b|^(\U0001F44E|❌)", re.I)
MARK = re.compile(r"<!-- linkedin-draft:([a-z0-9-]+) -->")
RESERVED = set("\\|{}@[]()<>#*_~")
HASHTAG = re.compile(r"(?<![\w#])#([A-Za-z][A-Za-z0-9]{1,40})\b")
SETUP = ("LinkedIn isn't connected yet, so nothing was posted and this draft stays open. Add the "
         "repository secret `LINKEDIN_ACCESS_TOKEN` (see linkedin/SETUP.md), then reply yes again.")
EXPIRED = ("LinkedIn turned the access token down (they expire after 60 days), so nothing was posted. "
           "Make a new token as in linkedin/SETUP.md, update the `LINKEDIN_ACCESS_TOKEN` secret, then reply yes again.")


def decide(event):
    """(draft id, 'yes' | 'no') when this comment is the owner answering a draft, else (None, why)."""
    issue, comment = event.get("issue") or {}, event.get("comment") or {}
    labels = {(lb or {}).get("name") for lb in issue.get("labels") or []}
    if LABEL not in labels:
        return None, "not a LinkedIn draft"
    if (issue.get("user") or {}).get("login") != BOT:
        return None, "issue was not opened by the workflow"
    if (comment.get("user") or {}).get("login") != USER:
        return None, "comment is not from the owner"
    if issue.get("state") != "open":
        return None, "issue is closed"
    m = MARK.search(issue.get("body") or "")
    if not m:
        return None, "no draft marker"
    first = (comment.get("body") or "").strip().splitlines()[0].strip() if (comment.get("body") or "").strip() else ""
    if YES.match(first):
        return m.group(1), "yes"
    if NO.match(first):
        return m.group(1), "no"
    return None, "not a yes or no"


def little_text(text):
    """LinkedIn's commentary format: escape reserved characters, keep #Tags as real hashtags."""
    out, last = [], 0
    for m in HASHTAG.finditer(text):
        out.append(_escape(text[last:m.start()]))
        out.append("{hashtag|\\#|" + m.group(1) + "}")
        last = m.end()
    out.append(_escape(text[last:]))
    return "".join(out)


def _escape(s):
    return "".join("\\" + c if c in RESERVED else c for c in s)


def li_version(today=None):
    override = os.environ.get("LINKEDIN_VERSION", "").strip()
    if re.fullmatch(r"\d{6}", override):
        return override
    d = today or datetime.now(timezone.utc)
    y, m = d.year, d.month - 2
    if m <= 0:
        y, m = y - 1, m + 12
    return f"{y}{m:02d}"


class LinkedInError(Exception):
    def __init__(self, status, text):
        super().__init__(f"LinkedIn answered {status}: {text[:300]}")
        self.status = status


def li(method, url, token, body=None, raw=None, ctype="application/json"):
    headers = {"Authorization": f"Bearer {token}", "LinkedIn-Version": li_version(),
               "X-Restli-Protocol-Version": "2.0.0", "User-Agent": "linkedin-post"}
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    if data is not None:
        headers["Content-Type"] = ctype
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            text = r.read().decode("utf-8", "replace")
            return r.status, (json.loads(text) if text.strip().startswith("{") else {}), dict(r.headers)
    except urllib.error.HTTPError as e:
        raise LinkedInError(e.code, e.read().decode("utf-8", "replace")) from None


def author_urn(token):
    urn = os.environ.get("LINKEDIN_AUTHOR_URN", "").strip()
    if urn:
        return urn
    _, info, _ = li("GET", "https://api.linkedin.com/v2/userinfo", token)
    if not info.get("sub"):
        raise RuntimeError("LinkedIn did not return the member id; set LINKEDIN_AUTHOR_URN")
    return f"urn:li:person:{info['sub']}"


def publish(draft, token):
    who = author_urn(token)
    _, init, _ = li("POST", "https://api.linkedin.com/rest/images?action=initializeUpload", token,
                    {"initializeUploadRequest": {"owner": who}})
    up, image = init["value"]["uploadUrl"], init["value"]["image"]
    with open(os.path.join(ROOT, draft["image"]), "rb") as f:
        li("PUT", up, token, raw=f.read(), ctype="application/octet-stream")
    post = {"author": who, "commentary": little_text(draft["text"]), "visibility": "PUBLIC",
            "distribution": {"feedDistribution": "MAIN_FEED", "targetEntities": [], "thirdPartyDistributionChannels": []},
            "content": {"media": {"id": image, "altText": draft.get("alt", "")[:300]}},
            "lifecycleState": "PUBLISHED", "isReshareDisabledByAuthor": False}
    _, _, headers = li("POST", "https://api.linkedin.com/rest/posts", token, post)
    urn = headers.get("x-restli-id") or headers.get("X-RestLi-Id") or ""
    return f"https://www.linkedin.com/feed/update/{urn}/" if urn else "https://www.linkedin.com/in/me/recent-activity/all/"


def reply(number, text, token, close=False):
    api("POST", f"/repos/{REPO}/issues/{number}/comments", {"body": text}, token=token)
    if close:
        api("PATCH", f"/repos/{REPO}/issues/{number}", {"state": "closed", "state_reason": "completed"}, token=token)


def remember(draft_id, outcome):
    state = load_state()
    state.setdefault("done", {})[draft_id] = {**outcome, "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    with open(STATE, "w", encoding="utf-8", newline="\n") as f:
        json.dump(state, f, indent=1)
        f.write("\n")
    for cmd in (["git", "add", "linkedin/state.json"], ["git", "commit", "-q", "-m", f"LinkedIn: {draft_id} {outcome['result']}"],
                ["git", "pull", "--rebase", "-q"], ["git", "push", "-q"]):
        subprocess.run(cmd, cwd=ROOT, check=True)


def main():
    with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as f:
        event = json.load(f)
    draft_id, verdict = decide(event)
    if not draft_id:
        print("ignored:", verdict)
        return 0
    gh = os.environ.get("GITHUB_TOKEN")
    number = event["issue"]["number"]
    if verdict == "no":
        reply(number, "Dropped. This one won't be drafted again.", gh, close=True)
        remember(draft_id, {"result": "declined"})
        return 0
    path = os.path.join(DIR, "drafts", f"{draft_id}.json")
    with open(path, encoding="utf-8") as f:
        draft = json.load(f)
    token = os.environ.get("LINKEDIN_ACCESS_TOKEN", "").strip()
    if not token:
        reply(number, SETUP, gh)
        return 0
    try:
        url = publish(draft, token)
    except LinkedInError as exc:
        reply(number, EXPIRED if exc.status == 401 else f"LinkedIn refused the post, so nothing went out: {exc}", gh)
        return 1
    except Exception as exc:   # anything else: say so on the issue instead of failing silently
        reply(number, f"Something broke before the post went out, so nothing was posted: {exc!r}"[:600], gh)
        return 1
    reply(number, f"Posted to LinkedIn: {url}", gh, close=True)
    remember(draft_id, {"result": "posted", "url": url})
    return 0


if __name__ == "__main__":
    sys.exit(main())
