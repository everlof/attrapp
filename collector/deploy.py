#!/usr/bin/env python3
"""Puts the collector on Cloudflare, or brings the one there up to date, with an API token: no login and no wrangler.

    python3 collector/deploy.py                     the database and its tables, the bundles' KV namespace, the Worker,
                                                    its trigger and its address
    python3 collector/deploy.py --check             what is there now, and whether Slack takes the webhook, changing
                                                    nothing and posting nothing
    python3 collector/deploy.py --subdomain NAME    the same, giving an account with no workers.dev subdomain this one
    python3 collector/deploy.py --github OWNER/REPO a webhook in that repository, with gh, so that Slack hears of each
                                                    issue opened there
    python3 collector/deploy.py --sql "SELECT 1"    a query on the reports' database
    python3 collector/deploy.py --bundles           the bundles kept now
    python3 collector/deploy.py --bundle CODE       one of them fetched, onto the Desktop unless --to names a folder
    pbpaste | python3 collector/deploy.py --store cloudflare-token

What it needs comes from the environment, or else from the login Keychain, under the service attrapp-collector, where
`--store NAME` keeps what comes on stdin. So nothing has to be signed in, and no value is in a file or in a command's
arguments:

    cloudflare-token     CLOUDFLARE_API_TOKEN    an account API token: Workers Admin, Workers Scripts Edit, D1 Edit,
                                                 Workers KV Storage Edit
    cloudflare-account   CLOUDFLARE_ACCOUNT_ID   the account's ID
    slack-webhook        SLACK_WEBHOOK           a Slack incoming webhook's address; without one the collector posts
                                                 nothing, and one given before is kept
    github-secret        GITHUB_SECRET           what GitHub signs the repository's events with; --github makes one

The workers.dev subdomain is part of the collector's address, which goes into settings.json's stats.to and so is
public: it should name nobody.
"""
import argparse
import json
import os
import pathlib
import re
import secrets
import subprocess
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
API = "https://api.cloudflare.com/client/v4"
NAME, DATABASE, NAMESPACE, COMPATIBILITY = "collector", "attrapp-reports", "attrapp-bundles", "2026-11-01"
# A bundle's code, as the Worker draws it.
CODE = r"[2-9A-HJ-NP-Z]{4}-[2-9A-HJ-NP-Z]{4}"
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
    "github-secret": ("GITHUB_SECRET", r"[0-9a-f]{64}"),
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

    def download(self, path, into):
        """The HTTP status of a GET whose answer, as it is, curl writes to the file `into`."""
        named = str(into).replace("\\", "\\\\").replace('"', '\\"')
        config = [f'url = "{API}{path}"', 'request = "GET"', f'header = "Authorization: Bearer {self.token}"',
                  "silent", "show-error", "max-time = 600", f'output = "{named}"', 'write-out = "%{http_code}"']
        done = subprocess.run(["/usr/bin/curl", "--config", "-"], input="\n".join(config) + "\n",
                              capture_output=True, text=True, timeout=660)
        if done.returncode or not done.stdout.strip().isdigit():
            raise Stopped(f"GET {path}: curl {done.returncode}, {done.stderr.strip()[:300]}")
        return int(done.stdout.strip())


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


def namespace(cloudflare, make):
    """The bundles' KV namespace's id, made where there is none and `make` says so, and whether it was made now."""
    status, answer = cloudflare.call("GET", f"/accounts/{cloudflare.account}/storage/kv/namespaces?per_page=100")
    if not answer.get("success"):
        if status in (401, 403):
            raise Stopped(f"the token may not use Workers KV ({status}, {said(answer)}): in Cloudflare's dashboard, under Manage "
                          "account, Account API tokens, Edit, give it Workers KV Storage: Edit; its value stays as it is")
        raise Stopped(f"the KV namespaces: {status}, {said(answer)}")
    for each in answer.get("result") or ():
        if each.get("title") == NAMESPACE:
            return each.get("id"), False
    if not make:
        return None, False
    return cloudflare.result("POST", f"/accounts/{cloudflare.account}/storage/kv/namespaces", body=dict(title=NAMESPACE))["id"], True


def metadata(database_id, namespace_id):
    """The Worker's configuration as the upload takes it. Its logs are off, and so is Logpush: the collector keeps no IP
    address, and Cloudflare's logs of the requests would. The secrets it had are kept; secret() sets them. Without a
    namespace it keeps no bundles."""
    bindings = [dict(type="d1", name="DB", database_id=database_id)]
    if namespace_id:
        bindings.append(dict(type="kv_namespace", name="BUNDLES", namespace_id=namespace_id))
    return dict(main_module=MODULES[0], compatibility_date=COMPATIBILITY, bindings=bindings, observability=dict(enabled=False),
                logpush=False, keep_bindings=["secret_text"])


def secret(cloudflare, name, value):
    """One of the Worker's secrets set, apart from an upload, which keeps those it had."""
    cloudflare.result("PUT", f"/accounts/{cloudflare.account}/workers/scripts/{NAME}/secrets",
                      body=dict(name=name, text=value, type="secret_text"))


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


def answers(address, within=90, bundles=True):
    """Whether the collector answers at its address: its page, an empty report and a bundle with no installation, which
    it must refuse, so that nothing is kept and nothing is posted; a collector without bundles refuses that as one that
    keeps none. A new workers.dev address can take a while to answer."""
    deadline = time.monotonic() + within
    while True:
        page, refused, unnamed = fetch(address + "/"), fetch(address + "/report", body="{}"), fetch(address + "/bundle", body="")
        ok = page[0] == 200 and refused[0] == 422 and unnamed[0] == (422 if bundles else 503)
        if ok or time.monotonic() >= deadline:
            return dict(ok=ok, page=page[0], emptyReport=f"{refused[0]} {refused[1]}".strip(),
                        unnamedBundle=f"{unnamed[0]} {unnamed[1]}".strip())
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


def deploy(cloudflare, webhook, wanted=None, signing=None):
    """The collector put on Cloudflare, or brought up to date there. Every step can be taken again: the tables and the
    namespace are made where they are not, and the Worker, its secrets, its trigger and its address are set to what is
    here. `signing` is the secret GitHub signs the repository's events with, where --github made one."""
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
    # Bundles are the one part a token without Workers KV cannot have: the rest goes up, and the deploy says why not.
    try:
        (namespace_id, spaced), unspaced = namespace(cloudflare, make=True), None
    except Stopped as why:
        if "may not use Workers KV" not in str(why):
            raise
        (namespace_id, spaced), unspaced = (None, False), f"it keeps no bundles: {why}"
    account = f"/accounts/{cloudflare.account}"
    cloudflare.result("POST", f"{account}/d1/database/{database_id}/query", body=dict(sql=(HERE / "schema.sql").read_text()))
    parts = [("metadata", "metadata.json", json.dumps(metadata(database_id, namespace_id)), "application/json")]
    parts += [(module, module, (HERE / module).read_text(), "application/javascript+module") for module in MODULES]
    cloudflare.result("PUT", f"{account}/workers/scripts/{NAME}", parts=parts)
    for name, value in (("SLACK_WEBHOOK", webhook), ("GITHUB_SECRET", signing)):
        if value:
            secret(cloudflare, name, value)
    cloudflare.result("PUT", f"{account}/workers/scripts/{NAME}/schedules", body=[dict(cron=cron) for cron in CRONS])
    cloudflare.result("POST", f"{account}/workers/scripts/{NAME}/subdomain", body=dict(enabled=True, previews_enabled=False))
    address, there = f"https://{NAME}.{named}.workers.dev", worker(cloudflare)
    bound, answered = bool(there) and "SLACK_WEBHOOK (secret_text)" in there["bindings"], answers(address, bundles=bool(namespace_id))
    # Deployed is said only of a collector that answers as it should, with the webhook it was given and its bundles.
    faults = ([] if answered["ok"] else [f"it does not answer at {address} as the collector does (its page {answered['page']}, "
                                         f"an empty report {answered['emptyReport'] or 'unanswered'}, a bundle with no installation "
                                         f"{answered['unnamedBundle'] or 'unanswered'})"]) + \
             (["the Worker has no SLACK_WEBHOOK, though one was given"] if webhook and not bound else []) + \
             ([unspaced] if unspaced else [])
    return dict(done="uploaded" if faults else "deployed", **({"faults": faults} if faults else {}), address=address,
                statsTo=f"{address}/report", database=dict(id=database_id, madeNow=made),
                bundles=dict(namespace=namespace_id, madeNow=spaced), worker=there, slack=bound, answers=answered,
                next=f"{address}/report goes into settings.json's stats.to. `python3 collector/deploy.py --check` says "
                     "what is there, `--sql` reads the reports and `--bundles` lists the bundles.")


def check(cloudflare):
    """What is there, changing nothing: the token, the subdomain, the database, the Worker, whether Slack takes the
    webhook kept here (None where there is none here; the Worker keeps the one it was given last), and whether the
    collector answers."""
    webhook = kept("slack-webhook")
    try:
        spaced = namespace(cloudflare, make=False)[0]
    except Stopped as why:
        spaced = f"unknown: {why}"
    found = dict(token=verified(cloudflare), subdomain=subdomain(cloudflare), database=database(cloudflare, make=False)[0],
                 bundles=spaced, worker=worker(cloudflare), slack=slack(webhook) if webhook else None)
    if found["subdomain"] and found["worker"]:
        found["address"] = f"https://{NAME}.{found['subdomain']}.workers.dev"
        found["answers"] = answers(found["address"], within=0, bundles="BUNDLES (kv_namespace)" in found["worker"]["bindings"])
    return found


def query(cloudflare, sql):
    """`--sql`: what the statements give, one list of rows for each."""
    database_id = database(cloudflare, make=False)[0]
    if not database_id:
        raise Stopped("there is no database yet: deploy first")
    found = cloudflare.result("POST", f"/accounts/{cloudflare.account}/d1/database/{database_id}/query", body=dict(sql=sql))
    return [each.get("results") for each in found or ()]


def bundles(cloudflare):
    """`--bundles`: those that came in the last 30 days, newest first. KV has removed the bundles of older rows."""
    return query(cloudflare, "SELECT code, day, substr(installation, 1, 6) AS installation, version, model, bytes FROM bundles "
                             "WHERE day > date('now', '-30 days') ORDER BY day DESC, rowid DESC")[0]


def fetched(cloudflare, code, folder=None):
    """`--bundle CODE`: the bundle KV keeps under that code, written into `folder`, else onto the Desktop. Nothing else
    reads it back: the Worker has no way to, so it takes the account's token."""
    if not re.fullmatch(CODE, code or ""):
        raise Stopped(f"{code} is not a bundle's code, which is as K7QM-2XPB")
    namespace_id = namespace(cloudflare, make=False)[0]
    if not namespace_id:
        raise Stopped("there is no namespace for bundles yet: deploy first")
    place = pathlib.Path(folder).expanduser() if folder else pathlib.Path.home() / "Desktop"
    path = place / f"attrapp-bundle-{code}.zip"
    status = cloudflare.download(f"/accounts/{cloudflare.account}/storage/kv/namespaces/{namespace_id}/values/{code}", path)
    whole = path.exists() and path.read_bytes()[:4] == b"PK\x03\x04"
    if status != 200 or not whole:
        path.unlink(missing_ok=True)
        raise Stopped(f"there is no bundle {code}: none came with that code, or it is older than 30 days" if status == 404
                      else f"the bundle {code} did not come back whole ({status})")
    return dict(done="fetched", code=code, file=str(path), megabytes=round(path.stat().st_size / 2 ** 20, 1))


def gh(arguments, body=None):
    """gh's answer, as JSON; `body` goes to it on stdin, so that a secret in it is in no process's arguments."""
    done = subprocess.run(["gh", *arguments], input=None if body is None else json.dumps(body), capture_output=True, text=True, timeout=60)
    if done.returncode:
        raise Stopped(f"gh {' '.join(arguments[:4])}: {(done.stderr or done.stdout).strip()[:300]}")
    return json.loads(done.stdout) if done.stdout.strip() else None


def github(cloudflare, repository, within=30):
    """`--github OWNER/REPO`: the repository's webhook for its issues, made or brought up to date with gh, pointing at the
    collector's /github and signed with a secret of the collector's own, which is made where the Keychain has none and
    set on the Worker. GitHub pings a webhook it has made; what the collector answered says whether the two agree."""
    if not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+", repository):
        raise Stopped(f"{repository} is not OWNER/REPO")
    named = subdomain(cloudflare)
    if not named or not worker(cloudflare):
        raise Stopped("there is no collector to point a webhook at yet: deploy first")
    address = f"https://{NAME}.{named}.workers.dev/github"
    signing = kept("github-secret")
    if not signing:
        store("github-secret", secrets.token_hex(32))
        signing = needed("github-secret")
    secret(cloudflare, "GITHUB_SECRET", signing)
    config = dict(url=address, content_type="json", secret=signing, insecure_ssl="0")
    there = next((hook for hook in gh(["api", f"repos/{repository}/hooks"]) or () if (hook.get("config") or {}).get("url") == address), None)
    if there:
        gh(["api", "--method", "PATCH", f"repos/{repository}/hooks/{there['id']}", "--input", "-"], dict(active=True, events=["issues"], config=config))
        gh(["api", "--method", "POST", f"repos/{repository}/hooks/{there['id']}/pings"])
    else:
        there = gh(["api", "--method", "POST", f"repos/{repository}/hooks", "--input", "-"],
                   dict(name="web", active=True, events=["issues"], config=config))
    deadline = time.monotonic() + within
    while True:
        hook = gh(["api", f"repos/{repository}/hooks/{there['id']}"])
        heard = hook.get("last_response") or {}
        if heard.get("code") or time.monotonic() >= deadline:
            break
        time.sleep(3)
    return dict(done="pointed" if heard.get("code") == 200 else "pointed, unconfirmed", repository=repository, hook=hook.get("id"),
                events=hook.get("events"), address=address, collectorAnswered=heard,
                next="Slack hears of each issue opened there. A new secret: remove github-secret from the Keychain and run this again.")


def main(arguments=None):
    parser = argparse.ArgumentParser(prog="collector/deploy.py", description="Put the collector on Cloudflare with an API token.")
    doing = parser.add_mutually_exclusive_group()
    doing.add_argument("--check", action="store_true", help="say what is there, changing nothing")
    doing.add_argument("--sql", metavar="SQL", help="run SQL on the reports' database and print what it gives")
    doing.add_argument("--store", choices=sorted(NEEDED), help="keep the value on stdin in the login Keychain")
    doing.add_argument("--github", metavar="OWNER/REPO", help="point that repository's webhook for issues at the collector, with gh")
    doing.add_argument("--bundles", action="store_true", help="list the bundles kept now")
    doing.add_argument("--bundle", metavar="CODE", help="fetch the bundle of that code")
    parser.add_argument("--to", metavar="FOLDER", help="--bundle: where to put it, the Desktop unless given")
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
            elif given.github:
                found = github(cloudflare, given.github)
            elif given.bundles:
                found = bundles(cloudflare)
            elif given.bundle:
                found = fetched(cloudflare, given.bundle, given.to)
            else:
                found = deploy(cloudflare, kept("slack-webhook"), given.subdomain, kept("github-secret"))
    except (Stopped, OSError, subprocess.SubprocessError) as why:
        print(json.dumps(dict(done="stopped", why=str(why)), indent=2))
        return 1
    print(json.dumps(found, indent=2))
    return 1 if isinstance(found, dict) and found.get("faults") else 0


if __name__ == "__main__":
    sys.exit(main())
