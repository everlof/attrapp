# The collector

Where attrapp's weekly reports go: a small Cloudflare Worker that takes what `attrapp health --report` prints, from
the Macs whose owners said yes (`attrapp settings stats.send true`), and keeps it. It also keeps a bundle that a Mac's
owner chooses to send, for the project's maintainer alone, and tells Slack of each issue opened in the project's
repository.

## What it keeps

- **The report as it came, and the day.** Nothing else of a request is read: no IP address, no header, no time of
  day. [worker.js](worker.js) has all of it, and logs of the requests are off ([deploy.py](deploy.py)).
- **Only a report that attrapp made.** A report is counts, versions and words from the lists in
  [scripts/health.py](../scripts/health.py), and a random number for the installation. The collector holds it to the
  same lists ([report.js](report.js), with [words.js](words.js) made from health.py) and refuses one with any other
  text or key in it. Nothing anyone posts can put a path, a name or a sentence into it, or into the Slack message.
- **One row a day for each installation** ([schema.sql](schema.sql)). A second report that day takes the first
  one's place. A day takes no more than 500 installations; one more is answered 429, to send it the next day.
- **A bundle, only when its owner sends one.** `attrapp health --bundle --send` sends the zip that `attrapp health
  --bundle` makes: the findings, the report, the journal's calls with their command lines and folders, CoreSimulator's
  log, and the names of devices and apps. It is kept apart from the reports, in the KV namespace attrapp-bundles, for
  30 days, after which KV removes it, and the sender is given a code to name it by in an issue. Only the account's API
  token reads it back (`deploy.py --bundle CODE`); the Worker has no way to. A day takes no more than 20 bundles, of no
  more than 24 MB each, and all that are kept no more than 900 MB.

With a Slack incoming webhook in the secret `SLACK_WEBHOOK`, an installation's first report of a day is posted, for no
more than 20 installations a day: the Mac by Apple's name for its model, its memory and versions, the devices made
light, the simctl calls and what attrapp adds to them, the agents, attrapp's version and whether it updates itself,
the devices seen and the commands used most, and under them attrapp's own faults and the calls it could not carry out.
A Mac that reported on no earlier day is headed New Mac. On Mondays the seven days up to then come in one message: how
many Macs sent one and how many of them are new, the devices made light, the calls, the agents, the versions, the
Macs, how many update themselves, and the faults.

Each bundle that is kept is posted too, by its code and size, the Mac and the installation it came from, never what it
holds. With a webhook in the project's repository (`--github`, below), so is each issue opened there: its number and
title, who opened it, and the start of what they wrote. GitHub signs each event with a secret that only it and the
collector have, and the collector takes no event that is not signed with it.

## Putting it on Cloudflare

With an API token, so that nothing has to be signed in: no `wrangler login`, no Node, nothing to install.

1. In Cloudflare's dashboard: Manage account, Account API tokens, Create token, a custom token with the permissions
   **Workers: Admin**, which a new Worker needs, **Workers Scripts: Edit**, **D1: Edit** and **Workers KV Storage:
   Edit**, for the bundles: without it the rest goes up, and bundles are refused. An account's token belongs to the
   account, not to whoever made it, and it reaches every Worker of the account: an account of the collector's own keeps
   it from the others.
2. Keep it, the account's ID and, for Slack, an incoming webhook's address in the login Keychain. Each is read from
   the clipboard, so it is never on the screen or in a command:

   ```sh
   pbpaste | python3 collector/deploy.py --store cloudflare-token
   pbpaste | python3 collector/deploy.py --store cloudflare-account
   pbpaste | python3 collector/deploy.py --store slack-webhook        # optional
   ```

   `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID` and `SLACK_WEBHOOK` give them instead where they are set. The
   webhook comes from a Slack app of the collector's own: at api.slack.com/apps, a new app from scratch with the one
   bot scope `incoming-webhook`, installed to the channel the lines should go to. Its Incoming Webhooks page has the
   address.
3. `python3 collector/deploy.py` makes the database and its table where they are not there, uploads the Worker with its
   logs off, sets its weekly trigger, turns its workers.dev address on, and sees that it answers. It prints the
   address: `/report` on it goes into settings.json's `stats.to`. The same command brings the collector up to date
   after a change here. An account with no workers.dev subdomain yet is given one with `--subdomain NAME`; it is part
   of the address, which is public, so it should name nobody. A new subdomain answers only once Cloudflare has made
   its certificate, some minutes later: until then the deploy says that the collector does not answer, and `--check`
   says it again later.

`python3 collector/deploy.py --github OWNER/REPO` makes that repository's webhook for issues, or brings it up to date,
with `gh` signed in as someone who may change the repository's settings. The secret it is signed with is made the first
time, kept in the Keychain as `github-secret` and set on the Worker; GitHub pings the collector, and the answer says
whether the two agree.

`python3 collector/deploy.py --check` says what is there, changing nothing, and whether Slack takes the webhook kept
here: it asks with an empty message, which Slack refuses without posting. A deploy stops where Slack refuses the
webhook. A test report is posted only as its installation's first of the day. To read what came:

```sh
python3 collector/deploy.py --sql "SELECT day, installation, version FROM reports ORDER BY day DESC LIMIT 20"
python3 collector/deploy.py --bundles                 # the bundles kept now
python3 collector/deploy.py --bundle K7QM-2XPB        # one of them, onto the Desktop, or --to FOLDER
attrapp stats                                         # at a terminal: this Mac, and every Mac's newest report
```

`attrapp stats` draws every Mac's part, the newest report of each installation in the last 30 days, only where the
login Keychain holds the token: it never reads `CLOUDFLARE_API_TOKEN`, which a developer's Mac may have for an account
of its own.

## Changing it

`node --test collector/worker.test.js` from the repository tests it without Cloudflare or a network. With
`ATTRAPP_REPORT=report.json` it takes that file, made with `attrapp health --report > report.json`, as the report
that must be taken.

Slack's Block Kit Builder shows how Slack draws a message without posting it: the address
`https://app.slack.com/block-kit-builder/TEAM#`, with TEAM a workspace you are signed in to, followed by
`{"blocks": …}` of [report.js](report.js)'s `post()` or `week()`, URL-encoded.

When the lists in scripts/health.py change, words.js is made again, and a unit test fails until it is:

```sh
python3 -c 'import sys; sys.path.insert(0, "scripts"); import health; print(health.words_module(), end="")' > collector/words.js
```

A report of a new format is a new number in `FORMAT` there; the collector takes the format its words.js names.
