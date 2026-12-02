# Connecting your real Gmail

Everything up to this point runs on an invented fixture inbox, by design — so the repo
is reviewable and demoable with zero credentials. This page is for switching
`openloop` over to your actual mailbox.

openloop only ever asks for the `gmail.modify` scope (read mail, create drafts, send
mail it drafted) — never `https://mail.google.com/`, which would also let it delete
mail or manage your account settings. It never requests more than it needs.

## 1. Create a Google Cloud project

1. Go to the [Google Cloud Console](https://console.cloud.google.com/) and create a
   new project (or pick an existing one you're happy to use for this).
2. In **APIs & Services → Library**, search for **Gmail API** and enable it.

## 2. Create a Desktop OAuth client

1. **APIs & Services → Credentials → Create Credentials → OAuth client ID**.
2. If prompted, configure the **OAuth consent screen** first:
   - User type: **External** is fine for personal use.
   - Fill in the required fields (app name, your email as support contact).
   - Scopes: you don't need to add any here - openloop requests `gmail.modify` itself
     at connect time.
   - **Test users**: add your own Gmail address. The app stays in "testing" mode,
     which means only addresses you list here can authorize it - that's fine, you're
     the only user.
3. Back in **Create Credentials**, choose **Application type: Desktop app**, give it
   any name, and create it.
4. Download the resulting JSON and save it as `.secrets/credentials.json` in the repo
   root (create the `.secrets/` directory if it doesn't exist - it's already in
   `.gitignore`, so this never gets committed).

## 3. Install the gmail extra and point openloop at Gmail

```bash
pip install -e ".[gmail]"
```

In your `.env`:

```bash
OPENLOOP_MAIL__PROVIDER=gmail
# Strongly recommended: narrow this to a label rather than searching your whole
# mailbox. Create a Gmail label (e.g. "job-search") and filter your application
# threads into it, then:
OPENLOOP_MAIL__QUERY=label:job-search
```

Leaving `OPENLOOP_MAIL__QUERY` unset searches your entire mailbox (minus chats), which
works but means the agent reads mail that's none of its business. A label costs one
filter rule in Gmail and keeps it scoped to what you actually want triaged.

## 4. Complete the browser consent flow

Run `openloop run` (or `openloop status`, anything that touches mail) once:

```bash
openloop run --once
```

The first time, this opens your browser to a Google sign-in and consent screen. Since
the app is in "testing" mode, you'll see an "unverified app" warning - that's expected
for an app only you use; click through it (**Advanced → Go to <app name> (unsafe)** is
Google's wording for "I know, it's my own app"). Approve the `gmail.modify` scope.

A token is cached to `.secrets/token.json` afterward (also gitignored), so this is a
one-time step - later runs refresh it silently.

## 5. Switch the model too

While you're in `.env`, this is also where you'd flip from the stub LLM to a real one
- see the main README's configuration table. The two changes are independent: you can
run a real mailbox against the stub LLM, or the fixture mailbox against a real LLM,
while you get each piece working.

## Troubleshooting

- **`openloop run` finds zero messages even though the label exists** - creating the
  label and applying it to a message are two separate steps. Open an email, click the
  label (tag) icon in the toolbar, and check the box next to your label - the label
  showing up in Gmail's sidebar only means it exists, not that anything has it yet.
- **A label name you typed got rejected** ("only hyphens, underscores, lowercase...")
  - that restriction isn't Gmail's; it's some other mail client's. Create the label
    directly at mail.google.com (Settings → Labels → Create new label), where spaces
    and mixed case are fine.

- **"Access blocked: this app's request is invalid"** - usually means the OAuth
  consent screen's scopes don't match what the code requests, or the client type isn't
  "Desktop app". Re-check step 2.
- **"The user could not be authenticated" / repeated login prompts** - delete
  `.secrets/token.json` and run again to redo the consent flow from scratch.
- **Nothing comes back from `openloop run`** - check `OPENLOOP_MAIL__QUERY`; a label
  that doesn't exist yet in your mailbox returns zero results.
