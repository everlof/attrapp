#!/usr/bin/env python3
"""Puts the collector on Cloudflare, or brings the one there up to date, with an API token: no login and no wrangler.

    python3 collector/deploy.py                     the database and its table, the Worker, its trigger and its address
    python3 collector/deploy.py --check             what is there now, and whether Slack takes the webhook, changing
                                                    nothing and posting nothing
    python3 collector/deploy.py --subdomain NAME    the same, giving an account with no workers.dev subdomain this one
    python3 collector/deploy.py --sql "SELECT 1"    a query on the reports' database
    pbpaste | python3 collector/deploy.py --store cloudflare-token

What it needs comes from the environment, or else from the login Keychain, under the service attrapp-collector, where
`--store NAME` keeps what comes on stdin. So nothing has to be signed in, and no value is in a file or in a command's
arguments:

    cloudflare-token     CLOUDFLARE_API_TOKEN    an account API token: Workers Admin, Workers Scripts Edit, D1 Edit
    cloudflare-account   CLOUDFLARE_ACCOUNT_ID   the account's ID
    slack-webhook        SLACK_WEBHOOK           a Slack incoming webhook's address; without one the collector posts
                                                 nothing, and one given before is kept

The workers.dev subdomain is part of the collector's address, which goes into settings.json's stats.to and so is
public: it should name nobody.
"""
import argparse
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
API = "https://api.cloudflare.com/client/v4"
NAME, DATABASE, COMPATIBILITY = "collector", "attrapp-reports", "2026-11-01"
# The week's message to Slack, on Mondays at 07:00 UTC.
CRONS = ("0 7 * * 1",)
# The Worker's modules, the first the one it starts from.
MODULES = ("worker.js", "report.js", "words.js")
KEYCHAIN = "attrapp-collector"
# What is needed, by its name in the Keychain: the variable that may give it instead, and the shape of a value.
NEEDED = {
    "cloudflare-token": ("CLOUDFLARE_API_TOKEN", r"[A-Za-z0-9_-]{20,200}"),
    "cloudflare-account": ("CLOUDFLARE_ACCOUNT_ID", r"[0-9a-f]{32}"),
    "slack-webhook": ("SLACK_WEBHOOK", r"https://hooks\.slack\.com/[A-Za-z0-9/_-]+"),
}


class Stopped(Exception):
    pass


def keychain(name):
    found = subprocess.run(["/usr/bin/security", "find-generic-password", "-s", KEYCHAIN, "-a", name, "-w"],
                           capture_output=True, text=True, timeout=30)
    return found.stdout.strip() if found.returncode == 0 and found.stdout.strip() else None


def kept(name):
    """A value from its variable, or else from the login Keychain, held to its shape; None where neither has one."""
    variable, shape = NEEDED[name]
    value = os.environ.get(variable, "").strip() or keychain(name)
    if value and not re.fullmatch(shape, value):
        raise Stopped(f"the {name} given ({len(value)} characters) does not look like one")
    return value or None


def needed(name):
    value = kept(name)
    if not value:
        raise Stopped(f"there is no {name}: `pbpaste | python3 collector/deploy.py --store {name}` keeps the one on the "
                      f"clipboard in the login Keychain, or {NEEDED[name][0]} gives one")
    return value


def store(name, value):
    """`--store NAME`: the value on stdin, kept in the login Keychain and read back. `security -i` takes its command on
    stdin, so the value is in no process's arguments."""
    value = value.strip()
    if not re.fullmatch(NEEDED[name][1], value):
        raise Stopped(f"what came on stdin ({len(value)} characters) does not look like a {name}; nothing was kept")
    subprocess.run(["/usr/bin/security", "-i"], input=f"add-generic-password -U -s {KEYCHAIN} -a {name} -w {value}\n",
                   capture_output=True, text=True, timeout=30)
    if keychain(name) != value:
        raise Stopped(f"the login Keychain did not keep the {name}")
    return dict(done="kept", name=name, characters=len(value), keychain=f"login, service {KEYCHAIN}, account {name}")


def said(answer):
    """What Cloudflare said was wrong, by its errors' codes and messages."""
    errors = [error for error in answer.get("errors") or () if isinstance(error, dict)]
    return "; ".join(f"{error.get('code', '')} {error.get('message', '')}".strip() for error in errors) or "no reason given"


class Cloudflare:
    """Cloudflare's API with curl, whose certificates are the Mac's own. The token goes to curl in a config on its
    stdin, so that it is in no process's arguments, where a list of the Mac's processes would show it."""

    def __init__(self, token, account):
        self.token, self.account = token, account

    def call(self, method, path, body=None, parts=()):
        """(the HTTP status, Cloudflare's answer). `body` goes as JSON, `parts` as a multipart form of (name, file name,
        text, type): curl names each part's file after the one it reads, so they are written under those names."""
        with tempfile.TemporaryDirectory(prefix="attrapp-collector-") as folder:
            config = [f'url = "{API}{path}"', f'request = "{method}"', f'header = "Authorization: Bearer {self.token}"',
                      "silent", "show-error", "max-time = 120", 'write-out = "\\n%{http_code}"']
            if body is not None:
                pathlib.Path(folder, "body.json").write_text(json.dumps(body))
                config += ['header = "Content-Type: application/json"', f'data-binary = "@{folder}/body.json"']
            for name, filename, text, kind in parts:
                pathlib.Path(folder, filename).write_text(text)
                config.append(f'form = "{name}=@{folder}/{filename};type={kind}"')
            done = subprocess.run(["/usr/bin/curl", "--config", "-"], input="\n".join(config) + "\n",
                                  capture_output=True, text=True, timeout=180)
        text, _, status = done.stdout.rpartition("\n")
        if done.returncode or not status.isdigit():
            raise Stopped(f"{method} {path}: curl {done.returncode}, {done.stderr.strip()[:300]}")
        try:
            answer = json.loads(text)
        except ValueError:
            answer = None
        if not isinstance(answer, dict):
            answer = dict(success=False, errors=[dict(message=text.strip()[:300])])
        return int(status), answer

    def result(self, method, path, **given):
        status, answer = self.call(method, path, **given)
        if not answer.get("success"):
            raise Stopped(f"{method} {path}: {status}, {said(answer)}")
        return answer.get("result")


def missing(status, answer):
    """Whether Cloudflare's answer says that what was asked for is not there."""
    return status == 404 or any(isinstance(error, dict) and error.get("code") == 10007 for error in answer.get("errors") or ())


def verified(cloudflare):
    """The token's status. An account API token answers at the account's endpoint, a user's token at the user's."""
    refused = []
    for path in (f"/accounts/{cloudflare.account}/tokens/verify", "/user/tokens/verify"):
        status, answer = cloudflare.call("GET", path)
        if answer.get("success"):
            return (answer.get("result") or {}).get("status")
        refused.append(f"{status}, {said(answer)}")
    raise Stopped("Cloudflare does not take the token: " + " / ".join(refused))


def subdomain(cloudflare, wanted=None):
    """The account's workers.dev subdomain. `wanted` becomes it where the account has none; one it has is never
    changed here, since that would change the address of every Worker of the account."""
    status, answer = cloudflare.call("GET", f"/accounts/{cloudflare.account}/workers/subdomain")
    if not answer.get("success") and not missing(status, answer):
        raise Stopped(f"the account's workers.dev subdomain: {status}, {said(answer)}")
    found = (answer.get("result") or {}).get("subdomain") if answer.get("success") else None
    if found and wanted and wanted != found:
        raise Stopped(f"the account's workers.dev subdomain is {found} already, and this does not change it")
    if found or not wanted:
        return found
    if not re.fullmatch(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?", wanted):
        raise Stopped(f"{wanted} cannot be a subdomain")
    made = cloudflare.result("PUT", f"/accounts/{cloudflare.account}/workers/subdomain", body=dict(subdomain=wanted))
    return (made or {}).get("subdomain") or wanted


def database(cloudflare, make):
    """The reports' database's id, made where there is none and `make` says so, and whether it was made now."""
    for each in cloudflare.result("GET", f"/accounts/{cloudflare.account}/d1/database?name={DATABASE}") or ():
        if each.get("name") == DATABASE:
            return each.get("uuid"), False
    if not make:
        return None, False
    return cloudflare.result("POST", f"/accounts/{cloudflare.account}/d1/database", body=dict(name=DATABASE))["uuid"], True


def metadata(database_id, webhook):
    """The Worker's configuration as the upload takes it. Its logs are off, and so is Logpush: the collector keeps no IP
    address, and Cloudflare's logs of the requests would."""
    bindings = [dict(type="d1", name="DB", database_id=database_id)]
    made = dict(main_module=MODULES[0], compatibility_date=COMPATIBILITY, bindings=bindings,
                observability=dict(enabled=False), logpush=False)
    if webhook:
        bindings.append(dict(type="secret_text", name="SLACK_WEBHOOK", text=webhook))
    else:
        made["keep_bindings"] = ["secret_text"]
    return made


def worker(cloudflare):
    """The Worker as Cloudflare has it: its bindings by name and type, never a secret's value, its compatibility date,
    whether its logs are on, and its triggers; None where there is no Worker. Its logs are in script-settings, which
    says null for logs that were never turned on."""
    script = f"/accounts/{cloudflare.account}/workers/scripts/{NAME}"
    status, answer = cloudflare.call("GET", f"{script}/settings")
    if not answer.get("success"):
        if missing(status, answer):
            return None
        raise Stopped(f"the Worker's settings: {status}, {said(answer)}")
    found = answer.get("result") or {}
    schedules = cloudflare.result("GET", f"{script}/schedules") or {}
    kept = cloudflare.result("GET", f"{script}/script-settings") or {}
    return dict(bindings=sorted(f"{binding.get('name')} ({binding.get('type')})" for binding in found.get("bindings") or ()),
                compatibilityDate=found.get("compatibility_date"), logs=bool((kept.get("observability") or {}).get("enabled")),
                logpush=bool(kept.get("logpush")), crons=[each.get("cron") for each in schedules.get("schedules") or ()])


def fetch(address, body=None):
    command = ["/usr/bin/curl", "--silent", "--max-time", "10", "--write-out", "\n%{http_code}"]
    if body is not None:
        command += ["--request", "POST", "--header", "Content-Type: application/json", "--data-binary", body]
    done = subprocess.run(command + [address], capture_output=True, text=True, timeout=30)
    text, _, status = done.stdout.rpartition("\n")
    return (int(status) if status.isdigit() else 0), text.strip()[:200]


def answers(address, within=90):
    """Whether the collector answers at its address: its page, and an empty report, which it must refuse, so that
    nothing is kept and nothing is posted. A new workers.dev address can take a while to answer."""
    deadline = time.monotonic() + within
    while True:
        page, refused = fetch(address + "/"), fetch(address + "/report", body="{}")
        ok = page[0] == 200 and refused[0] == 422
        if ok or time.monotonic() >= deadline:
            return dict(ok=ok, page=page[0], emptyReport=f"{refused[0]} {refused[1]}".strip())
        time.sleep(3)


def slack(webhook):
    """Whether Slack takes the webhook, posting nothing. Slack looks at the address before the message, so an empty
    message is refused as `400 invalid_payload` where the address is live, and as `403 invalid_token` or `404 no_team`
    where it is wrong or was removed (measured, 9 December 2026). live is None where Slack did not answer. The address
    goes to curl in a config on stdin, as the token does."""
    config = "\n".join([f'url = "{webhook}"', 'request = "POST"', 'header = "Content-Type: application/json"', 'data = "{}"',
                        "silent", "max-time = 30", 'write-out = "\\n%{http_code}"'])
    done = subprocess.run(["/usr/bin/curl", "--config", "-"], input=config + "\n", capture_output=True, text=True, timeout=60)
    text, _, status = done.stdout.rpartition("\n")
    status = int(status) if status.isdigit() else 0
    return dict(live=(status == 400) if status else None, said=f"{status} {text.strip()[:100]}".strip())


def deploy(cloudflare, webhook, wanted=None):
    """The collector put on Cloudflare, or brought up to date there. Every step can be taken again: the table is made
    where it is not, and the Worker, its trigger and its address are set to what is here."""
    status = verified(cloudflare)
    if status != "active":
        raise Stopped(f"the token is {status}, not active")
    heard = slack(webhook) if webhook else None
    if heard and heard["live"] is False:
        raise Stopped(f"Slack refuses the webhook ({heard['said']}): it is wrong or was removed, and nothing was changed. "
                      "Keep a new one with `pbpaste | python3 collector/deploy.py --store slack-webhook`")
    named = subdomain(cloudflare, wanted)
    if not named:
        raise Stopped("the account has no workers.dev subdomain yet, and nothing was changed. It becomes part of the "
                      "collector's address, which goes into settings.json and so is public: choose one that names nobody, "
                      "and run this again with --subdomain NAME")
    database_id, made = database(cloudflare, make=True)
    account = f"/accounts/{cloudflare.account}"
    cloudflare.result("POST", f"{account}/d1/database/{database_id}/query", body=dict(sql=(HERE / "schema.sql").read_text()))
    parts = [("metadata", "metadata.json", json.dumps(metadata(database_id, webhook)), "application/json")]
    parts += [(module, module, (HERE / module).read_text(), "application/javascript+module") for module in MODULES]
    cloudflare.result("PUT", f"{account}/workers/scripts/{NAME}", parts=parts)
    cloudflare.result("PUT", f"{account}/workers/scripts/{NAME}/schedules", body=[dict(cron=cron) for cron in CRONS])
    cloudflare.result("POST", f"{account}/workers/scripts/{NAME}/subdomain", body=dict(enabled=True, previews_enabled=False))
    address, there = f"https://{NAME}.{named}.workers.dev", worker(cloudflare)
    return dict(done="deployed", address=address, statsTo=f"{address}/report", database=dict(id=database_id, madeNow=made),
                worker=there, slack=bool(there) and "SLACK_WEBHOOK (secret_text)" in there["bindings"],
                answers=answers(address),
                next=f"{address}/report goes into settings.json's stats.to. `python3 collector/deploy.py --check` says "
                     "what is there, and `--sql` reads the reports.")


def check(cloudflare):
    """What is there, changing nothing: the token, the subdomain, the database, the Worker, whether Slack takes the
    webhook kept here (None where there is none here; the Worker keeps the one it was given last), and whether the
    collector answers."""
    webhook = kept("slack-webhook")
    found = dict(token=verified(cloudflare), subdomain=subdomain(cloudflare), database=database(cloudflare, make=False)[0],
                 worker=worker(cloudflare), slack=slack(webhook) if webhook else None)
    if found["subdomain"] and found["worker"]:
        found["address"] = f"https://{NAME}.{found['subdomain']}.workers.dev"
        found["answers"] = answers(found["address"], within=0)
    return found


def query(cloudflare, sql):
    """`--sql`: what the statements give, one list of rows for each."""
    database_id = database(cloudflare, make=False)[0]
    if not database_id:
        raise Stopped("there is no database yet: deploy first")
    found = cloudflare.result("POST", f"/accounts/{cloudflare.account}/d1/database/{database_id}/query", body=dict(sql=sql))
    return [each.get("results") for each in found or ()]


def main(arguments=None):
    parser = argparse.ArgumentParser(prog="collector/deploy.py", description="Put the collector on Cloudflare with an API token.")
    doing = parser.add_mutually_exclusive_group()
    doing.add_argument("--check", action="store_true", help="say what is there, changing nothing")
    doing.add_argument("--sql", metavar="SQL", help="run SQL on the reports' database and print what it gives")
    doing.add_argument("--store", choices=sorted(NEEDED), help="keep the value on stdin in the login Keychain")
    parser.add_argument("--subdomain", metavar="NAME", help="the workers.dev subdomain for an account that has none")
    given = parser.parse_args(arguments)
    try:
        if given.store:
            found = store(given.store, sys.stdin.read())
        else:
            cloudflare = Cloudflare(needed("cloudflare-token"), needed("cloudflare-account"))
            if given.check:
                found = check(cloudflare)
            elif given.sql:
                found = query(cloudflare, given.sql)
            else:
                found = deploy(cloudflare, kept("slack-webhook"), given.subdomain)
    except (Stopped, OSError, subprocess.SubprocessError) as why:
        print(json.dumps(dict(done="stopped", why=str(why)), indent=2))
        return 1
    print(json.dumps(found, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
