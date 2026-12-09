# The collector

Where attrapp's weekly reports go: a small Cloudflare Worker that takes what `attrapp health --report` prints, from
the Macs whose owners said yes (`attrapp settings stats.send true`), and keeps it.

## What it keeps

- **The report as it came, and the day.** Nothing else of a request is read: no IP address, no header, no time of
  day. [worker.js](worker.js) has all of it, and logs of the requests are off ([wrangler.toml](wrangler.toml)).
- **Only a report that attrapp made.** A report is counts, versions and words from the lists in
  [scripts/health.py](../scripts/health.py), and a random number for the installation. The collector holds it to the
  same lists ([report.js](report.js), with [words.js](words.js) made from health.py) and refuses one with any other
  text or key in it. Nothing anyone posts can put a path, a name or a sentence into it, or into the Slack message.
- **One row a day for each installation** ([schema.sql](schema.sql)). A second report that day takes the first
  one's place.

With a Slack incoming webhook in the secret `SLACK_WEBHOOK`, each report is posted as one line, and on Mondays the
week in one message: how many Macs sent one, the calls, the devices made light, attrapp's own faults, the versions
and the agents.

## Putting it on Cloudflare

Once, from this folder, with a Cloudflare account (the free plan is enough):

```sh
npx wrangler login
npx wrangler d1 create attrapp-reports          # put the database_id it prints into wrangler.toml
npx wrangler d1 execute attrapp-reports --remote --file schema.sql
npx wrangler secret put SLACK_WEBHOOK           # optional: a Slack incoming webhook's address
npx wrangler deploy                             # prints the address; /report on it goes into settings.json's stats.to
```

To read what came:

```sh
npx wrangler d1 execute attrapp-reports --remote --command "SELECT day, installation, version FROM reports ORDER BY day DESC LIMIT 20"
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
