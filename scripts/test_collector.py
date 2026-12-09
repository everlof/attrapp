"""collector/deploy.py with Cloudflare, curl and the Keychain played here: nothing leaves the Mac and nothing is kept."""
import importlib.util
import json
import os
import pathlib
import re
import shlex
import subprocess
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("collector_deploy", ROOT / "collector/deploy.py")
deploy = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(deploy)

TOKEN = "T0ken_" + "x" * 34
ACCOUNT = "0123456789abcdef0123456789abcdef"
WEBHOOK = "https://hooks.slack.com/services/T000/B000/secretpart"
SCRIPT = f"/accounts/{ACCOUNT}/workers/scripts/collector"


class Cloud:
    """Cloudflare's API, the collector and the login Keychain, as subprocess.run reaches them, with every call kept."""

    def __init__(self, subdomain="example", databases=(), worker=False):
        self.subdomain, self.databases, self.worker = subdomain, [dict(each) for each in databases], worker
        self.calls, self.api, self.uploads, self.keychain, self.slack = [], [], [], {}, []
        self.crons = self.enabled = None

    def run(self, command, input=None, **_):
        self.calls.append(dict(command=list(command), input=input))
        if command[0] == "/usr/bin/security":
            return self.security(command, input)
        if command[1:3] == ["--config", "-"] and 'url = "https://hooks.slack.com/' in input:
            return self.hooks(input)
        if command[1:3] == ["--config", "-"]:
            return self.cloudflare(input)
        text, status = ("attrapp's collector.", 200) if command[-1].endswith("/") else ("a report of format 1 is taken", 422)
        return subprocess.CompletedProcess(command, 0, f"{text}\n{status}", "")

    def security(self, command, given):
        if command[1] == "-i":
            words = shlex.split(given)
            self.keychain[words[words.index("-a") + 1]] = words[words.index("-w") + 1]
            return subprocess.CompletedProcess(command, 0, "security> ", "")
        name = command[command.index("-a") + 1]
        if name not in self.keychain:
            return subprocess.CompletedProcess(command, 44, "", "The specified item could not be found in the keychain.")
        return subprocess.CompletedProcess(command, 0, self.keychain[name] + "\n", "")

    def hooks(self, config):
        """Slack, as it answers an empty message: refused as a payload where the address is live, else as an address."""
        url, data = (re.search(rf'^{key} = "(.*)"$', config, re.M).group(1) for key in ("url", "data"))
        self.slack.append(data)
        answer = "invalid_payload\n400" if url == WEBHOOK else "no_team\n404"
        return subprocess.CompletedProcess(["/usr/bin/curl"], 0, answer, "")

    def cloudflare(self, config):
        found = dict(re.findall(r'^(url|request) = "(.*)"$', config, re.M))
        method, path = found["request"], found["url"].removeprefix(deploy.API)
        assert f'header = "Authorization: Bearer {TOKEN}"' in config
        body = re.search(r'^data-binary = "@(.*)"$', config, re.M)
        body = json.loads(pathlib.Path(body.group(1)).read_text()) if body else None
        parts = {name: (pathlib.Path(place).name, kind, pathlib.Path(place).read_text())
                 for name, place, kind in re.findall(r'^form = "([^=]+)=@([^;]+);type=(.*)"$', config, re.M)}
        self.api.append((method, path))
        status, answer = self.answer(method, path, body, parts)
        return subprocess.CompletedProcess(["/usr/bin/curl"], 0, json.dumps(answer) + f"\n{status}", "")

    def answer(self, method, path, body, parts):
        ok = lambda result=None: (200, dict(success=True, errors=[], messages=[], result=result))
        gone = (404, dict(success=False, errors=[dict(code=10007, message="not found")], result=None))
        if path == f"/accounts/{ACCOUNT}/tokens/verify":
            return ok(dict(id="t", status="active"))
        if path == f"/accounts/{ACCOUNT}/workers/subdomain":
            if method == "PUT":
                self.subdomain = body["subdomain"]
            return ok(dict(subdomain=self.subdomain)) if self.subdomain else gone
        if path == f"/accounts/{ACCOUNT}/d1/database?name=attrapp-reports":
            return ok([each for each in self.databases if each["name"].startswith("attrapp-reports")])
        if (method, path) == ("POST", f"/accounts/{ACCOUNT}/d1/database"):
            self.databases.append(dict(name=body["name"], uuid="made-1"))
            return ok(dict(name=body["name"], uuid="made-1"))
        if path.endswith("/query"):
            return ok([dict(results=[dict(day="2026-12-09")], success=True)])
        if (method, path) == ("PUT", SCRIPT):
            self.uploads.append(dict(metadata=json.loads(parts.pop("metadata")[2]), modules=parts))
            self.worker = True
            return ok(dict(id="collector"))
        if path == f"{SCRIPT}/schedules":
            if method == "PUT":
                self.crons = body
            return ok(dict(schedules=self.crons or []))
        if path == f"{SCRIPT}/subdomain":
            self.enabled = body
            return ok(body)
        if path == f"{SCRIPT}/settings":
            if not self.worker:
                return gone
            bindings = [dict(name=each["name"], type=each["type"]) for each in self.uploads[-1]["metadata"]["bindings"]]
            return ok(dict(bindings=bindings, compatibility_date="2026-11-01", logpush=False))
        if path == f"{SCRIPT}/script-settings":
            return ok(dict(logpush=False, observability=None, tags=None, tail_consumers=None))
        raise AssertionError(f"no such call here: {method} {path}")


class DeployTests(unittest.TestCase):
    def deploy(self, cloud, webhook=WEBHOOK, wanted=None):
        with mock.patch.object(deploy.subprocess, "run", side_effect=cloud.run), mock.patch.object(deploy.time, "sleep"):
            return deploy.deploy(deploy.Cloudflare(TOKEN, ACCOUNT), webhook, wanted)

    def test_a_first_deploy_makes_the_database_and_puts_the_worker_up_without_logs(self):
        cloud = Cloud()
        found = self.deploy(cloud)
        self.assertEqual(found["statsTo"], "https://collector.example.workers.dev/report")
        self.assertEqual(found["database"], dict(id="made-1", madeNow=True))
        metadata = cloud.uploads[-1]["metadata"]
        self.assertEqual((metadata["main_module"], metadata["compatibility_date"]), ("worker.js", deploy.COMPATIBILITY))
        self.assertIn(dict(type="d1", name="DB", database_id="made-1"), metadata["bindings"])
        self.assertIn(dict(type="secret_text", name="SLACK_WEBHOOK", text=WEBHOOK), metadata["bindings"])
        self.assertEqual((metadata["observability"], metadata["logpush"]), (dict(enabled=False), False))
        self.assertNotIn("keep_bindings", metadata)
        self.assertEqual(sorted(cloud.uploads[-1]["modules"]), ["report.js", "words.js", "worker.js"])
        for name, (filename, kind, text) in cloud.uploads[-1]["modules"].items():
            self.assertEqual((filename, kind, text), (name, "application/javascript+module", (ROOT / "collector" / name).read_text()))
        self.assertEqual(cloud.crons, [dict(cron="0 7 * * 1")])
        self.assertEqual(cloud.enabled, dict(enabled=True, previews_enabled=False))
        self.assertTrue(found["slack"])
        self.assertEqual(cloud.slack, ["{}"])                                     # asked once, with nothing to post
        self.assertEqual(found["answers"], dict(ok=True, page=200, emptyReport="422 a report of format 1 is taken"))

    def test_the_token_and_the_webhook_are_in_no_commands_arguments(self):
        cloud = Cloud()
        self.deploy(cloud)
        for call in cloud.calls:
            self.assertFalse([part for part in call["command"] if TOKEN in part or WEBHOOK in part], call["command"])
        self.assertTrue(any(TOKEN in (call["input"] or "") for call in cloud.calls))

    def test_a_deploy_again_finds_its_database_and_keeps_the_webhook_given_before(self):
        cloud = Cloud(databases=[dict(name="attrapp-reports-old", uuid="old-1"), dict(name="attrapp-reports", uuid="there-1")])
        found = self.deploy(cloud, webhook=None)
        self.assertEqual(found["database"], dict(id="there-1", madeNow=False))
        self.assertNotIn(("POST", f"/accounts/{ACCOUNT}/d1/database"), cloud.api)
        metadata = cloud.uploads[-1]["metadata"]
        self.assertIn(dict(type="d1", name="DB", database_id="there-1"), metadata["bindings"])
        self.assertEqual(metadata["keep_bindings"], ["secret_text"])
        self.assertEqual([each for each in metadata["bindings"] if each["type"] == "secret_text"], [])

    def test_a_webhook_slack_refuses_stops_the_deploy_before_anything_changes(self):
        cloud = Cloud(databases=[dict(name="attrapp-reports", uuid="there-1")])
        with self.assertRaisesRegex(deploy.Stopped, "404 no_team"):
            self.deploy(cloud, webhook="https://hooks.slack.com/services/T000/B000/removed")
        self.assertEqual({method for method, _ in cloud.api}, {"GET"})
        self.assertEqual(cloud.uploads, [])

    def test_an_account_without_a_workers_dev_subdomain_is_left_as_it_was(self):
        cloud = Cloud(subdomain=None)
        with self.assertRaisesRegex(deploy.Stopped, "--subdomain NAME"):
            self.deploy(cloud)
        self.assertEqual({method for method, _ in cloud.api}, {"GET"})

    def test_a_subdomain_is_given_only_to_an_account_that_has_none(self):
        found = self.deploy(Cloud(subdomain=None), wanted="reports")
        self.assertEqual(found["address"], "https://collector.reports.workers.dev")
        cloud = Cloud(subdomain="example")
        with self.assertRaisesRegex(deploy.Stopped, "example already"):
            self.deploy(cloud, wanted="reports")
        self.assertEqual({method for method, _ in cloud.api}, {"GET"})
        with self.assertRaisesRegex(deploy.Stopped, "cannot be a subdomain"):
            self.deploy(Cloud(subdomain=None), wanted="Not one")

    def test_check_changes_nothing(self):
        cloud = Cloud(databases=[dict(name="attrapp-reports", uuid="there-1")])
        self.deploy(cloud)
        cloud.api.clear()
        with mock.patch.object(deploy.subprocess, "run", side_effect=cloud.run), mock.patch.dict(os.environ, {"SLACK_WEBHOOK": ""}):
            found = deploy.check(deploy.Cloudflare(TOKEN, ACCOUNT))
        self.assertEqual({method for method, _ in cloud.api}, {"GET"})
        self.assertEqual((found["token"], found["database"], found["worker"]["crons"]), ("active", "there-1", ["0 7 * * 1"]))
        self.assertIn("SLACK_WEBHOOK (secret_text)", found["worker"]["bindings"])
        self.assertEqual((found["worker"]["logs"], found["worker"]["logpush"]), (False, False))
        self.assertIsNone(found["slack"])
        self.assertTrue(found["answers"]["ok"])
        with mock.patch.object(deploy.subprocess, "run", side_effect=cloud.run), mock.patch.dict(os.environ, {"SLACK_WEBHOOK": WEBHOOK}):
            found = deploy.check(deploy.Cloudflare(TOKEN, ACCOUNT))
        self.assertEqual(found["slack"], dict(live=True, said="400 invalid_payload"))
        self.assertEqual({method for method, _ in cloud.api}, {"GET"})
        self.assertEqual(cloud.slack[-1], "{}")


class KeychainTests(unittest.TestCase):
    def test_a_value_is_kept_with_security_reading_it_on_stdin(self):
        cloud = Cloud()
        with mock.patch.object(deploy.subprocess, "run", side_effect=cloud.run):
            found = deploy.store("cloudflare-token", TOKEN + "\n")
        self.assertEqual((found["done"], cloud.keychain), ("kept", {"cloudflare-token": TOKEN}))
        for call in cloud.calls:
            self.assertNotIn(TOKEN, " ".join(call["command"]))

    def test_what_is_not_one_is_refused_before_the_keychain_is_asked(self):
        cloud = Cloud()
        with mock.patch.object(deploy.subprocess, "run", side_effect=cloud.run):
            for name, value in (("cloudflare-token", "two words"), ("cloudflare-token", TOKEN + "\n-w other"),
                                ("cloudflare-account", "abc"), ("slack-webhook", "https://example.com/hook")):
                with self.assertRaises(deploy.Stopped):
                    deploy.store(name, value)
        self.assertEqual(cloud.calls, [])

    def test_a_variable_comes_before_the_keychain_and_is_held_to_the_same_shape(self):
        cloud = Cloud()
        cloud.keychain["cloudflare-account"] = ACCOUNT
        with mock.patch.object(deploy.subprocess, "run", side_effect=cloud.run):
            with mock.patch.dict(os.environ, {"CLOUDFLARE_ACCOUNT_ID": ""}):
                self.assertEqual(deploy.needed("cloudflare-account"), ACCOUNT)
            with mock.patch.dict(os.environ, {"CLOUDFLARE_ACCOUNT_ID": "f" * 32}):
                self.assertEqual(deploy.needed("cloudflare-account"), "f" * 32)
            with mock.patch.dict(os.environ, {"CLOUDFLARE_API_TOKEN": 'x" header = "Other: 1'}):
                with self.assertRaisesRegex(deploy.Stopped, "does not look like one"):
                    deploy.needed("cloudflare-token")
            with mock.patch.dict(os.environ, {"CLOUDFLARE_API_TOKEN": ""}):
                with self.assertRaisesRegex(deploy.Stopped, "--store cloudflare-token"):
                    deploy.needed("cloudflare-token")


if __name__ == "__main__":
    unittest.main()
