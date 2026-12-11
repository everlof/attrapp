"""`xcrun simctl` for devices that are served here: boot, install, launch and screenshot without starting a Simulator.

With simctl.override on, `simctl boot` marks a shut down iPhone as booted here instead of starting it.
What serves it is simctl.route. As a preview, install, launch, terminate, io screenshot, openurl and a few
more act on a preview of the app in a Mac process, and spawn runs the Mac's own log, defaults and
notifyutil for it. As a device of the shared kind, its apps run unchanged in the lab's one booted device
beside those of every other such device, each from a folder and with a home of its own, and a screenshot
is that app's own picture (shared_device.py). A device the Simulator has really booted, and every
command not handled here, goes to the real simctl unchanged.

Override on or off, every call that arrives here is written down with what became of it: journal.py.
"""
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import secrets
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid

import journal
import light_device
import settings
import shared_device

ROOT = settings.ROOT
XCRUN = "/usr/bin/xcrun"
DEVICES = ROOT / "devices"
SIMULATORS = Path.home() / "Library/Developer/CoreSimulator/Devices"
STAND_IN = Path.home() / ".local/bin"
MARK = "# attrapp stand-in for xcrun"
UDID = r"[0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}"
BUNDLE = r"[A-Za-z0-9][A-Za-z0-9._-]*"
# The models src/DeviceProfiles.m can draw.
PROFILES = ("iPhone 18 Pro", "iPhone 18 Pro Max", "iPhone 17 Pro", "iPhone 17 Pro Max", "iPhone 17", "iPhone 17e")
# These act on the Simulator's own record of a device, or on none.
PASSED = {"create", "clone", "rename", "upgrade", "help", "pair", "unpair", "pair_activate", "runtime", "diagnose"}
IMAGES = {"png": "png", "jpg": "jpeg", "jpeg": "jpeg", "tif": "tiff", "tiff": "tiff", "bmp": "bmp", "gif": "gif"}
DEFAULTS, GLOBAL = "/usr/bin/defaults", ("-g", "-globalDomain", "NSGlobalDomain")
DEFAULTS_VERBS = ("read", "read-type", "write", "rename", "delete", "export", "import")
# What `boot` makes of a shut down iPhone: a preview, or a device served from the lab's shared device.
ROUTES = ("preview", "shared")
PREVIEW = (Path(__file__).resolve().parent / "preview_session.py").exists()   # attrapp's public copy has none
SERVED = "preview"                                   # which of them answered the call this process handles; the journal says it


class Real(Exception):
    """Run the real simctl with the arguments as given; an optional message says why."""


class QuietReal(Real):
    """As Real, with the reason written into the journal and not said: the shared route hands a device it does not
    serve on to the Simulator without a word unless simctl.sharedNote is on (since 6 December:
    the word had sent an agent to read the stand-in, agent-experiment-10)."""


class Promoted(QuietReal):
    """A command for a device served from the shared device that the shared device cannot carry out: the device was
    booted for real (promote), and the command goes on to the real simctl with the device named by its identifier."""

    def __init__(self, said, simctl):
        super().__init__(said)
        self.simctl = simctl


class Failure(Exception):
    def __init__(self, message, code=1):
        super().__init__(message)
        self.code = code


class Unsupported(Failure):
    """A command that a device served here cannot be given; the message names the way to the Simulator."""


def enabled():
    choice = os.environ.get("ATTRAPP_SIMCTL")
    return choice == "1" if choice in ("0", "1") else bool(settings.value("simctl.override"))


def route():
    """What `boot` makes of a device: simctl.route, or ATTRAPP_ROUTE for one command or one shell."""
    choice = os.environ.get("ATTRAPP_ROUTE") or settings.value("simctl.route")
    if choice not in ROUTES:
        raise ValueError(f"simctl.route must be one of {', '.join(ROUTES)}; it is {choice}")
    if choice == "preview" and not PREVIEW:
        raise ValueError("simctl.route is preview, and this copy of attrapp has no preview: shared is the route it has")
    return choice


def light():
    """What `create` makes of a new device: simctl.light, or ATTRAPP_LIGHT for one command or one shell."""
    choice = os.environ.get("ATTRAPP_LIGHT") or settings.value("simctl.light")
    if choice not in ("off", *light_device.LEVELS):
        raise ValueError(f"simctl.light must be one of off, {', '.join(light_device.LEVELS)}; it is {choice}")
    return choice


def shared(state):
    return state.get("route") == "shared"


def served_model(udid):
    """The model of a device served from a shared device, which names the shared device that serves it."""
    return (read_json(DEVICES / udid / "device.json") or {}).get("profile") or profile(simulator(udid) or {}) or shared_device.MODEL


def shared_host(udid):
    """The record of the shared device of this device's model, for a command of a device served from it that has to
    reach it. It is brought up here when it is down, by the first such command: a served boot leaves it down, since an
    agent that boots its device just before xcodebuild boots it for real had brought it up for nothing
    (agent-experiment-11). How long that took goes into the journal."""
    model = served_model(udid)
    standing = shared_device.standing(model)
    if not standing:
        began = time.monotonic()
        with shared_device.locked(model):
            bring_up(udid, simulator(udid) or {}, model)
        standing = shared_device.standing(model)
        journal.note(sharedUp=model, sharedUpSeconds=round(time.monotonic() - began, 1))
    if not standing:
        raise Failure("attrapp: the shared device is not up after it was brought up; shut the device down with simctl and boot it again")
    return standing


def read_json(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def write_json(path, value):
    """The file whole or not at all, through a temporary file of this writer's own: the watcher of the shared route and a
    command can write one device's record at the same moment, and with one name between them one lost its file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w") as file:
            file.write(json.dumps(value, indent=2) + "\n")
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


@contextmanager
def locked(udid):
    """One install, launch or shutdown at a time for a device; they replace each other's files."""
    (DEVICES / udid).mkdir(parents=True, exist_ok=True)
    with (DEVICES / udid / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def simulator(udid):
    """CoreSimulator's own record of a device: name, deviceType and state, where 1 is shut down."""
    try:
        record = plistlib.loads((SIMULATORS / udid / "device.plist").read_bytes())
    except (OSError, ValueError):
        return None
    return None if record.get("isDeleted") else record


def profile(record):
    return record.get("deviceType", "").rsplit(".", 1)[-1].replace("-", " ")


def preview(udid, let_go=True):
    """This device's record while it is booted here, as a preview or out of the shared device; else None.

    A device that the Simulator has booted for real meanwhile, or that is gone, is let go (let_go_of) under the device's
    lock. Without let_go, for a caller that holds a shared device's lock, which is taken after a device's and never
    before, such a device is only found not to be served; the next command or the watcher lets it go."""
    state = read_json(DEVICES / udid / "device.json")
    if not state or not state.get("booted"):
        return None
    record = simulator(udid)
    if not record or record.get("state") != 1:
        if let_go and (not record or not shared(state) or not state.get("real")):
            with locked(udid):
                still_served(udid)
        return None
    if shared(state) and state.get("since", 0) < booted_at():
        # Served before the Mac last started: the shared device went down with it, and this device's apps too.
        close(udid, state)
        return None
    if shared(state) and (state.get("real") or booted_for_real(record) > state.get("realSince", state.get("since", 0))):
        # Shut down again by the Simulator, also when nothing saw it run. Booted by xcodebuild for a test, it is served
        # again, with what it installed while it ran (take_real_installs, the next command that names it). Booted by
        # another, Threading's panel or the real simctl, which shut it down again, it is shut down here too
        # (threading-1). Who it was, if the log has already turned over, is taken to be xcodebuild.
        by = state.get("realBy") if state.get("real") else booted_by(udid)
        if by and "xcodebuild" not in by:
            close(udid, state)
            return None
        state = {key: value for key, value in state.items() if key not in ("real", "realBy")}
        state.update(realSince=booted_for_real(record) or time.time(), take=True)
        write_json(DEVICES / udid / "device.json", state)
    return state


def still_served(udid):
    """Inside the device's lock: the device's record while it is served here, else None, the device let go first if the
    Simulator has booted it for real meanwhile or it is gone. An install or a launch holds the lock until its app is
    written down, and checks with this under it: preview() asked before the lock, and a launch that went on into the
    shared device after xcodebuild had booted the device left its app running beside the real device, in the data
    container the device's install takes over. preview() lets go under the same lock, so it ends that app too."""
    state = read_json(DEVICES / udid / "device.json")
    if not state or not state.get("booted"):
        return None
    record = simulator(udid)
    if not record or (record.get("state") != 1 and not shared(state)):
        # The Simulator has started this preview since, or the device is gone: it is no longer kept here.
        close(udid, state)
        return None
    if record.get("state") != 1:
        # Booted for real meanwhile, by xcodebuild for its tests (the hybrid): its apps in the shared device end, so that
        # none writes into the data container the device's install takes over, and it is the Simulator's own until the
        # Simulator shuts it down again. Then it is served again, as booted as its agent left it: a Simulator that an
        # agent booted is still booted after xcodebuild's tests, and an uninstall between two test runs had failed
        # on a device that was shut down (agent-experiment-15).
        if not state.get("real"):
            for entry in apps(udid):
                stop(udid, entry)
            write_json(DEVICES / udid / "device.json", dict(state, real=time.time(), realBy=booted_by(udid)))
        return None
    # Booted for real and shut down again since preview() looked: preview() decides whether it is served again.
    return None if state.get("real") else state


CORESIMULATOR_LOG = Path.home() / "Library/Logs/CoreSimulator/CoreSimulator.log"


def booted_by(udid):
    """Which program last asked CoreSimulator to boot the device, by CoreSimulator's own log, which names it: such as
    com.apple.dt.xcodebuild for a test, com.apple.CoreSimulator.simctl for the real simctl, Threading's panel among its
    callers. None when the log, which is short and turned over, no longer has it."""
    try:
        with CORESIMULATOR_LOG.open("rb") as log:
            log.seek(max(0, log.seek(0, 2) - 4_000_000))
            text = log.read().decode(errors="replace")
    except OSError:
        return None
    found = re.findall(r" ([\w.\-]+)\[\d+\] <\w+>: Boot requested: [^\n]*\(" + re.escape(udid), text)
    found = [name for name in found if name != "CoreSimulatorService"]
    return found[-1] if found else None


def booted_for_real(record):
    """When CoreSimulator last booted the device: its record's lastUsedAt, which a boot sets and a served one does not."""
    used = record.get("lastUsedAt")
    return used.replace(tzinfo=timezone.utc).timestamp() if isinstance(used, datetime) else 0


def booted_at():
    """When the Mac last started, near enough: the wall clock less the time it has been up, sleep included."""
    return time.time() - time.clock_gettime(time.CLOCK_MONOTONIC)


def previews(let_go=True):
    """The devices that are booted here, of either kind, the one booted last first."""
    found = [(path.parent.name, preview(path.parent.name, let_go)) for path in DEVICES.glob("*/device.json")]
    return sorted((item for item in found if item[1]), key=lambda item: -item[1].get("since", 0))


def resolve(name):
    """The UDID a simctl device argument names here, or None to let the real simctl decide."""
    if re.fullmatch(UDID, name):
        return name.upper()
    booted = previews()
    if name == "booted":
        return booted[0][0] if booted else None
    named = [udid for udid, state in booted if state["name"] == name]
    if not named:
        named = [path.parent.name for path in SIMULATORS.glob("*/device.plist")
                 if (simulator(path.parent.name) or {}).get("name") == name]
    return named[0] if len(named) == 1 else None


def target(name):
    udid = resolve(name)
    state = udid and preview(udid)
    if not state:
        if udid:
            finish_promotion(udid)
        raise Real
    if state.pop("take", None):
        # Served again after the Simulator ran it: what xcodebuild installed meanwhile is in this world too.
        take_real_installs(udid)
        write_json(DEVICES / udid / "device.json", state)
    if not shared(state) and not state.get("isolatedDefaults"):
        with locked(udid):
            state = read_json(DEVICES / udid / "device.json") or state
            isolate_device_defaults(udid, state)
            write_json(DEVICES / udid / "device.json", state)
    served(udid, state)
    return udid, state


def served(udid, state):
    """The call is for a device that is served here: say so in the journal, and which kind.

    CoreSimulator's own folder for the device is touched as well. The device is shut down there for as long
    as it is served here, and on the lab's first Mac a cleanup job deletes a shut-down device that nothing
    has written to for an hour (techniques.md, "Traps"): a device that is in use here must not look unused.
    """
    global SERVED
    SERVED = "shared" if shared(state) else "preview"
    journal.note(device=udid, name=state["name"], route=SERVED)
    try:
        os.utime(SIMULATORS / udid)
    except OSError:
        pass                                         # a sandboxed shell may not, or the device has just gone


def place(state):
    """How a message names where a device's apps run."""
    return f"{state['name']} (in the shared device)" if shared(state) else f"the preview of {state['name']}"


def unsupported(command, udid, state):
    how = "is served from attrapp's shared device" if shared(state) else "is running as a preview"
    return Unsupported(f"attrapp: `simctl {command}` needs the Simulator; {state['name']} ({udid}) {how}.\n"
                       f"To start it in the Simulator instead: {XCRUN} simctl boot {udid}   (then install and launch again)")


def refused(command, udid, state, simctl, device):
    """What a device served here cannot be given. One served from the shared device is booted for real and the command
    goes on to the Simulator (promote); a preview says so, with the way to the Simulator."""
    if shared(state):
        promote(udid, state, simctl, device)
    return unsupported(command, udid, state)


def promote(udid, state, simctl, device):
    """Make a device served from the shared device the Simulator's own, for a command the shared device cannot carry
    out (privacy, push, location, a video, the device's launchd and the like), and hand the command on.

    As while xcodebuild tests in it: its apps are ended in the shared device, which goes down when no other device is
    served from it, and the device is booted for real; its apps' data is its own already (data_container). Its apps
    are installed in it from their copies, and the one that was in front is started again, but for privacy, which
    ends an app on a device too. It is served again at its next boot. Without this such a command had an answer that
    named attrapp, and an agent that read it went around (7 December).
    """
    began = time.monotonic()
    with locked(udid):
        entries = apps(udid)
        live = [entry for entry in entries if running(udid, entry)]
        front = max(live, key=in_front) if live else None
        close(udid, state)
        # What is left to do once the device is up, kept until it is done: a first boot can take two minutes on a
        # busy Mac, as long as a caller may wait for a command, and the next command for the device finishes it.
        write_json(DEVICES / udid / PROMOTION, dict(apps=[entry["app"] for entry in entries if not entry.get("fromTheDevice")], since=time.time(),
                                                   front=front["bundleIdentifier"] if front and simctl[0] != "privacy" else None))
    release()
    journal.note(promoted=simctl[0])
    finish_promotion(udid, state["name"], boot=True)
    journal.note(promotedSeconds=round(time.monotonic() - began, 1))
    # The device by its identifier: "booted", or a name, could mean another booted device to the real simctl.
    at = next((index for index, word in enumerate(simctl) if index and word == device), None)
    raise Promoted(f"{simctl[0]} needs the device itself, which is booted for it",
                   [*simctl[:at], udid, *simctl[at + 1:]] if at is not None else simctl)


PROMOTION = "promotion.json"

# simctl's own words for three errors, as the shared device gave them (evidence/promote-1). A device served from it
# answers with them: words that named attrapp sent agents looking (agent-experiment-12).
NOTHING_TO_TERMINATE = ("An error was encountered processing the command (domain=NSPOSIXErrorDomain, code=3):\n"
                        "Simulator device failed to terminate {bundle}.\nfound nothing to terminate\n"
                        "Underlying error (domain=NSPOSIXErrorDomain, code=3):\n"
                        "\tThe request to terminate \"{bundle}\" failed. found nothing to terminate\n\tfound nothing to terminate")
NOT_INSTALLED = ("An error was encountered processing the command (domain=FBSOpenApplicationServiceErrorDomain, code=4):\n"
                 "Simulator device failed to launch {bundle}.\n"
                 "Underlying error (domain=FBSOpenApplicationServiceErrorDomain, code=4):\n"
                 "\tThe request to open \"{bundle}\" failed.")
NO_CONTAINER = ("An error was encountered processing the command (domain=NSPOSIXErrorDomain, code=2):\n"
                "The operation couldn\u2019t be completed. No such file or directory\nNo such file or directory")


def finish_promotion(udid, name=None, boot=False):
    """What promote has left to do for a device that is booted for real: wait until it is up, install its apps and
    start again the one that was in front. Done by the promoting command, which boots the device (boot), or by the
    next command for the device while it runs, when that one did not live to do it. A device shut down meanwhile is
    not booted for it: its next boot here serves it afresh."""
    plan = read_json(DEVICES / udid / PROMOTION)
    if not plan or not (boot or (simulator(udid) or {}).get("state", 1) != 1):
        return
    began = time.monotonic()
    with locked(udid):
        plan = read_json(DEVICES / udid / PROMOTION)
        if not plan:
            return
        booted = subprocess.run([XCRUN, "simctl", "bootstatus", udid, "-b"], capture_output=True, text=True, timeout=900)
        if booted.returncode:
            raise Failure((booted.stderr or booted.stdout or "").strip() or f"Unable to boot {name or udid}", booted.returncode)
        while plan.get("apps"):
            app = plan["apps"][0]
            # From a clone beside: the device's installer replaces a container it did not make, and the copy is in one.
            staged = DEVICES / udid / "staging" / Path(app).name
            shutil.rmtree(staged.parent, ignore_errors=True)
            staged.parent.mkdir(parents=True)
            try:
                promotion_step(["/bin/cp", "-Rc", app, str(staged)], 600)
                promotion_step([XCRUN, "simctl", "install", udid, str(staged)], 600)
            finally:
                shutil.rmtree(staged.parent, ignore_errors=True)
            plan["apps"].pop(0)
            write_json(DEVICES / udid / PROMOTION, plan)
        if plan.get("front"):
            promotion_step([XCRUN, "simctl", "launch", udid, plan["front"]], 300)
        (DEVICES / udid / PROMOTION).unlink(missing_ok=True)
    if not boot:
        journal.note(device=udid, finishedPromotionSeconds=round(time.monotonic() - began, 1))


def promotion_step(arguments, timeout):
    """Leave the promotion pending until each copy, install and launch has succeeded."""
    result = subprocess.run(arguments, capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        message = result.stderr or result.stdout or "Unable to finish device promotion"
        if isinstance(message, bytes):
            message = message.decode(errors="replace")
        raise Failure(message.strip(), result.returncode)


def app_folder(udid, bundle):
    if not re.fullmatch(BUNDLE, bundle):
        raise Failure("attrapp: not a bundle identifier: " + bundle)
    return DEVICES / udid / "apps" / bundle


def label(udid, bundle):
    # Punctuation and case are meaningful in bundle identifiers; the whole device UUID is meaningful too.
    return "sim-" + udid.lower() + "-" + hashlib.sha256(bundle.encode()).hexdigest()


def identifier(udid, bundle):
    """The bundle identifier, and so the defaults domain, that convert gives an app's copy on this device."""
    entry = read_json(app_folder(udid, bundle) / "install.json")
    if entry and entry.get("route") != "shared":
        # Installed copies keep their signed identifier until reinstalled. Reinstallation migrates their defaults.
        return entry.get("previewIdentifier") or legacy_identifier(udid, bundle)
    return "dev.scratch.simulacrum.imported." + label(udid, bundle).lower()


def legacy_identifier(udid, bundle):
    return "dev.scratch.simulacrum.imported.sim-" + udid[:8].lower() + "-" + re.sub(r"[^A-Za-z0-9]", "-", bundle).lower()


def shared_domain(udid):
    """Where a preview device keeps what `defaults write -g` set; its apps cannot share the Mac's global domain."""
    return "dev.scratch.simulacrum.device." + udid.lower()


def isolate_device_defaults(udid, state):
    """Migrate an existing preview's global choices once, while its device is locked. Leave the old domain intact:
    another legacy device may still use it. A newly served device must never inherit that ambiguous domain."""
    if state.get("isolatedDefaults"):
        return
    old = exported("dev.scratch.simulacrum.device." + udid[:8].lower())
    if old:
        current = exported(shared_domain(udid))
        subprocess.run([DEFAULTS, "import", shared_domain(udid), "-"], input=plistlib.dumps({**old, **current}), check=True)
    state["isolatedDefaults"] = True


def exported(domain):
    result = subprocess.run([DEFAULTS, "export", domain, "-"], capture_output=True)
    try:
        return plistlib.loads(result.stdout) if result.returncode == 0 else {}
    except ValueError:
        return {}


def installed(udid, bundle):
    entry = read_json(app_folder(udid, bundle) / "install.json")
    if entry and entry.get("route") == "shared" and not Path(entry.get("app", "")).exists():
        # Its container has gone: the device's own install of the app replaced it (bundle-1), or took it away.
        found = real_installs(udid).get(bundle)
        if not found:
            return None
        entry = dict(entry, app=str(found[0]), container=None, fromTheDevice=True)
        write_json(app_folder(udid, bundle) / "install.json", entry)
    return entry


def apps(udid):
    found = [read_json(path) for path in sorted((DEVICES / udid / "apps").glob("*/install.json"))]
    return [entry for entry in found if entry]


def sessions(udid, bundle):
    import preview_session
    preview_session.RUNS = app_folder(udid, bundle) / "runs"
    return preview_session


def running(udid, entry):
    """The status of the app's live preview, or of its process in the shared device; None when it does not run."""
    if entry.get("route") == "shared":
        live = shared_device.runs(entry.get("pid"), Path(entry["app"]) / entry["executable"])
        return dict(pid=entry["pid"], running=True) if live else None
    if not entry.get("run"):
        return None
    try:
        status = sessions(udid, entry["bundleIdentifier"]).status(entry["run"])
    except (OSError, ValueError, KeyError):
        return None
    return status if status["running"] else None


def in_front(entry):
    """When the app last came to the front: when it was started, or since, when a launch or a URL found it running and
    brought it forward. A screenshot is of the app in front; by its start alone, launch A, launch B, launch A again
    captured B."""
    return max(entry.get("launched", 0), entry.get("front", 0))


def brought_forward(udid, entry):
    entry["front"] = time.time()
    write_json(app_folder(udid, entry["bundleIdentifier"]) / "install.json", entry)


def stop(udid, entry):
    """Close the app's preview, or end its process in the shared device. False when there was none."""
    if not running(udid, entry):
        return False
    if entry.get("route") == "shared":
        shared_device.end(entry["pid"], entry.get("owner"))
    else:
        sessions(udid, entry["bundleIdentifier"]).stop(entry["run"])
    return True


def release():
    """Shut each shared device down when no device of its model is served from it any more: it is what costs."""
    for model in shared_device.HOSTS:
        if not shared_device.standing(model):
            continue
        with shared_device.locked(model):
            # Without letting a device go, which takes the device's lock: a launch holds that and then waits for this one.
            if not any(shared(state) and state.get("profile", shared_device.MODEL) == model for _, state in previews(let_go=False)):
                shared_device.down(model)


CONTAINERS = "data/Containers/Data/Application"
CONTAINER_METADATA = ".com.apple.mobile_container_manager.metadata.plist"


def data_container(udid, bundle, make=False):
    """The app's data container in the device as CoreSimulator keeps it, for a device served from the shared device.

    One place for the app's data whichever way the device runs, served or booted for real when xcodebuild tests in it
    (since 6 December: a device of its own only while a test runs). It is found by the bundle identifier its
    metadata names, since the device's container manager renames a container it takes over at a real install; with
    make, one is made where there is none, with the metadata an installation writes. The device takes it over with
    what the app wrote, also at its very first boot (adopt-1, adopt-2)."""
    folder = SIMULATORS / udid / CONTAINERS
    found = []
    for path in folder.glob("*/" + CONTAINER_METADATA) if folder.is_dir() else ():
        try:
            if plistlib.loads(path.read_bytes()).get("MCMMetadataIdentifier") == bundle:
                found.append(path.parent)
        except (OSError, plistlib.InvalidFileException, ValueError):
            continue
    if found or not make:
        return max(found, key=lambda path: path.stat().st_mtime) if found else None
    container = folder / str(uuid.uuid4()).upper()
    for part in ("Documents", "Library/Preferences", "Library/Caches", "SystemData", "tmp"):
        (container / part).mkdir(parents=True, exist_ok=True)
    (container / CONTAINER_METADATA).write_bytes(plistlib.dumps({
        "MCMMetadataActiveDPClass": 0, "MCMMetadataContentClass": 2, "MCMMetadataCreator": "com.apple.installd",
        "MCMMetadataIdentifier": bundle, "MCMMetadataInfo": {"com.apple.MobileInstallation.ContentProtectionClass": 0},
        "MCMMetadataOwnership": {"gid": os.getgid(), "mode": "u+rwx,g+rx,o+rx", "uid": os.getuid(), "version": 1},
        "MCMMetadataSchemaVersion": 1, "MCMMetadataUserIdentity": {"posixGID": os.getgid(), "posixUID": os.getuid(), "type": 2, "version": "2"},
        "MCMMetadataUUID": str(uuid.uuid4()).upper(), "MCMMetadataVersion": 11}))
    return container


BUNDLES = "data/Containers/Bundle/Application"


def real_installs(udid):
    """The apps the device itself has installed, by bundle identifier: the app in its bundle container and when that
    was written, the newest for each. Installed means registered: installd's container has its BundleMetadata.plist, and
    a container the stand-in made gets a SerializedPlaceholder.ipa when a first boot registers it (bundle-1); one that
    has neither is a served copy the device has not taken (place_copy)."""
    found = {}
    folder = SIMULATORS / udid / BUNDLES
    for metadata in folder.glob("*/" + CONTAINER_METADATA) if folder.is_dir() else ():
        if not any((metadata.parent / name).exists() for name in ("BundleMetadata.plist", "SerializedPlaceholder.ipa")):
            continue
        try:
            bundle = plistlib.loads(metadata.read_bytes()).get("MCMMetadataIdentifier")
            app, when = next(metadata.parent.glob("*.app"), None), metadata.stat().st_mtime
        except (OSError, plistlib.InvalidFileException, ValueError):
            continue
        if bundle and app and (bundle not in found or when > found[bundle][1]):
            found[bundle] = (app, when)
    return found


def place_copy(udid, bundle, source):
    """A served app's copy, in a bundle container of the device's own, made as installd makes one: its path is then a
    device's, as `listapps` and `get_app_container` say it (agent fifteen found the lab through a copy in the lab's
    folder), and the device's first boot finds the app installed. A container made after a first boot the device leaves
    as it is, and its own install of the app later replaces it (bundle-1). A clone, so its bytes are on the disk once."""
    container = SIMULATORS / udid / BUNDLES / str(uuid.uuid4()).upper()
    container.mkdir(parents=True)
    subprocess.run(["/bin/cp", "-Rc", str(source), str(container / source.name)], check=True, capture_output=True)
    (container / CONTAINER_METADATA).write_bytes(plistlib.dumps({
        "MCMMetadataActiveDPClass": 0, "MCMMetadataContentClass": 1, "MCMMetadataCreator": "com.apple.installd",
        "MCMMetadataIdentifier": bundle, "MCMMetadataInfo": {"com.apple.MobileInstallation.ContentProtectionClass": 0},
        "MCMMetadataOwnership": {"gid": 20, "mode": "u+rwx,g+rx,o+rx", "uid": os.getuid(), "version": 1},
        "MCMMetadataSchemaVersion": 0, "MCMMetadataUUID": str(uuid.uuid4()).upper(), "MCMMetadataVersion": 11}, fmt=plistlib.FMT_BINARY))
    return container / source.name


def take_real_installs(udid):
    """The apps the device was given while it ran for real, xcodebuild's for its tests, installed in the served world as
    well, as they stay installed on a Simulator after the test. An app is taken when the device installed it after this
    world last installed or uninstalled it, so that one uninstalled here does not come back. Without it an agent's
    launch after its tests found nothing, and it went looking (agent-experiment-11)."""
    changed = read_json(DEVICES / udid / "changed.json") or {}
    for bundle, (app, when) in real_installs(udid).items():
        entry = installed(udid, bundle)
        if when <= max(changed.get(bundle, 0), (entry or {}).get("installed", 0)):
            continue
        folder = app_folder(udid, bundle)
        with locked(udid):
            for path in folder.glob("copy-*"):
                shutil.rmtree(path) if path.is_dir() else path.unlink()
            if entry and entry.get("container") and Path(entry["container"]) != app.parent:
                shutil.rmtree(entry["container"], ignore_errors=True)     # the served copy the device's install replaces
            folder.mkdir(parents=True, exist_ok=True)
            executable = plistlib.loads((app / "Info.plist").read_bytes()).get("CFBundleExecutable", app.stem)
            write_json(folder / "install.json", dict(bundleIdentifier=bundle, source=str(app), name=app.stem, installed=time.time(),
                                                     pids=(entry or {}).get("pids", []), app=str(app),
                                                     executable=executable, route="shared", fromTheDevice=True))
        journal.note(taken=bundle)


def changed_here(udid, bundle):
    """When this world last installed or uninstalled an app, for take_real_installs."""
    record = read_json(DEVICES / udid / "changed.json") or {}
    record[bundle] = time.time()
    write_json(DEVICES / udid / "changed.json", record)


def served_home(udid, bundle, make=True):
    """Where an app of a device served from the shared device keeps its data: the device's own container for it.
    What such an app had in the lab's folder for the device, as before 6 December, moves in with it."""
    container = data_container(udid, bundle, make=make)
    earlier = DEVICES / udid / "data" / bundle
    if container and earlier.is_dir():
        for item in earlier.iterdir():
            target = container / item.name
            if target.is_dir() and not any(target.iterdir()):
                target.rmdir()
            if not target.exists():
                shutil.move(str(item), str(target))
        shutil.rmtree(earlier, ignore_errors=True)
    return container


def close(udid, state):
    for entry in apps(udid):
        stop(udid, entry)
    if state.get("booted"):
        write_json(DEVICES / udid / "device.json", dict(state, booted=False))


def forget(udid, record=False):
    """Remove what was installed on a device, and with record its preview state too."""
    folder = DEVICES / udid
    if not re.fullmatch(UDID, udid) or not folder.is_dir():
        return
    with locked(udid):
        state = read_json(folder / "device.json") or {}
        close(udid, state)
        # A preview's preferences are kept by the Mac under the copy's identifier, not in the app's data folder.
        domains = [identifier(udid, entry["bundleIdentifier"]) for entry in apps(udid) if entry.get("route") != "shared"]
        for domain in domains if shared(state) else [*domains, shared_domain(udid)]:
            subprocess.run([DEFAULTS, "delete", domain], capture_output=True)
        for entry in apps(udid):
            if entry.get("route") == "shared":
                forget_preferences(udid, entry["bundleIdentifier"])
        for name in ("apps", "data"):
            shutil.rmtree(folder / name, ignore_errors=True)
    if record:
        shutil.rmtree(folder, ignore_errors=True)
    release()


def command(udid, entry, request, timeout=30):
    session = sessions(udid, entry["bundleIdentifier"])
    deadline = time.monotonic() + 15
    while True:
        try:
            response = session.command(entry["run"], request, timeout=timeout)
            break
        except ValueError as error:
            # Another simctl call is talking to this preview.
            if "already in use" not in str(error) or time.monotonic() > deadline:
                raise
            time.sleep(.2)
    if "error" in response:
        raise RuntimeError(response["error"])
    return response


def boot(arguments):
    names = [argument for argument in arguments if not argument.startswith("-")]
    udid = resolve(names[0]) if len(names) == 1 else None
    record = udid and simulator(udid)
    if not record or record.get("state") != 1:
        raise Real
    if preview(udid):
        served(udid, preview(udid))
        raise Failure("An error was encountered processing the command (domain=com.apple.CoreSimulator.SimError, code=405):\n"
                      "Unable to boot device in current state: Booted", 149)
    kind = route()
    if kind == "shared":
        # A device is served from the shared one with that one's screen and iOS, so it has to be of the same model
        # and runtime. The shared device itself, named here, is the real simctl's business.
        if record.get("name") in shared_device.HOSTS.values():
            raise Real
        if profile(record) not in shared_device.HOSTS or record.get("runtime") != shared_device.RUNTIME:
            # Which way it went and why, for whoever reads the journal: a caller can be told which models are served.
            journal.note(device=udid, name=record.get("name"), chose="simulator", model=profile(record) or None,
                         why="model" if profile(record) not in shared_device.HOSTS else "runtime")
            served_ones = " and ".join(f"an {model}" for model in shared_device.HOSTS)
            raise (Real if settings.value("simctl.sharedNote") else QuietReal)(f"the shared devices are {served_ones} with {shared_device.RUNTIME.rsplit('.', 1)[-1].replace('-', ' ', 1).replace('-', '.')}, "
                       f"and {record.get('name')} is not; starting it in the Simulator")
    elif profile(record) not in PROFILES:
        raise Real(f"the preview cannot draw {profile(record) or 'this device'}; starting {record.get('name')} in the Simulator")
    try:
        with locked(udid):
            earlier = read_json(DEVICES / udid / "device.json") or {}
            state = dict(udid=udid, name=record["name"], profile=profile(record), booted=True, since=time.time(),
                         appearance=earlier.get("appearance", "light"), route=kind,
                         isolatedDefaults=earlier.get("isolatedDefaults", not earlier or shared(earlier)))
            if kind == "shared":
                (DEVICES / udid / PROMOTION).unlink(missing_ok=True)      # served afresh, its apps with it
                # The shared device itself comes up with the first command that needs it (shared_host). A shell that
                # could not bring it up then, a sandboxed one, goes to the Simulator now, as it did when this brought it up.
                if not shared_device.standing(profile(record)):
                    shared_device.may_bring_up()
                # Booted under the shared device's lock: a shutdown of the last other device meanwhile must see this one.
                with shared_device.locked(profile(record)):
                    write_json(DEVICES / udid / "device.json", state)
            else:
                isolate_device_defaults(udid, state)
                write_json(DEVICES / udid / "device.json", state)
    except PermissionError as error:
        # A sandboxed shell cannot keep a device's state here, but can still reach the Simulator.
        journal.note(device=udid, name=record.get("name"), chose="simulator", why="sandbox", model=profile(record) or None)
        raise Real(f"this shell may not write {error.filename or DEVICES}; starting {record.get('name')} in the Simulator") from error
    if kind == "shared":
        take_real_installs(udid)
    served(udid, state)
    journal.note(chose=kind, model=profile(record))
    return 0


def bring_up(udid, record, model=None):
    """Boot the shared device of a model if it is not up, with almost nothing in it. Call it inside that shared device's
    lock."""
    try:
        # ATTRAPP_HEAVY is the limit for one shell, as ATTRAPP_ROUTE is the route: the journey uses it to see an app ended.
        shared_device.up(settings.value("simctl.sharedStatusBar"), settings.value("simctl.sharedLog"),
                         int(os.environ.get("ATTRAPP_HEAVY") or settings.value("simctl.sharedHeavy")), model=model or shared_device.MODEL)
    except (shared_device.Down, subprocess.SubprocessError, OSError) as error:
        raise Failure(f"attrapp: the shared device did not come up, so {record.get('name')} cannot be served from it: {error}\n"
                      f"To start it in the Simulator instead: {XCRUN} simctl boot {udid}   (then install and launch again)") from error
    start_watcher()


def start_watcher():
    """The watcher, detached, as a preview's owner is; one that runs already holds the lock, and the new one leaves."""
    DEVICES.mkdir(parents=True, exist_ok=True)
    with (DEVICES / "watch.log").open("a") as log:
        subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--watch-served"], stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                         start_new_session=True, cwd=str(ROOT), env=dict(os.environ, ATTRAPP_SIMCTL="1"))


def watch_served(pause=1.0):
    """While the shared device is up: let go of a device served from it as soon as the Simulator boots it for real,
    which xcodebuild does for its tests, and shut the shared device down with the last device served from it.

    preview() lets a device go, as every command does, and closing it ends its apps in the shared device, so that
    none runs on beside the real device and writes into the data container that the real device's install takes
    over (since 6 December: a device of its own only while a test runs). Every command asks only when it runs; this
    asks every second. One watcher at a time, the one that holds devices/watch.lock.
    """
    DEVICES.mkdir(parents=True, exist_ok=True)
    with (DEVICES / "watch.lock").open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return 0
        faults = 0
        while True:
            try:
                standing = shared_device.standing_all()
                if not standing:
                    break
                models = {state.get("profile", shared_device.MODEL) for _, state in previews() if shared(state)}
                if set(standing) - models:
                    release()                           # a shared device whose last device has gone
                if not models:
                    break
                faults = 0
            except Exception:                           # asked again in a second; a watcher that ended left the device up
                faults += 1
                if faults * pause >= 60:
                    raise
            time.sleep(pause)
    return 0


def bootstatus(arguments):
    names = [argument for argument in arguments if not argument.startswith("-")]
    udid = resolve(names[0]) if len(names) == 1 else None
    if not udid:
        raise Real
    if not preview(udid):
        finish_promotion(udid)
        if not any("b" in argument for argument in arguments if re.fullmatch(r"-[bcd]+", argument)):
            raise Real
        boot(names)
    served(udid, preview(udid))
    print(f"Monitoring boot status for {preview(udid)['name']} ({udid}).\nDevice already booted, nothing to do.")
    return 0


def held_real(udid):
    """The record of a device served here that the Simulator has booted for real meanwhile, else None."""
    state = read_json(DEVICES / udid / "device.json") if udid and not preview(udid) else None
    return state if state and state.get("booted") and state.get("real") else None


def shutdown(arguments):
    if arguments == ["all"]:
        for udid, state in [*previews(), *((path.parent.name, held) for path in DEVICES.glob("*/device.json") if (held := held_real(path.parent.name)))]:
            with locked(udid):
                close(udid, state)
        release()
        raise Real
    # A device the Simulator runs for real is shut down there, and is not to be served again after it.
    udid = resolve(arguments[0]) if len(arguments) == 1 else None
    if held := held_real(udid):
        with locked(udid):
            close(udid, held)
        raise Real
    udid, state = target(arguments[0]) if len(arguments) == 1 else (None, None)
    if not state:
        raise Real
    with locked(udid):
        close(udid, state)
    release()
    return 0


def erase(arguments):
    """`simctl erase` as it is, the devices kept here let go of first, and each light device made light again after it,
    as it was, override on or off.

    An erase empties a device's data, the lab's home-screen job with it, while its list of the jobs that are off is kept
    beside CoreSimulator's own files: an almost-empty device then booted with SpringBoard off and nothing in its place,
    and no app would start, "Host is down" (agent-experiment-15, which erased its device for a fresh question to send
    notifications)."""
    udids = [udid for udid in ([path.name for path in DEVICES.iterdir()] if arguments == ["all"] and DEVICES.is_dir() else
                               [resolve(argument) for argument in arguments]) if udid]
    for udid in udids:
        forget(udid)
    light = {udid: record for udid in udids if (record := light_device.state(udid))}
    if not light:
        raise Real
    global SERVED
    SERVED = "light"                                 # erased by the Simulator here, and made light again
    erased = subprocess.run([XCRUN, "simctl", "erase", *arguments])
    # Whatever simctl's exit: `erase all` fails for a booted device after it has erased the shut-down ones. A device that
    # is not shut down was not erased, and keeps what makes it light.
    for udid, record in light.items():
        if (light_device.simulator(udid) or {}).get("state") != 1:
            continue
        try:
            journal.note(device=udid, light=light_device.apply(udid, record.get("asked") or record["level"])["level"])
        except (OSError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError) as error:
            journal.note(device=udid, light="whole", lightError=str(error)[:300])
    return erased.returncode


def delete(arguments):
    for udid in ([path.name for path in DEVICES.iterdir()] if arguments == ["all"] and DEVICES.is_dir() else
                 [resolve(argument) for argument in arguments if argument != "unavailable"]):
        if udid:
            forget(udid, record=True)
    raise Real


def lab_devices():
    """The lab's own devices, named SIMULACRUM …: its test devices, the shared device, the journeys' devices."""
    found = set()
    for path in SIMULATORS.glob("*/device.plist"):
        try:
            if str(plistlib.loads(path.read_bytes()).get("name", "")).startswith("SIMULACRUM"):
                found.add(path.parent.name)
        except (OSError, plistlib.InvalidFileException, ValueError):
            continue
    return found


def lab_hidden():
    """The lab's devices to leave out of a list: every one of them for a caller outside the lab's folder, override on or
    off, and none inside it or with ATTRAPP_SHOW_LAB=1. Two agents took them for spare Simulators on 6 December, one
    of them booting one whole at 13 GB (TODO T26), so they are hidden since that evening. What goes around the stand-in, Xcode and xcodebuild's destinations still see them."""
    if os.environ.get("ATTRAPP_SHOW_LAB") == "1":
        return set()
    try:
        if Path.cwd().resolve().is_relative_to(ROOT.resolve()):
            return set()
    except OSError:
        pass
    return lab_devices()


def listing(arguments):
    global SERVED
    here = previews()
    booted = {udid for udid, _ in here}
    # The shared device is the lab's plumbing: an agent that sees it booted would take it for a device to use. So are
    # the lab's other devices, for a caller outside the lab.
    hosts = {host["udid"] for host in shared_device.standing_all().values()}
    hidden = hosts | lab_hidden()
    words = [argument for argument in arguments if not argument.startswith("-")]
    if not (booted or hidden) or words[:1] not in ([], ["devices"]):
        raise Real
    # A device can be served while the shared device is down: it comes up with the first command that needs it.
    SERVED = "shared" if hosts or any(shared(state) for _, state in here) else ("preview" if booted else "listed")
    journal.note(hidden=len(hidden))
    # `list devices booted` filters inside simctl, which sees these devices as shut down.
    only_booted = words == ["devices", "booted"]
    asked = [argument for argument in arguments if argument != "booted"] if only_booted else arguments
    result = subprocess.run([XCRUN, "simctl", "list", *asked], stdout=subprocess.PIPE, encoding="utf-8")
    if result.returncode:
        return result.returncode
    if {"-j", "--json"} & set(arguments):
        data = json.loads(result.stdout)
        for runtime, devices in list(data.get("devices", {}).items()):
            devices = data["devices"][runtime] = [device for device in devices if device.get("udid") not in hidden]
            for device in devices:
                if device.get("udid") in booted:
                    device["state"] = "Booted"
            if only_booted:
                data["devices"][runtime] = [device for device in devices if device.get("state") == "Booted"]
        print(json.dumps(data, indent=2, ensure_ascii=False, separators=(",", " : ")).replace("/", "\\/"))
        return 0
    lines, kept = [], []
    for line in result.stdout.splitlines():
        device = re.search(rf"\(({UDID})\) \(([^)]+)\)", line)                # "(Shutting Down)" too
        if device and device[1] in hidden:
            continue
        if device and device[1] in booted:
            line = line.replace(f"({device[1]}) (Shutdown)", f"({device[1]}) (Booted)")
        if not only_booted:
            lines.append(line)
        elif not device:
            # Keep a runtime heading only when a booted device follows it.
            if line.startswith("--") and kept and kept[-1].startswith("--"):
                kept.pop()
            kept.append(line)
        elif "(Booted)" in line:
            kept.append(line)
    if only_booted and kept and kept[-1].startswith("--"):
        kept.pop()
    print("\n".join(kept if only_booted else lines))
    return 0


def install(arguments):
    if len(arguments) != 2:
        raise Real
    udid, state = target(arguments[0])
    import app_bundle
    source = Path(arguments[1]).expanduser().resolve()
    try:
        app = app_bundle.detect(source)
        if app.backend != "catalyst" or app.prepared:
            raise ValueError("simctl install takes an iOS Simulator build (arm64, iphonesimulator)")
        bundle = plistlib.loads((source / "Info.plist").read_bytes()).get("CFBundleIdentifier", "")
        folder = app_folder(udid, bundle)
        with locked(udid):
            earlier = installed(udid, bundle)
            old_identifier = identifier(udid, bundle) if earlier and not shared(state) else None
            # Prepare the replacement before stopping or removing the installed app. Failed preparations stay as evidence.
            name = "copy-" + time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2)
            entry = dict(bundleIdentifier=bundle, source=str(source), name=source.stem, installed=time.time(), pids=(earlier or {}).get("pids", []))
            if shared(state):
                # The build as it is, in a bundle container of this device's own (place_copy): two devices can hold the
                # same app, and the shared device tells them apart by process.
                folder.mkdir(parents=True, exist_ok=True)
                placed = place_copy(udid, bundle, source)
                entry.update(app=str(placed), container=str(placed.parent), executable=app.binary.name, route="shared")
                served_home(udid, bundle)                 # a real install makes the app's data container
                changed_here(udid, bundle)
                omitted = sorted(path.name for kind in ("PlugIns", "Extensions") for path in source.glob(kind + "/*.appex"))
            else:
                from convert_app import convert
                report = convert(source, label(udid, bundle), True, folder / name, folder / (name + ".json"))
                entry.update(app=report["app"], executable=Path(report["binary"]).name,
                             previewIdentifier="dev.scratch.simulacrum.imported." + label(udid, bundle).lower())
                omitted = report["omitted"]
            if earlier:
                stop(udid, earlier)
            if old_identifier and old_identifier != entry.get("previewIdentifier"):
                previous = exported(old_identifier)
                if previous:
                    subprocess.run([DEFAULTS, "import", entry["previewIdentifier"], "-"], input=plistlib.dumps(previous), check=True)
            write_json(folder / "install.json", entry)
            if earlier and earlier.get("container"):
                shutil.rmtree(earlier["container"], ignore_errors=True)
            elif earlier and earlier.get("app"):
                previous_copy = Path(earlier["app"]).parent
                if previous_copy.parent == folder and previous_copy.name.startswith("copy-"):
                    shutil.rmtree(previous_copy, ignore_errors=True)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        raise Failure(f"attrapp: cannot install {source.name} on {place(state)}: {error}\n"
                      f"To use the Simulator instead: {XCRUN} simctl boot {udid}   (then install again)") from error
    if omitted and shared(state):
        # Said only with simctl.sharedNote on, as the shared route's other words are; written down always.
        journal.note(extensionsNotStarted=omitted)
        if settings.value("simctl.sharedNote"):
            print("attrapp: " + ", ".join(omitted) + ": extensions are copied but nothing in the shared device starts them", file=sys.stderr)
    elif omitted:
        print("attrapp: left out " + ", ".join(omitted) + "; extensions do not run in a preview", file=sys.stderr)
    return 0


def uninstall(arguments):
    if len(arguments) != 2:
        raise Real
    udid, state = target(arguments[0])
    # An app the device itself has installed too, xcodebuild's for its tests, is taken out of there by Apple's uninstall,
    # the device booted for real for it (promote, after the served copy has gone, so that it is not installed there
    # again): with it go its notification settings, which an uninstall between two test runs had left
    # (agent-experiment-15).
    there = shared(state) and arguments[1] in real_installs(udid)
    with locked(udid):
        entry = installed(udid, arguments[1])
        if entry:
            stop(udid, entry)
            if entry.get("container"):
                shutil.rmtree(entry["container"], ignore_errors=True)
        if shared(state):
            forget_preferences(udid, arguments[1])
        else:
            subprocess.run([DEFAULTS, "delete", identifier(udid, arguments[1])], capture_output=True)
        shutil.rmtree(app_folder(udid, arguments[1]), ignore_errors=True)
        shutil.rmtree(DEVICES / udid / "data" / arguments[1], ignore_errors=True)
        container = data_container(udid, arguments[1]) if shared(state) and not there else None
        if container:
            shutil.rmtree(container, ignore_errors=True)
        if shared(state):
            changed_here(udid, arguments[1])
    if there:
        promote(udid, state, ["uninstall", *arguments], arguments[0])
    return 0


def forget_preferences(udid, bundle):
    """Have the shared device's preferences daemon let go of what it keeps for an app of this device.

    The app's preferences are a file in its home, which goes with the home. The daemon also keeps them in
    memory, and would hand them to the app's next installation. Nothing depends on this working: an app
    that is installed again then finds the preferences it had, where a Simulator gives it none.
    """
    home, standing = data_container(udid, bundle) or DEVICES / udid / "data" / bundle, shared_device.standing(served_model(udid))
    if not home.is_dir() or not re.fullmatch(BUNDLE, bundle) or not standing:
        return                                       # a shared device that is down keeps nothing in memory
    try:
        shared_device.run(standing, home, "defaults", "delete", bundle, limit=30)
    except (Failure, OSError, subprocess.SubprocessError):
        pass


def supervise(path):
    """The process that owns one preview, started detached by launch."""
    import preview_app
    spec = json.loads(Path(path).read_text())
    session = sessions(spec["udid"], spec["bundleIdentifier"])
    session.run(preview_app.detect(spec["app"]), spec["label"], preview_app.DEFAULT_DRIVER, spec["seconds"], spec["device"],
                "phone", "portrait", spec["environment"], spec["arguments"], spec["home"], spec["stdout"], spec["stderr"],
                spec["appearance"])


def start(udid, state, entry, arguments, stdout, stderr):
    bundle = entry["bundleIdentifier"]
    if (entry.get("route") == "shared") != shared(state):
        # A converted copy does not run in the shared device, nor a build as it came as a preview.
        raise Failure(f"attrapp: {bundle} was installed on {state['name']} while that was "
                      f"{'served from the shared device' if entry.get('route') == 'shared' else 'a preview'}; install it again", 4)
    if shared(state):
        return start_shared(udid, state, entry, arguments, stdout, stderr)
    session = sessions(udid, bundle)
    runs = session.RUNS
    runs.mkdir(parents=True, exist_ok=True)
    # Only the run before this one keeps its logs.
    for path in runs.glob("run-*"):
        if not (entry.get("run") and path.name.startswith(entry["run"])):
            shutil.rmtree(path) if path.is_dir() else path.unlink()
    run = time.strftime("run-%Y%m%d-%H%M%S-") + secrets.token_hex(2)
    out = runs / run
    environment = [key[len("SIMCTL_CHILD_"):] + "=" + value for key, value in os.environ.items() if key.startswith("SIMCTL_CHILD_")]
    spec = dict(udid=udid, bundleIdentifier=bundle, app=entry["app"], label=run, device=state["profile"],
                seconds=settings.value("simctl.seconds"), environment=session.with_settings(environment), arguments=arguments,
                home=str(DEVICES / udid / "data" / bundle), stdout=stdout, stderr=stderr, appearance=state.get("appearance", "light"))
    session.app_environment(spec["environment"])
    write_json(runs / (run + ".spec.json"), spec)
    # What `defaults write -g` set on this device before the app was installed.
    device_wide, own = exported(shared_domain(udid)), exported(identifier(udid, bundle))
    if device_wide.keys() - own.keys():
        subprocess.run([DEFAULTS, "import", identifier(udid, bundle), "-"], input=plistlib.dumps({**device_wide, **own}), check=True)
    # The preview inherits nothing of the calling shell but the basics.
    basics = {key: os.environ[key] for key in ("HOME", "USER", "LOGNAME", "SHELL", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE",
                                               "__CF_USER_TEXT_ENCODING") if key in os.environ}
    with (runs / (run + ".log")).open("w") as log:
        child = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--supervise", str(runs / (run + ".spec.json"))],
                                 stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True, cwd=str(ROOT),
                                 env=dict(basics, PATH="/usr/bin:/bin:/usr/sbin:/sbin"))
    deadline = time.monotonic() + 120
    while not (out / "ready.json").exists():
        if child.poll() is not None or (out / "exit.json").exists() or time.monotonic() > deadline:
            if child.poll() is None:
                child.send_signal(signal.SIGINT)
            tail = "\n".join((runs / (run + ".log")).read_text(errors="replace").strip().splitlines()[-3:])
            raise Failure(f"attrapp: {bundle} did not start as a preview on {state['name']}: {tail or 'no window appeared'}\n"
                          f"Its output is in {stderr or out / 'stderr.txt'}\n"
                          f"To use the Simulator instead: {XCRUN} simctl boot {udid}   (then install and launch again)", 4)
        time.sleep(.1)
    try:
        pid = json.loads((out / "session.json").read_text())["pid"]
        entry.update(run=run, launched=time.time(), stdout=stdout or str(out / "stdout.txt"), stderr=stderr or str(out / "stderr.txt"),
                     pids=[*entry.get("pids", []), pid][-50:])
        write_json(app_folder(udid, bundle) / "install.json", entry)
    except BaseException:
        # Up, but not written down: nothing would ever stop it. Its supervisor closes it as for a Control-C.
        child.send_signal(signal.SIGINT)
        raise
    return pid


def start_shared(udid, state, entry, arguments, stdout, stderr):
    """Start the app as it was built, in the shared device: from this device's copy of it, with this device's
    data for it as its home, and in this device's appearance."""
    standing, bundle = shared_host(udid), entry["bundleIdentifier"]
    runs = app_folder(udid, bundle) / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    # Only the run before this one keeps its output.
    for path in runs.glob("run-*"):
        if not (entry.get("run") and path.name.startswith(entry["run"])):
            shutil.rmtree(path) if path.is_dir() else path.unlink()
    run = time.strftime("run-%Y%m%d-%H%M%S-") + secrets.token_hex(2)
    out = runs / run
    out.mkdir()
    executable = os.path.realpath(Path(entry["app"]) / entry["executable"])
    given = {key[len("SIMCTL_CHILD_"):]: value for key, value in os.environ.items() if key.startswith("SIMCTL_CHILD_")}
    appearance = state.get("appearance", "light")
    stdout, stderr = stdout or str(out / "stdout.txt"), stderr or str(out / "stderr.txt")
    # The home-screen process is told the appearance before the app is there, so that its scene starts in it.
    shared_device.ask(dict(ask="appearance", program=executable, style=appearance), standing)
    try:
        pid, owner = shared_device.start(standing, executable, arguments, served_home(udid, bundle), given, stdout, stderr)
    except RuntimeError as error:
        raise Failure(f"attrapp: {bundle} did not start in the shared device for {state['name']}: {error}\n"
                      f"Its output is in {stderr}\n"
                      f"To use the Simulator instead: {XCRUN} simctl boot {udid}   (then install and launch again)", 4) from error
    try:
        if appearance != "light":
            # Again by its process, should the home-screen process not have known the program by its path.
            shared_device.ask(dict(ask="appearance", pid=pid, style=appearance), standing)
        entry.update(run=run, pid=pid, owner=owner, launched=time.time(), stdout=stdout, stderr=stderr, pids=[*entry.get("pids", []), pid][-50:])
        write_json(app_folder(udid, bundle) / "install.json", entry)
    except BaseException:
        # Started, but not written down: no later command would know to end it, and it ran on in the shared device.
        shared_device.end(pid, owner)
        raise
    return pid


def follow(udid, entry):
    """Copy the app's output here until it exits, as `launch --console` does."""
    offsets = [0, 0]
    try:
        while True:
            alive = running(udid, entry)
            for index, (path, stream) in enumerate(((entry["stdout"], sys.stdout), (entry["stderr"], sys.stderr))):
                with open(path, "rb") as file:
                    file.seek(offsets[index])
                    data = file.read()
                offsets[index] += len(data)
                stream.buffer.write(data)
                stream.flush()
            if not alive:
                return 0
            time.sleep(.5)
    except KeyboardInterrupt:
        stop(udid, entry)
        return 130


def launch(arguments):
    options = []
    while arguments and arguments[0].startswith("-"):
        options, arguments = options + [arguments[0]], arguments[1:]
    if len(arguments) < 2:
        raise Real
    udid, state = target(arguments[0])
    bundle = arguments[1]
    flags = {option.partition("=")[0]: option.partition("=")[2] for option in options}
    for flag in flags.keys() - {"--console", "--console-pty", "--terminate-running-process", "--stdout", "--stderr"}:
        raise refused("launch " + flag, udid, state, ["launch", *options, *arguments], arguments[0])
    with locked(udid):
        if not still_served(udid):
            raise Real                                  # booted for real since target() looked: the Simulator's to launch in
        entry = installed(udid, bundle)
        if not entry:
            raise Failure(NOT_INSTALLED.format(bundle=bundle) if shared(state) else
                          f"attrapp: {bundle} is not installed on {place(state)} ({udid}); run simctl install first", 4)
        live = running(udid, entry)
        if live and "--terminate-running-process" not in flags:
            pid = live["pid"]
            if shared(state):
                try:
                    # A launch of an app that runs brings it to the front: of the shared device's one screen, here.
                    shared_device.ask(dict(ask="front", pid=pid), shared_host(udid))
                except (OSError, ValueError):
                    pass
            brought_forward(udid, entry)
        else:
            stop(udid, entry)
            try:
                pid = start(udid, state, entry, arguments[2:], *(flags.get(name) and str(Path(flags[name]).expanduser().resolve())
                                                                 for name in ("--stdout", "--stderr")))
            except (OSError, ValueError, RuntimeError) as error:
                raise Failure(f"attrapp: {error}", 4) from error
    print(f"{bundle}: {pid}", flush=True)
    return follow(udid, entry) if flags.keys() & {"--console", "--console-pty"} else 0


def terminate(arguments):
    if len(arguments) != 2:
        raise Real
    udid, state = target(arguments[0])
    with locked(udid):
        entry = installed(udid, arguments[1])
        if not entry or not stop(udid, entry):
            raise Failure(NOTHING_TO_TERMINATE.format(bundle=arguments[1]) if shared(state) else
                          f"attrapp: found nothing to terminate; {arguments[1]} is not running on {place(state)}", 3)
    return 0


def io(arguments):
    if len(arguments) < 2:
        raise Real
    udid, state = target(arguments[0])
    if arguments[1] != "screenshot":
        raise refused("io " + arguments[1], udid, state, ["io", *arguments], arguments[0])
    options = dict(argument.partition("=")[::2] for argument in arguments[2:] if argument.startswith("--"))
    paths = [argument for argument in arguments[2:] if not argument.startswith("--")]
    kind = options.get("--type") or (IMAGES.get(Path(paths[0]).suffix[1:].lower(), "png") if paths else "png")
    if len(paths) != 1 or kind not in IMAGES.values() or options.keys() - {"--type", "--display", "--mask"}:
        raise Failure("attrapp: usage: simctl io <device> screenshot [--type=png|jpeg|tiff|bmp|gif] <file or ->", 22)
    live = [entry for entry in apps(udid) if running(udid, entry)]
    if not live and not shared(state):
        raise Failure(f"attrapp: no app is running on {place(state)}, so it has no screen to capture; launch one first")
    entry = max(live, key=in_front) if live else None
    if not entry:
        try:
            # None of its apps runs: the device shows its home screen, as a Simulator whose apps are all closed does. It
            # had answered that there was no screen, which sent an agent looking (agent-experiment-12).
            data = shared_device.home_picture(shared_host(udid))
        except (OSError, ValueError, RuntimeError) as error:
            raise Failure(f"attrapp: could not capture the home screen of {place(state)}: {error}") from error
    elif shared(state):
        try:
            # The app's own picture, under its own status bar. It need not be in front in the shared device.
            data = shared_device.picture(shared_host(udid), entry["pid"])
        except (OSError, ValueError, RuntimeError) as error:
            raise Failure(f"attrapp: could not capture {entry['bundleIdentifier']}: {error}") from error
    else:
        data = preview_screen(udid, entry)
    if kind != "png":
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "capture.png").write_bytes(data)
            subprocess.run(["/usr/bin/sips", "-s", "format", kind, str(Path(folder, "capture.png")), "--out", str(Path(folder, "converted"))],
                           check=True, capture_output=True)
            data = Path(folder, "converted").read_bytes()
    if options.get("--mask") in ("alpha", "black"):
        print("attrapp: --mask is not applied; the capture has square corners", file=sys.stderr)
    if paths[0] == "-":
        sys.stdout.buffer.write(data)
    else:
        Path(paths[0]).expanduser().write_bytes(data)
        print("Wrote screenshot to: " + str(Path(paths[0]).expanduser().resolve()), file=sys.stderr)
    return 0


def preview_screen(udid, entry):
    """A preview's screen as a Simulator screenshot has it, as PNG bytes."""
    identifier = "screenshot-" + secrets.token_hex(4)
    out = sessions(udid, entry["bundleIdentifier"]).RUNS / entry["run"]
    try:
        response = command(udid, entry, dict(operation="snapshot", id=identifier, capture="screen"))
        # Without a device frame (borderless or desktop mode) there is only the app's own content.
        return (out / (response.get("deviceScreen") or response["screenshot"])).read_bytes()
    except (OSError, ValueError, RuntimeError, KeyError) as error:
        raise Failure(f"attrapp: could not capture {entry['bundleIdentifier']}: {error}") from error
    finally:
        for path in [*out.glob(f"*{identifier}*"), *(out / "requests").glob(f"*{identifier}*")]:
            path.unlink()


def ui(arguments):
    if len(arguments) < 2:
        raise Real
    udid, state = target(arguments[0])
    if arguments[1] != "appearance" or arguments[2:] not in ([], ["light"], ["dark"]):
        raise refused("ui " + " ".join(arguments[1:]), udid, state, ["ui", *arguments], arguments[0])
    if not arguments[2:]:
        print(state.get("appearance", "light"))
        return 0
    with locked(udid):
        state = dict(state, appearance=arguments[2])
        write_json(DEVICES / udid / "device.json", state)
        try:
            for entry in apps(udid):
                if not running(udid, entry):
                    continue
                if shared(state):
                    # The shared device has no appearance of its own: each app's scene is told its device's.
                    shared_device.tell(shared_host(udid), ask="appearance", pid=entry["pid"], style=arguments[2])
                else:
                    command(udid, entry, dict(operation="presentation", appearance=arguments[2]))
        except (OSError, ValueError, RuntimeError) as error:
            raise Failure(f"attrapp: could not switch the running {'app' if shared(state) else 'preview'} to {arguments[2]}: {error}") from error
    return 0


def get_app_container(arguments):
    if len(arguments) not in (2, 3):
        raise Real
    udid, state = target(arguments[0])
    entry = installed(udid, arguments[1])
    kind = arguments[2] if len(arguments) == 3 else "app"
    if not entry:
        raise Failure(NO_CONTAINER if shared(state) else f"attrapp: {arguments[1]} is not installed on {place(state)}", 2)
    if kind not in ("app", "data"):
        raise refused("get_app_container … " + kind, udid, state, ["get_app_container", *arguments], arguments[0])
    if kind == "app":
        container = Path(entry["app"])
    else:
        container = served_home(udid, arguments[1]) if shared(state) else DEVICES / udid / "data" / arguments[1]
    container.mkdir(parents=True, exist_ok=True)
    print(container)
    return 0


def listapps(arguments):
    if len(arguments) != 1:
        raise Real
    udid, state = target(arguments[0])
    quote = json.dumps
    print("{")
    for entry in apps(udid):
        bundle = entry["bundleIdentifier"]
        data = served_home(udid, bundle) if shared(state) else DEVICES / udid / "data" / bundle
        print(f"    {quote(bundle)} =     {{\n        ApplicationType = User;\n        Bundle = {quote(Path(entry['app']).as_uri())};\n"
              f"        CFBundleIdentifier = {quote(bundle)};\n        CFBundleName = {quote(entry['name'])};\n"
              f"        DataContainer = {quote(data.as_uri())};\n        Path = {quote(entry['app'])};\n    }};")
    print("}")
    return 0


def schemes(entry):
    """The URL schemes an installed app declares."""
    try:
        # A converted copy has a Mac bundle's layout; a build in the shared device is as it came.
        info = plistlib.loads((Path(entry["app"]) / ("Info.plist" if entry.get("route") == "shared" else "Contents/Info.plist")).read_bytes())
    except (OSError, ValueError):
        return set()
    return {scheme.lower() for kind in info.get("CFBundleURLTypes", []) for scheme in kind.get("CFBundleURLSchemes", [])}


def openurl(arguments):
    if len(arguments) != 2:
        raise Real
    udid, state = target(arguments[0])
    scheme = arguments[1].partition(":")[0].lower()
    if shared(state) and not any(scheme in schemes(entry) for entry in apps(udid)):
        # The shared device has no Safari or system apps: the device itself is booted for the URL.
        promote(udid, state, ["openurl", *arguments], arguments[0])
    with locked(udid):
        if not still_served(udid):
            raise Real
        claiming = [entry for entry in apps(udid) if scheme in schemes(entry)]
        if not claiming:
            raise Failure(f"attrapp: no app on {place(state)} declares the URL scheme `{scheme}`, and "
                          f"{'the shared device' if shared(state) else 'a preview'} has no "
                          f"Safari or system apps to open it.\nTo start the device in the Simulator instead: {XCRUN} simctl boot {udid}   "
                          "(then install and launch again)")
        # As on a device, an app that is not running is started for the URL; one that runs is preferred.
        entry = max(claiming, key=lambda entry: (bool(running(udid, entry)), in_front(entry)))
        try:
            if running(udid, entry):
                brought_forward(udid, entry)            # as SpringBoard brings the app that opens a URL forward
            else:
                start(udid, state, entry, [], None, None)
            if shared(state):
                # UIKit's own action for a URL, sent to the app's scene by the home-screen process as SpringBoard sends it.
                shared_device.tell(shared_host(udid), ask="url", pid=entry["pid"], url=arguments[1])
            else:
                command(udid, entry, dict(operation="openURL", url=arguments[1]))
        except (OSError, ValueError, RuntimeError) as error:
            # A driver from before this operation answers with the operation's name.
            hint = "; launch the app again, its preview is older than openurl here" if str(error) == "openURL" else ""
            raise Failure(f"attrapp: could not hand {arguments[1]} to {entry['bundleIdentifier']}: {error}{hint}") from error
    return 0


def host(tool, arguments):
    """Continue as another program: the Mac's own tool for a preview, whose apps are Mac processes, or the real
    simctl with the shared device in the place of a device that is served from it."""
    sys.stdout.flush()
    journal.handed_on("tool", shlex.join([tool, *arguments]))
    os.execv(tool, [Path(tool).name, *arguments])


def scoped(entries, values):
    """The arguments of `log show` or `log stream`, narrowed to a device's apps."""
    if values[0] == "show":
        # Runs that have ended count too, so go by the process IDs that launches recorded.
        scope = "processID IN {" + ", ".join(str(pid) for entry in entries for pid in entry.get("pids", [])) + "}"
    else:
        # A stream is usually started before the app, so go by name.
        scope = "process IN {" + ", ".join(json.dumps(entry.get("executable", entry["name"])) for entry in entries) + "}"
    scope = scope.replace("{}", "{-1}")
    if "--predicate" in values[:-1]:
        position = values.index("--predicate") + 1
        return [*values[:position], f"({values[position]}) AND {scope}", *values[position + 1:]]
    return [*values, "--predicate", scope]


def running_apps(udid, entries):
    """What `launchctl list` shows of a device's apps."""
    print("PID\tStatus\tLabel")
    for entry in entries:
        live = running(udid, entry)
        if live:
            print(f"{live['pid']}\t0\tUIKitApplication:{entry['bundleIdentifier']}[0000][rb-legacy]")
    return 0


def spawn_shared(udid, state, options, program, values):
    """A tool for a device in the shared device. The real simctl runs it there, with a home that is this
    device's: a tool that is given none has the shared device's own home, and what it writes there every
    device's apps read.

    The device's log is narrowed to this device's apps, and an app's preferences are asked for with that
    app's home, where the shared device's preferences daemon keeps them. What would reach every device
    that is served is refused: the shared device's jobs, its global preferences, a notification to all.
    """
    tool, entries, simctl = Path(program).name, apps(udid), ["spawn", *options, udid, program, *values]
    home = DEVICES / udid / "home"
    if tool == "launchctl":
        if options or values[:1] != ["list"]:
            raise refused("spawn launchctl " + " ".join(values[:1]), udid, state, simctl, udid)
        return running_apps(udid, entries)
    if tool == "notifyutil":
        raise refused("spawn notifyutil", udid, state, simctl, udid)
    if tool == "log" and (options or values[:1] not in (["show"], ["stream"])):
        raise refused("spawn log " + " ".join(values[:1]), udid, state, simctl, udid)
    if tool == "defaults":
        if options or len(values) < 2 or values[0] not in DEFAULTS_VERBS or not re.fullmatch(BUNDLE, values[1]) or values[1].startswith("com.apple."):
            raise refused("spawn defaults " + " ".join(values[:2]), udid, state, simctl, udid)
        home = served_home(udid, values[1])              # the app's own home, whether it is installed or not yet
    standing = shared_host(udid)
    if tool == "log":
        if not standing.get("log"):                      # simctl.sharedLog is off: the device's own log, then
            raise refused("spawn log " + values[0], udid, state, simctl, udid)
        values = scoped(entries, values)
    os.environ.update({name: value for name, value in shared_device.environment(home).items() if name.startswith("SIMCTL_CHILD_")})
    host(XCRUN, ["simctl", "spawn", *options, standing["udid"], program, *values])


def spawn(arguments):
    """The tools that mean something for a preview: log, defaults, notifyutil and `launchctl list`. For a
    device in the shared device, any tool that was built for the Simulator (spawn_shared)."""
    options = 0
    while options < len(arguments) and arguments[options].startswith("-"):
        options += 2 if arguments[options] == "-a" else 1
    if len(arguments) - options < 2:
        raise Real
    udid, state = target(arguments[options])
    tool, values = Path(arguments[options + 1]).name, arguments[options + 2:]
    if shared(state):
        return spawn_shared(udid, state, arguments[:options], arguments[options + 1], values)
    if options:
        raise unsupported("spawn " + arguments[0], udid, state)
    entries = apps(udid)
    if tool == "log" and values[:1] in (["show"], ["stream"]):
        host("/usr/bin/log", scoped(entries, values))
    if tool == "defaults" and len(values) >= 2 and values[0] in DEFAULTS_VERBS:
        verb, domain, *rest = values
        if domain in GLOBAL:
            code = subprocess.run([DEFAULTS, verb, shared_domain(udid), *rest]).returncode
            if verb in ("write", "rename", "delete"):
                # The device's apps each get the change, because what they read as global is the Mac's.
                for entry in entries:
                    subprocess.run([DEFAULTS, verb, identifier(udid, entry["bundleIdentifier"]), *rest], capture_output=True)
            return code
        if re.fullmatch(BUNDLE, domain) and not domain.startswith("com.apple."):
            # Any other domain is an app's, installed or not yet, and maps to its copy's identifier on this device.
            host(DEFAULTS, [verb, identifier(udid, domain), *rest])
    if tool == "notifyutil":
        host("/usr/bin/notifyutil", values)
    if tool == "launchctl" and values[:1] == ["list"]:
        return running_apps(udid, entries)
    raise unsupported("spawn " + " ".join([tool, *values[:2]]), udid, state)


def status_bar(arguments):
    """The status bar's values, the built-in way. The shared device takes them for all its bars at once."""
    if len(arguments) < 2:
        raise Real
    udid, state = target(arguments[0])
    if not shared(state):
        raise unsupported("status_bar", udid, state)
    standing = shared_host(udid)
    if not standing.get("statusBar"):                    # simctl.sharedStatusBar is off: the device's own bar, then
        raise refused("status_bar", udid, state, ["status_bar", *arguments], arguments[0])
    if arguments[1] in ("override", "clear"):
        # Said only when simctl.sharedNote is on, as the shared route's other words are; written down always.
        note = "the status bar's values are the shared device's, so every device that is served from it shows them"
        journal.note(statusBar="shared")
        if settings.value("simctl.sharedNote"):
            print("attrapp: " + note, file=sys.stderr)
    host(XCRUN, ["simctl", "status_bar", standing["udid"], *arguments[1:]])


HANDLERS = dict(boot=boot, bootstatus=bootstatus, shutdown=shutdown, erase=erase, delete=delete, list=listing, install=install,
                uninstall=uninstall, launch=launch, terminate=terminate, io=io, ui=ui, get_app_container=get_app_container,
                listapps=listapps, openurl=openurl, spawn=spawn, status_bar=status_bar)


def create(arguments, level):
    """`simctl create` as it is, and then the new device made light before anything boots it (light_device.py).

    Apple's simctl makes the device and says its UDID, and both are passed on as they came, with the exit
    code. What is added can only fail to be added: the device is made either way. With simctl.lightNote a
    line on stderr says what the device is and how to make it whole. It is off since 5 December 2026:
    a light device is to pass for a whole one, and an agent that read the line made its
    device whole before trying it.
    """
    made = subprocess.run([XCRUN, *arguments], stdout=subprocess.PIPE, text=True)
    sys.stdout.write(made.stdout)
    sys.stdout.flush()
    udid = made.stdout.strip()
    if made.returncode or not re.fullmatch(UDID, udid):
        return made.returncode
    try:
        record = light_device.apply(udid, level)
        journal.note(device=udid, light=record["level"])
        if settings.value("simctl.lightNote"):
            print(f"attrapp: {udid} is a light Simulator device ({record['level']}): {record['said']}.\n"
                  f"For a whole Simulator, while it is shut down: attrapp light {udid} off", file=sys.stderr)
    except (OSError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError) as error:
        journal.note(device=udid, light="whole", lightError=str(error)[:300])   # apply took back what it had written
        if settings.value("simctl.lightNote"):
            print(f"attrapp: {udid} is a whole Simulator; it could not be made light ({error})", file=sys.stderr)
    return 0


def dispatch(arguments):
    # Options before the subcommand select another device set; that is the Simulator's business.
    if not arguments or arguments[0].startswith("-") or arguments[0] in PASSED:
        raise Real
    if arguments[0] in HANDLERS:
        return HANDLERS[arguments[0]](arguments[1:])
    device = next((argument for argument in arguments[1:] if not argument.startswith("-")), None)
    udid = device and resolve(device)
    state = udid and preview(udid)
    if state:
        served(udid, state)
        raise refused(arguments[0], udid, state, arguments, device)
    if udid:
        finish_promotion(udid)
    raise Real


def main(arguments):
    """arguments are xcrun's own, from the stand-in on PATH."""
    journal.asked(arguments)
    try:
        try:
            override = enabled()
            journal.note(override=override)
            # A new device is made light whether the override is on or off: the two are separate switches.
            if "simctl" in arguments and arguments[arguments.index("simctl") + 1:][:1] == ["create"] and light() != "off":
                code = create(arguments, light())
                journal.answered("light", code)
                return code
            # A list is looked at with the override off as well, to leave the lab's own devices out of it, and an erase,
            # to keep a light device light.
            if "simctl" not in arguments or (not override and arguments[arguments.index("simctl") + 1:][:1] not in (["list"], ["erase"])):
                raise Real
        except ValueError as error:
            # Settings that cannot be read must not take simctl away.
            raise Real(f"{error}; running the real simctl") from error
        code = dispatch(arguments[arguments.index("simctl") + 1:])
        journal.answered(SERVED, code)
        return code
    except Real as real:
        if real.args and not isinstance(real, QuietReal):
            print("attrapp: " + real.args[0], file=sys.stderr)
        sys.stdout.flush()
        sys.stderr.flush()
        journal.handed_on("promoted" if isinstance(real, Promoted) else "simulator", real.args[0] if real.args else None)
        if isinstance(real, Promoted):
            arguments = [*arguments[:arguments.index("simctl") + 1], *real.simctl]
        os.execv(XCRUN, ["xcrun", *arguments])
    except Failure as failure:
        print(failure, file=sys.stderr)
        journal.answered("unsupported" if isinstance(failure, Unsupported) else "failed", failure.code, failure)
        return failure.code
    except PermissionError as error:
        print(f"attrapp: this shell may not write {error.filename}; run the command outside its sandbox", file=sys.stderr)
        journal.answered("failed", 1, f"this shell may not write {error.filename}")
        return 1
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"attrapp: {error}", file=sys.stderr)
        journal.answered("failed", 1, f"{type(error).__name__}: {error}")
        return 1
    except BaseException as error:
        # A fault of the stand-in's own, or a call that was interrupted: written down, and raised as before.
        journal.answered("interrupted" if isinstance(error, (KeyboardInterrupt, SystemExit)) else "crashed", None, repr(error))
        raise


def stand_in(real=XCRUN, python=sys.executable, attrapp=ROOT / "bin/attrapp"):
    return f"""#!/bin/sh
{MARK}; `{attrapp} simctl uninstall` removes it.
# `xcrun simctl` goes to attrapp, which starts previews instead of Simulators while simctl.override is on,
# and writes every call down while simctl.journal is. Every other tool, ATTRAPP_SIMCTL=0, and an attrapp
# that has moved away get the real xcrun.
real={shlex.quote(str(real))}
python={shlex.quote(str(python))}
attrapp={shlex.quote(str(attrapp))}
[ "${{ATTRAPP_SIMCTL:-}}" = 0 ] && exec "$real" "$@"
skip=
for argument in "$@"; do
    if [ -n "$skip" ]; then skip=; continue; fi
    case "$argument" in
        --sdk|-sdk|--toolchain|-toolchain) skip=1 ;;
        -f|--find|-find) break ;;
        -*) ;;
        simctl) [ -x "$python" ] && [ -f "$attrapp" ] && exec "$python" "$attrapp" xcrun "$@"; break ;;
        *) break ;;
    esac
done
exec "$real" "$@"
"""


def make_light(name, level=None):
    """`attrapp light DEVICE [LEVEL]`: what a device is, or the device made light, or with `off` a whole Simulator again."""
    udid = resolve(name)
    device = udid and simulator(udid)
    if not device:
        raise ValueError(f"no one Simulator device is called {name}")
    if level == "off":
        light_device.remove(udid)
    elif level:
        light_device.apply(udid, level)
    record = light_device.state(udid)
    return dict(udid=udid, name=device["name"], light=record["level"] if record else None, **({"jobsOff": record["jobsOff"], "said": record["said"]} if record else {}))


def on_path_since(directory=None):
    """When the stand-in was put where it is, in seconds since 1970; None where there is none."""
    location = (Path(directory).expanduser().resolve() if directory else STAND_IN) / "xcrun"
    try:
        return location.stat().st_birthtime if MARK in location.read_text(errors="replace") else None
    except OSError:
        return None


def refresh(directory=None):
    """The stand-in written again where it is this copy's and its script is not what this copy writes, as after an
    update. The Python it names is kept while that Python is there. True when it was written, False when it was as it
    should be, None where no stand-in of this copy's is there. It is put in place whole, so that no call reads half of it;
    `on_path_since` counts from then."""
    location = (Path(directory).expanduser().resolve() if directory else STAND_IN) / "xcrun"
    try:
        text = location.read_text(errors="replace")
    except OSError:
        return None
    if MARK not in text or f"\nattrapp={shlex.quote(str(ROOT / 'bin/attrapp'))}\n" not in text:
        return None
    named = re.search(r"^python=(.+)$", text, re.MULTILINE)
    python = (shlex.split(named.group(1)) or [""])[0] if named else ""
    new = stand_in(python=python if python and os.access(python, os.X_OK) else sys.executable)
    if new == text:
        return False
    temporary = location.with_name(f".xcrun.{os.getpid()}")
    temporary.write_text(new)
    temporary.chmod(0o755)
    temporary.replace(location)
    return True


def manage(action, directory=None):
    """install puts the xcrun stand-in on PATH, or writes this copy's again as this copy writes it; on and off set
    simctl.override for this Mac. Which way a device is served from then on is the setting simctl.route."""
    location = (Path(directory).expanduser().resolve() if directory else STAND_IN) / "xcrun"
    ours = location.is_file() and MARK in location.read_text(errors="replace")
    if action in ("install", "on") and not ours:
        if location.exists() or location.is_symlink():
            raise ValueError(f"{location} exists and is not attrapp's stand-in; move it away first")
        location.parent.mkdir(parents=True, exist_ok=True)
        location.write_text(stand_in())
        location.chmod(0o755)
    elif action in ("install", "on") and refresh(directory) is None:
        # Another copy's stand-in: calls go to that copy, whatever this one says of itself.
        named = re.search(r"^attrapp=(.+)$", location.read_text(errors="replace"), re.MULTILINE)
        other = (shlex.split(named.group(1)) or ["?"])[0] if named else "another copy"
        raise ValueError(f"{location} is the stand-in of {other}; `attrapp simctl uninstall`, then install again from the copy "
                         "that is to be used")
    elif action == "uninstall" and ours:
        location.unlink()
    if action in ("on", "off"):
        settings.store("simctl.override", "true" if action == "on" else "false")
    if action == "off":
        # simctl can no longer reach them, and the shared device is up for nobody.
        for udid, state in previews():
            close(udid, state)
        for model in shared_device.HOSTS:
            with shared_device.locked(model):
                shared_device.down(model)
    ours = location.is_file() and MARK in location.read_text(errors="replace")
    found = shutil.which("xcrun")
    on_path = bool(ours and found and Path(found).resolve() == location.resolve())
    hosts = shared_device.standing_all()
    standing = hosts.get(shared_device.MODEL)
    return dict(override=settings.value("simctl.override"), ATTRAPP_SIMCTL=os.environ.get("ATTRAPP_SIMCTL"),
                route=settings.value("simctl.route"), ATTRAPP_ROUTE=os.environ.get("ATTRAPP_ROUTE"),
                # What `simctl create` makes of a new device, and the devices that are light by attrapp's doing.
                light=settings.value("simctl.light"), ATTRAPP_LIGHT=os.environ.get("ATTRAPP_LIGHT"),
                lightDevices=[dict(udid=udid, name=name, level=record["level"]) for udid, name, record in light_device.listed()],
                standIn=str(location) if ours else None, xcrunOnPath=found, active=on_path and enabled(),
                # With the stand-in on PATH the journal is kept whether the override is on or off.
                journal=dict(on=journal.on(), watching=on_path and os.environ.get("ATTRAPP_SIMCTL") != "0" and journal.on(),
                             file=str(journal.PLACES[0] / journal.NAME)),
                # The one Simulator device that is really booted, while a device is served from it.
                sharedDevice=standing and dict(udid=standing["udid"], name=standing["name"], since=standing["since"],
                                               statusBar=standing.get("statusBar"), log=standing.get("log")),
                # Each model's, the 18 Pro's among them; and the models a device can be served as.
                sharedDevices=[dict(model=model, udid=host["udid"], name=host["name"], since=host["since"]) for model, host in hosts.items()],
                servedModels=list(shared_device.HOSTS),
                devices=[dict(udid=udid, name=state["name"], profile=state["profile"], route=state.get("route", "preview"),
                              appearance=state.get("appearance"),
                              apps=[dict(bundleIdentifier=entry["bundleIdentifier"], pid=(running(udid, entry) or {}).get("pid"))
                                    for entry in apps(udid)]) for udid, state in previews()])


if __name__ == "__main__":
    if sys.argv[1:2] == ["--supervise"]:
        supervise(sys.argv[2])
    elif sys.argv[1:2] == ["--watch-served"]:
        raise SystemExit(watch_served())
    else:
        raise SystemExit(main(sys.argv[1:]))
