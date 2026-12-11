"""Settings, the xcrun stand-in's routing, which simctl commands a device answers as a preview and out of the
shared device, the shared device's own coming up and going down, and the journal of the calls."""
from contextlib import contextmanager
from datetime import datetime, timezone
import io
import itertools
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest.mock import patch

import journal
import light_device
import app_bundle
try:
    import preview_app
    import preview_session
except ImportError:                                  # attrapp's public copy has no preview
    preview_app = preview_session = None
PREVIEW = preview_session is not None
import settings
import shared_device
import simctl

PRO, PAD, RUNNING = "11111111-2222-3333-4444-555555555555", "AAAAAAAA-2222-3333-4444-555555555555", "BBBBBBBB-2222-3333-4444-555555555555"
# Two phones of the shared device's kind, one on an older iOS, and the shared device itself.
ONE, TWO, OLDER, HOSTED = ("22222222-2222-3333-4444-555555555555", "33333333-2222-3333-4444-555555555555", "44444444-2222-3333-4444-555555555555",
                           "DDDDDDDD-2222-3333-4444-555555555555")
HOSTED17 = "EEEEEEEE-2222-3333-4444-555555555555"           # the iPhone 17 Pro's shared device
# simctl ends a device line with a space.
LISTING = "\n".join(["== Devices ==", "-- iOS 26.4 --", "    Old phone (CCCCCCCC-2222-3333-4444-555555555555) (Shutdown) ", "-- iOS 27.2 --",
                     f"    Work phone ({PRO}) (Shutdown) ", f"    Tablet ({PAD}) (Shutdown) ", f"    Busy phone ({RUNNING}) (Booted) ", ""])


class Executed(Exception):
    """Stands in for os.execv, which would turn the test process into the tool."""


def executed(tool, arguments):
    raise Executed(tool, arguments)


class Host:
    """Stands in for shared_device, the lab's booted devices, one for each model that is served, as the stand-in uses
    them. Nothing is booted. up_now is the 18 Pro's, others holds the other models whose shared device is up."""
    HOST, MODEL, RUNTIME, Down, HOSTS = shared_device.HOST, shared_device.MODEL, shared_device.RUNTIME, shared_device.Down, shared_device.HOSTS
    environment = staticmethod(shared_device.environment)

    def __init__(self):
        self.up_now, self.refuses, self.last, self.others = False, None, 500, set()
        self.boots, self.models, self.asked, self.ran, self.processes = [], [], [], [], {}

    def may_bring_up(self):
        # A sandboxed shell is told at the boot that it may not write where the shared device is brought up.
        if isinstance(self.refuses, PermissionError):
            raise self.refuses

    def standing(self, model=shared_device.MODEL):
        if not (self.up_now if model == self.MODEL else model in self.others):
            return None
        return dict(udid=HOSTED if model == self.MODEL else HOSTED17, name=self.HOSTS[model], since=1.0, statusBar=True, log=True, model=model)

    def standing_all(self):
        return {model: host for model in self.HOSTS if (host := self.standing(model))}

    @contextmanager
    def locked(self, model=shared_device.MODEL):
        yield

    def up(self, status_bar=True, log=True, heavy=shared_device.HEAVY, model=shared_device.MODEL):
        if self.refuses:
            raise self.refuses
        if not self.standing(model):
            self.boots.append((status_bar, log, heavy))
            self.models.append(model)
        if model == self.MODEL:
            self.up_now = True
        else:
            self.others.add(model)
        return self.standing(model)

    def down(self, model=shared_device.MODEL):
        if model == self.MODEL:
            self.up_now = False
        else:
            self.others.discard(model)
        self.processes = {pid: process for pid, process in self.processes.items() if process["model"] != model}

    def ask(self, request, host=None, limit=20):
        self.asked.append(request)
        return {}

    def tell(self, host, **request):
        self.asked.append(request)
        if request.get("pid") not in self.processes:
            raise RuntimeError(f"no scene of process {request.get('pid')} is on the screen")
        return {}

    def start(self, host, executable, arguments, home, given, stdout, stderr, limit=120):
        self.last += 1
        self.processes[self.last] = dict(executable=str(executable), arguments=arguments, home=str(home), given=given,
                                         model=host.get("model", self.MODEL))
        return self.last, self.last + 1000

    def end(self, pid, owner=None, limit=5):
        self.processes.pop(pid, None)

    def runs(self, pid, executable):
        return pid in self.processes and self.processes[pid]["executable"] == os.path.realpath(executable)

    def home_picture(self, host):
        return b"the home screen"

    def picture(self, host, pid):
        if pid not in self.processes:
            raise RuntimeError(f"no scene of process {pid} is on the screen")
        return f"the picture of {pid}".encode()

    def run(self, host, home, tool, *arguments, limit=60):
        self.ran.append((str(home), tool, *arguments))
        return subprocess.CompletedProcess([], 0, stdout="", stderr="")


class Folders(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        patcher = patch.object(simctl.os, "execv", side_effect=executed)
        patcher.start()
        self.addCleanup(patcher.stop)
        for target, name, value in ((settings, "SHARED", self.root / "settings.json"), (settings, "LOCAL", self.root / "settings.local.json"),
                                    (simctl, "DEVICES", self.root / "devices"), (simctl, "SIMULATORS", self.root / "CoreSimulator"),
                                    # The journal is kept in the test's folder, and no process stays behind to watch.
                                    (journal, "PLACES", [self.root / "journal"]), (journal, "ELSEWHERE", str(self.root / "sandboxes/*/attrapp-journal")),
                                    (journal, "PLACE", None), (journal, "CALL", None), (journal, "watch", lambda: None),
                                    # No test reaches the lab's shared device: a stand-in for it is all the stand-in sees.
                                    (simctl, "shared_device", Host()), (simctl, "SERVED", "preview"),
                                    # CoreSimulator's log is the test's own, which says who booted a device.
                                    (simctl, "CORESIMULATOR_LOG", self.root / "CoreSimulator.log")):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.host = simctl.shared_device
        # What a test sets in the environment is gone after it, and nothing of the shell's own decides a route.
        patcher = patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in [name for name in os.environ if name.startswith(("ATTRAPP_", "SIMCTL_CHILD_"))]:
            del os.environ[name]
        settings.SHARED.write_text(json.dumps(dict(device="iPhone 18 Pro", seconds=600, deviceChrome=True, phoneParity=True, identity=None,
                                                   simctl=dict(override=False, seconds=3600, journal=True, route="preview",
                                                               sharedStatusBar=True, sharedLog=True, sharedHeavy=2048, light="off",
                                                               lightNote=False, sharedNote=False, lightKeyboard=True, lightNotifications=True,
                                                               lightNotificationAnswer="allow", lightLazy=True, lightIdleExit=60,
                                                               lightPermissionAnswer="allow", lightWatch=False))))
        # The watcher of the shared route would look at the Mac's own devices: it is never started by a test.
        patcher = patch.object(simctl, "start_watcher")
        patcher.start()
        self.addCleanup(patcher.stop)
        # What makes a device light is written into the test's folder, never into a real device's.
        for name, value in (("DEVICES", simctl.DEVICES), ("SIMULATORS", simctl.SIMULATORS), ("BOOTED", self.root / "booted")):
            patcher = patch.object(light_device, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def simulator(self, udid, name, kind, state=1, runtime=shared_device.RUNTIME, used=None):
        folder = simctl.SIMULATORS / udid
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "device.plist").write_bytes(plistlib.dumps(dict(
            UDID=udid, name=name, state=state, deviceType="com.apple.CoreSimulator.SimDeviceType." + kind, runtime=runtime,
            **({"lastUsedAt": datetime.fromtimestamp(used, timezone.utc).replace(tzinfo=None)} if used else {}))))

    def booted_by(self, udid, program):
        """A line of CoreSimulator's log: that program asked for the device to boot."""
        with simctl.CORESIMULATOR_LOG.open("a") as log:
            log.write(f"Dec  7 14:40:30 mac {program}[85905] <Debug>: Boot requested: A device ({udid}, iOS 27.2, Shutdown) Options: (null)\n")

    def failure(self, *arguments):
        with self.assertRaises(simctl.Failure) as raised:
            simctl.dispatch(list(arguments))
        return raised.exception

    def listed(self, *arguments, output):
        completed = subprocess.CompletedProcess([], 0, stdout=output)
        with patch.object(simctl.subprocess, "run", return_value=completed) as run, patch("sys.stdout", io.StringIO()) as printed:
            self.assertEqual(simctl.dispatch(["list", *arguments]), 0)
        return run.call_args.args[0][3:], printed.getvalue()


class SettingsTests(Folders):
    def test_concurrent_choices_are_all_kept(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        names = [f"choice{number}" for number in range(16)]
        settings.SHARED.write_text(json.dumps(dict.fromkeys(names, False)))
        ready = Barrier(len(names))

        def choose(name):
            ready.wait(timeout=5)
            return settings.store(name, "true")

        with ThreadPoolExecutor(max_workers=len(names)) as workers:
            self.assertEqual(list(workers.map(choose, names)), [True] * len(names))
        self.assertEqual(settings.read(settings.LOCAL), dict.fromkeys(names, True))
        self.assertEqual(list(settings.LOCAL.parent.glob(settings.LOCAL.name + ".*.tmp")), [])

    def test_this_macs_choices_sit_on_top_of_the_tracked_defaults(self):
        settings.LOCAL.write_text(json.dumps(dict(device="iPhone 17", simctl=dict(override=True))))
        self.assertEqual((settings.value("device"), settings.value("simctl.override"), settings.value("simctl.seconds")),
                         ("iPhone 17", True, 3600))

    def test_rejects_unknown_and_mistyped_choices(self):
        for local, message in ((dict(devise="iPhone 17"), "does not define"), (dict(seconds="long"), "whole number"),
                               (dict(deviceChrome=0), "true or false"), (dict(simctl=True), "group"), (dict(identity=7), "text")):
            settings.LOCAL.write_text(json.dumps(local))
            with self.subTest(local=local), self.assertRaisesRegex(ValueError, message):
                settings.load()

    def test_store_reads_a_value_as_the_default_has_it(self):
        self.assertIs(settings.store("simctl.override", "true"), True)
        self.assertEqual(settings.store("identity", "1234"), "1234")
        self.assertIsNone(settings.store("identity", "null"))
        self.assertEqual(json.loads(settings.LOCAL.read_text()), dict(simctl=dict(override=True), identity=None))
        for name, text in (("seconds", "soon"), ("simctl", "true"), ("nothing", "1"), ("deviceChrome", "7")):
            with self.subTest(name=name), self.assertRaises(ValueError):
                settings.store(name, text)

    def test_a_word_simctl_would_refuse_is_refused_when_it_is_stored(self):
        self.assertEqual(settings.store("simctl.light", "slim"), "slim")
        for name, text in (("simctl.light", "Empty"), ("simctl.route", "share"), ("simctl.lightPermissionAnswer", "yes")):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "must be one of"):
                settings.store(name, text)
        self.assertEqual(json.loads(settings.LOCAL.read_text()), dict(simctl=dict(light="slim")))
        # The words are simctl's own.
        self.assertEqual(settings.WORDS["simctl.route"], simctl.ROUTES)
        self.assertEqual(settings.WORDS["simctl.light"], ("off", *light_device.LEVELS))

    @unittest.skipUnless(PREVIEW, "this copy of attrapp has no preview")
    def test_a_switch_turned_off_in_settings_reaches_the_run_unless_the_run_sets_it(self):
        settings.LOCAL.write_text(json.dumps(dict(deviceChrome=False)))
        self.assertEqual(preview_session.with_settings(["A=1"]), ["A=1", "SIMULACRUM_DEVICE_CHROME=0"])
        self.assertEqual(preview_session.with_settings(["SIMULACRUM_DEVICE_CHROME=1"]), ["SIMULACRUM_DEVICE_CHROME=1"])


class StandInTests(Folders):
    def setUp(self):
        super().setUp()
        real = self.root / "real-xcrun"
        real.write_text('#!/bin/sh\necho "REAL $*"\n')
        real.chmod(0o755)
        self.attrapp = self.root / "attrapp"
        self.attrapp.write_text("")
        self.script = self.root / "xcrun"
        self.script.write_text(simctl.stand_in(real, "/bin/echo", self.attrapp))
        self.script.chmod(0o755)

    def run_xcrun(self, *arguments, environment=None):
        return subprocess.run([str(self.script), *arguments], capture_output=True, text=True, env=environment or {}).stdout.strip()

    def test_only_a_simctl_invocation_reaches_attrapp(self):
        routed = f"{self.attrapp} xcrun "
        self.assertEqual(self.run_xcrun("simctl", "list", "devices"), routed + "simctl list devices")
        self.assertEqual(self.run_xcrun("--sdk", "iphonesimulator", "simctl", "boot", "x y"), routed + "--sdk iphonesimulator simctl boot x y")
        for arguments in (("clang", "-v"), ("--find", "simctl"), ("--sdk", "simctl", "--show-sdk-path"), ("swift", "simctl"), ()):
            with self.subTest(arguments=arguments):
                self.assertEqual(self.run_xcrun(*arguments), ("REAL " + " ".join(arguments)).strip())

    def test_the_real_xcrun_runs_when_asked_or_when_attrapp_is_gone(self):
        self.assertEqual(self.run_xcrun("simctl", "list", environment=dict(ATTRAPP_SIMCTL="0")), "REAL simctl list")
        self.attrapp.unlink()
        self.assertEqual(self.run_xcrun("simctl", "list"), "REAL simctl list")

    def test_install_keeps_its_hands_off_another_xcrun(self):
        folder = self.root / "bin"
        status = simctl.manage("install", folder)
        self.assertEqual((status["standIn"], status["override"], status["active"]), (str(folder / "xcrun"), False, False))
        self.assertIn(simctl.MARK, (folder / "xcrun").read_text())
        self.assertAlmostEqual(simctl.on_path_since(folder), time.time(), delta=600)
        self.assertIsNone(simctl.manage("uninstall", folder)["standIn"])
        self.assertIsNone(simctl.on_path_since(folder))
        (folder / "xcrun").write_text("#!/bin/sh\n")
        self.assertIsNone(simctl.on_path_since(folder))
        with self.assertRaisesRegex(ValueError, "not attrapp's"):
            simctl.manage("on", folder)
        self.assertIsNone(simctl.manage("uninstall", folder)["standIn"])
        self.assertTrue((folder / "xcrun").exists())
        self.assertFalse(settings.value("simctl.override"))

    def test_this_copys_stand_in_is_written_again_where_its_script_changed(self):
        folder = self.root / "bin"
        simctl.manage("install", folder)
        script = folder / "xcrun"
        self.assertIs(simctl.refresh(folder), False)                                 # as this copy writes it: left alone
        script.write_text(simctl.stand_in() + "# a line of an older attrapp's\n")
        simctl.manage("install", folder)                                             # install writes it again, as an update does
        self.assertEqual(script.read_text(), simctl.stand_in())
        self.assertTrue(os.access(script, os.X_OK))
        python = self.root / "real-xcrun"                                            # a Python that is there is kept
        script.write_text(simctl.stand_in(python=python) + "# older\n")
        self.assertIs(simctl.refresh(folder), True)
        self.assertEqual(script.read_text(), simctl.stand_in(python=python))
        script.write_text(simctl.stand_in(python="/nowhere/python3"))                # one that is gone is not
        self.assertIs(simctl.refresh(folder), True)
        self.assertEqual(script.read_text(), simctl.stand_in())
        elsewhere = simctl.stand_in(attrapp=self.root / "another copy/bin/attrapp") + "# older\n"
        script.write_text(elsewhere)                                                 # another copy's stand-in is that copy's
        self.assertIsNone(simctl.refresh(folder))
        with self.assertRaisesRegex(ValueError, "is the stand-in of .*another copy/bin/attrapp"):
            simctl.manage("install", folder)                                         # said, where it reported this copy's
        self.assertEqual(script.read_text(), elsewhere)
        self.assertEqual(sorted(path.name for path in folder.iterdir()), ["xcrun"])


class DeviceTests(Folders):
    def setUp(self):
        super().setUp()
        self.simulator(PRO, "Work phone", "iPhone-17-Pro")
        self.simulator(PAD, "Tablet", "iPad-Pro-13-inch-M5")
        self.simulator(RUNNING, "Busy phone", "iPhone-17", state=3)
        # The Mac's own tools are recorded here, never run.
        self.calls = []
        patcher = patch.object(simctl.subprocess, "run", side_effect=lambda arguments, **options: self.calls.append(arguments) or
                               subprocess.CompletedProcess(arguments, 0, stdout=b"", stderr=b""))
        patcher.start()
        self.addCleanup(patcher.stop)

    def install(self, bundle="com.example.app", **values):
        folder = simctl.DEVICES / PRO / "apps" / bundle
        (folder / "copy-1/Example.app/Contents").mkdir(parents=True)
        (folder / "copy-1/Example.app/Contents/Info.plist").write_bytes(plistlib.dumps(dict(
            CFBundleURLTypes=[dict(CFBundleURLSchemes=["Example"])])))
        simctl.write_json(folder / "install.json", dict(bundleIdentifier=bundle, app=str(folder / "copy-1/Example.app"), name="Example", **values))
        return folder

    def test_preview_domains_keep_the_whole_device_and_bundle_identity(self):
        other = PRO[:-1] + "6"
        bundles = ("com.example.app", "com.example-app", "com.example_app", "com.Example.app")
        domains = {simctl.identifier(udid, bundle) for udid in (PRO, other) for bundle in bundles}
        self.assertEqual(len(domains), 8)
        self.assertNotEqual(simctl.shared_domain(PRO), simctl.shared_domain(other))
        self.assertEqual(simctl.label(PRO.lower(), bundles[0]), simctl.label(PRO, bundles[0]))

    @unittest.skipUnless(PREVIEW, "this copy of attrapp has no preview")
    def test_failed_conversion_keeps_the_installed_preview_and_its_process(self):
        import app_bundle
        import convert_app
        simctl.dispatch(["boot", PRO])
        folder = self.install()
        previous = simctl.installed(PRO, "com.example.app")
        source = self.root / "Example.app"
        source.mkdir()
        (source / "Info.plist").write_bytes(plistlib.dumps(dict(CFBundleIdentifier="com.example.app")))
        app = types.SimpleNamespace(backend="catalyst", prepared=False, binary=source / "Example")
        with patch.object(app_bundle, "detect", return_value=app), patch.object(convert_app, "convert", side_effect=ValueError("conversion failed")), \
                patch.object(simctl, "stop") as stop:
            self.assertIn("conversion failed", str(self.failure("install", PRO, str(source))))
        stop.assert_not_called()
        self.assertEqual(simctl.installed(PRO, "com.example.app"), previous)
        self.assertTrue((folder / "copy-1/Example.app/Contents/Info.plist").exists())

    @unittest.skipUnless(PREVIEW, "this copy of attrapp has no preview")
    def test_a_preview_that_is_up_but_not_written_down_is_closed(self):
        # The preview came up, and its install.json could not be written: its supervisor is told to close it, as for a
        # Control-C, since no later command would know to (AUDIT, 10 December).
        simctl.dispatch(["boot", PRO])
        self.install()
        children = []

        def supervisor(arguments, **options):
            out = Path(arguments[-1][:-len(".spec.json")])
            out.mkdir(parents=True)
            (out / "session.json").write_text(json.dumps(dict(pid=4242)))
            (out / "ready.json").write_text("{}")
            children.append(types.SimpleNamespace(poll=lambda: None, send_signal=lambda number: children.append(number)))
            return children[0]

        written = simctl.write_json

        def refused(path, value):
            if path.name == "install.json":
                raise OSError(28, "No space left on device")
            written(path, value)

        with patch.object(simctl.subprocess, "Popen", side_effect=supervisor), patch.object(simctl, "write_json", side_effect=refused):
            self.assertIn("No space left", str(self.failure("launch", PRO, "com.example.app")))
        self.assertEqual(children[1:], [simctl.signal.SIGINT])

    @unittest.skipUnless(PREVIEW, "this copy of attrapp has no preview")
    def test_reinstall_migrates_legacy_preferences_only_after_preparation_succeeds(self):
        import app_bundle
        import convert_app
        simctl.dispatch(["boot", PRO])
        folder = self.install()
        previous = simctl.identifier(PRO, "com.example.app")
        source = self.root / "Example.app"
        source.mkdir()
        (source / "Info.plist").write_bytes(plistlib.dumps(dict(CFBundleIdentifier="com.example.app")))
        app = types.SimpleNamespace(backend="catalyst", prepared=False, binary=source / "Example")

        def converted(source, label, main_only, into, report):
            (into / "Example.app").mkdir(parents=True)
            return dict(app=str(into / "Example.app"), binary=str(into / "Example.app/Example"), omitted=[])

        with patch.object(app_bundle, "detect", return_value=app), patch.object(convert_app, "convert", side_effect=converted), \
                patch.object(simctl, "stop"), patch.object(simctl, "exported", return_value=dict(saved=True)) as exported, \
                patch.object(simctl.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run:
            simctl.dispatch(["install", PRO, str(source)])
        exported.assert_called_once_with(previous)
        current = simctl.identifier(PRO, "com.example.app")
        self.assertNotEqual(current, previous)
        self.assertEqual(current, "dev.scratch.simulacrum.imported." + simctl.label(PRO, "com.example.app"))
        self.assertEqual(run.call_args.args[0], [simctl.DEFAULTS, "import", current, "-"])
        self.assertEqual(plistlib.loads(run.call_args.kwargs["input"]), dict(saved=True))
        self.assertFalse((folder / "copy-1").exists())

    @unittest.skipUnless(PREVIEW, "this copy of attrapp has no preview")
    def test_existing_devices_migrate_global_preferences_once(self):
        simctl.dispatch(["boot", PRO])
        path = simctl.DEVICES / PRO / "device.json"
        state = simctl.read_json(path)
        state.pop("isolatedDefaults")
        simctl.write_json(path, state)
        with patch.object(simctl, "exported", side_effect=[dict(AppleLanguages=["sv"]), {}]) as exported, \
                patch.object(simctl.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run:
            simctl.target(PRO)
            simctl.target(PRO)
        self.assertEqual(exported.call_count, 2)
        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args.args[0], [simctl.DEFAULTS, "import", simctl.shared_domain(PRO), "-"])
        self.assertTrue(simctl.read_json(path)["isolatedDefaults"])

    @unittest.skipUnless(PREVIEW, "this copy of attrapp has no preview")
    def test_profiles_are_the_ones_the_driver_draws(self):
        source = (simctl.ROOT / "src/DeviceProfiles.m").read_text()
        names = re.search(r"for \(NSString \*name in @\[(.*?)\]\)", source)[1]
        self.assertEqual(tuple(re.findall(r'@"([^"]+)"', names)), simctl.PROFILES)

    @unittest.skipUnless(PREVIEW, "this copy of attrapp has no preview")
    def test_boot_makes_a_supported_shut_down_phone_a_preview(self):
        self.assertEqual(simctl.dispatch(["boot", PRO.lower()]), 0)
        state = simctl.preview(PRO)
        self.assertEqual((state["name"], state["profile"], state["appearance"]), ("Work phone", "iPhone 17 Pro", "light"))
        self.assertEqual(self.failure("boot", "Work phone").code, 149)
        self.assertEqual([simctl.resolve(name) for name in ("booted", "Work phone", "Tablet", "Nobody")], [PRO, PRO, PAD, None])

    @unittest.skipUnless(PREVIEW, "this copy of attrapp has no preview")
    def test_the_simulator_keeps_what_the_preview_cannot_serve(self):
        with self.assertRaisesRegex(simctl.Real, "cannot draw iPad Pro"):
            simctl.dispatch(["boot", PAD])
        for arguments in (["boot", RUNNING], ["install", RUNNING, "App.app"], ["spawn", PRO, "log"], ["create", "Work phone", "x", "y"],
                          ["--set", "other", "boot", PRO], ["shutdown", PRO], ["list"], ["bootstatus", PRO], []):
            with self.subTest(arguments=arguments), self.assertRaises(simctl.Real) as raised:
                simctl.dispatch(arguments)
            self.assertEqual(raised.exception.args, ())
        self.assertIsNone(simctl.preview(PRO))

    @unittest.skipUnless(PREVIEW, "this copy of attrapp has no preview")
    def test_a_device_in_use_here_does_not_look_unused_to_coresimulator(self):
        simctl.dispatch(["boot", PRO])
        folder = simctl.SIMULATORS / PRO
        long_ago = time.time() - 7200
        os.utime(folder, (long_ago, long_ago))
        with patch("sys.stdout", io.StringIO()):
            simctl.dispatch(["ui", PRO, "appearance"])
        self.assertGreater(folder.stat().st_mtime, time.time() - 60)
        # A device that is not served here is left as it is.
        os.utime(simctl.SIMULATORS / PAD, (long_ago, long_ago))
        with self.assertRaises(simctl.Real):
            simctl.dispatch(["install", PAD, "App.app"])
        self.assertLess((simctl.SIMULATORS / PAD).stat().st_mtime, long_ago + 1)

    @unittest.skipUnless(PREVIEW, "this copy of attrapp has no preview")
    def test_a_shell_that_may_not_keep_state_gets_the_simulator(self):
        with patch.object(simctl, "write_json", side_effect=PermissionError(1, "Operation not permitted")), \
                self.assertRaisesRegex(simctl.Real, "may not write"):
            simctl.dispatch(["boot", PRO])

    @unittest.skipUnless(PREVIEW, "this copy of attrapp has no preview")
    def test_a_device_the_simulator_starts_is_no_longer_a_preview(self):
        simctl.dispatch(["boot", PRO])
        self.simulator(PRO, "Work phone", "iPhone-17-Pro", state=3)
        with self.assertRaises(simctl.Real):
            simctl.dispatch(["launch", PRO, "com.example.app"])
        self.assertFalse(json.loads((simctl.DEVICES / PRO / "device.json").read_text())["booted"])

    @unittest.skipUnless(PREVIEW, "this copy of attrapp has no preview")
    def test_a_preview_device_answers_or_says_how_to_get_the_simulator(self):
        with patch("sys.stdout", io.StringIO()) as output:
            self.assertEqual(simctl.dispatch(["bootstatus", PRO, "-b"]), 0)
        self.assertIn("already booted", output.getvalue())
        for arguments in (["spawn", PRO, "launchctl", "print", "system"], ["spawn", PRO, "sqlite3", "x.db"], ["spawn", "-w", PRO, "log", "show"],
                          ["spawn", PRO, "defaults", "write", "com.apple.Preferences", "k", "v"], ["spawn", PRO, "log", "collect"],
                          ["openurl", "booted", "https://example.com/"], ["push", PRO, "com.example.app", "p.json"],
                          ["status_bar", PRO, "override", "--time", "9:41"],
                          ["io", PRO, "recordVideo", "a.mov"], ["ui", PRO, "content_size", "large"], ["launch", "-w", PRO, "com.example.app"]):
            with self.subTest(arguments=arguments):
                self.assertIn(f"{simctl.XCRUN} simctl boot {PRO}", str(self.failure(*arguments)))
        self.assertEqual(self.failure("launch", "--terminate-running-process", PRO, "com.example.app").code, 4)
        self.assertEqual(self.failure("terminate", PRO, "com.example.app").code, 3)
        self.assertIn("no app is running", str(self.failure("io", PRO, "screenshot", "shot.png")))
        self.assertEqual(self.failure("io", PRO, "screenshot", "--type=webp", "shot.webp").code, 22)
        self.assertEqual(self.failure("get_app_container", PRO, "../x").code, 1)
        self.assertEqual(simctl.dispatch(["shutdown", PRO]), 0)
        self.assertIsNone(simctl.preview(PRO))

    @unittest.skipUnless(PREVIEW, "this copy of attrapp has no preview")
    def test_appearance_is_kept_with_the_device(self):
        simctl.dispatch(["boot", PRO])
        self.assertEqual(simctl.dispatch(["ui", PRO, "appearance", "dark"]), 0)
        simctl.dispatch(["shutdown", PRO])
        simctl.dispatch(["boot", PRO])
        with patch("sys.stdout", io.StringIO()) as output:
            simctl.dispatch(["ui", "booted", "appearance"])
        self.assertEqual(output.getvalue(), "dark\n")

    @unittest.skipUnless(PREVIEW, "this copy of attrapp has no preview")
    def test_spawn_runs_the_macs_tools_for_the_devices_apps(self):
        simctl.dispatch(["boot", PRO])
        self.install(executable="Example", pids=[41, 42])
        domain = "dev.scratch.simulacrum.imported.sim-11111111-com-example-app"
        for arguments, expected in (
                (["log", "show", "--last", "3m"], ("/usr/bin/log", ["log", "show", "--last", "3m", "--predicate", "processID IN {41, 42}"])),
                (["log", "stream", "--predicate", 'subsystem == "x"', "--level", "debug"],
                 ("/usr/bin/log", ["log", "stream", "--predicate", '(subsystem == "x") AND process IN {"Example"}', "--level", "debug"])),
                (["defaults", "write", "com.example.app", "greeting", "hello"], (simctl.DEFAULTS, ["defaults", "write", domain, "greeting", "hello"])),
                (["defaults", "read", "se.not.installed"], (simctl.DEFAULTS, ["defaults", "read", simctl.identifier(PRO, "se.not.installed")])),
                (["/usr/bin/notifyutil", "-p", "com.example.ping"], ("/usr/bin/notifyutil", ["notifyutil", "-p", "com.example.ping"]))):
            with self.subTest(arguments=arguments), self.assertRaises(Executed) as raised:
                simctl.dispatch(["spawn", PRO, *arguments])
            self.assertEqual(raised.exception.args, expected)
        self.calls.clear()
        self.assertEqual(simctl.dispatch(["spawn", PRO, "defaults", "write", "-g", "AppleLanguages", "-array", "sv"]), 0)
        self.assertEqual(simctl.dispatch(["spawn", PRO, "defaults", "read", "-g", "AppleLanguages"]), 0)
        shared = "dev.scratch.simulacrum.device." + PRO.lower()
        self.assertEqual(self.calls, [[simctl.DEFAULTS, "write", shared, "AppleLanguages", "-array", "sv"],
                                      [simctl.DEFAULTS, "write", domain, "AppleLanguages", "-array", "sv"],
                                      [simctl.DEFAULTS, "read", shared, "AppleLanguages"]])
        with patch("sys.stdout", io.StringIO()) as output:
            self.assertEqual(simctl.dispatch(["spawn", PRO, "launchctl", "list"]), 0)
        self.assertEqual(output.getvalue(), "PID\tStatus\tLabel\n")
        simctl.dispatch(["shutdown", PRO])
        with self.assertRaises(simctl.Real):
            simctl.dispatch(["spawn", PRO, "log", "show"])

    @unittest.skipUnless(PREVIEW, "this copy of attrapp has no preview")
    def test_openurl_goes_to_the_app_that_declares_the_scheme(self):
        simctl.dispatch(["boot", PRO])
        self.install()
        request = dict(operation="openURL", url="EXAMPLE://a/b?c=1")
        with patch.object(simctl, "running", return_value=dict(pid=7)), patch.object(simctl, "start") as start, \
                patch.object(simctl, "command") as command:
            self.assertEqual(simctl.dispatch(["openurl", "booted", "EXAMPLE://a/b?c=1"]), 0)
        self.assertEqual((start.called, command.call_args.args[2]), (False, request))
        with patch.object(simctl, "running", return_value=None), patch.object(simctl, "start") as start, \
                patch.object(simctl, "command") as command:
            self.assertEqual(simctl.dispatch(["openurl", PRO, "EXAMPLE://a/b?c=1"]), 0)
        self.assertEqual((start.call_args.args[3], command.call_args.args[2]), ([], request))
        self.assertIn("declares the URL scheme `other`", str(self.failure("openurl", PRO, "other://a")))

    @unittest.skipUnless(PREVIEW, "this copy of attrapp has no preview")
    def test_an_installed_app_has_containers_and_goes_with_erase(self):
        simctl.dispatch(["boot", PRO])
        folder = self.install()
        with patch("sys.stdout", io.StringIO()) as output:
            simctl.dispatch(["get_app_container", PRO, "com.example.app", "data"])
            simctl.dispatch(["listapps", PRO])
        self.assertEqual(output.getvalue().splitlines()[0], str(simctl.DEVICES / PRO / "data/com.example.app"))
        self.assertIn('"com.example.app" =', output.getvalue())
        with self.assertRaises(simctl.Real):
            simctl.dispatch(["erase", PRO])
        self.assertFalse(folder.exists())
        self.assertFalse((simctl.DEVICES / PRO / "data").exists())
        self.assertIsNone(simctl.preview(PRO))
        # Its preferences live with the Mac, under the copy's identifier.
        self.assertEqual(self.calls, [[simctl.DEFAULTS, "delete", "dev.scratch.simulacrum.imported.sim-11111111-com-example-app"],
                                      [simctl.DEFAULTS, "delete", "dev.scratch.simulacrum.device." + PRO.lower()]])
        simctl.dispatch(["boot", PRO])
        self.install()
        self.calls.clear()
        self.assertEqual(simctl.dispatch(["uninstall", PRO, "com.example.app"]), 0)
        self.assertEqual(self.calls, [[simctl.DEFAULTS, "delete", "dev.scratch.simulacrum.imported.sim-11111111-com-example-app"]])
        with self.assertRaises(simctl.Real):
            simctl.dispatch(["delete", "Tablet", PRO])
        self.assertFalse((simctl.DEVICES / PRO).exists())

    @unittest.skipUnless(PREVIEW, "this copy of attrapp has no preview")
    def test_list_shows_a_preview_device_as_booted(self):
        simctl.dispatch(["boot", PRO])
        asked, text = self.listed("devices", output=LISTING)
        self.assertEqual(asked, ["devices"])
        self.assertEqual(text, LISTING.replace(f"({PRO}) (Shutdown)", f"({PRO}) (Booted)"))
        asked, text = self.listed("devices", "booted", output=LISTING)
        self.assertEqual(asked, ["devices"])
        self.assertEqual(text.splitlines(), ["== Devices ==", "-- iOS 27.2 --", f"    Work phone ({PRO}) (Booted) ",
                                             f"    Busy phone ({RUNNING}) (Booted) "])
        devices = {"com.apple.CoreSimulator.SimRuntime.iOS-27-2": [dict(udid=PRO, state="Shutdown", dataPath="/a/b"),
                                                                    dict(udid=PAD, state="Shutdown")]}
        asked, text = self.listed("devices", "booted", "-j", output=json.dumps(dict(devices=devices)))
        self.assertEqual(asked, ["devices", "-j"])
        self.assertEqual(json.loads(text)["devices"], {"com.apple.CoreSimulator.SimRuntime.iOS-27-2": [dict(udid=PRO, state="Booted", dataPath="/a/b")]})
        self.assertIn('"dataPath" : "\\/a\\/b"', text)

    @unittest.skipUnless(PREVIEW, "this copy of attrapp has no preview")
    def test_off_means_the_real_simctl_with_the_same_arguments(self):
        arguments = ["--sdk", "iphonesimulator", "simctl", "boot", PRO]
        for choice, real in (("0", True), (None, True), ("1", False)):
            environment = {key: value for key, value in os.environ.items() if key != "ATTRAPP_SIMCTL"}
            environment.update(ATTRAPP_SIMCTL=choice) if choice else None
            with self.subTest(choice=choice), patch.dict(os.environ, environment, clear=True), patch.object(simctl.os, "execv") as execv:
                self.assertEqual(simctl.main(arguments), None if real else 0)
                self.assertEqual(execv.call_args and execv.call_args.args, (simctl.XCRUN, ["xcrun", *arguments]) if real else None)
        self.assertIsNotNone(simctl.preview(PRO))

    def test_unreadable_settings_leave_simctl_alone(self):
        settings.LOCAL.write_text("{")
        environment = {key: value for key, value in os.environ.items() if key != "ATTRAPP_SIMCTL"}
        with patch.dict(os.environ, environment, clear=True), patch.object(simctl.os, "execv") as execv, \
                patch("sys.stderr", io.StringIO()) as errors:
            simctl.main(["simctl", "boot", PRO])
        execv.assert_called_once_with(simctl.XCRUN, ["xcrun", "simctl", "boot", PRO])
        self.assertIn("not valid JSON", errors.getvalue())


class SharedTests(Folders):
    """A device that is served from the shared device: its apps run there, beside those of every other device."""

    def setUp(self):
        super().setUp()
        settings.LOCAL.write_text(json.dumps(dict(simctl=dict(route="shared"))))
        self.simulator(ONE, "Agent one", "iPhone-18-Pro")
        self.simulator(TWO, "Agent two", "iPhone-18-Pro")
        # The Mac's own tools are recorded here, never run; a copy is made the plain way.
        self.calls = []
        patcher = patch.object(simctl.subprocess, "run", side_effect=self.ran)
        patcher.start()
        self.addCleanup(patcher.stop)
        # A folder that is a Simulator build to everything but the look at its Mach-O, which is stood in for.
        self.source = self.root / "builds/Example.app"
        (self.source / "PlugIns/Widget.appex").mkdir(parents=True)
        (self.source / "Example").write_text("the program")
        (self.source / "Info.plist").write_bytes(plistlib.dumps(dict(CFBundleIdentifier="com.example.app", CFBundleExecutable="Example",
                                                                    CFBundleURLTypes=[dict(CFBundleURLSchemes=["Example"])])))

    def ran(self, arguments, **options):
        self.calls.append(arguments)
        if arguments[:2] == ["/bin/cp", "-Rc"]:
            shutil.copytree(arguments[2], arguments[3])
        return subprocess.CompletedProcess(arguments, 0, stdout=b"", stderr=b"")

    def boot(self, *devices):
        for udid in devices:
            self.assertEqual(simctl.dispatch(["boot", udid]), 0)

    def install(self, udid):
        build = lambda source: app_bundle.AppBundle(source, source, source / "Example", "com.example.app", 7, "catalyst", False)
        with patch.object(app_bundle, "detect", side_effect=build), patch("sys.stderr", io.StringIO()) as errors:
            self.assertEqual(simctl.dispatch(["install", udid, str(self.source)]), 0)
        return simctl.installed(udid, "com.example.app"), errors.getvalue()

    def launched(self, *arguments):
        with patch("sys.stdout", io.StringIO()) as output:
            self.assertEqual(simctl.dispatch(["launch", *arguments]), 0)
        return int(output.getvalue().strip().rpartition(": ")[2])

    def test_boot_serves_a_phone_of_the_shared_devices_kind_from_it(self):
        self.boot(ONE)
        state = simctl.preview(ONE)
        # The shared device is not brought up by the boot but by the first command that needs it (agent-experiment-11).
        self.assertEqual((state["route"], state["name"], state["appearance"], self.host.boots), ("shared", "Agent one", "light", []))
        self.assertEqual(self.failure("boot", "Agent one").code, 149)
        self.install(ONE)
        self.assertEqual(self.host.boots, [])
        self.launched(ONE, "com.example.app")
        self.assertEqual(self.host.boots, [(True, True, 2048)])
        # The second device is served by the boot that was made for the first.
        self.boot(TWO)
        self.install(TWO)
        self.launched(TWO, "com.example.app")
        self.assertEqual((len(self.host.boots), [udid for udid, _ in simctl.previews()]), (1, [TWO, ONE]))
        self.assertEqual(simctl.resolve("booted"), TWO)

    def test_what_the_shared_device_cannot_be_goes_to_the_simulator(self):
        self.simulator(PRO, "Work phone", "iPhone-17")
        self.simulator(OLDER, "Older iOS", "iPhone-18-Pro", runtime="com.apple.CoreSimulator.SimRuntime.iOS-26-4")
        self.simulator(HOSTED, shared_device.HOST, "iPhone-18-Pro")
        self.simulator(HOSTED17, shared_device.HOSTS["iPhone 17 Pro"], "iPhone-17-Pro")
        served = "the shared devices are an iPhone 18 Pro and an iPhone 17 Pro with iOS 27.2"
        for udid, message in ((PRO, (f"{served}, and Work phone is not; starting it in the Simulator",)),
                              (OLDER, (f"{served}, and Older iOS is not; starting it in the Simulator",)),
                              # A shared device itself is never served from one.
                              (HOSTED, ()), (HOSTED17, ())):
            with self.subTest(udid=udid), self.assertRaises(simctl.Real) as raised:
                simctl.dispatch(["boot", udid])
            self.assertEqual(raised.exception.args, message)
            # Said only when simctl.sharedNote is on: by default the reason goes into the journal alone.
            self.assertEqual(isinstance(raised.exception, simctl.QuietReal), bool(message))
        self.assertEqual((self.host.boots, simctl.previews()), ([], []))
        settings.LOCAL.write_text(json.dumps(dict(simctl=dict(route="shared", sharedNote=True))))
        with self.assertRaises(simctl.Real) as raised:
            simctl.dispatch(["boot", PRO])
        self.assertNotIsInstance(raised.exception, simctl.QuietReal)

    def test_the_settings_say_what_the_shared_device_is_booted_with(self):
        settings.LOCAL.write_text(json.dumps(dict(simctl=dict(route="shared", sharedStatusBar=False, sharedLog=False, sharedHeavy=512))))
        self.boot(ONE)
        self.install(ONE)
        self.launched(ONE, "com.example.app")
        self.assertEqual(self.host.boots, [(False, False, 512)])
        simctl.dispatch(["shutdown", ONE])
        # One shell can have another limit for an app's weight: the shell of the command that brings the device up.
        with patch.dict(os.environ, dict(ATTRAPP_HEAVY="25")):
            self.boot(ONE)
            self.launched(ONE, "com.example.app")
        self.assertEqual(self.host.boots[1], (False, False, 25))

    def test_each_model_is_served_from_a_shared_device_of_its_own(self):
        self.simulator(PRO, "Work phone", "iPhone-17-Pro")
        self.boot(ONE, PRO)
        self.install(ONE), self.install(PRO)
        one, pro = self.launched(ONE, "com.example.app"), self.launched(PRO, "com.example.app")
        # Each brought up the shared device of its own model, and its app runs there.
        self.assertEqual((self.host.models, self.host.processes[one]["model"], self.host.processes[pro]["model"]),
                         (["iPhone 18 Pro", "iPhone 17 Pro"], "iPhone 18 Pro", "iPhone 17 Pro"))
        shot = self.root / "pro.png"
        with patch("sys.stderr", io.StringIO()):
            self.assertEqual(simctl.dispatch(["io", PRO, "screenshot", str(shot)]), 0)
        self.assertEqual(shot.read_bytes(), f"the picture of {pro}".encode())
        status = simctl.manage("status", self.root / "bin")
        self.assertEqual(sorted((each["model"], each["udid"]) for each in status["sharedDevices"]), [("iPhone 17 Pro", HOSTED17), ("iPhone 18 Pro", HOSTED)])
        # Neither shared device is in a list, and each goes down with the last device of its model.
        listing = "\n".join(["== Devices ==", "-- iOS 27.2 --", f"    Agent one ({ONE}) (Shutdown) ", f"    Work phone ({PRO}) (Shutdown) ",
                             f"    {shared_device.HOST} ({HOSTED}) (Booted) ", f"    {shared_device.HOSTS['iPhone 17 Pro']} ({HOSTED17}) (Booted) ", ""])
        asked, text = self.listed("devices", output=listing)
        self.assertEqual(text.splitlines()[2:], [f"    Agent one ({ONE}) (Booted) ", f"    Work phone ({PRO}) (Booted) "])
        simctl.dispatch(["shutdown", PRO])
        self.assertEqual((self.host.standing_all().keys(), one in self.host.processes), ({"iPhone 18 Pro"}, True))
        simctl.dispatch(["shutdown", ONE])
        self.assertEqual(self.host.standing_all(), {})

    @unittest.skipUnless(PREVIEW, "this copy of attrapp has no preview")
    def test_one_shell_can_choose_the_other_way(self):
        self.simulator(PRO, "Work phone", "iPhone-17-Pro")
        with patch.dict(os.environ, dict(ATTRAPP_ROUTE="preview")):
            self.boot(PRO, ONE)
        self.assertEqual(([simctl.preview(udid).get("route") for udid in (PRO, ONE)], self.host.boots), (["preview", "preview"], []))
        settings.LOCAL.write_text(json.dumps(dict(simctl=dict(route="somewhere"))))
        with self.assertRaisesRegex(ValueError, "simctl.route must be one of preview, shared"):
            simctl.dispatch(["boot", TWO])

    def test_a_shared_device_that_does_not_come_up_fails_the_command_that_needs_it(self):
        self.host.refuses = shared_device.Down("its home-screen process did not come up in 300 s")
        self.boot(ONE)
        self.install(ONE)
        failure = self.failure("launch", ONE, "com.example.app")
        self.assertIn("so Agent one cannot be served from it: its home-screen process did not come up in 300 s", str(failure))
        self.assertIn(f"{simctl.XCRUN} simctl boot {ONE}", str(failure))
        self.assertIn("so Agent one cannot be served from it", str(self.failure("io", ONE, "screenshot", str(self.root / "shot.png"))))
        simctl.dispatch(["shutdown", ONE])
        # A sandboxed shell could not bring it up, but can still reach the Simulator: it is sent there at the boot.
        self.host.refuses = PermissionError(1, "Operation not permitted", "/private/var/tmp")
        with self.assertRaisesRegex(simctl.Real, "may not write /private/var/tmp; starting Agent one in the Simulator"):
            simctl.dispatch(["boot", ONE])
        self.assertIsNone(simctl.preview(ONE))

    def test_the_shared_device_goes_down_with_the_last_device_it_serves(self):
        self.boot(ONE, TWO)
        self.install(ONE)
        self.launched(ONE, "com.example.app")
        self.assertEqual(simctl.dispatch(["shutdown", ONE]), 0)
        self.assertTrue(self.host.up_now and simctl.preview(TWO) and not simctl.preview(ONE))
        self.assertEqual(simctl.dispatch(["shutdown", "booted"]), 0)
        self.assertFalse(self.host.up_now)
        self.boot(ONE)
        self.assertEqual(len(self.host.boots), 1)
        self.launched(ONE, "com.example.app")
        self.assertEqual(len(self.host.boots), 2)
        with self.assertRaises(simctl.Real):
            simctl.dispatch(["shutdown", "all"])
        self.assertFalse(self.host.up_now or simctl.previews())

    def test_a_device_outlives_its_shared_device_but_not_the_mac(self):
        self.boot(ONE)
        self.install(ONE)
        first = self.launched(ONE, "com.example.app")
        self.host.down()                         # shut down by somebody
        # The device is booted still, as one is that has not needed the shared device yet; its app went with it, and the
        # next launch brings the shared device up again.
        self.assertTrue(simctl.preview(ONE))
        self.assertIsNone(simctl.running(ONE, simctl.installed(ONE, "com.example.app")))
        self.assertNotEqual(self.launched(ONE, "com.example.app"), first)
        self.assertEqual(len(self.host.boots), 2)
        # Served before the Mac last started, it is shut down: the shared device went down with the Mac.
        with patch.object(simctl, "booted_at", return_value=time.time() + 1), self.assertRaises(simctl.Real):
            simctl.dispatch(["launch", ONE, "com.example.app"])
        self.assertFalse(json.loads((simctl.DEVICES / ONE / "device.json").read_text())["booted"])

    def test_two_devices_hold_the_same_app_and_run_it_side_by_side(self):
        self.boot(ONE, TWO)
        (first, said), (second, _) = self.install(ONE), self.install(TWO)
        # That its extension does not run is said only with simctl.sharedNote on; the journal has it.
        self.assertEqual(said, "")
        self.assertEqual((first["route"], first["executable"], first["source"]), ("shared", "Example", str(self.source)))
        # The build as it came, in a bundle container of each device's own, with installd's metadata: its path is a
        # device's, as listapps says it (agent fifteen had found the lab through a copy in the lab's folder).
        self.assertEqual(self.calls, [["/bin/cp", "-Rc", str(self.source), first["app"]], ["/bin/cp", "-Rc", str(self.source), second["app"]]])
        self.assertTrue(Path(first["app"]).is_relative_to(simctl.SIMULATORS / ONE / simctl.BUNDLES) and
                        Path(second["app"]).is_relative_to(simctl.SIMULATORS / TWO / simctl.BUNDLES))
        self.assertEqual(plistlib.loads((Path(first["app"]).parent / simctl.CONTAINER_METADATA).read_bytes())["MCMMetadataIdentifier"], "com.example.app")
        # Not one the device has installed itself, until a first boot registers it.
        self.assertEqual(simctl.real_installs(ONE), {})
        self.assertEqual(Path(first["app"], "Example").read_text(), "the program")
        with patch.dict(os.environ, dict(SIMCTL_CHILD_THEME="dark")):
            one = self.launched(ONE, "com.example.app", "--demo")
        other = self.launched(TWO, "com.example.app")
        homes = [simctl.data_container(udid, "com.example.app") for udid in (ONE, TWO)]
        self.assertEqual([home.parent for home in homes], [simctl.SIMULATORS / udid / simctl.CONTAINERS for udid in (ONE, TWO)])
        self.assertEqual(self.host.processes[one], dict(executable=str(Path(first["app"]) / "Example"), arguments=["--demo"],
                                                        home=str(homes[0]), given=dict(THEME="dark"), model="iPhone 18 Pro"))
        self.assertEqual(self.host.processes[other], dict(executable=str(Path(second["app"]) / "Example"), arguments=[],
                                                          home=str(homes[1]), given={}, model="iPhone 18 Pro"))
        # The home-screen process is told an app's appearance before the app is there.
        self.assertEqual(self.host.asked[0], dict(ask="appearance", program=str(Path(first["app"]) / "Example"), style="light"))
        # A launch of an app that runs answers with its process, and brings it to the front.
        self.assertEqual((self.launched(ONE, "com.example.app"), self.host.asked[-1]), (one, dict(ask="front", pid=one)))
        again = self.launched("--terminate-running-process", ONE, "com.example.app")
        self.assertTrue(again != one and one not in self.host.processes and other in self.host.processes)
        self.assertEqual(simctl.dispatch(["terminate", ONE, "com.example.app"]), 0)
        failure = self.failure("terminate", ONE, "com.example.app")
        # In simctl's own words, as the shared device gave them: words that named attrapp sent agents looking.
        self.assertEqual((failure.code, str(failure)), (3, simctl.NOTHING_TO_TERMINATE.format(bundle="com.example.app")))
        self.assertNotIn("attrapp", str(failure))
        self.assertEqual((list(self.host.processes), simctl.installed(ONE, "com.example.app")["pids"]), ([other], [one, again]))
        self.assertEqual(self.failure("launch", ONE, "se.not.installed").code, 4)

    def test_an_apps_data_is_the_devices_own_container_whichever_way_it_runs(self):
        # The container the device made when it was booted for real, xcodebuild's install for one.
        real = simctl.SIMULATORS / ONE / simctl.CONTAINERS / "AAAAAAAA-0000-0000-0000-000000000000"
        (real / "Documents").mkdir(parents=True)
        (real / "Documents/from-the-tests.txt").write_text("written while the device ran for real")
        (real / simctl.CONTAINER_METADATA).write_bytes(plistlib.dumps({"MCMMetadataIdentifier": "com.example.app"}))
        other = simctl.SIMULATORS / ONE / simctl.CONTAINERS / "BBBBBBBB-0000-0000-0000-000000000000"
        other.mkdir(parents=True)
        (other / simctl.CONTAINER_METADATA).write_bytes(plistlib.dumps({"MCMMetadataIdentifier": "com.example.other"}))
        # What a served app had in the lab's own folder before moves into its container.
        earlier = simctl.DEVICES / TWO / "data/com.example.app/Documents/earlier.txt"
        earlier.parent.mkdir(parents=True)
        earlier.write_text("from before")
        self.boot(ONE, TWO)
        self.install(ONE), self.install(TWO)
        self.assertEqual(simctl.data_container(ONE, "com.example.app"), real)
        pid = self.launched(ONE, "com.example.app")
        self.assertEqual(self.host.processes[pid]["home"], str(real))
        made = simctl.data_container(TWO, "com.example.app")
        self.assertEqual(made.parent, simctl.SIMULATORS / TWO / simctl.CONTAINERS)
        metadata = plistlib.loads((made / simctl.CONTAINER_METADATA).read_bytes())
        self.assertEqual((metadata["MCMMetadataIdentifier"], metadata["MCMMetadataContentClass"], metadata["MCMMetadataCreator"]),
                         ("com.example.app", 2, "com.apple.installd"))
        self.assertEqual(((made / "Documents/earlier.txt").read_text(), (simctl.DEVICES / TWO / "data/com.example.app").exists()), ("from before", False))
        # Uninstalled, the app's data goes, as on a device; another app's stays.
        self.assertEqual(simctl.dispatch(["uninstall", ONE, "com.example.app"]), 0)
        self.assertEqual((real.exists(), other.exists(), simctl.data_container(ONE, "com.example.app")), (False, True, None))

    def test_a_device_the_simulator_boots_for_real_is_let_go_at_once(self):
        self.boot(ONE, TWO)
        self.install(ONE), self.install(TWO)
        one, two = self.launched(ONE, "com.example.app"), self.launched(TWO, "com.example.app")
        self.assertTrue(simctl.start_watcher.called)          # with the shared device; the lock keeps one running
        # xcodebuild boots the first device for its tests: its app in the shared device is ended, the second goes on.
        self.simulator(ONE, "Agent one", "iPhone-18-Pro", state=3)
        with patch.object(simctl.time, "sleep", side_effect=lambda seconds: self.simulator(TWO, "Agent two", "iPhone-18-Pro", state=3)):
            self.assertEqual(simctl.watch_served(pause=0), 0)
        # Then the second as well, and the shared device goes down with the last of them.
        self.assertEqual((simctl.preview(ONE), simctl.preview(TWO), one in self.host.processes, two in self.host.processes, self.host.up_now),
                         (None, None, False, False, False))

    def test_a_launch_under_way_when_the_simulator_boots_the_device_leaves_no_app_running(self):
        # xcodebuild boots the device while a launch is starting its app in the shared device: the watcher that lets the
        # device go waits for the launch to write its process down, and then ends it (AUDIT, 10 December).
        self.boot(ONE)
        self.install(ONE)
        start, watcher = self.host.start, []

        def booted_meanwhile(*arguments, **options):
            started = start(*arguments, **options)
            self.simulator(ONE, "Agent one", "iPhone-18-Pro", state=3)
            watcher.append(threading.Thread(target=simctl.previews))
            watcher[0].start()
            watcher[0].join(.3)
            self.assertTrue(watcher[0].is_alive())     # held by the launch's lock until the process is written down
            return started

        with patch.object(self.host, "start", side_effect=booted_meanwhile):
            pid = self.launched(ONE, "com.example.app")
        watcher[0].join(10)
        self.assertEqual((pid in self.host.processes, simctl.preview(ONE), bool(simctl.read_json(simctl.DEVICES / ONE / "device.json")["real"])),
                         (False, None, True))

    def test_a_launch_after_the_simulator_booted_the_device_is_the_simulators(self):
        # Booted for real between the stand-in's look at the device and its lock: the launch starts nothing in the shared
        # device and goes to the real simctl; the device is let go there and then.
        self.boot(ONE)
        self.install(ONE)
        self.launched(ONE, "com.example.app")
        target = simctl.target

        def booted_meanwhile(name):
            found = target(name)
            self.simulator(ONE, "Agent one", "iPhone-18-Pro", state=3)
            return found

        with patch.object(simctl, "target", side_effect=booted_meanwhile), self.assertRaises(simctl.Real):
            simctl.dispatch(["launch", "--terminate-running-process", ONE, "com.example.app"])
        self.assertEqual((self.host.processes, simctl.preview(ONE)), ({}, None))

    def test_a_launch_that_fails_after_its_app_started_ends_the_app(self):
        # The home-screen process does not answer when it is told the started app's appearance: the launch fails, and the
        # app it started, which install.json would never name, is ended (AUDIT, 10 December).
        self.boot(ONE)
        self.install(ONE)
        self.assertEqual(simctl.dispatch(["ui", ONE, "appearance", "dark"]), 0)

        def ask(request, host=None, limit=20):
            if "pid" in request:
                raise OSError("the home-screen process did not answer")
            return {}

        with patch.object(self.host, "ask", side_effect=ask):
            self.assertIn("did not answer", str(self.failure("launch", ONE, "com.example.app")))
        self.assertEqual((self.host.processes, simctl.installed(ONE, "com.example.app").get("pid")), ({}, None))

    def test_a_device_the_simulator_booted_while_nobody_looked_is_served_again(self):
        # Served, and straight after the boot xcodebuild's test in the device of its own, booted and shut down again by
        # xcodebuild while the shared device was down: no watcher ran, and no command saw it run (hybrid-2).
        self.boot(ONE)
        state = json.loads((simctl.DEVICES / ONE / "device.json").read_text())
        simctl.write_json(simctl.DEVICES / ONE / "device.json", dict(state, since=time.time() - 10))
        container = simctl.SIMULATORS / ONE / simctl.BUNDLES / "CCCCCCCC-0000-0000-0000-000000000000"   # what the test installed
        (container / "Example.app").mkdir(parents=True)
        (container / "Example.app" / "Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": "com.example.app", "CFBundleExecutable": "Example"}))
        (container / simctl.CONTAINER_METADATA).write_bytes(plistlib.dumps({"MCMMetadataIdentifier": "com.example.app"}))
        (container / "BundleMetadata.plist").write_bytes(plistlib.dumps({}))
        self.simulator(ONE, "Agent one", "iPhone-18-Pro", used=time.time() - 5)
        # It is served again, still booted, as a Simulator an agent booted is after the test (agent-experiment-15), and
        # the next command that names it has what the test installed.
        self.assertEqual(self.failure("boot", ONE).code, 149)
        with patch("sys.stdout", io.StringIO()):
            simctl.dispatch(["listapps", ONE])
        self.assertTrue(simctl.installed(ONE, "com.example.app")["fromTheDevice"])

    def test_a_device_the_simulator_runs_is_served_again_after_it_unless_it_was_shut_down(self):
        self.boot(ONE)
        self.install(ONE)
        pid = self.launched(ONE, "com.example.app")
        # xcodebuild boots it for its tests: the device is the Simulator's own, and its app in the shared device ends.
        self.booted_by(ONE, "com.apple.dt.xcodebuild")
        self.simulator(ONE, "Agent one", "iPhone-18-Pro", state=3)
        self.assertEqual((simctl.preview(ONE), pid in self.host.processes), (None, False))
        # xcodebuild shuts it down after them: it is served again.
        self.simulator(ONE, "Agent one", "iPhone-18-Pro", used=time.time())
        self.assertTrue(simctl.preview(ONE))
        # Booted by another, Threading's panel through the real simctl, and shut down there: shut down here too.
        self.booted_by(ONE, "com.apple.CoreSimulator.simctl")
        self.simulator(ONE, "Agent one", "iPhone-18-Pro", state=3, used=time.time() + 1)
        self.assertIsNone(simctl.preview(ONE))
        self.simulator(ONE, "Agent one", "iPhone-18-Pro", used=time.time() + 1)
        self.assertIsNone(simctl.preview(ONE))
        self.boot(ONE)
        # A shutdown asked for while the Simulator runs it shuts it down for good.
        self.simulator(ONE, "Agent one", "iPhone-18-Pro", state=3, used=time.time() + 1)
        with self.assertRaises(simctl.Real):
            simctl.dispatch(["shutdown", ONE])
        self.simulator(ONE, "Agent one", "iPhone-18-Pro", used=time.time() + 1)
        self.assertIsNone(simctl.preview(ONE))

    def test_a_command_the_shared_device_cannot_carry_out_makes_the_device_the_simulators_own(self):
        self.boot(ONE, TWO)
        self.install(ONE)
        second, _ = self.install(TWO)
        one, two = self.launched(ONE, "com.example.app"), self.launched(TWO, "com.example.app")
        self.calls.clear()
        # "booted" is the device booted here last; the real simctl is given it by its identifier, since to it the word
        # could mean another booted device.
        with self.assertRaises(simctl.Promoted) as raised:
            simctl.dispatch(["location", "booted", "set", "59.33,18.07"])
        self.assertEqual(raised.exception.simctl, ["location", TWO, "set", "59.33,18.07"])
        # Its app ended in the shared device, the device booted for real, its app installed there and started again.
        staged = str(simctl.DEVICES / TWO / "staging" / "Example.app")
        self.assertEqual(self.calls, [[simctl.XCRUN, "simctl", "bootstatus", TWO, "-b"], ["/bin/cp", "-Rc", second["app"], staged],
                                      [simctl.XCRUN, "simctl", "install", TWO, staged], [simctl.XCRUN, "simctl", "launch", TWO, "com.example.app"]])
        self.assertEqual((simctl.preview(TWO), two in self.host.processes, one in self.host.processes, self.host.up_now), (None, False, True, True))
        # Privacy ends an app on a device too, so it is not started again; the shared device goes down with the last.
        self.calls.clear()
        with self.assertRaises(simctl.Promoted) as raised:
            simctl.dispatch(["privacy", "Agent one", "grant", "contacts", "com.example.app"])
        self.assertEqual(raised.exception.simctl, ["privacy", ONE, "grant", "contacts", "com.example.app"])
        self.assertEqual([call[2] if call[0] == simctl.XCRUN else "cp" for call in self.calls], ["bootstatus", "cp", "install"])
        self.assertFalse(self.host.up_now)

    def test_what_a_promotion_did_not_live_to_do_the_next_command_does(self):
        self.boot(ONE)
        entry, _ = self.install(ONE)
        self.launched(ONE, "com.example.app")
        # The command that promoted the device was ended while the device booted, before its app was installed.
        with patch.object(simctl, "finish_promotion"), self.assertRaises(simctl.Promoted):
            simctl.dispatch(["push", ONE, "com.example.app", "p.json"])
        self.assertEqual(json.loads((simctl.DEVICES / ONE / simctl.PROMOTION).read_text())["apps"], [entry["app"]])
        # Shut down meanwhile, the device is not booted for it; running, the next command for it finishes first.
        self.calls.clear()
        with self.assertRaises(simctl.Real):
            simctl.dispatch(["launch", ONE, "com.example.app"])
        self.assertEqual(self.calls, [])
        self.simulator(ONE, "Agent one", "iPhone-18-Pro", state=3)
        with self.assertRaises(simctl.Real):
            simctl.dispatch(["launch", ONE, "com.example.app"])
        staged = str(simctl.DEVICES / ONE / "staging" / "Example.app")
        self.assertEqual(self.calls, [[simctl.XCRUN, "simctl", "bootstatus", ONE, "-b"], ["/bin/cp", "-Rc", entry["app"], staged],
                                      [simctl.XCRUN, "simctl", "install", ONE, staged], [simctl.XCRUN, "simctl", "launch", ONE, "com.example.app"]])
        self.assertFalse((simctl.DEVICES / ONE / simctl.PROMOTION).exists())
        # A plan that is left when the device is served again goes: the served world has the apps.
        (simctl.DEVICES / ONE / simctl.PROMOTION).write_text(json.dumps(dict(apps=[entry["app"]], front=None)))
        self.simulator(ONE, "Agent one", "iPhone-18-Pro")
        self.boot(ONE)
        self.assertFalse((simctl.DEVICES / ONE / simctl.PROMOTION).exists())

    def test_a_device_that_does_not_boot_for_real_says_what_the_simulator_said(self):
        self.boot(ONE)
        def ran(arguments, **options):
            self.calls.append(arguments)
            failed = "bootstatus" in arguments
            return subprocess.CompletedProcess(arguments, 149 if failed else 0, stdout="", stderr="Unable to boot device in current state: Booted" if failed else "")
        with patch.object(simctl.subprocess, "run", side_effect=ran):
            failure = self.failure("addmedia", ONE, "photo.jpg")
        self.assertEqual((str(failure), failure.code), ("Unable to boot device in current state: Booted", 149))

    def test_apps_the_device_installed_for_real_are_the_served_worlds_too(self):
        # xcodebuild's install while the device ran for real: a bundle container the device's installer wrote.
        container = simctl.SIMULATORS / ONE / simctl.BUNDLES / "CCCCCCCC-0000-0000-0000-000000000000"
        app = container / "Example.app"
        app.mkdir(parents=True)
        (app / "Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": "com.example.app", "CFBundleExecutable": "Example"}))
        (container / simctl.CONTAINER_METADATA).write_bytes(plistlib.dumps({"MCMMetadataIdentifier": "com.example.app"}))
        (container / "BundleMetadata.plist").write_bytes(plistlib.dumps({}))          # installd's: it is registered
        self.boot(ONE)
        entry = simctl.installed(ONE, "com.example.app")
        self.assertEqual((entry["route"], entry["executable"], entry["fromTheDevice"], entry["source"]), ("shared", "Example", True, str(app)))
        # The device's install itself, not a copy of it.
        self.assertEqual(entry["app"], str(app))
        pid = self.launched(ONE, "com.example.app")
        self.assertEqual(self.host.processes[pid]["executable"], str(Path(entry["app"]) / "Example"))
        # Uninstalled here, it is uninstalled in the device itself too, its notification settings with it: the device is
        # booted for real for Apple's uninstall (agent-experiment-15), and the copy here has gone first.
        with self.assertRaises(simctl.Promoted) as raised:
            simctl.dispatch(["uninstall", ONE, "com.example.app"])
        self.assertEqual(raised.exception.simctl, ["uninstall", ONE, "com.example.app"])
        self.assertIsNone(simctl.installed(ONE, "com.example.app"))
        # Served again at its next boot, the app does not come back from the device's older install.
        self.boot(ONE)
        self.assertIsNone(simctl.installed(ONE, "com.example.app"))
        # Installed by the device again after that, it does.
        os.utime(container / simctl.CONTAINER_METADATA, (time.time() + 5, time.time() + 5))
        simctl.dispatch(["shutdown", ONE])
        self.boot(ONE)
        self.assertTrue(simctl.installed(ONE, "com.example.app"))

    def test_installing_again_replaces_the_copy_and_keeps_the_apps_data(self):
        self.boot(ONE)
        first, _ = self.install(ONE)
        pid = self.launched(ONE, "com.example.app")
        kept = simctl.data_container(ONE, "com.example.app") / "Documents/kept.txt"
        kept.write_text("mine")
        second, _ = self.install(ONE)
        self.assertTrue(second["app"] != first["app"] and not Path(first["app"]).exists() and Path(second["app"]).is_dir())
        self.assertEqual((self.host.processes, second["pids"], kept.read_text()), ({}, [pid], "mine"))

    def test_failed_shared_preparation_keeps_the_installed_app_running(self):
        self.boot(ONE)
        previous, _ = self.install(ONE)
        pid = self.launched(ONE, "com.example.app")
        with patch.object(simctl, "served_home", side_effect=OSError("disk full")):
            with self.assertRaisesRegex(simctl.Failure, "disk full"):
                self.install(ONE)
        self.assertEqual(simctl.installed(ONE, "com.example.app")["app"], previous["app"])
        self.assertTrue(Path(previous["app"]).exists())
        self.assertIn(pid, self.host.processes)

    def test_failed_promotion_steps_remain_pending_and_retry_only_unfinished_work(self):
        self.boot(ONE)
        entry, _ = self.install(ONE)
        path = simctl.DEVICES / ONE / simctl.PROMOTION
        for failed in ("bootstatus", "cp", "install", "launch"):
            with self.subTest(step=failed):
                simctl.write_json(path, dict(apps=[entry["app"]], front="com.example.app"))
                called = []

                def run(arguments, **options):
                    step = "cp" if arguments[0] == "/bin/cp" else arguments[2]
                    called.append(step)
                    return subprocess.CompletedProcess(arguments, 7 if step == failed else 0, stdout="", stderr="step failed")

                with patch.object(simctl.subprocess, "run", side_effect=run):
                    with self.assertRaisesRegex(simctl.Failure, "step failed"):
                        simctl.finish_promotion(ONE, boot=True)
                self.assertEqual(called[-1], failed)
                self.assertEqual(simctl.read_json(path)["apps"], [] if failed == "launch" else [entry["app"]])
                called.clear()
                with patch.object(simctl.subprocess, "run", side_effect=lambda arguments, **options:
                                  called.append("cp" if arguments[0] == "/bin/cp" else arguments[2]) or subprocess.CompletedProcess(arguments, 0)):
                    simctl.finish_promotion(ONE, boot=True)
                self.assertEqual(called, ["bootstatus", "launch"] if failed == "launch" else ["bootstatus", "cp", "install", "launch"])
                self.assertFalse(path.exists())

    def test_an_app_that_did_not_start_says_so_and_names_the_simulator(self):
        self.boot(ONE)
        self.install(ONE)
        with patch.object(self.host, "start", side_effect=RuntimeError("no scene of it came onto the screen in 120 s")):
            failure = self.failure("launch", ONE, "com.example.app")
        self.assertEqual(failure.code, 4)
        self.assertIn("did not start in the shared device for Agent one: no scene of it came onto the screen in 120 s", str(failure))
        self.assertIn(f"{simctl.XCRUN} simctl boot {ONE}", str(failure))

    @unittest.skipUnless(PREVIEW, "this copy of attrapp has no preview")
    def test_an_app_that_was_installed_as_a_preview_has_to_be_installed_again(self):
        with patch.dict(os.environ, dict(ATTRAPP_ROUTE="preview")):
            self.boot(ONE)
        folder = simctl.DEVICES / ONE / "apps/com.example.app"
        simctl.write_json(folder / "install.json", dict(bundleIdentifier="com.example.app", app=str(folder / "copy-1/Example.app"), name="Example",
                                                        executable="Example"))
        simctl.dispatch(["shutdown", ONE])
        self.boot(ONE)
        failure = self.failure("launch", ONE, "com.example.app")
        self.assertEqual((failure.code, self.host.processes), (4, {}))
        self.assertIn("was installed on Agent one while that was a preview; install it again", str(failure))

    def test_a_screenshot_is_the_apps_own_picture_whoever_is_in_front(self):
        self.boot(ONE, TWO)
        self.install(ONE), self.install(TWO)
        one, other = self.launched(ONE, "com.example.app"), self.launched(TWO, "com.example.app")
        shots = self.root / "one.png", self.root / "two.png"
        with patch("sys.stderr", io.StringIO()) as errors:
            self.assertEqual(simctl.dispatch(["io", ONE, "screenshot", str(shots[0])]), 0)
            self.assertEqual(simctl.dispatch(["io", "booted", "screenshot", "--type=png", str(shots[1])]), 0)
        self.assertEqual([shot.read_bytes() for shot in shots], [f"the picture of {one}".encode(), f"the picture of {other}".encode()])
        self.assertIn("Wrote screenshot to: " + str(shots[0]), errors.getvalue())
        # Nothing was put in front for it.
        self.assertEqual([request["ask"] for request in self.host.asked], ["appearance", "appearance"])
        simctl.dispatch(["terminate", ONE, "com.example.app"])
        # With none of its apps running, the device's picture is its home screen, as a Simulator's is.
        with patch("sys.stderr", io.StringIO()):
            self.assertEqual(simctl.dispatch(["io", ONE, "screenshot", str(shots[0])]), 0)
        self.assertEqual(shots[0].read_bytes(), b"the home screen")
        # A video the shared device cannot make: the device is booted for real and the command goes on to it.
        with self.assertRaises(simctl.Promoted) as raised:
            simctl.dispatch(["io", ONE, "recordVideo", "a.mov"])
        self.assertEqual(raised.exception.simctl, ["io", ONE, "recordVideo", "a.mov"])

    def test_a_launch_of_an_app_that_runs_brings_it_forward_for_the_screenshot(self):
        # Launch A, launch B, launch A again: A is in front, and the screenshot is A's, as on a device (AUDIT, 10 December).
        self.boot(ONE)
        self.install(ONE)
        other = self.root / "builds/Other.app"
        shutil.copytree(self.source, other)
        (other / "Info.plist").write_bytes(plistlib.dumps(dict(CFBundleIdentifier="com.example.other", CFBundleExecutable="Example")))
        build = lambda source: app_bundle.AppBundle(source, source, source / "Example", "com.example.other", 7, "catalyst", False)
        with patch.object(app_bundle, "detect", side_effect=build), patch("sys.stderr", io.StringIO()):
            self.assertEqual(simctl.dispatch(["install", ONE, str(other)]), 0)
        first = self.launched(ONE, "com.example.app")
        self.launched(ONE, "com.example.other")
        self.assertEqual(self.launched(ONE, "com.example.app"), first)
        shot = self.root / "shot.png"
        with patch("sys.stderr", io.StringIO()):
            self.assertEqual(simctl.dispatch(["io", ONE, "screenshot", str(shot)]), 0)
        self.assertEqual(shot.read_bytes(), f"the picture of {first}".encode())

    def test_appearance_is_each_devices_own(self):
        self.boot(ONE, TWO)
        self.install(ONE), self.install(TWO)
        one, other = self.launched(ONE, "com.example.app"), self.launched(TWO, "com.example.app")
        self.host.asked.clear()
        self.assertEqual(simctl.dispatch(["ui", ONE, "appearance", "dark"]), 0)
        self.assertEqual(self.host.asked, [dict(ask="appearance", pid=one, style="dark")])
        # An app that is started later starts in it, told by its program and then by its process.
        again = self.launched("--terminate-running-process", ONE, "com.example.app")
        program = self.host.processes[again]["executable"]
        self.assertEqual(self.host.asked[-2:], [dict(ask="appearance", program=program, style="dark"), dict(ask="appearance", pid=again, style="dark")])
        with patch("sys.stdout", io.StringIO()) as output:
            simctl.dispatch(["ui", TWO, "appearance"])
            simctl.dispatch(["ui", ONE, "appearance"])
        self.assertEqual(output.getvalue(), "light\ndark\n")
        with self.assertRaises(simctl.Promoted) as raised:
            simctl.dispatch(["ui", ONE, "content_size", "large"])
        self.assertEqual(raised.exception.simctl, ["ui", ONE, "content_size", "large"])

    def test_an_erased_light_device_is_made_light_again(self):
        # An erase empties the device's data, the home-screen job with it, while its list of jobs that are off stays:
        # an almost-empty device booted with no system shell after it (agent-experiment-15). Override on or off.
        self.simulator(PRO, "Work phone", "iPhone-17-Pro", runtime=shared_device.RUNTIME)
        (simctl.DEVICES / PRO).mkdir(parents=True, exist_ok=True)
        (simctl.DEVICES / PRO / "light.json").write_text(json.dumps(dict(level="empty", asked="empty")))
        with patch.object(simctl.light_device, "apply", return_value=dict(level="empty")) as apply:
            for override in ("0", "1"):
                self.calls.clear()
                with self.subTest(override=override), patch.dict(os.environ, dict(ATTRAPP_SIMCTL=override)):
                    self.assertEqual(simctl.main(["simctl", "erase", PRO]), 0)
                    self.assertEqual(self.calls[-1], [simctl.XCRUN, "simctl", "erase", PRO])
            self.assertEqual([call.args for call in apply.call_args_list], [(PRO, "empty"), (PRO, "empty")])
        # A device that is not light goes to the Simulator as before.
        with patch.dict(os.environ, dict(ATTRAPP_SIMCTL="0")), self.assertRaises(Executed):
            simctl.main(["simctl", "erase", ONE])

    def test_erase_all_that_fails_for_a_booted_device_makes_the_erased_ones_light_again(self):
        for udid, state in ((PRO, 1), (ONE, 3)):
            (simctl.DEVICES / udid).mkdir(parents=True, exist_ok=True)
            (simctl.DEVICES / udid / "light.json").write_text(json.dumps(dict(level="empty", asked="empty")))
        self.simulator(PRO, "Work phone", "iPhone-17-Pro")
        self.simulator(ONE, "Agent one", "iPhone-18-Pro", state=3)
        failed = lambda arguments, **options: self.calls.append(arguments) or subprocess.CompletedProcess(arguments, 149)
        with patch.object(simctl.subprocess, "run", side_effect=failed), \
                patch.object(simctl.light_device, "apply", return_value=dict(level="empty")) as apply, \
                patch.dict(os.environ, dict(ATTRAPP_SIMCTL="0")):
            self.assertEqual(simctl.main(["simctl", "erase", "all"]), 149)
        self.assertEqual([call.args for call in apply.call_args_list], [(PRO, "empty")])    # the booted one was not erased

    def test_a_url_goes_to_the_app_that_declares_its_scheme(self):
        self.boot(ONE)
        self.install(ONE)
        # As on a device, an app that is not running is started for the URL.
        self.assertEqual(simctl.dispatch(["openurl", ONE, "EXAMPLE://a/b?c=1"]), 0)
        (pid,) = self.host.processes
        self.assertEqual(self.host.asked[-1], dict(ask="url", pid=pid, url="EXAMPLE://a/b?c=1"))
        self.assertEqual(simctl.dispatch(["openurl", "booted", "example://again"]), 0)
        self.assertEqual((list(self.host.processes), self.host.asked[-1]), ([pid], dict(ask="url", pid=pid, url="example://again")))
        # A URL that none of its apps opens: the shared device has no Safari or system apps, so the device itself is
        # booted for it, and the Simulator says what becomes of it.
        with self.assertRaises(simctl.Promoted) as raised:
            simctl.dispatch(["openurl", ONE, "https://example.com/"])
        self.assertEqual(raised.exception.simctl, ["openurl", ONE, "https://example.com/"])

    def test_spawn_runs_a_tool_in_the_shared_device_with_a_home_of_this_devices(self):
        self.boot(ONE)
        self.install(ONE)
        pid = self.launched(ONE, "com.example.app")
        device = simctl.DEVICES / ONE
        for arguments, expected, home in (
                # An app's preferences are asked for with the app's home, installed or not yet.
                (["defaults", "write", "com.example.app", "greeting", "hello"], ["defaults", "write", "com.example.app", "greeting", "hello"],
                 lambda: simctl.data_container(ONE, "com.example.app")),
                (["defaults", "read", "se.not.installed"], ["defaults", "read", "se.not.installed"], lambda: simctl.data_container(ONE, "se.not.installed")),
                # The device's log is narrowed to this device's apps.
                (["log", "show", "--last", "3m"], ["log", "show", "--last", "3m", "--predicate", f"processID IN {{{pid}}}"], device / "home"),
                (["log", "stream", "--predicate", 'subsystem == "x"', "--level", "debug"],
                 ["log", "stream", "--predicate", '(subsystem == "x") AND process IN {"Example"}', "--level", "debug"], device / "home"),
                # Any other tool that was built for the Simulator runs there as it is.
                (["/builds/test.kexe", "--ktest_filter=A"], ["/builds/test.kexe", "--ktest_filter=A"], device / "home")):
            with self.subTest(arguments=arguments), self.assertRaises(Executed) as raised:
                simctl.dispatch(["spawn", ONE, *arguments])
            self.assertEqual(raised.exception.args, (simctl.XCRUN, ["xcrun", "simctl", "spawn", HOSTED, *expected]))
            home = home() if callable(home) else home
            self.assertEqual([os.environ["SIMCTL_CHILD_" + name] for name in ("HOME", "CFFIXED_USER_HOME", "TMPDIR")], [str(home), str(home), str(home / "tmp")])
        with self.assertRaises(Executed) as raised:
            simctl.dispatch(["spawn", "-w", "-a", "arm64", ONE, "tool"])
        self.assertEqual(raised.exception.args[1], ["xcrun", "simctl", "spawn", "-w", "-a", "arm64", HOSTED, "tool"])
        with patch("sys.stdout", io.StringIO()) as output:
            self.assertEqual(simctl.dispatch(["spawn", ONE, "launchctl", "list"]), 0)
        self.assertEqual(output.getvalue(), f"PID\tStatus\tLabel\n{pid}\t0\tUIKitApplication:com.example.app[0000][rb-legacy]\n")
        # What would reach every device that is served, or says nothing of this one, goes to the device itself,
        # booted for real for it; the shared device is not asked.
        for arguments in (["launchctl", "kickstart", "-k", "system/com.apple.locationd"], ["notifyutil", "-p", "a.name"], ["log", "collect"],
                          ["defaults", "write", "-g", "AppleLanguages", "-array", "sv"], ["defaults", "read"], ["defaults", "find", "word"],
                          ["defaults", "write", "com.apple.Preferences", "k", "v"], ["-w", ONE, "log", "show"]):
            with self.subTest(arguments=arguments):
                if not simctl.preview(ONE):
                    self.boot(ONE)
                self.host.down()
                with self.assertRaises(simctl.Promoted) as raised:
                    simctl.dispatch(["spawn", *([] if arguments[0] == "-w" else [ONE]), *arguments])
                self.assertEqual(raised.exception.simctl, ["spawn", *arguments] if arguments[0] == "-w" else ["spawn", ONE, *arguments])
                self.assertFalse(self.host.up_now)

    def test_a_shared_device_without_its_log_or_bar_hands_them_to_the_device_itself(self):
        with patch.object(self.host, "standing", return_value=dict(udid=HOSTED, name="x", since=1.0, statusBar=False, log=False)):
            for arguments in (["spawn", ONE, "log", "show"], ["status_bar", ONE, "list"]):
                self.boot(ONE)
                with self.subTest(arguments=arguments), self.assertRaises(simctl.Promoted) as raised:
                    simctl.dispatch(arguments)
                self.assertEqual(raised.exception.simctl, arguments)

    def test_the_status_bars_values_are_the_shared_devices(self):
        self.boot(ONE)
        with patch("sys.stderr", io.StringIO()) as errors, self.assertRaises(Executed) as raised:
            simctl.dispatch(["status_bar", ONE, "override", "--time", "9:41"])
        self.assertEqual(raised.exception.args, (simctl.XCRUN, ["xcrun", "simctl", "status_bar", HOSTED, "override", "--time", "9:41"]))
        # That every served device shows them is said only with simctl.sharedNote on, as the route's other words are.
        self.assertEqual(errors.getvalue(), "")
        settings.LOCAL.write_text(json.dumps(dict(simctl=dict(route="shared", sharedNote=True))))
        with patch("sys.stderr", io.StringIO()) as errors, self.assertRaises(Executed):
            simctl.dispatch(["status_bar", ONE, "clear"])
        self.assertIn("every device that is served from it shows them", errors.getvalue())
        with patch("sys.stderr", io.StringIO()) as errors, self.assertRaises(Executed) as raised:
            simctl.dispatch(["status_bar", "Agent one", "list"])
        self.assertEqual((raised.exception.args[1], errors.getvalue()), (["xcrun", "simctl", "status_bar", HOSTED, "list"], ""))

    def test_containers_and_the_list_of_apps_are_the_devices_own(self):
        self.boot(ONE, TWO)
        (first, _), (second, _) = self.install(ONE), self.install(TWO)
        with patch("sys.stdout", io.StringIO()) as output:
            simctl.dispatch(["get_app_container", ONE, "com.example.app"])
            simctl.dispatch(["get_app_container", TWO, "com.example.app", "data"])
            simctl.dispatch(["listapps", ONE])
        lines = output.getvalue().splitlines()
        self.assertEqual(lines[:2], [first["app"], str(simctl.data_container(TWO, "com.example.app"))])
        self.assertIn(f'        DataContainer = "{simctl.data_container(ONE, "com.example.app").as_uri()}";', lines)
        self.assertIn(f'        Path = "{first["app"]}";', lines)
        self.assertEqual(self.failure("get_app_container", ONE, "se.not.installed").code, 2)
        with self.assertRaises(simctl.Promoted) as raised:
            simctl.dispatch(["get_app_container", ONE, "com.example.app", "groups"])
        self.assertEqual(raised.exception.simctl, ["get_app_container", ONE, "com.example.app", "groups"])

    def test_uninstall_and_erase_take_the_apps_preferences_with_them(self):
        self.boot(ONE, TWO)
        self.install(ONE), self.install(TWO)
        self.launched(ONE, "com.example.app")
        homes = [simctl.data_container(udid, "com.example.app") for udid in (ONE, TWO)]
        self.calls.clear()
        self.assertEqual(simctl.dispatch(["uninstall", ONE, "com.example.app"]), 0)
        # The shared device's preferences daemon is told with the app's home; the Mac's defaults is not asked.
        self.assertEqual((self.host.ran, self.calls, self.host.processes), ([(str(homes[0]), "defaults", "delete", "com.example.app")], [], {}))
        self.assertFalse(homes[0].exists() or simctl.installed(ONE, "com.example.app"))
        with self.assertRaises(simctl.Real):
            simctl.dispatch(["erase", TWO])
        self.assertEqual((self.host.ran[1:], self.calls), ([(str(homes[1]), "defaults", "delete", "com.example.app")], []))
        self.assertFalse((simctl.DEVICES / TWO / "apps").exists() or (simctl.DEVICES / TWO / "data").exists() or simctl.preview(TWO))
        self.assertTrue(self.host.up_now)        # the first device is still served
        with self.assertRaises(simctl.Real):
            simctl.dispatch(["delete", ONE])
        self.assertFalse(self.host.up_now or (simctl.DEVICES / ONE).exists())

    def test_list_shows_the_devices_as_booted_and_not_the_shared_device(self):
        self.boot(ONE)
        self.install(ONE)
        self.launched(ONE, "com.example.app")
        listing = "\n".join(["== Devices ==", "-- iOS 27.2 --", f"    Agent one ({ONE}) (Shutdown) ", f"    Agent two ({TWO}) (Shutdown) ",
                             f"    {shared_device.HOST} ({HOSTED}) (Booted) ", ""])
        asked, text = self.listed("devices", output=listing)
        self.assertEqual((asked, text.splitlines()), (["devices"], ["== Devices ==", "-- iOS 27.2 --", f"    Agent one ({ONE}) (Booted) ",
                                                                   f"    Agent two ({TWO}) (Shutdown) "]))
        asked, text = self.listed("devices", "booted", output=listing)
        self.assertEqual((asked, text.splitlines()), (["devices"], ["== Devices ==", "-- iOS 27.2 --", f"    Agent one ({ONE}) (Booted) "]))
        devices = {shared_device.RUNTIME: [dict(udid=ONE, state="Shutdown"), dict(udid=TWO, state="Shutdown"), dict(udid=HOSTED, state="Booted")]}
        asked, text = self.listed("devices", "-j", output=json.dumps(dict(devices=devices)))
        self.assertEqual(json.loads(text)["devices"], {shared_device.RUNTIME: [dict(udid=ONE, state="Booted"), dict(udid=TWO, state="Shutdown")]})
        # With nothing booted here and the shared device down, the list is the Simulator's own.
        simctl.dispatch(["shutdown", ONE])
        with self.assertRaises(simctl.Real):
            simctl.dispatch(["list", "devices"])

    def test_the_labs_own_devices_are_left_out_of_a_list_outside_the_lab(self):
        lab = "77777777-2222-3333-4444-555555555555"
        self.simulator(PRO, "Work phone", "iPhone-18-Pro")
        self.simulator(lab, "SIMULACRUM XCTEST", "iPhone-18-Pro")
        listing = "\n".join(["== Devices ==", "-- iOS 27.2 --", f"    Work phone ({PRO}) (Shutdown) ", f"    SIMULACRUM XCTEST ({lab}) (Shutting Down) ", ""])
        devices = {shared_device.RUNTIME: [dict(udid=PRO, name="Work phone", state="Shutdown"), dict(udid=lab, name="SIMULACRUM XCTEST", state="Shutdown")]}
        with patch.object(simctl.Path, "cwd", return_value=Path("/Users/someone/elsewhere")):
            _, text = self.listed("devices", output=listing)
            self.assertEqual(text.splitlines(), ["== Devices ==", "-- iOS 27.2 --", f"    Work phone ({PRO}) (Shutdown) "])
            _, text = self.listed("devices", "-j", output=json.dumps(dict(devices=devices)))
            self.assertEqual([device["udid"] for device in json.loads(text)["devices"][shared_device.RUNTIME]], [PRO])
            # With the override off as well: the call is looked at, answered, and written down.
            completed = subprocess.CompletedProcess([], 0, stdout=listing)
            with patch.object(simctl.subprocess, "run", return_value=completed), patch("sys.stdout", io.StringIO()) as printed:
                self.assertEqual(simctl.main(["simctl", "list", "devices"]), 0)
            self.assertNotIn("SIMULACRUM", printed.getvalue())
            self.assertEqual((journal.calls()[-1]["answer"], journal.calls()[-1]["hidden"]), ("listed", 1))
            # Asked to show them, the list is the Simulator's own.
            with patch.dict(os.environ, dict(ATTRAPP_SHOW_LAB="1")), self.assertRaises(simctl.Real):
                simctl.dispatch(["list", "devices"])
        # Inside the lab's folder, the same.
        with patch.object(simctl.Path, "cwd", return_value=simctl.ROOT / "scripts"), self.assertRaises(simctl.Real):
            simctl.dispatch(["list", "devices"])

    @unittest.skipUnless(PREVIEW, "this copy of attrapp has no preview")
    def test_the_journal_says_which_way_a_call_was_served(self):
        self.simulator(PRO, "Work phone", "iPhone-17-Pro")
        with patch.dict(os.environ, dict(ATTRAPP_SIMCTL="1")), patch("sys.stderr", io.StringIO()) as errors:
            codes = [simctl.main(["simctl", "boot", ONE])]
            # A push goes to the device itself, booted for real for it, and named by its identifier.
            with self.assertRaises(Executed) as raised:
                simctl.main(["simctl", "push", "Agent one", "com.example.app", "p.json"])
            codes.append(simctl.main(["simctl", "boot", ONE]))
            codes.append(simctl.main(["simctl", "shutdown", ONE]))
            with patch.dict(os.environ, dict(ATTRAPP_ROUTE="preview")):
                codes.append(simctl.main(["simctl", "boot", PRO]))
        self.assertEqual((codes, errors.getvalue()), ([0, 0, 0, 0], ""))
        self.assertEqual(raised.exception.args, (simctl.XCRUN, ["xcrun", "simctl", "push", ONE, "com.example.app", "p.json"]))
        self.assertEqual([(journal.command(call), call["answer"], call["route"], call["device"]) for call in journal.calls()],
                         [("boot", "shared", "shared", ONE), ("push", "promoted", "shared", ONE), ("boot", "shared", "shared", ONE),
                          ("shutdown", "shared", "shared", ONE), ("boot", "preview", "preview", PRO)])

    def test_the_journal_says_which_way_each_device_went_and_why(self):
        self.simulator(PRO, "Work phone", "iPhone-17")             # a model no shared device serves
        with patch.dict(os.environ, dict(ATTRAPP_SIMCTL="1")), patch("sys.stderr", io.StringIO()):
            self.assertEqual(simctl.main(["simctl", "boot", ONE]), 0)
            with self.assertRaises(Executed):
                simctl.main(["simctl", "boot", PRO])
            with self.assertRaises(Executed):
                simctl.main(["simctl", "privacy", ONE, "grant", "contacts", "com.example.app"])
        found = journal.summary(served=list(shared_device.HOSTS))["choices"]
        ways = {device["device"]: (device["way"], device["why"], device["model"], [each["by"] for each in device["promoted"]])
                for device in found["devices"]}
        self.assertEqual(ways, {ONE: ("shared", None, "iPhone 18 Pro", ["privacy"]), PRO: ("simulator", "model", "iPhone 17", [])})
        # What a user could tell agents: which models are served, and what made a device the Simulator's own.
        self.assertIn("iPhone 17 ×1", found["hints"][0]["seen"])
        self.assertIn("Agents asked for an iPhone 18 Pro or an iPhone 17 Pro on iOS 27.2 are served", found["hints"][0]["seen"])
        self.assertIn("privacy ×1", found["hints"][1]["seen"])

    def test_status_names_the_shared_device_and_off_shuts_it_down(self):
        self.boot(ONE)
        status = simctl.manage("status", self.root / "bin")
        self.assertEqual((status["sharedDevice"], [(device["udid"], device["route"]) for device in status["devices"]]), (None, [(ONE, "shared")]))
        self.install(ONE)
        self.launched(ONE, "com.example.app")
        status = simctl.manage("status", self.root / "bin")
        self.assertEqual((status["route"], status["sharedDevice"]["udid"], [(device["udid"], device["route"]) for device in status["devices"]]),
                         ("shared", HOSTED, [(ONE, "shared")]))
        status = simctl.manage("off", self.root / "bin")
        self.assertEqual((status["sharedDevice"], status["devices"], self.host.up_now, status["route"]), (None, [], False, "shared"))


class HomeScreenBuildTests(unittest.TestCase):
    def test_a_build_that_lost_the_race_to_its_place_is_not_left_beside_it(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            (root / "device").mkdir(parents=True)
            (root / "device/homescreen.m").write_text("int main(void) { return 0; }\n")
            built = []

            def build_shell(mine, entitlements):
                mine.mkdir(parents=True)
                (mine / "SpringBoard").write_text("ours")
                place = mine.with_name(mine.name.rsplit(".", 1)[0])  # another call's build gets there first
                place.mkdir()
                (place / "SpringBoard").write_text("theirs")
                built.append(mine)
            tool = types.SimpleNamespace(__file__=str(root / "device/homescreen.m"), display_shapes=lambda: {},
                                         build_shell=build_shell, SHELL_ENTITLEMENTS=(), SHELL_ENTITLEMENT_VALUES={})
            with patch.object(shared_device, "ROOT", root):
                program = shared_device.home_screen(tool)
            self.assertEqual((program.read_text(), built[0].exists()), ("theirs", False))


class HostTests(unittest.TestCase):
    """shared_device itself, with CoreSimulator and the lab's device tool stood in for. Nothing is booted."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.commands, self.switches, self.devices, self.steps, self.answering = [], [], [], ["start", "root window"], True
        # The jobs a runtime defines; CoreSimulator adds its own to a device when that first boots.
        self.jobs = {"com.apple.backboardd": "backboardd", "com.apple.runningboardd": "runningboardd", "com.apple.SpringBoard": "SpringBoard",
                     "com.apple.systemstatusd": "systemstatusd", "com.apple.logd": "logd", "com.apple.securityd": "securityd"}
        tool = types.SimpleNamespace(
            HOME_IDENTIFIER="dev.scratch.simulacrum.homescreen", SHELL_SERVICES=("a.service", "another"), APP_JOBS=("com.apple.backboardd", "com.apple.runningboardd"),
            STATUS_JOBS=("com.apple.CoreSimulator.bridge", "com.apple.systemstatusd"), LOG_JOBS=("com.apple.logd",),
            jobs=lambda udid: {**self.jobs, **({"dev.scratch.simulacrum.homescreen": "homescreen"} if self.job(udid).exists() else {})},
            said=lambda path, *steps: [(step, None) for step in self.steps if not steps or step in steps])
        for name, value in (("STATE", self.root / "devices/shared"), ("SIMULATORS", self.root / "CoreSimulator"), ("BOOTED", self.root / "booted"),
                            ("simctl", self.simctl), ("lab", lambda: tool), ("answers", lambda host, limit=5: self.answering),
                            ("home_screen", lambda tool: self.root / "build/homescreen")):
            patcher = patch.object(shared_device, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def job(self, udid):
        return shared_device.SIMULATORS / udid / "data/Library/LaunchDaemons/dev.scratch.simulacrum.homescreen.plist"

    def test_a_failed_or_cancelled_scene_request_ends_the_unclaimed_processes(self):
        for error in (RuntimeError("socket closed"), OSError("connection failed"), KeyboardInterrupt()):
            with self.subTest(error=type(error).__name__), \
                    patch.object(shared_device.subprocess, "Popen", return_value=types.SimpleNamespace(pid=43)) as spawn, \
                    patch.object(shared_device, "running", return_value=42), patch.object(shared_device, "ask", side_effect=error), \
                    patch.object(shared_device, "end") as end:
                with self.assertRaises(type(error)):
                    shared_device.start(dict(udid=HOSTED), self.root / "Example", [], self.root / "home", {},
                                        self.root / "out", self.root / "err")
                spawn.assert_called_once()
                end.assert_called_once_with(42, 43)

    def test_a_ready_scene_keeps_its_processes_for_the_caller(self):
        with patch.object(shared_device.subprocess, "Popen", return_value=types.SimpleNamespace(pid=43)), \
                patch.object(shared_device, "running", return_value=42), patch.object(shared_device, "ask", return_value=dict(apps=[42])), \
                patch.object(shared_device, "end") as end:
            self.assertEqual(shared_device.start(dict(udid=HOSTED), self.root / "Example", [], self.root / "home", {},
                                                self.root / "out", self.root / "err"), (42, 43))
        end.assert_not_called()

    def state(self, udid, state):
        folder = shared_device.SIMULATORS / udid
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "device.plist").write_bytes(plistlib.dumps(dict(UDID=udid, name=shared_device.HOST, state=state)))
        for device in self.devices:
            device["state"] = "Booted" if state == 3 else "Shutdown"

    def simctl(self, *arguments, limit=300, check=False):
        """CoreSimulator as far as the shared device's coming up asks it."""
        self.commands.append(arguments)
        output = ""
        if arguments[0] == "list":
            output = json.dumps(dict(devices={shared_device.RUNTIME: self.devices}))
        elif arguments[0] == "create":
            self.devices.append(dict(name=arguments[1], udid=HOSTED, state="Shutdown"))
            output = HOSTED + "\n"
        elif arguments[0] == "boot":
            self.switches.append(plistlib.loads((shared_device.BOOTED / f"com.apple.CoreSimulator.SimDevice.{arguments[1]}/disabled.plist").read_bytes()))
            self.jobs["com.apple.CoreSimulator.bridge"] = "CoreSimulatorBridge"
            self.state(arguments[1], 3)
        elif arguments[0] == "shutdown":
            self.state(arguments[1], 1)
        return subprocess.CompletedProcess(arguments, 0, stdout=output, stderr="")

    def test_a_device_that_is_missing_is_made_and_booted_with_little_in_it(self):
        host = shared_device.up()
        self.assertEqual([command[0] for command in self.commands], ["list", "create", "boot", "shutdown", "boot"])
        self.assertEqual(self.commands[1], ("create", shared_device.HOST, shared_device.MODEL, shared_device.RUNTIME))
        # A device that has never booted lacks CoreSimulator's own jobs: once with every job off, then with the few.
        first, second = self.switches
        self.assertTrue(all(first.values()))
        self.assertEqual({label for label, off in second.items() if not off},
                         {"com.apple.backboardd", "com.apple.runningboardd", "com.apple.CoreSimulator.bridge", "com.apple.systemstatusd", "com.apple.logd",
                          "com.apple.securityd", "dev.scratch.simulacrum.homescreen"})
        self.assertTrue(second["com.apple.SpringBoard"])
        job = plistlib.loads(self.job(HOSTED).read_bytes())
        self.assertEqual((job["Program"], job["MachServices"], job["EnvironmentVariables"]),
                         (str(self.root / "build/homescreen"), {"a.service": True, "another": True},
                          dict(HOMESCREEN_CONTROL=host["socket"], HOMESCREEN_HEAVY=str(shared_device.HEAVY))))
        # A socket's path may be 103 characters, counted with the folder CoreSimulator really keeps a booted device's files in.
        self.assertLess(len("/private/var/tmp/" + str(Path(host["socket"]).relative_to(shared_device.BOOTED))), 104)
        self.assertEqual((host["udid"], host["made"], host["statusBar"], host["log"], host["heavy"]), (HOSTED, True, True, True, shared_device.HEAVY))
        self.assertEqual(shared_device.standing(), host)
        # Up already: nothing is asked of CoreSimulator.
        self.commands.clear()
        self.assertEqual((shared_device.up(), self.commands), (host, []))

    def test_the_jobs_for_the_status_bar_and_the_log_can_be_left_out(self):
        shared_device.up(status_bar=False, log=False, heavy=512)
        self.assertEqual({label for label, off in self.switches[-1].items() if not off},
                         {"com.apple.backboardd", "com.apple.runningboardd", "com.apple.securityd", "dev.scratch.simulacrum.homescreen"})
        self.assertEqual(plistlib.loads(self.job(HOSTED).read_bytes())["EnvironmentVariables"]["HOMESCREEN_HEAVY"], "512")

    def test_down_shuts_it_and_takes_the_home_screen_job_out(self):
        host = shared_device.up()
        self.commands.clear()
        shared_device.down()
        self.assertEqual((self.commands, self.job(HOSTED).exists(), shared_device.record(), shared_device.standing()), ([("shutdown", HOSTED)], False, None, None))
        # Booted with no record of it, as a call that was ended in the middle leaves it: looked for, and shut down.
        self.state(HOSTED, 3)
        self.commands.clear()
        shared_device.down()
        self.assertEqual(self.commands, [("list", "devices", "-j"), ("shutdown", HOSTED)])

    def test_a_shared_device_whose_home_screen_does_not_answer_is_booted_anew(self):
        first = shared_device.up()
        self.commands.clear()
        with patch.object(shared_device, "answers", side_effect=[False] + [True] * 9), patch.object(shared_device.time, "sleep"), \
                patch.object(shared_device.time, "monotonic", side_effect=itertools.chain([0, 0], itertools.repeat(40))):
            second = shared_device.up()
        self.assertEqual([command[0] for command in self.commands], ["list", "shutdown", "boot"])
        self.assertEqual((second["udid"], second["made"]), (first["udid"], False))

    def test_a_home_screen_process_that_does_not_stay_up_fails_it(self):
        self.steps = ["start", "start", "start"]
        (shared_device.STATE).mkdir(parents=True)
        with self.assertRaisesRegex(shared_device.Down, "stops and is started again"):
            shared_device.up()
        self.assertEqual((self.commands[-1], shared_device.record(), shared_device.standing()), (("shutdown", HOSTED), None, None))

    def test_a_program_gets_a_home_of_its_own_and_little_of_the_callers_shell(self):
        home = self.root / "home"
        with patch.dict(os.environ, dict(A_SECRET="x", LANG="sv_SE.UTF-8", DEVELOPER_DIR="/Applications/Xcode.app/Contents/Developer")):
            environment = shared_device.environment(home, dict(THEME="dark", HOME="/elsewhere"))
        self.assertEqual({name: value for name, value in environment.items() if name.startswith("SIMCTL_CHILD_")},
                         dict(SIMCTL_CHILD_THEME="dark", SIMCTL_CHILD_HOME=str(home), SIMCTL_CHILD_CFFIXED_USER_HOME=str(home),
                              SIMCTL_CHILD_TMPDIR=str(home / "tmp")))
        self.assertEqual((environment.get("A_SECRET"), environment["LANG"], environment["DEVELOPER_DIR"]),
                         (None, "sv_SE.UTF-8", "/Applications/Xcode.app/Contents/Developer"))
        self.assertTrue(all((home / folder).is_dir() for folder in ("Documents", "Library/Caches", "Library/Preferences", "tmp")))

    def test_a_process_is_known_by_the_program_it_runs_and_ended_by_its_number(self):
        program = shared_device.program_of(os.getpid())
        self.assertTrue(shared_device.runs(os.getpid(), program))
        self.assertFalse(shared_device.runs(os.getpid(), "/bin/ls") or shared_device.runs(None, program) or shared_device.program_of(0))
        self.assertEqual(shared_device.program_of(shared_device.running(program)), program)
        self.assertIsNone(shared_device.running(self.root / "no/such/program"))
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.addCleanup(child.kill)
        shared_device.end(child.pid)
        self.assertEqual(child.wait(10), -15)
        shared_device.end(child.pid)                 # gone already: nothing to do


class LightTests(Folders):
    def setUp(self):
        super().setUp()
        self.simulator(PRO, "Work phone", "iPhone-17-Pro")

    def create(self, made=None, **environment):
        """`simctl create` as the stand-in gets it, with Apple's simctl stood in for: the code, what Apple's was asked, stdout, stderr."""
        made = made or subprocess.CompletedProcess([], 0, stdout=PRO + "\n")
        with patch.object(simctl.subprocess, "run", return_value=made) as run, patch("sys.stdout", io.StringIO()) as said, \
                patch("sys.stderr", io.StringIO()) as noted, patch.dict(os.environ, environment):
            code = simctl.main(["simctl", "create", "Work phone", "iPhone 17 Pro"])
        return code, run.call_args.args[0], said.getvalue(), noted.getvalue()

    def test_create_is_apples_own_while_the_setting_is_off(self):
        with self.assertRaises(Executed) as became:
            simctl.main(["simctl", "create", "Work phone", "iPhone 17 Pro"])
        self.assertEqual(became.exception.args, (simctl.XCRUN, ["xcrun", "simctl", "create", "Work phone", "iPhone 17 Pro"]))
        self.assertFalse(light_device.switches(PRO).exists())

    def test_a_device_made_with_the_setting_on_is_slim_before_it_boots(self):
        settings.LOCAL.write_text(json.dumps(dict(simctl=dict(light="slim"))))
        code, asked, said, noted = self.create()
        self.assertEqual((code, asked, said), (0, [simctl.XCRUN, "simctl", "create", "Work phone", "iPhone 17 Pro"], PRO + "\n"))
        off = plistlib.loads(light_device.switches(PRO).read_bytes())
        self.assertEqual((len(off), all(off.values()), off["com.apple.PosterBoard"]), (168, True, True))
        self.assertNotIn("com.apple.gamed", off)                 # its authors leave it on for XCUITest
        self.assertEqual(noted, "")                              # it passes for a whole one: simctl.lightNote is off
        call = journal.calls()[-1]
        self.assertEqual((call["answer"], call["code"], call["device"], call["light"]), ("light", 0, PRO, "slim"))
        self.assertEqual([(udid, name, record["level"]) for udid, name, record in light_device.listed()], [(PRO, "Work phone", "slim")])
        self.assertEqual(simctl.manage("status", self.root / "bin")["lightDevices"], [dict(udid=PRO, name="Work phone", level="slim")])

    def test_the_line_on_stderr_comes_with_its_setting(self):
        settings.LOCAL.write_text(json.dumps(dict(simctl=dict(light="slim", lightNote=True))))
        code, _, said, noted = self.create()
        self.assertEqual((code, said), (0, PRO + "\n"))
        self.assertRegex(noted, rf"attrapp: {PRO} is a light Simulator device \(slim\): 168 background jobs")
        self.assertIn(f"attrapp light {PRO} off", noted)

    def test_one_shell_can_ask_for_it_and_a_wrong_word_leaves_create_alone(self):
        self.assertEqual(self.create(ATTRAPP_LIGHT="slim")[0], 0)
        self.assertTrue(light_device.switches(PRO).exists())
        with patch.dict(os.environ, ATTRAPP_LIGHT="thin"), patch("sys.stderr", io.StringIO()) as noted, self.assertRaises(Executed):
            simctl.main(["simctl", "create", "Work phone", "iPhone 17 Pro"])
        self.assertIn("simctl.light must be one of off, slim, empty", noted.getvalue())

    def test_a_create_that_fails_is_passed_on_as_it_failed(self):
        code, _, said, noted = self.create(subprocess.CompletedProcess([], 2, stdout=""), ATTRAPP_LIGHT="slim")
        self.assertEqual((code, said, noted), (2, "", ""))
        self.assertEqual(journal.calls()[-1]["code"], 2)

    def test_a_device_that_cannot_be_made_light_is_made_all_the_same(self):
        self.simulator(PRO, "A watch", "Apple-Watch-Series-11", runtime="com.apple.CoreSimulator.SimRuntime.watchOS-27-2")
        code, _, said, noted = self.create(ATTRAPP_LIGHT="slim")
        self.assertEqual((code, said, noted), (0, PRO + "\n", ""))
        settings.LOCAL.write_text(json.dumps(dict(simctl=dict(lightNote=True))))
        code, _, said, noted = self.create(ATTRAPP_LIGHT="slim")
        self.assertEqual((code, said), (0, PRO + "\n"))
        self.assertRegex(noted, r"is a whole Simulator; it could not be made light \(A watch runs watchOS-27-2; only iOS 27.2 has been booted light\)")
        self.assertFalse(light_device.switches(PRO).exists())

    def test_empty_is_for_iphones(self):
        settings.LOCAL.write_text(json.dumps(dict(simctl=dict(lightNote=True, lightKeyboard=False, lightNotifications=False, lightLazy=False,
                                                              lightIdleExit=0))))   # the line says which level it got
        self.simulator(PRO, "Work tablet", "iPad-Pro-13-inch-M5")
        _, _, _, noted = self.create(ATTRAPP_LIGHT="empty")
        self.assertRegex(noted, r"\(slim\): 168 background jobs .* it is not almost empty, which only an iPhone on iOS 27.2 can be")
        lab = types.SimpleNamespace(HOME_IDENTIFIER="dev.home", SHELL_SERVICES=("the.app.services",), ALERT_SERVICE="the.alerts", LAZY_LABEL="lab.lazy.", APP_JOBS=("compositor",), STATUS_JOBS=("bar",),
                                    LOG_JOBS=("log",), jobs=lambda udid: {"compositor": "a", "com.apple.lsd": "lsd", "siri": "b", "dev.home": "homescreen"})
        host = types.SimpleNamespace(lab=lambda: lab, home_screen=lambda tool: Path("/built/homescreen"))
        for model in ("iPhone-18-Pro", "iPhone-17-Pro", "iPhone-17", "iPhone-SE-3rd-generation"):
            self.simulator(PRO, "Work phone", model)
            with patch.object(light_device, "shared_device", host):
                _, _, _, noted = self.create(ATTRAPP_LIGHT="empty")
                self.assertRegex(noted, r"\(empty\): almost nothing of iOS runs in it: 1 jobs are off .* no keyboard")
                self.assertEqual(plistlib.loads(light_device.switches(PRO).read_bytes()), {"compositor": False, "com.apple.lsd": False, "siri": True, "dev.home": False})
                job = plistlib.loads(light_device.home_job(PRO, lab).read_bytes())
                self.assertEqual((job["Program"], job["Label"], list(job["MachServices"])), ("/built/homescreen", "dev.home", ["the.alerts", "the.app.services"]))
                self.assertEqual(simctl.make_light(PRO, "off")["light"], None)
                self.assertFalse(light_device.home_job(PRO, lab).exists() or light_device.switches(PRO).exists())

    def test_an_empty_device_has_the_keyboard_unless_it_is_turned_off(self):
        lab = types.SimpleNamespace(HOME_IDENTIFIER="dev.home", SHELL_SERVICES=("the.app.services",), ALERT_SERVICE="the.alerts", LAZY_LABEL="lab.lazy.", APP_JOBS=(), STATUS_JOBS=(), LOG_JOBS=(),
                                    KEYBOARD_SERVICE="the.keyboard.service", KEYBOARD_JOBS=("keyboard.ui",),
                                    jobs=lambda udid: {"keyboard.ui": "InputUI", "siri": "b", "dev.home": "homescreen"})
        host = types.SimpleNamespace(lab=lambda: lab, home_screen=lambda tool: Path("/built/homescreen"))
        self.simulator(PRO, "Work phone", "iPhone-18-Pro")
        for keyboard, services, off in ((True, ["the.alerts", "the.app.services", "the.keyboard.service"], False), (False, ["the.alerts", "the.app.services"], True)):
            settings.LOCAL.write_text(json.dumps(dict(simctl=dict(lightKeyboard=keyboard, lightNotifications=False, lightLazy=False))))
            with patch.object(light_device, "shared_device", host):
                record = light_device.apply(PRO, "empty")
            job = plistlib.loads(light_device.home_job(PRO, lab).read_bytes())
            self.assertEqual((record["keyboard"], list(job["MachServices"]), job["EnvironmentVariables"].get("HOMESCREEN_KEYBOARD")),
                             (keyboard, services, "1" if keyboard else None))
            self.assertEqual(plistlib.loads(light_device.switches(PRO).read_bytes())["keyboard.ui"], off)
            self.assertIn("typed" if keyboard else "no keyboard", record["said"])
        self.assertNotIn("keyboard", light_device.apply(PRO, "slim"))   # a slim device is SpringBoard's, keyboard and all

    def test_an_empty_device_has_notifications_unless_they_are_turned_off(self):
        lab = types.SimpleNamespace(HOME_IDENTIFIER="dev.home", SHELL_SERVICES=("the.app.services",), ALERT_SERVICE="the.alerts", LAZY_LABEL="lab.lazy.", APP_JOBS=(), STATUS_JOBS=(), LOG_JOBS=(),
                                    NOTIFICATION_SERVICES=("the.bulletin.board", "the.notification.server"), NOTIFICATION_JOBS=("notification.daemon",),
                                    jobs=lambda udid: {"notification.daemon": "usernotificationsd", "siri": "b", "dev.home": "homescreen"})
        host = types.SimpleNamespace(lab=lambda: lab, home_screen=lambda tool: Path("/built/homescreen"))
        self.simulator(PRO, "Work phone", "iPhone-18-Pro")
        for notifications, answer, services, off in ((True, "deny", ["the.alerts", "the.app.services", "the.bulletin.board", "the.notification.server"], False),
                                                     (False, "allow", ["the.alerts", "the.app.services"], True)):
            settings.LOCAL.write_text(json.dumps(dict(simctl=dict(lightKeyboard=False, lightNotifications=notifications, lightNotificationAnswer=answer,
                                                                  lightLazy=False))))
            with patch.object(light_device, "shared_device", host):
                record = light_device.apply(PRO, "empty")
            job = plistlib.loads(light_device.home_job(PRO, lab).read_bytes())
            given = job["EnvironmentVariables"]
            self.assertEqual((record["notifications"], list(job["MachServices"]), given.get("HOMESCREEN_NOTIFICATIONS"), given.get("HOMESCREEN_NOTIFICATION_ANSWER")),
                             (notifications, services, "1" if notifications else None, answer if notifications else None))
            self.assertEqual(plistlib.loads(light_device.switches(PRO).read_bytes())["notification.daemon"], off)
            self.assertIn("answered deny" if notifications else "Notifications do not reach", record["said"])
        self.assertNotIn("notifications", light_device.apply(PRO, "slim"))   # a slim device has SpringBoard's own

    def test_an_empty_device_starts_services_when_asked_and_ends_them_when_idle(self):
        lab = types.SimpleNamespace(HOME_IDENTIFIER="dev.home", SHELL_SERVICES=("the.app.services",), ALERT_SERVICE="the.alerts", LAZY_LABEL="lab.lazy.", APP_JOBS=(), STATUS_JOBS=(), LOG_JOBS=(),
                                    WATCH_LAUNCHER=("watch.launcher",),
                                    on_demand=lambda udid, events, asked: {"accounts": "service"},
                                    lazy_copies=lambda besides: {"lab.lazy.calendars": {"Label": "lab.lazy.calendars", "MachServices": {"calendar.service": True}}},
                                    jobs=lambda udid: {"calendars": "calaccessd", "accounts": "accountsd", "siri": "b", "dev.home": "homescreen",
                                                       **({"lab.lazy.calendars": "calaccessd"} if (light_device.home_job(udid, lab).parent / "lab.lazy.calendars.plist").exists() else {})})
        host = types.SimpleNamespace(lab=lambda: lab, home_screen=lambda tool: Path("/built/homescreen"))
        self.simulator(PRO, "Work phone", "iPhone-18-Pro")
        for lazy, idle, on, ending in ((True, 60, False, "60"), (False, 0, True, None)):
            settings.LOCAL.write_text(json.dumps(dict(simctl=dict(lightKeyboard=False, lightNotifications=False, lightLazy=lazy, lightIdleExit=idle))))
            with patch.object(light_device, "shared_device", host):
                record = light_device.apply(PRO, "empty")
            switched = plistlib.loads(light_device.switches(PRO).read_bytes())
            job = plistlib.loads(light_device.home_job(PRO, lab).read_bytes())
            copy = light_device.home_job(PRO, lab).parent / "lab.lazy.calendars.plist"
            # The runtime's calendars job stays off; its copy, which starts only when asked for, is on.
            self.assertEqual((record["lazy"], record["idleExit"], switched["calendars"], switched["accounts"], switched["siri"], copy.exists()),
                             (lazy, idle, True, on, True, lazy))
            if lazy:
                self.assertEqual((switched["lab.lazy.calendars"], plistlib.loads(copy.read_bytes())["MachServices"]), (False, {"calendar.service": True}))
            self.assertEqual(job["EnvironmentVariables"].get("HOMESCREEN_IDLE_EXIT"), ending)
            self.assertEqual("start when an app asks" in record["said"], lazy)
        settings.LOCAL.write_text(json.dumps(dict(simctl=dict(lightKeyboard=False, lightNotifications=False, lightLazy=True))))
        with patch.object(light_device, "shared_device", host):
            light_device.apply(PRO, "empty")
            self.assertTrue(light_device.remove(PRO))
        self.assertFalse((light_device.home_job(PRO, lab).parent / "lab.lazy.calendars.plist").exists())   # a whole boot finds no copy
        with patch.object(light_device, "shared_device", host):
            self.assertNotIn("lazy", light_device.apply(PRO, "slim"))   # a slim device starts what SpringBoard's does

    def test_an_empty_device_starts_no_watch_companions_unless_the_setting_says(self):
        # nanoregistryd asks for the launcher at boot, which then starts the companions of a watch none has paired (TODO T45)
        lab = types.SimpleNamespace(HOME_IDENTIFIER="dev.home", SHELL_SERVICES=("the.app.services",), ALERT_SERVICE="the.alerts", LAZY_LABEL="lab.lazy.",
                                    APP_JOBS=(), STATUS_JOBS=(), LOG_JOBS=(), WATCH_LAUNCHER=("watch.launcher",),
                                    on_demand=lambda udid, events, asked: {"accounts": "service", "watch.launcher": "service"},
                                    lazy_copies=lambda besides: {}, jobs=lambda udid: {"accounts": "accountsd", "watch.launcher": "nanoregistrylaunchd", "dev.home": "homescreen"})
        host = types.SimpleNamespace(lab=lambda: lab, home_screen=lambda tool: Path("/built/homescreen"))
        self.simulator(PRO, "Work phone", "iPhone-18-Pro")
        for watch, off in ((False, True), (True, False)):
            settings.LOCAL.write_text(json.dumps(dict(simctl=dict(lightKeyboard=False, lightNotifications=False, lightLazy=True, lightWatch=watch))))
            with patch.object(light_device, "shared_device", host):
                record = light_device.apply(PRO, "empty")
            switched = plistlib.loads(light_device.switches(PRO).read_bytes())
            self.assertEqual((record["watch"], switched["watch.launcher"], switched["accounts"]), (watch, off, False))

    def test_an_empty_device_answers_permission_questions_as_the_setting_says(self):
        lab = types.SimpleNamespace(HOME_IDENTIFIER="dev.home", SHELL_SERVICES=("the.app.services",), ALERT_SERVICE="the.alerts", LAZY_LABEL="lab.lazy.", APP_JOBS=(),
                                    STATUS_JOBS=(), LOG_JOBS=(), jobs=lambda udid: {"siri": "b", "dev.home": "homescreen"})
        host = types.SimpleNamespace(lab=lambda: lab, home_screen=lambda tool: Path("/built/homescreen"))
        self.simulator(PRO, "Work phone", "iPhone-18-Pro")
        for answer, said in (("allow", True), ("deny", True), ("ask", False), ("none", False)):
            settings.LOCAL.write_text(json.dumps(dict(simctl=dict(lightKeyboard=False, lightNotifications=False, lightLazy=False, lightIdleExit=0,
                                                                  lightPermissionAnswer=answer))))
            with patch.object(light_device, "shared_device", host):
                record = light_device.apply(PRO, "empty")
            job = plistlib.loads(light_device.home_job(PRO, lab).read_bytes())
            self.assertEqual((record["permissionAnswer"], job["EnvironmentVariables"]["HOMESCREEN_ALERTS"], "the.alerts" in job["MachServices"]), (answer, answer, True))
            self.assertEqual(f"answered {answer}" in record["said"], said)
            self.assertEqual("wait for a tap" in record["said"], not said)
        self.assertNotIn("permissionAnswer", light_device.apply(PRO, "slim"))   # a slim device's SpringBoard shows the questions

    def test_no_question_is_answered_for_the_user_unless_a_mac_says_so(self):
        # Answering a question nobody tapped is a choice a Mac makes in settings.local.json, never the default.
        defaults = json.loads((Path(__file__).resolve().parents[1] / "settings.json").read_text())["simctl"]
        self.assertEqual((defaults["lightPermissionAnswer"], defaults["lightNotificationAnswer"]), ("ask", "ask"))

    def test_a_write_that_fails_half_way_leaves_the_device_whole(self):
        lab = types.SimpleNamespace(HOME_IDENTIFIER="dev.home", SHELL_SERVICES=("the.app.services",), ALERT_SERVICE="the.alerts", LAZY_LABEL="lab.lazy.", APP_JOBS=(),
                                    STATUS_JOBS=(), LOG_JOBS=(), jobs=lambda udid: {"siri": "b", "dev.home": "homescreen"})
        host = types.SimpleNamespace(lab=lambda: lab, home_screen=lambda tool: Path("/built/homescreen"))
        self.simulator(PRO, "Work phone", "iPhone-18-Pro")
        settings.LOCAL.write_text(json.dumps(dict(simctl=dict(light="empty", lightKeyboard=False, lightNotifications=False, lightLazy=False, lightIdleExit=0))))
        somebody = plistlib.dumps({"com.apple.searchd": True})
        light_device.switches(PRO).parent.mkdir(parents=True)
        light_device.switches(PRO).write_bytes(somebody)
        # The record is written last; its write failing leaves the home-screen job and the list written before it.
        with patch.object(light_device, "shared_device", host), patch.object(light_device, "_keep", side_effect=OSError("disk full")):
            with self.assertRaisesRegex(OSError, "disk full"):
                light_device.apply(PRO, "empty")
            self.assertFalse(light_device.home_job(PRO, lab).exists())
            self.assertEqual(light_device.switches(PRO).read_bytes(), somebody)   # the list somebody else made is back
            self.assertIsNone(light_device.state(PRO))
            code, _, said, _ = self.create()
        self.assertEqual((code, said), (0, PRO + "\n"))                          # the device is made, whole
        self.assertFalse(light_device.home_job(PRO, lab).exists())
        call = journal.calls()[-1]
        self.assertEqual((call["light"], call["lightError"]), ("whole", "disk full"))

    def test_an_apply_ended_between_its_writes_is_undone_by_light_off_and_by_the_next_apply(self):
        # A process ended where no except runs, after the list and the job but before the record (review of 10 December):
        # `off` had taken the job away and left SpringBoard off, a device with no home screen of either kind.
        lab = types.SimpleNamespace(HOME_IDENTIFIER="dev.home", SHELL_SERVICES=("the.app.services",), ALERT_SERVICE="the.alerts", LAZY_LABEL="lab.lazy.", APP_JOBS=(),
                                    STATUS_JOBS=(), LOG_JOBS=(), jobs=lambda udid: {"com.apple.springboard": "SpringBoard", "dev.home": "homescreen"})
        host = types.SimpleNamespace(lab=lambda: lab, home_screen=lambda tool: Path("/built/homescreen"))
        self.simulator(PRO, "Work phone", "iPhone-18-Pro")
        settings.LOCAL.write_text(json.dumps(dict(simctl=dict(lightKeyboard=False, lightNotifications=False, lightLazy=False, lightIdleExit=0))))
        switches, job, pending = light_device.switches(PRO), light_device.home_job(PRO, lab), light_device.pending(PRO)

        class Ended(BaseException):
            pass

        def ended_there(udid, record):
            left[:] = [(path, path.read_bytes() if path.exists() else None) for path in (switches, job, pending)]
            raise Ended

        for somebody in (plistlib.dumps({"com.apple.searchd": True}), None):
            for undo in ("off", "apply"):
                switches.unlink(missing_ok=True)
                if somebody is not None:
                    switches.parent.mkdir(parents=True, exist_ok=True)
                    switches.write_bytes(somebody)
                left = []
                with patch.object(light_device, "shared_device", host):
                    with patch.object(light_device, "_keep", side_effect=ended_there), self.assertRaises(Ended):
                        light_device.apply(PRO, "empty")
                    for path, data in left:                    # the files as the ended process left them: its except never ran
                        path.write_bytes(data) if data is not None else path.unlink(missing_ok=True)
                    self.assertTrue(plistlib.loads(switches.read_bytes())["com.apple.springboard"])
                    self.assertTrue(job.exists())
                    self.assertIsNone(light_device.state(PRO))
                    if undo == "off":
                        self.assertEqual(simctl.make_light(PRO, "off")["light"], None)
                    else:
                        self.assertEqual(light_device.apply(PRO, "slim", unless_light=True)["level"], "slim")
                        self.assertTrue(light_device.remove(PRO))
                self.assertEqual(switches.read_bytes() if switches.exists() else None, somebody)
                self.assertFalse(job.exists() or pending.exists())
                self.assertIsNone(light_device.state(PRO))

    def test_light_off_restores_the_original_switches_after_reapplication(self):
        self.simulator(PRO, "Work phone", "iPhone-18-Pro")
        switches = light_device.switches(PRO)
        switches.parent.mkdir(parents=True)
        original = plistlib.dumps({"com.example.own": True, "com.example.enabled": False}, fmt=plistlib.FMT_BINARY)
        switches.write_bytes(original)
        light_device.apply(PRO, "slim")
        light_device.apply(PRO, "slim")
        self.assertNotEqual(switches.read_bytes(), original)
        self.assertTrue(light_device.remove(PRO))
        self.assertEqual(switches.read_bytes(), original)
        self.assertIsNone(light_device.state(PRO))

    def test_one_apply_at_a_time_and_none_over_a_light_device_when_asked(self):
        # The stand-in's create and the recorder can come to one new device at once (review of 9 December).
        self.simulator(PRO, "Work phone", "iPhone-18-Pro")
        done = []
        with light_device.held(PRO):
            other = threading.Thread(target=lambda: done.append(light_device.apply(PRO, "slim")))
            other.start()
            other.join(0.3)
            self.assertTrue(other.is_alive())                  # it waits for the lock
            self.assertIsNone(light_device.state(PRO))
        other.join(10)
        self.assertEqual(done[0]["level"], "slim")
        since = light_device.state(PRO)["since"]
        self.assertIsNone(light_device.apply(PRO, "slim", unless_light=True))
        self.assertEqual(light_device.state(PRO)["since"], since)
        self.assertEqual([path.name for path in light_device.switches(PRO).parent.iterdir() if path.name.endswith(".tmp")], [])

    def test_a_home_job_left_without_a_record_is_taken_away(self):
        lab = types.SimpleNamespace(HOME_IDENTIFIER="dev.home", LAZY_LABEL="lab.lazy.")
        host = types.SimpleNamespace(lab=lambda: lab)
        job = light_device.home_job(PRO, lab)
        job.parent.mkdir(parents=True)
        job.write_bytes(plistlib.dumps({"Label": "dev.home"}))
        (job.parent / "lab.lazy.assetsd.plist").write_bytes(plistlib.dumps({"Label": "lab.lazy.assetsd"}))
        (job.parent / "com.example.other.plist").write_bytes(plistlib.dumps({"Label": "com.example.other"}))
        with patch.object(light_device, "shared_device", host):
            self.assertTrue(light_device.remove(PRO))
            self.assertFalse(light_device.remove(PRO))
        self.assertEqual(sorted(path.name for path in job.parent.iterdir()), ["com.example.other.plist"])

    def test_an_empty_device_keeps_one_app_in_front(self):
        lab = types.SimpleNamespace(HOME_IDENTIFIER="dev.home", SHELL_SERVICES=("the.app.services",), ALERT_SERVICE="the.alerts", LAZY_LABEL="lab.lazy.", APP_JOBS=(),
                                    STATUS_JOBS=(), LOG_JOBS=(), jobs=lambda udid: {"dev.home": "homescreen"})
        host = types.SimpleNamespace(lab=lambda: lab, home_screen=lambda tool: Path("/built/homescreen"))
        self.simulator(PRO, "Work phone", "iPhone-18-Pro")
        settings.LOCAL.write_text(json.dumps(dict(simctl=dict(lightKeyboard=False, lightNotifications=False, lightLazy=False, lightIdleExit=0))))
        with patch.object(light_device, "shared_device", host):
            light_device.apply(PRO, "empty")
        self.assertEqual(plistlib.loads(light_device.home_job(PRO, lab).read_bytes())["EnvironmentVariables"]["HOMESCREEN_ONE_APP"], "1")

    def test_one_device_is_made_light_and_whole_again_by_name_while_it_is_shut_down(self):
        self.assertEqual(simctl.make_light("Work phone")["light"], None)
        made = simctl.make_light("Work phone", "slim")
        self.assertEqual((made["udid"], made["light"], made["jobsOff"]), (PRO, "slim", 168))
        self.simulator(PRO, "Work phone", "iPhone-17-Pro", state=3)
        for level in ("off", "slim"):
            with self.assertRaisesRegex(ValueError, "is not shut down"):
                simctl.make_light(PRO, level)
        self.simulator(PRO, "Work phone", "iPhone-17-Pro")
        self.assertEqual(simctl.make_light(PRO, "off")["light"], None)
        self.assertFalse(light_device.switches(PRO).exists())
        with self.assertRaisesRegex(ValueError, "no one Simulator device"):
            simctl.make_light("No such phone", "slim")

    def test_a_list_that_somebody_else_wrote_is_left_alone(self):
        light_device.switches(PRO).parent.mkdir(parents=True)
        light_device.switches(PRO).write_bytes(plistlib.dumps({"com.apple.searchd": True}))
        self.assertFalse(light_device.remove(PRO))
        self.assertEqual(simctl.make_light(PRO, "off")["light"], None)
        self.assertEqual(plistlib.loads(light_device.switches(PRO).read_bytes()), {"com.apple.searchd": True})

    def test_the_empty_devices_that_are_shut_down_are_given_another_home_screen_process(self):
        # A device's job names the build it was made light with, and an update gives it the new one (TODO T77).
        lab = types.SimpleNamespace(HOME_IDENTIFIER="dev.home", SHELL_SERVICES=("the.app.services",), ALERT_SERVICE="the.alerts", LAZY_LABEL="lab.lazy.", APP_JOBS=(),
                                    STATUS_JOBS=(), LOG_JOBS=(), jobs=lambda udid: {"siri": "b", "dev.home": "homescreen"})
        built = [Path("/built/homescreen-old/SpringBoard")]
        host = types.SimpleNamespace(lab=lambda: lab, home_screen=lambda tool: built[0])
        settings.LOCAL.write_text(json.dumps(dict(simctl=dict(lightKeyboard=False, lightNotifications=False, lightLazy=False, lightIdleExit=0))))
        self.assertEqual(light_device.renew(), dict(home=None, renewed=[], waiting=[], failed=[], said=""))
        self.simulator(RUNNING, "Busy phone", "iPhone-17-Pro")
        self.simulator(PAD, "Work tablet", "iPad-Pro-13-inch-M5")
        with patch.object(light_device, "shared_device", host):
            for udid in (PRO, RUNNING):
                light_device.apply(udid, "empty")
            light_device.apply(PAD, "slim")                            # SpringBoard's own home screen: nothing to give it
            self.assertEqual(light_device.renew(), dict(home=str(built[0]), renewed=[], waiting=[], failed=[], said=""))
            built[0] = Path("/built/homescreen-new/SpringBoard")
            self.simulator(RUNNING, "Busy phone", "iPhone-17-Pro", state=3)
            done = light_device.renew()
            self.assertEqual((done["home"], done["renewed"], done["waiting"], done["failed"]),
                             (str(built[0]), [dict(udid=PRO, name="Work phone")], [dict(udid=RUNNING, name="Busy phone")], []))
            self.assertEqual((light_device.made_with(PRO, lab), light_device.made_with(RUNNING, lab), light_device.state(PRO)["level"]),
                             (str(built[0]), "/built/homescreen-old/SpringBoard", "empty"))
            self.assertRegex(done["said"], rf"^1 light devices have this copy's home-screen process from their next boot: Work phone\. Busy phone keeps "
                                           rf"the home-screen process it has while it is booted; once it is shut down, `attrapp light {RUNNING} empty`")
            self.assertEqual(light_device.renew([PRO])["renewed"], [])     # one that has it is left as it is
            self.simulator(RUNNING, "Busy phone", "iPhone-17-Pro")
            self.assertEqual(light_device.renew([PRO])["renewed"], [])     # and one that was not asked for
            with patch.object(light_device, "apply", side_effect=OSError("disk full")):
                self.assertEqual(light_device.renew()["failed"], [dict(udid=RUNNING, name="Busy phone", error="disk full")])
            self.assertEqual(light_device.renew()["renewed"], [dict(udid=RUNNING, name="Busy phone")])

    def test_the_jobs_coresimulator_wrote_into_a_device_stay_on_when_it_is_made_light_again(self):
        # Written at a device's first boot, they are not in the list it was made light with before it, and are on (TODO T77).
        own = ("com.apple.coredevice.dtpasteboardd", "com.apple.CoreSimulator.bridge")
        lab = types.SimpleNamespace(HOME_IDENTIFIER="dev.home", SHELL_SERVICES=("the.app.services",), ALERT_SERVICE="the.alerts", LAZY_LABEL="lab.lazy.", APP_JOBS=(),
                                    STATUS_JOBS=(), LOG_JOBS=(),
                                    jobs=lambda udid: {"siri": "b", "dev.home": "homescreen",
                                                       **{label: "daemon" for label in own if (light_device.home_job(udid, lab).parent / f"{label}.plist").exists()}})
        host = types.SimpleNamespace(lab=lambda: lab, home_screen=lambda tool: Path("/built/homescreen"))
        settings.LOCAL.write_text(json.dumps(dict(simctl=dict(lightKeyboard=False, lightNotifications=False, lightLazy=False, lightIdleExit=0))))
        with patch.object(light_device, "shared_device", host):
            light_device.apply(PRO, "empty")
            self.assertEqual(plistlib.loads(light_device.switches(PRO).read_bytes()), {"siri": True, "dev.home": False})
            for label in own:                                          # the device's first boot
                (light_device.home_job(PRO, lab).parent / f"{label}.plist").write_bytes(plistlib.dumps({"Label": label, "MachServices": {label: True}}))
            light_device.apply(PRO, "empty")
        self.assertEqual(plistlib.loads(light_device.switches(PRO).read_bytes()),
                         {"siri": True, "dev.home": False, "com.apple.coredevice.dtpasteboardd": False, "com.apple.CoreSimulator.bridge": False})


class JournalTests(Folders):
    def setUp(self):
        super().setUp()
        self.simulator(PRO, "Work phone", "iPhone-17-Pro")
        self.simulator(RUNNING, "Busy phone", "iPhone-17", state=3)

    def call(self, *arguments, override="1", **environment):
        """One call as the stand-in on PATH makes it: what it returned, or the program it went on as."""
        values = {key: value for key, value in os.environ.items() if key != "ATTRAPP_SIMCTL" and not key.startswith("SIMCTL_CHILD_")}
        values.update(environment, **(dict(ATTRAPP_SIMCTL=override) if override else {}))
        with patch.dict(os.environ, values, clear=True), patch("sys.stderr", io.StringIO()):
            try:
                return simctl.main(["simctl", *arguments])
            except Executed as became:
                return became.args

    @unittest.skipUnless(PREVIEW, "this copy of attrapp has no preview")
    def test_every_call_leaves_what_was_asked_and_what_became_of_it(self):
        real = lambda *arguments: (simctl.XCRUN, ["xcrun", "simctl", *arguments])
        self.assertEqual(self.call("list", "devices", override=None), real("list", "devices"))
        self.assertEqual(self.call("boot", PRO), 0)
        self.assertEqual(self.call("push", PRO, "com.example.app", "p.json"), 1)
        self.assertEqual(self.call("launch", PRO, "com.example.app"), 4)
        self.assertEqual(self.call("install", RUNNING, "App.app"), real("install", RUNNING, "App.app"))
        found = journal.calls()
        self.assertEqual([(journal.command(call), call["answer"], call["override"], call.get("code"), call.get("device")) for call in found],
                         [("list", "simulator", False, None, None), ("boot", "preview", True, 0, PRO), ("push", "unsupported", True, 1, PRO),
                          ("launch", "failed", True, 4, PRO), ("install", "simulator", True, None, None)])
        self.assertEqual((found[0]["asked"], found[0]["pid"], found[0]["folder"]), (["simctl", "list", "devices"], os.getpid(), os.getcwd()))
        self.assertEqual(found[0]["by"][0]["pid"], os.getppid())
        self.assertIn("needs the Simulator", found[2]["said"])
        self.assertIn("is not installed", found[3]["said"])
        self.assertEqual([journal.command(dict(asked=asked)) for asked in (["--sdk", "iphonesimulator", "simctl", "--set", "other", "boot", PRO],
                                                                         ["simctl", "-h"], ["simctl"])], ["boot", "(none)", "(none)"])

    @unittest.skipUnless(PREVIEW, "this copy of attrapp has no preview")
    def test_a_call_that_goes_on_as_a_tool_of_the_macs_says_which(self):
        self.call("boot", PRO)
        self.assertEqual(self.call("spawn", PRO, "notifyutil", "-p", "a name"), ("/usr/bin/notifyutil", ["notifyutil", "-p", "a name"]))
        rows = [json.loads(line) for line in (self.root / "journal" / journal.NAME).read_text().splitlines()]
        # Here execv raises where a real one never returns, and the stand-in writes that down as a fault of
        # its own; the line before it is the last one a real call leaves.
        self.assertEqual([(row["answer"], row.get("said"), row.get("device")) for row in rows if "answer" in row][:2],
                         [("preview", None, PRO), ("tool", "/usr/bin/notifyutil -p 'a name'", PRO)])

    def test_values_of_the_environment_stay_out_of_it(self):
        self.call("boot", PRO, SIMCTL_CHILD_API_TOKEN="hemligt", CLAUDE_CODE_SESSION_ID="0123-session", ANOTHER_TOKEN="hemligare")
        call = journal.calls()[0]
        self.assertEqual((call["environment"], call["session"]["CLAUDE_CODE_SESSION_ID"]), (["SIMCTL_CHILD_API_TOKEN"], "0123-session"))
        self.assertNotIn("hemlig", (self.root / "journal" / journal.NAME).read_text())
        self.assertRegex(journal.who(call), r" 0123-ses in ")

    @unittest.skipUnless(PREVIEW, "this copy of attrapp has no preview")
    def test_a_journal_that_cannot_be_written_changes_nothing(self):
        (self.root / "taken").write_text("")
        # The first place is no folder: the next one takes the lines, as for a sandboxed shell.
        with patch.object(journal, "PLACES", [self.root / "taken/journal", self.root / "second"]):
            self.assertEqual(self.call("boot", PRO), 0)
            self.assertEqual([call["answer"] for call in journal.calls()], ["preview"])
        self.assertTrue((self.root / "second" / journal.NAME).exists())
        with patch.object(journal, "PLACES", [self.root / "taken/journal"]), patch.object(journal, "PLACE", None):
            self.assertEqual(self.call("shutdown", PRO), 0)
            self.assertEqual(journal.calls(), [])
        self.assertIsNone(simctl.preview(PRO))

    @unittest.skipUnless(PREVIEW, "this copy of attrapp has no preview")
    def test_switched_off_it_leaves_nothing(self):
        settings.LOCAL.write_text(json.dumps(dict(simctl=dict(journal=False))))
        self.assertEqual(self.call("boot", PRO), 0)
        self.assertFalse((self.root / "journal").exists())

    def test_a_fault_of_the_stand_ins_own_is_written_down_and_raised(self):
        with patch.object(simctl, "dispatch", side_effect=KeyError("run")), self.assertRaises(KeyError):
            self.call("launch", PRO, "com.example.app")
        self.assertEqual([(call["answer"], call["said"]) for call in journal.calls()], [("crashed", "KeyError('run')")])

    def test_a_full_file_is_put_aside_and_the_oldest_goes(self):
        # Every first line of a call is longer than this, so each one fills a file.
        with patch.object(journal, "LIMIT", 200), patch.object(journal, "KEPT", 2):
            for _ in range(8):
                self.call("list", override=None)
        self.assertEqual(sorted(path.name for path in (self.root / "journal").glob(journal.NAME + "*")),
                         [journal.NAME, journal.NAME + ".1", journal.NAME + ".2"])
        with patch.object(journal, "KEPT", 2):
            found = journal.calls()
        self.assertTrue(0 < len(found) < 8)
        self.assertEqual(found[-1]["answer"], "simulator")

    def test_a_line_that_was_cut_short_is_passed_over(self):
        self.call("boot", PRO)
        with (self.root / "journal" / journal.NAME).open("a") as file:
            file.write('{"call": "half", "asked": ["simctl", "li')
        self.assertEqual([journal.command(call) for call in journal.calls()], ["boot"])

    def test_lines_from_a_sandboxed_shell_are_read_too(self):
        with patch.object(journal, "PLACES", [self.root / "sandboxes/claude-501/attrapp-journal"]):
            self.call("boot", PRO)
        self.assertFalse((self.root / "journal").exists())
        self.assertEqual([journal.command(call) for call in journal.calls()], ["boot"])
        self.assertEqual(list(journal.summary()["journal"]["files"]), [str(self.root / "sandboxes/claude-501/attrapp-journal" / journal.NAME)])

    @unittest.skipUnless(PREVIEW, "this copy of attrapp has no preview")
    def test_the_summary_counts_by_command_answer_and_caller(self):
        for arguments, override in ((("list", "devices"), None), (("list", "-j"), None), (("boot", PRO), "1"), (("push", PRO, "a", "b"), "1")):
            self.call(*arguments, override=override, CLAUDE_CODE_SESSION_ID="0123-session", AI_AGENT="an-agent")
        first, second = journal.calls()[:2]
        # What the processes that stay behind would have written: one list ended well, the other was ended.
        journal.write(dict(call=first["call"], ended=True, code=0, seconds=1.5, time=journal.now()))
        journal.write(dict(call=second["call"], ended=True, signal=15, seconds=30.0, time=journal.now()))
        summary = journal.summary(1, last=3)
        self.assertEqual((summary["calls"], summary["answers"]), (4, dict(simulator=2, preview=1, unsupported=1)))
        self.assertEqual(summary["commands"][0], dict(command="list", calls=2, answers=dict(simulator=2), notWell=1, typicalSeconds=15.75,
                                                      longestSeconds=30.0))
        self.assertEqual([entry["command"] for entry in summary["commands"]], ["list", "boot", "push"])
        self.assertEqual(summary["callers"], [dict(who="an-agent 0123-ses in " + os.getcwd().replace(str(Path.home()), "~", 1), calls=4)])
        self.assertEqual(len(summary["latest"]), 3)
        self.assertRegex(summary["notWell"][0], r"^\d\d-\d\d \d\d:\d\d:\d\d  list -j  ->  simulator, signal 15 after 30.0 s  \[an-agent 0123-ses in ")
        self.assertRegex(summary["notWell"][1], r"  push .*  ->  unsupported, exit 1 after [\d.e-]+ s: attrapp: `simctl push` needs the Simulator")
        self.assertEqual(journal.summary(1)["journal"]["on"], True)

    def test_coresimulators_own_log_says_what_went_around(self):
        self.call("list", "devices", override=None)
        self.call("boot", PRO)
        handed, answered = journal.calls()
        line = lambda moment, text: time.strftime("%b %e %H:%M:%S", time.localtime(moment)) + f" A-Mac CoreSimulatorService[77] <Debug>: {text}\n"
        log = self.root / "CoreSimulator.log"
        log.write_text(
            line(handed["at"] - 7200, "Client connected: simctl[11]")
            # Nobody's call here: a simctl that took a picture of one device, and one that shut another down.
            + line(handed["at"] - 600, "Client connected: simctl[12]")
            + line(handed["at"] - 600, f"Received request for device {RUNNING} from peer simctl[12]: device_io_enumerate_ports")
            + line(handed["at"] - 400, "Client connected: simctl[14]")
            + line(handed["at"] - 400, f"Received request for device {PRO} from peer simctl[14]: device_shutdown")
            # xcodebuild boots the device for its tests itself, and connects more than once.
            + line(handed["at"] - 500, "Client connected: xcodebuild[13]") * 2
            + line(handed["at"] - 500, f"Received request for device {RUNNING} from peer xcodebuild[13]: device_boot")
            # The call that went on as Apple's simctl, and a simctl that the stand-in ran for a call it answered itself.
            + line(handed["at"], f"Client connected: simctl[{os.getpid()}]")
            + line(answered["at"], "Client connected: simctl[15]")
            + "a line of another kind\n"
            + "Okt 44 25:00:00 A-Mac CoreSimulatorService[77] <Debug>: Client connected: simctl[16]\n")
        with patch.object(journal, "CORE_SIMULATOR", log), patch.object(journal, "SIMULATORS", simctl.SIMULATORS):
            found = journal.around(1)
            self.assertEqual((found["log"], found["programs"]), (str(log), dict(simctl=4, xcodebuild=1)))
            self.assertRegex(found["since"], r"^\d\d-\d\d \d\d:\d\d$")
            self.assertEqual(found["simctl"], dict(connected=4, throughTheStandIn=2, around=2, aroundFor={"Busy phone": 1, "Work phone": 1}))
            self.assertEqual((found["boots"], found["shutdowns"]), (dict(xcodebuild=1), {"simctl around it": 1}))
            # A stand-in that went onto PATH five minutes ago: what came before went around by necessity.
            self.assertEqual(journal.around(1, time.time() - 300)["simctl"], dict(connected=2, throughTheStandIn=2, around=0, aroundFor={}))
        with patch.object(journal, "CORE_SIMULATOR", self.root / "none.log"):
            self.assertIsNone(journal.around(1))

    def test_the_process_left_behind_writes_how_the_program_ended(self):
        # A call as the stand-in makes it, in a process of its own, which then becomes a shell that ends in the way asked for.
        script = ("import os, sys\nsys.path.insert(0, sys.argv[1])\nimport journal\nfrom pathlib import Path\n"
                  "journal.PLACES, journal.on = [Path(sys.argv[2])], lambda: True\n"
                  "journal.asked(['simctl', 'help'])\njournal.handed_on('simulator')\nos.execv('/bin/sh', ['sh', '-c', sys.argv[3]])\n")
        for number, (ending, expected) in enumerate((("exit 7", dict(code=7)), ("kill -TERM $$", dict(signal=15)))):
            folder = self.root / f"watched-{number}"
            subprocess.run([sys.executable, "-c", script, str(Path(simctl.__file__).parent), str(folder), ending], capture_output=True, timeout=120)
            deadline = time.monotonic() + 60
            while True:
                with patch.object(journal, "PLACES", [folder]):
                    found = journal.calls()
                if found and "ended" in found[0] or time.monotonic() > deadline:
                    break
                time.sleep(.05)
            with self.subTest(ending=ending):
                self.assertEqual({key: found[0].get(key) for key in ("answer", "ended", "code", "signal")},
                                 dict(dict(answer="simulator", ended=True, code=None, signal=None), **expected))
                self.assertGreaterEqual(found[0]["lasted"], found[0]["seconds"])


if __name__ == "__main__":
    unittest.main()
