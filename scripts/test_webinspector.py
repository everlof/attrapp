"""WebKit's Web Inspector as attrapp's way into a web view's loads (experiments/webinspector_device.py, TODO T48): the
relay protocol's frames and messages, the Target domain's wrapping, the rules as the host applies them to a page's
requests, the inspector's events as archive entries, and the host itself against a stand-in for webinspectord on a Unix
socket in a temporary folder.

The device's tools are never run: xctest_device.simctl is replaced by a recorder, subprocess's ways of starting a
process fail the test, and the network's kind is a stand-in that reads nothing.
"""
import base64
import json
import os
import pathlib
import plistlib
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "experiments"))
import webinspector_device as wi

URL = "http://127.0.0.1:5860/web/data.json?round=3"
PLACES = dict(held=50001, lost=50002, plain=50003, closed=50004)


def guarded(case):
    """No tool of the Mac's or the device's runs in a test."""
    case.calls = []

    def simctl(*arguments, limit=300):
        case.calls.append(arguments)
        return case.answer(arguments)
    patcher = mock.patch.object(wi.xctest, "simctl", side_effect=simctl)
    patcher.start()
    case.addCleanup(patcher.stop)
    for name in ("run", "check_output", "Popen"):
        guard = mock.patch.object(subprocess, name, side_effect=AssertionError(f"subprocess.{name} was called"))
        guard.start()
        case.addCleanup(guard.stop)


class Frames(unittest.TestCase):
    def test_a_message_is_a_length_and_a_binary_property_list(self):
        data = wi.encode("_rpc_reportIdentifier:", {"WIRConnectionIdentifierKey": "C"})
        self.assertEqual(int.from_bytes(data[:4], "big"), len(data) - 4)
        self.assertTrue(data[4:].startswith(b"bplist00"))
        self.assertEqual(plistlib.loads(data[4:]), {"__selector": "_rpc_reportIdentifier:", "__argument": {"WIRConnectionIdentifierKey": "C"}})

    def test_messages_come_out_however_the_bytes_are_cut(self):
        data = wi.encode("a:", {"n": 1}) + wi.encode("b:", {"n": 2})
        frames, found = wi.Frames(), []
        for index in range(0, len(data), 7):
            found += frames.feed(data[index:index + 7])
        self.assertEqual([(each["__selector"], each["__argument"]["n"]) for each in found], [("a:", 1), ("b:", 2)])
        self.assertEqual(frames.buffer, b"")

    def test_half_a_message_waits_for_the_rest(self):
        data = wi.encode("a:", {"n": 1})
        frames = wi.Frames()
        self.assertEqual(frames.feed(data[:-1]), [])
        self.assertEqual(len(frames.feed(data[-1:])), 1)


class Messages(unittest.TestCase):
    def test_attaching_names_the_page_and_the_sender(self):
        selector, argument = wi.socket_setup("C", "PID:7", 1, "S")
        self.assertEqual(selector, "_rpc_forwardSocketSetup:")
        self.assertEqual(argument["WIRApplicationIdentifierKey"], "PID:7")
        self.assertEqual(argument["WIRPageIdentifierKey"], 1)
        self.assertEqual(argument["WIRSenderKey"], "S")
        self.assertIs(argument["WIRAutomaticallyPause"], False)

    def test_protocol_messages_travel_as_json_bytes(self):
        selector, argument = wi.socket_data("C", "PID:7", 1, "S", {"id": 1, "method": "Network.enable"})
        self.assertEqual(selector, "_rpc_forwardSocketData:")
        self.assertEqual(json.loads(argument["WIRSocketDataKey"]), {"id": 1, "method": "Network.enable"})

    def test_a_page_target_is_reached_through_the_target_domain(self):
        wrapped = wi.to_target("page-6", {"id": 3, "method": "Network.enable"}, 4)
        self.assertEqual(wrapped["method"], "Target.sendMessageToTarget")
        self.assertEqual(wrapped["id"], 4)
        self.assertEqual(json.loads(wrapped["params"]["message"]), {"id": 3, "method": "Network.enable"})
        answer = {"method": "Target.dispatchMessageFromTarget", "params": {"targetId": "page-6", "message": json.dumps({"id": 3, "result": {}})}}
        self.assertEqual(wi.from_target(answer), ("page-6", {"id": 3, "result": {}}))
        self.assertIsNone(wi.from_target({"method": "Target.targetCreated", "params": {}}))

    def test_a_listing_and_an_application_in_fewer_words(self):
        listed = wi.pages({"1": {"WIRPageIdentifierKey": 1, "WIRTypeKey": "WIRTypeWebPage", "WIRURLKey": "about:blank"}})
        self.assertEqual(listed[1]["type"], "WIRTypeWebPage")
        details = wi.application({"WIRApplicationIdentifierKey": "PID:42", "WIRApplicationBundleIdentifierKey": "dev.example.web"})
        self.assertEqual((details["pid"], details["bundle"]), (42, "dev.example.web"))
        self.assertNotIn("namedByWebinspectord", details)
        self.assertIsNone(wi.pid_of("com.apple.mobilesafari"))

    def test_an_app_webinspectord_cannot_name_is_named_by_its_bundle(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        app = pathlib.Path(folder.name) / "Containers/Bundle/Application/X/First.app"
        app.mkdir(parents=True)
        (app / "Info.plist").write_bytes(plistlib.dumps(dict(CFBundleIdentifier="dev.example.first")))
        with mock.patch.object(wi, "executable_of", side_effect=lambda pid: app / "First" if pid == 42 else None):
            details = wi.application({"WIRApplicationIdentifierKey": "PID:42", "WIRApplicationBundleIdentifierKey": "process-First"})
            self.assertEqual((details["bundle"], details["namedByWebinspectord"]), ("dev.example.first", "process-First"))
            gone = wi.application({"WIRApplicationIdentifierKey": "PID:43", "WIRApplicationBundleIdentifierKey": "process-First"})
            self.assertEqual(gone["bundle"], "process-First")
        self.assertIsNone(wi.bundle_of(None))

    def test_the_log_keeps_an_icon_as_its_length(self):
        self.assertEqual(wi.readable({"icon": b"\x89PNG" + bytes(10), "data": b'{"id": 1}'}), {"icon": "<14 bytes>", "data": '{"id": 1}'})


class Rules(unittest.TestCase):
    def setUp(self):
        self.archives = wi.Archives()

    def decide(self, rules, url=URL, method="GET", kind=0, places=PLACES, sent=None):
        return wi.decide(rules, method, url, "dev.example.web", kind, self.archives, sent, places)

    def test_a_pattern_is_the_whole_url_with_stars(self):
        self.assertTrue(wi.fits("*/web/data.json*", URL))
        self.assertFalse(wi.fits("*/web/data.json", URL))
        self.assertTrue(wi.fits(None, URL) and wi.fits("*", URL))
        self.assertEqual(wi.as_expression("*"), "")
        expression = wi.as_expression("*/web/data.json*")
        self.assertTrue(expression.startswith("^") and expression.endswith("$"))
        import re
        self.assertTrue(re.search(expression, URL))
        self.assertFalse(re.search(expression, "http://127.0.0.1:5860/web/page.js"))

    def test_the_first_rule_for_the_app_and_method_wins(self):
        rules = [dict(id=1, kind="answer", url="*", app="dev.other"), dict(id=2, kind="answer", url="*", method="POST"),
                 dict(id=3, kind="fail", url="*/data.json*", error="dns"), dict(id=4, kind="answer", url="*")]
        self.assertEqual(wi.rule_for(rules, "GET", URL, "dev.example.web", self.archives)["id"], 3)
        self.assertEqual(wi.rule_for(rules, "post", URL, "dev.example.web", self.archives)["id"], 2)

    def test_an_answer_is_whole_and_says_its_length(self):
        rule = dict(id=1, kind="answer", url="*", status=201, body="hello", headers={"Content-Type": "text/plain", "Content-Encoding": "gzip"},
                    after=1.0, rate=5)
        decision = self.decide([rule])
        self.assertEqual(decision["do"], "answer")
        self.assertEqual(decision["after"], 2.0)                          # one second, then five bytes at five a second
        self.assertEqual(decision["headers"], {"Content-Type": "text/plain", "Content-Length": "5"})
        method, params = wi.command_for("R1", decision)
        self.assertEqual(method, "Network.interceptRequestWithResponse")
        self.assertEqual((base64.b64decode(params["content"]), params["status"], params["statusText"], params["mimeType"]),
                         (b"hello", 201, "Created", "text/plain"))

    def test_each_error_is_cfnetworks_own_where_a_place_fails_so(self):
        sent = {error: self.decide([dict(id=1, kind="fail", url="*", error=error)]) for error in ("dns", "refused", "lost", "tls", "timeout")}
        self.assertEqual({error: each["do"] for error, each in sent.items()}, dict.fromkeys(sent, "rewrite"))
        self.assertEqual(sent["dns"]["url"], "http://attrapp-nowhere.invalid:5860/web/data.json?round=3")
        self.assertEqual(sent["refused"]["url"], "http://127.0.0.1:50004/web/data.json?round=3")
        self.assertEqual(sent["lost"]["url"], "http://127.0.0.1:50002/web/data.json?round=3")
        self.assertEqual(sent["tls"]["url"], "https://127.0.0.1:50003/web/data.json?round=3")
        self.assertEqual(sent["timeout"]["url"], "http://127.0.0.1:50001/web/data.json?round=3")
        self.assertEqual(wi.command_for("R1", sent["dns"]), ("Network.interceptWithRequest", {"requestId": "R1", "url": sent["dns"]["url"]}))

    def test_offline_and_a_timed_timeout_are_the_inspectors(self):
        offline = self.decide([dict(id=1, kind="fail", url="*", error="offline")])
        self.assertEqual((offline["do"], offline["errorType"], offline["after"]), ("fail", "General", 0.0))
        timed = self.decide([dict(id=1, kind="fail", url="*", error="timeout", after=2)])
        self.assertEqual((timed["do"], timed["errorType"], timed["after"]), ("fail", "Timeout", 2.0))
        self.assertEqual(wi.command_for("R1", timed), ("Network.interceptRequestWithError", {"requestId": "R1", "errorType": "Timeout"}))

    def test_without_places_every_error_is_the_inspectors(self):
        dns = self.decide([dict(id=1, kind="fail", url="*", error="dns", after=0.5)], places=None)
        self.assertEqual((dns["do"], dns["errorType"], dns["after"]), ("fail", "General", 0.5))
        timeout = self.decide([dict(id=1, kind="fail", url="*", error="timeout")], places=None)
        self.assertEqual((timeout["errorType"], timeout["after"]), ("Timeout", wi.DEFAULT_TIMEOUT))

    def test_the_kind_cuts_what_goes_out_but_not_the_loopback_unless_asked(self):
        offline, loopback = 1 | 2, 1 | 2 | 16
        self.assertEqual(self.decide([], url="https://www.example.com/", kind=offline)["do"], "fail")
        self.assertEqual(self.decide([], url="https://www.example.com/", kind=offline)["byKind"], offline)
        self.assertEqual(self.decide([], kind=offline)["do"], "continue")
        self.assertEqual(self.decide([], kind=loopback)["do"], "fail")
        self.assertEqual(self.decide([], url="http://localhost:5860/", kind=loopback)["do"], "fail")
        self.assertEqual(self.decide([], kind=2)["do"], "continue")       # a value that does not count is no kind
        answered = self.decide([dict(id=1, kind="answer", url="*", body="x")], kind=loopback)
        self.assertEqual(answered["do"], "answer")                        # an answer needs no network
        slowed = self.decide([dict(id=1, kind="slow", url="*", after=1.5)], kind=loopback)
        self.assertEqual((slowed["do"], slowed["after"], slowed["rule"]["kind"]), ("fail", 1.5, "slow"))

    def test_slow_holds_and_pass_lets_go(self):
        slow = self.decide([dict(id=1, kind="slow", url="*", after=1.5, rate=40)])
        self.assertEqual((slow["do"], slow["after"], slow["rate"]), ("continue", 1.5, 40.0))
        passed = self.decide([dict(id=2, kind="pass", url="*/data.json*"), dict(id=1, kind="fail", url="*", error="offline")])
        self.assertEqual((passed["do"], passed["rule"]["kind"]), ("continue", "pass"))
        self.assertEqual(self.decide([])["rule"], None)

    def test_an_archive_answers_what_it_holds_in_order(self):
        folder = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(lambda: [path.unlink() for path in folder.iterdir()] and folder.rmdir())

        def entry(text, status=200, size=None, posted=None):
            request = dict(method="GET" if posted is None else "POST", url=URL, **({"postData": dict(text=posted)} if posted else {}))
            return dict(request=request, response=dict(status=status, headers=[dict(name="Content-Type", value="application/json")],
                                                       content=dict(text=text, size=len(text) if size is None else size, mimeType="application/json")))
        path = folder / "archive.har"
        path.write_text(json.dumps(dict(log=dict(entries=[entry("one"), entry("two"), entry("cut", size=10), entry("for b", posted="b"),
                                                          entry("for a", posted="a")]))))
        rules = [dict(id=1, kind="play", url="*", archive=str(path))]
        said = [wi.content_of(dict(content=dict(text=self.decide(rules)["body"].decode()))) for _ in range(3)]
        self.assertEqual(said, [b"one", b"two", b"two"])                  # the cut one is not played; the last again
        self.assertEqual(self.decide(rules, method="POST", sent="a")["body"], b"for a")
        self.assertEqual(self.decide(rules, url=URL + "&other")["do"], "continue")       # not held: as with no rule
        only = [dict(rules[0], others="offline")]
        self.assertEqual((self.decide(only, url=URL + "&other")["do"], self.decide(only, url=URL + "&other")["errorType"]), ("fail", "General"))

    def test_requests_stop_only_for_the_rules_urls_or_a_kind_that_cuts(self):
        self.assertEqual(wi.interception_plan([], 0, "dev.example.web"), ([], []))
        self.assertEqual(wi.interception_plan([dict(kind="answer", url="*/a*", app="dev.other")], 0, "dev.example.web"), ([], []))
        requests, responses = wi.interception_plan([dict(kind="answer", url="*/a*"), dict(kind="slow", url="*/b*", rate=10)], 0, "dev.example.web")
        self.assertEqual(requests, sorted([wi.as_expression("*/a*"), wi.as_expression("*/b*")]))
        self.assertEqual(responses, [wi.as_expression("*/b*")])
        self.assertEqual(wi.interception_plan([dict(kind="answer", url="*/a*"), dict(kind="pass", url="*")], 0, "x")[0], [""])
        self.assertEqual(wi.interception_plan([], 1 | 2, "x"), ([""], []))

    def test_interceptions_change_by_what_is_wanted(self):
        commands, now = wi.interception_changes(set(), [""], [])
        self.assertEqual(commands, [("Network.setInterceptionEnabled", {"enabled": True}),
                                    ("Network.addInterception", {"url": "", "stage": "request", "caseSensitive": True})])
        commands, later = wi.interception_changes(now, ["^a$"], ["^a$"])
        self.assertEqual([method for method, _ in commands], ["Network.removeInterception", "Network.addInterception", "Network.addInterception"])
        self.assertTrue(all(params.get("isRegex") for method, params in commands if params["url"]))
        commands, last = wi.interception_changes(later, [], [])
        self.assertEqual(commands[-1], ("Network.setInterceptionEnabled", {"enabled": False}))
        self.assertEqual(last, set())

    def test_the_loopback_is_known_by_address_or_as_localhost(self):
        self.assertTrue(wi.loopback("http://127.0.0.2:1/") and wi.loopback("http://[::1]:1/") and wi.loopback("http://LOCALHOST/"))
        self.assertFalse(wi.loopback("https://www.example.com/"))
        self.assertEqual(wi.kind_for(1 | 2, 1), 3)
        self.assertEqual(wi.kind_for(0, 1 | 2 | 16), 19)


def record(**more):
    base = dict(request=dict(url=URL, method="GET", headers={"Accept": "*/*"}), walltime=1796795728.05, seen=100.0, ended=100.25, requestId="0.12",
                type="Fetch", bundle="dev.example.web", pid=42, page=1, target="page-6", received=24,
                response=dict(url=URL, status=200, statusText="OK", headers={"Content-Type": "application/json", "Content-Length": "24"},
                              mimeType="application/json", source="network", timing=dict(startTime=0, requestStart=2.37, responseStart=4.4)),
                metrics=dict(protocol="http/1.1", remoteAddress="127.0.0.1:5860", connectionIdentifier="C1", responseBodyDecodedSize=24))
    base.update(more)
    return base


class Archive(unittest.TestCase):
    def test_a_load_from_the_server_is_an_entry_like_cfnetworks(self):
        entry = wi.har_entry(record(), '{"said": "from the Mac"}')
        self.assertEqual(entry["request"]["httpVersion"], "HTTP/1.1")
        self.assertEqual(entry["request"]["queryString"], [dict(name="round", value="3")])
        self.assertEqual(entry["serverIPAddress"], "127.0.0.1")
        self.assertEqual(entry["response"]["content"], dict(size=24, mimeType="application/json", text='{"said": "from the Mac"}'))
        self.assertEqual(entry["timings"]["wait"], 2.03)
        self.assertEqual(entry["time"], 250.0)
        self.assertEqual((entry["_served"], entry["_fetchType"], entry["_bundle"]), ("server", "Network Load", "dev.example.web"))
        self.assertEqual(entry["_webView"]["source"], "network")
        self.assertTrue(entry["startedDateTime"].startswith("20"))
        self.assertEqual(entry["_macTime"], 100.0)     # the host's clock, the Mac's, whatever the app's says

    def test_an_answer_of_the_hosts_is_served_by_a_rule(self):
        decision = dict(do="answer", body=b"x", rule=dict(id=4, kind="answer"))
        entry = wi.har_entry(record(decision=decision, metrics={}, response=dict(status=200, headers={}, mimeType="text/plain", source="inspector-override")),
                             base64.b64encode(b"x").decode(), True)
        self.assertEqual((entry["_served"], entry["_process"]["name"]), ("rule", "attrapp"))
        self.assertNotIn("serverIPAddress", entry)
        self.assertEqual(entry["_attrapp"], dict(id=4, kind="answer", by="webinspector"))
        self.assertEqual(entry["response"]["content"]["encoding"], "base64")

    def test_a_failure_says_how_it_failed(self):
        by_inspector = wi.har_entry(record(response=None, metrics={}, failed="Blocked by Web Inspector",
                                           decision=dict(do="fail", errorType="General", rule=dict(id=1, kind="fail", error="offline"))))
        self.assertEqual(by_inspector["_error"], dict(text="Blocked by Web Inspector", canceled=False, domain="InspectorNetworkAgent", code=0))
        self.assertEqual((by_inspector["_served"], by_inspector["_attrapp"]["errorType"]), ("rule", "General"))
        rewritten = wi.har_entry(record(response=None, metrics={}, failed="Could not connect to the server.",
                                        decision=dict(do="rewrite", url="http://127.0.0.1:50004/x", rule=dict(id=1, kind="fail", error="refused"))))
        self.assertEqual(rewritten["_attrapp"]["sentTo"], "http://127.0.0.1:50004/x")
        self.assertNotIn("domain", rewritten["_error"])
        cut = wi.har_entry(record(response=None, metrics={}, failed="Blocked by Web Inspector", decision=dict(do="fail", errorType="General", byKind=3)))
        self.assertEqual((cut["_served"], cut["_attrapp"]["kind"], cut["_attrapp"]["words"]), ("nobody", "kind", ["offline"]))

    def test_a_body_over_the_limit_is_cut_and_the_size_says_so(self):
        entry = wi.har_entry(record(metrics=dict(responseBodyDecodedSize=10)), "0123456789", limit=4)
        self.assertEqual(entry["response"]["content"], dict(size=10, mimeType="application/json", text="0123"))
        self.assertFalse(wi.net.whole(entry["response"]))

    def test_the_memory_cache_is_the_cache(self):
        entry = wi.har_entry(record(cached=True, metrics={}, response=dict(status=200, headers={}, source="memory-cache")))
        self.assertEqual((entry["_served"], entry["_fetchType"]), ("cache", "Local Cache"))

    def test_protocols_get_hars_names(self):
        self.assertEqual([wi.http_version(each) for each in ("h2", "h3", "http/1.1", None)], ["HTTP/2.0", "HTTP/3.0", "HTTP/1.1", ""])

    def test_a_round_moves_on_in_urls_and_in_the_page(self):
        page = "<script>var said = {round: 3, document: \"loaded\"};</script><link href=\"style.css?round=3\"><h1>Web, round 3</h1>"
        archive = dict(log=dict(entries=[
            dict(request=dict(method="GET", url="http://h/web/page.html?round=3", queryString=[dict(name="round", value="3")]),
                 response=dict(status=200, headers=[dict(name="Content-Length", value=str(len(page)))],
                               content=dict(text=page, size=len(page), mimeType="text/html"))),
            dict(request=dict(method="GET", url="http://h/web/pixel.png?round=3"), response=dict(status=200, headers=[],
                                                                                                content=dict(text="iVBO", encoding="base64", mimeType="image/png")))]))
        moved = wi.moved(archive, 3, 4)
        first, second = moved["log"]["entries"]
        self.assertEqual(first["request"]["url"], "http://h/web/page.html?round=4")
        self.assertEqual(first["request"]["queryString"], [dict(name="round", value="4")])
        self.assertIn("round: 4,", first["response"]["content"]["text"])
        self.assertIn("style.css?round=4", first["response"]["content"]["text"])
        self.assertIn("Web, round 4<", first["response"]["content"]["text"])
        self.assertEqual(first["response"]["headers"][0]["value"], str(first["response"]["content"]["size"]))
        self.assertEqual(second["request"]["url"], "http://h/web/pixel.png?round=4")
        self.assertEqual(second["response"]["content"]["text"], "iVBO")
        self.assertEqual(archive["log"]["entries"][0]["request"]["url"], "http://h/web/page.html?round=3")   # the archive given is left as it was

    def test_a_failing_place_keeps_the_path_and_query(self):
        self.assertEqual(wi.failing_url("https://example.com/a/b?c=d#e", "dns", PLACES), "https://attrapp-nowhere.invalid/a/b?c=d")
        self.assertIsNone(wi.failing_url(URL, "lost", {}))


class Kind(unittest.TestCase):
    def test_notifyutil_says_the_state_of_the_name_posted(self):
        self.assertEqual(wi.posted("[2] 1796796398.315 dev.scratch.attrapp.network.kind 3 port\n", "dev.scratch.attrapp.network.kind"), 3)
        self.assertIsNone(wi.posted("[2] 1796796398.315 dev.scratch.attrapp.network.kind.app 3 port", "dev.scratch.attrapp.network.kind"))
        self.assertIsNone(wi.posted("notifyutil: something else", "x"))


class Device(unittest.TestCase):
    def setUp(self):
        guarded(self)

    def answer(self, arguments):
        if arguments[0] == "getenv":
            return subprocess.CompletedProcess([], 0, "/private/tmp/com.apple.launchd.x/com.apple.webinspectord_sim.socket\n", "")
        if arguments[2:4] == ("log", "show"):
            lines = [dict(eventMessage="attrapp-inspectable: web view 1's first navigation held 0.412 s: the host is ready", processID=42),
                     dict(eventMessage="attrapp-inspectable: in dev.example.web: web views are inspectable unless the app says not", processID=42)]
            return subprocess.CompletedProcess([], 0, "".join(json.dumps(line) + "\n" for line in lines), "")
        return subprocess.CompletedProcess([], 1, "", "not booted")

    def test_the_socket_is_named_in_the_devices_environment(self):
        self.assertTrue(wi.socket_path("UDID").endswith(wi.SOCKET_NAME))
        self.assertEqual(self.calls[0], ("getenv", "UDID", "RWI_LISTEN_SOCKET"))

    def test_a_device_without_the_socket_says_so(self):
        self.answer = lambda arguments: subprocess.CompletedProcess([], 1, "", "Invalid device state")
        with self.assertRaises(RuntimeError):
            wi.socket_path("UDID")

    def test_what_the_library_held_comes_from_the_devices_log(self):
        self.assertEqual(wi.held_lines("UDID", 60), {42: [dict(webView=1, seconds=0.412, why="the host is ready")]})

    def test_first_is_opened_with_its_delegate_and_the_host_started_as_simctl_returns(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        report = pathlib.Path(folder.name) / "first.json"
        report.write_text(json.dumps(dict(ready=dict(pid=1))))        # an earlier launch's, which must not count
        order = []

        def answer(arguments):
            if arguments[0] == "launch":
                order.append("launched")
                report.write_text(json.dumps(dict(ready=dict(pid=4242, made=10.0, asked=10.01, delegate="response"))))
                return subprocess.CompletedProcess([], 0, f"{wi.APP_BUNDLE}: 4242\n", "")
            return subprocess.CompletedProcess([], 1, "", "")
        self.answer = answer
        pid, made, ready = wi.open_first("UDID", "http://127.0.0.1:5860", "response", report, then=lambda: order.append("host") or "a host")
        self.assertEqual((pid, made, ready["asked"]), (4242, "a host", 10.01))
        self.assertEqual(order, ["launched", "host"])
        self.assertEqual(self.calls[0][-4:], ("-base", "http://127.0.0.1:5860", "-delegate", "response"))

    def test_the_servers_log_says_when_the_page_was_asked_for(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        log = pathlib.Path(folder.name) / "server.log"
        log.write_text("".join(json.dumps(line) + "\n" for line in (dict(at=5.0, path="/web/page.html?round=1"), dict(at=7.0, path="/web/style.css?round=1"),
                                                                  dict(at=8.0, path="/web/page.html?round=1"))) + "not json\n")
        self.assertEqual(wi.server_hits(log, 6.0), [8.0])
        self.assertEqual(wi.server_hits(log, 0, "/web/style.css"), [7.0])
        self.assertEqual(wi.server_hits(pathlib.Path(folder.name) / "none.log", 0), [])

    def test_some_ways_and_delegates_can_be_chosen(self):
        self.assertEqual(wi.chosen(None, wi.AT_LAUNCH_WAYS, "way"), list(wi.AT_LAUNCH_WAYS))
        self.assertEqual(wi.chosen(["no-host-hold-left"], wi.AT_LAUNCH_WAYS, "way"), [("no-host-hold-left", 5.0, "left")])
        self.assertEqual(wi.chosen(["action", "none"], wi.DELEGATES, "delegate"), ["none", "action"])
        with self.assertRaises(AssertionError):
            wi.chosen(["host-early"], wi.AT_LAUNCH_WAYS, "way")
        self.assertTrue(all(late is True or late is False or late in wi.NO_HOST or type(late) is float for _, _, late in wi.AT_LAUNCH_WAYS))


class StandInKinds:
    """The network's kind with nothing read from a device."""

    def __init__(self, udid, on_change=None):
        self.kind = 0

    def watch(self, name, now=False):
        pass

    def value(self, bundle):
        return self.kind

    def close(self):
        pass


class Relay(threading.Thread):
    """webinspectord as the host meets it: one application with one page, whose page target answers every command but
    those of `held_back`, and that sends a load's events when told to and as the host carries out its decision on it.
    Once the host has gone it stops, as webinspectord does, and `close` takes its sockets away."""

    def __init__(self, path):
        super().__init__(daemon=True)
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.server.bind(path)
        self.server.listen(1)
        self.commands, self.connection, self.sender, self.lock = [], None, None, threading.Lock()
        self.held_back, self.stopped = set(), threading.Event()

    def run(self):
        self.server.settimeout(0.1)
        while self.connection is None:
            if self.stopped.is_set():
                return
            try:
                self.connection, _ = self.server.accept()
            except TimeoutError:
                continue
            except OSError:
                return
        self.connection.settimeout(None)
        frames = wi.Frames()
        while not self.stopped.is_set():
            try:
                data = self.connection.recv(1 << 16)
                if not data:
                    return
                for message in frames.feed(data):
                    self.handle(message["__selector"], message["__argument"])
            except OSError:                              # the host has gone, or `close`
                return

    def close(self):
        self.stopped.set()
        for each in (self.connection, self.server):
            if each is not None:
                try:
                    each.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                each.close()
        self.join(5)
        if self.connection is not None:              # accepted as `close` began
            self.connection.close()

    def app_gone(self):
        self.send("_rpc_applicationDisconnected:", {"WIRApplicationIdentifierKey": "PID:42"})

    def hang_up(self):
        """webinspectord's end of the connection closed, as when the device shuts down."""
        self.connection.shutdown(socket.SHUT_RDWR)

    def send(self, selector, argument):
        with self.lock:
            self.connection.sendall(wi.encode(selector, argument))

    def data(self, message):
        self.send("_rpc_applicationSentData:", {"WIRDestinationKey": self.sender, "WIRMessageDataKey": json.dumps(message).encode()})

    def event(self, method, params):
        self.data({"method": "Target.dispatchMessageFromTarget", "params": {"targetId": "page-6", "message": json.dumps({"method": method, "params": params})}})

    def handle(self, selector, argument):
        if selector == "_rpc_reportIdentifier:":
            self.send("_rpc_reportConnectedApplicationList:", {"WIRApplicationDictionaryKey": {"PID:42": {
                "WIRApplicationIdentifierKey": "PID:42", "WIRApplicationBundleIdentifierKey": "dev.example.web", "WIRApplicationNameKey": "Web"}}})
        elif selector == "_rpc_forwardGetListing:":
            self.send("_rpc_applicationSentListing:", {"WIRApplicationIdentifierKey": "PID:42", "WIRListingKey": {
                "1": {"WIRPageIdentifierKey": 1, "WIRTypeKey": "WIRTypeWebPage", "WIRURLKey": "about:blank"}}})
        elif selector == "_rpc_forwardSocketSetup:":
            self.sender = argument["WIRSenderKey"]
            self.data({"method": "Target.targetCreated", "params": {"targetInfo": {"targetId": "page-6", "type": "page"}}})
        elif selector == "_rpc_forwardSocketData:":
            message = json.loads(argument["WIRSocketDataKey"])
            if message["method"] != "Target.sendMessageToTarget":
                self.commands.append((message["method"], message.get("params")))
                self.data({"result": {}, "id": message["id"]})
                return
            inner = json.loads(message["params"]["message"])
            self.commands.append((inner["method"], inner.get("params")))
            self.data({"result": {}, "id": message["id"]})
            if inner["method"] in self.held_back:
                return
            result = {"body": '{"said": "from the Mac"}', "base64Encoded": False} if inner["method"] == "Network.getResponseBody" else {}
            self.data({"method": "Target.dispatchMessageFromTarget", "params": {"targetId": "page-6", "message": json.dumps({"result": result, "id": inner["id"]})}})
            self.carry_out(inner["method"], inner.get("params") or {})

    def carry_out(self, method, params):
        """What WebKit does once the host has decided on a stopped request."""
        request_id = params.get("requestId")
        if method == "Network.interceptRequestWithResponse":
            self.event("Network.responseReceived", {"requestId": request_id, "type": "Fetch", "response": {
                "url": URL, "status": params["status"], "statusText": params["statusText"], "headers": params["headers"], "mimeType": params["mimeType"],
                "source": "inspector-override"}})
            self.event("Network.loadingFinished", {"requestId": request_id, "metrics": {}})
        elif method == "Network.interceptContinue" and params.get("stage") == "request":
            self.event("Network.responseReceived", {"requestId": request_id, "type": "Stylesheet", "response": {
                "url": "u", "status": 200, "statusText": "OK", "headers": {"Content-Type": "text/css"}, "mimeType": "text/css", "source": "network"}})
            self.event("Network.loadingFinished", {"requestId": request_id, "metrics": {"protocol": "http/1.1", "remoteAddress": "127.0.0.1:5860"}})
        elif method == "Network.interceptRequestWithError":
            self.event("Network.loadingFailed", {"requestId": request_id, "errorText": "Blocked by Web Inspector", "canceled": False})

    def request(self, request_id, url):
        self.event("Network.requestWillBeSent", {"requestId": request_id, "request": {"url": url, "method": "GET", "headers": {}}, "walltime": time.time(),
                                                 "type": "Fetch"})
        self.event("Network.requestIntercepted", {"requestId": request_id, "request": {"url": url, "method": "GET", "headers": {}}})


class Host(unittest.TestCase):
    def setUp(self):
        guarded(self)
        self.folder = pathlib.Path(tempfile.mkdtemp(prefix="wi"))
        self.home = self.folder / "network"
        for target, value in ((wi.net, "folder"), (wi, "Kinds")):
            patcher = mock.patch.object(target, value, (lambda udid: self.home) if value == "folder" else StandInKinds)
            patcher.start()
            self.addCleanup(patcher.stop)
        # An exception in any thread, the host's or the stand-in's, fails the test rather than being printed.
        self.thread_faults = []
        patcher = mock.patch.object(threading, "excepthook", lambda raised: self.thread_faults.append(raised.exc_value))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(lambda: self.assertEqual(self.thread_faults, []))
        self.relay = Relay(str(self.folder / "r.sock"))
        self.relay.start()
        self.addCleanup(self.relay.close)

    def answer(self, arguments):
        raise AssertionError(f"simctl {arguments} was called")

    def tearDown(self):
        import shutil
        shutil.rmtree(self.folder, ignore_errors=True)

    def until(self, test, limit=10):
        end = time.time() + limit
        while time.time() < end and not test():
            time.sleep(0.01)
        return test()

    def test_the_host_sets_up_the_page_answers_by_rule_and_writes_each_load_down(self):
        wi.net.keep(self.home, [dict(id=1, kind="answer", url="*/data.json*", body='{"said": "from a rule"}', headers={"Content-Type": "application/json"}),
                                dict(id=2, kind="fail", url="*/pixel.png*", error="offline")], 3)
        host = wi.Host("UDID", only="dev.example.web", errors="inspector", path=str(self.folder / "r.sock"), keep_log=True)
        try:
            self.assertTrue(self.until(lambda: host.ready.get(42) == 1), host.timeline)
            self.assertEqual((self.home / "web" / "ready-42").read_text().strip(), "1")
            sent = [method for method, _ in self.relay.commands]
            self.assertEqual(sent[:2], ["Target.setPauseOnStart", "Inspector.enable"])
            self.assertIn(("Network.addInterception", {"url": wi.as_expression("*/data.json*"), "stage": "request", "caseSensitive": True, "isRegex": True}),
                          self.relay.commands)
            self.assertEqual(sent[-1], "Inspector.initialized")
            self.relay.request("0.1", URL)
            self.relay.request("0.2", "http://127.0.0.1:5860/web/style.css?round=3")
            self.relay.request("0.3", "http://127.0.0.1:5860/web/pixel.png?round=3")
            self.assertTrue(self.until(lambda: len(host.entries) == 3), host.problems)
            served = {entry["request"]["url"].split("/")[-1]: entry for entry in host.entries}
            answered = served["data.json?round=3"]
            self.assertEqual((answered["_served"], answered["response"]["content"]["text"]), ("rule", '{"said": "from the Mac"}'))
            self.assertEqual(served["style.css?round=3"]["_served"], "server")
            self.assertEqual(served["pixel.png?round=3"]["_error"]["domain"], "InspectorNetworkAgent")
            failed = json.loads((self.home / "web" / "failed.json").read_text())["failures"]
            self.assertEqual([(each["url"], each["error"], each["sentTo"]) for each in failed],
                             [("http://127.0.0.1:5860/web/pixel.png?round=3", "offline", None)])
            self.assertEqual(len((self.home / "web.ndjson").read_text().splitlines()), 3)
            answered_command = next(params for method, params in self.relay.commands if method == "Network.interceptRequestWithResponse")
            self.assertEqual(base64.b64decode(answered_command["content"]), b'{"said": "from a rule"}')
            self.assertEqual(host.problems, [])
        finally:
            host.close()
        self.assertFalse((self.home / "web" / "ready-42").exists())
        self.assertFalse((self.home / "web" / "host.json").exists())
        self.assertFalse((self.home / "web" / "failed.json").exists())

    def test_the_failures_given_are_written_down_newest_last_and_not_for_long(self):
        host = wi.Host("UDID", errors="inspector", path=str(self.folder / "r.sock"), keep_log=False)
        try:
            host.failed = [dict(url="http://old.example/", error="offline", sentTo=None, at=time.time() - wi.FAILURES_KEPT - 1)]
            host.note_failure("http://example.com/a", dict(do="rewrite", url="http://127.0.0.1:9/a", error="refused"))
            for number in range(wi.FAILURES_MAX + 5):
                host.note_failure(f"http://example.com/{number}", dict(do="fail", error="timeout", errorType="Timeout"))
            failed = json.loads((self.home / "web" / "failed.json").read_text())["failures"]
            self.assertEqual(len(failed), wi.FAILURES_MAX)
            self.assertEqual((failed[-1]["url"], failed[-1]["error"], failed[-1]["sentTo"]), (f"http://example.com/{wi.FAILURES_MAX + 4}", "timeout", None))
            self.assertNotIn("http://old.example/", [each["url"] for each in failed])
            self.assertEqual(list(self.home.glob("web/.failed-*")), [])
        finally:
            host.close()

    def test_a_request_sent_elsewhere_is_written_down_with_the_place(self):
        host = wi.Host("UDID", errors="inspector", path=str(self.folder / "r.sock"), keep_log=False)
        try:
            host.note_failure("http://example.com/a?b=1", dict(do="rewrite", url="http://127.0.0.1:9/a?b=1", error="refused", after=0.0))
            failed = json.loads((self.home / "web" / "failed.json").read_text())["failures"]
            self.assertEqual([(each["url"], each["error"], each["sentTo"]) for each in failed], [("http://example.com/a?b=1", "refused", "http://127.0.0.1:9/a?b=1")])
        finally:
            host.close()

    def test_rules_that_change_change_what_stops(self):
        host = wi.Host("UDID", errors="inspector", path=str(self.folder / "r.sock"), keep_log=False)
        try:
            self.assertTrue(self.until(lambda: host.ready.get(42) == 1))
            self.assertNotIn("Network.addInterception", [method for method, _ in self.relay.commands])
            wi.net.keep(self.home, [dict(id=1, kind="pass", url="*")], 2)
            self.assertTrue(host.sync(5))
            self.assertIn(("Network.addInterception", {"url": "", "stage": "request", "caseSensitive": True}), self.relay.commands)
            wi.net.keep(self.home, [], 2)
            self.assertTrue(host.sync(5))
            self.assertEqual(self.relay.commands[-1], ("Network.setInterceptionEnabled", {"enabled": False}))
        finally:
            host.close()

    def held_body(self, end, **host):
        """A load whose body the page never gives, and how it is written down when `end(host)` ends the wait."""
        self.relay.held_back.add("Network.getResponseBody")
        host = wi.Host("UDID", errors="inspector", path=str(self.folder / "r.sock"), keep_log=False, **host)
        try:
            self.assertTrue(self.until(lambda: host.ready.get(42) == 1))
            self.relay.request("0.4", "http://127.0.0.1:5860/web/style.css?round=4")
            self.assertTrue(self.until(lambda: host.bodies), host.problems)
            self.assertEqual(host.entries, [])
            end(host)
            self.assertTrue(self.until(lambda: host.entries, 5), host.timeline)
            self.assertFalse(host.bodies)
        finally:
            host.close()
        entry, = host.entries
        self.assertEqual((entry["response"]["status"], entry["_served"]), (200, "server"))
        self.assertNotIn("text", entry["response"]["content"])
        self.assertEqual(len((self.home / "web.ndjson").read_text().splitlines()), 1)
        return entry["_bodyMissing"]

    def test_a_load_whose_page_goes_before_its_body_is_written_down_without_it(self):
        # It was taken from the loads while its body was awaited, and nothing wrote it down when the page went.
        self.assertIn("app went away", self.held_body(lambda host: self.relay.app_gone()))

    def test_a_load_waiting_for_its_body_when_webinspectord_hangs_up_is_written_down(self):
        self.assertIn("connection to webinspectord ended", self.held_body(lambda host: self.relay.hang_up()))

    def test_a_body_never_answered_is_waited_for_a_while(self):
        with mock.patch.object(wi, "BODY_WAIT", 0.2):
            self.assertIn("no answer to Network.getResponseBody", self.held_body(lambda host: None))

    def test_a_load_waiting_for_its_body_when_the_host_ends_is_in_the_archive(self):
        out = self.folder / "out"
        self.assertIn("host ended", self.held_body(lambda host: host.close(), out=out))
        entry, = json.loads((out / "web.har").read_text())["log"]["entries"]
        self.assertIn("host ended", entry["_bodyMissing"])

    def test_one_host_for_a_device(self):
        (self.home / "web").mkdir(parents=True)
        (self.home / "web" / "host.json").write_text(json.dumps(dict(pid=os.getppid())))
        with self.assertRaises(RuntimeError):
            wi.Host("UDID", errors="inspector", path=str(self.folder / "r.sock"))


if __name__ == "__main__":
    unittest.main()
