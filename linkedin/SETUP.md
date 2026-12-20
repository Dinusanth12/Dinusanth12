# Connecting LinkedIn (one time, about 10 minutes)

The workflow drafts posts without this. Publishing needs a LinkedIn access token, which only you can create, because it acts as your account.

1. Open the LinkedIn developer portal (linkedin.com/developers/apps) and create an app. LinkedIn asks for a LinkedIn Page to attach it to. Any page you admin works, and nothing is ever posted to the page.
2. On the app's **Products** tab, add **Share on LinkedIn** and **Sign In with LinkedIn using OpenID Connect**. Both are self-serve and usually approved straight away.
3. Open the **OAuth token generator** under Docs and tools. Pick the app, tick `openid`, `profile` and `w_member_social`, sign in, and copy the access token.
4. In this repository, open Settings, then Secrets and variables, then Actions, and add a repository secret named `LINKEDIN_ACCESS_TOKEN` with that token.

That's it. Your member id is read from the token, so nothing else is needed.

## Every 60 days

LinkedIn tokens expire after 60 days. ARC reminds you about a week before. Repeat steps 3 and 4 to renew. If a yes ever lands after the token expired, the issue says so, nothing is posted, and the draft stays open for another yes.

## What gets posted

- At most one draft a week, and only one waits at a time.
- Each draft is an issue labelled `linkedin-post` showing the exact text and picture.
- Reply **yes** on the issue, or tap Yes on the ARC push, to publish it. Reply **no** to drop it for good.
- To change the wording, edit the draft file named in the issue before saying yes.
