# The collector

Where attrapp's weekly reports go: a small Cloudflare Worker that takes what `attrapp health --report` prints, from
the Macs whose owners said yes (`attrapp settings stats.send true`), and keeps it.

## What it keeps

- **The report as it came, and the day.** Nothing else of a request is read: no IP address, no header, no time of
  day. [worker.js](worker.js) has all of it, and logs of the requests are off ([deploy.py](deploy.py)).
- **Only a report that attrapp made.** A report is counts, versions and words from the lists in
  [scripts/health.py](../scripts/health.py), and a random number for the installation. The collector holds it to the
  same lists ([report.js](report.js), with [words.js](words.js) made from health.py) and refuses one with any other
  text or key in it. Nothing anyone posts can put a path, a name or a sentence into it, or into the Slack message.
- **One row a day for each installation** ([schema.sql](schema.sql)). A second report that day takes the first
  one's place. A day takes no more than 500 installations; one more is answered 429, to send it the next day.

With a Slack incoming webhook in the secret `SLACK_WEBHOOK`, an installation's first report of a day is posted as one
line, for no more than 20 installations a day, and on Mondays the seven days up to then in one message: how many Macs
sent one, the calls, the devices made light, attrapp's own faults, the versions and the agents.

## Putting it on Cloudflare

With an API token, so that nothing has to be signed in: no `wrangler login`, no Node, nothing to install.

1. In Cloudflare's dashboard: Manage account, Account API tokens, Create token, a custom token with the permissions
   **Workers: Admin**, which a new Worker needs, **Workers Scripts: Edit** and **D1: Edit**. An account's token belongs
   to the account, not to whoever made it, and it reaches every Worker of the account: an account of the collector's
   own keeps it from the others.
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

`python3 collector/deploy.py --check` says what is there, changing nothing, and whether Slack takes the webhook kept
here: it asks with an empty message, which Slack refuses without posting. A deploy stops where Slack refuses the
webhook. A test report posts a line only as its installation's first of the day. To read what came:

```sh
python3 collector/deploy.py --sql "SELECT day, installation, version FROM reports ORDER BY day DESC LIMIT 20"
```

## Changing it

`node --test collector/worker.test.js` from the repository tests it without Cloudflare or a network. With
`ATTRAPP_REPORT=report.json` it takes that file, made with `attrapp health --report > report.json`, as the report
that must be taken.

When the lists in scripts/health.py change, words.js is made again, and a unit test fails until it is:

```sh
python3 -c 'import sys; sys.path.insert(0, "scripts"); import health; print(health.words_module(), end="")' > collector/words.js
```

A report of a new format is a new number in `FORMAT` there; the collector takes the format its words.js names.
