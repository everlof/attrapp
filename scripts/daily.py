"""The daily job: attrapp brought up to date, and its weekly report sent, where this Mac's owner said yes to each.

    attrapp daily             what the job does each time launchd starts it: an update where update.auto is on and the
                              last one was tried a day ago, and the report where stats.send is on and the last one went
                              a week ago; nothing in between

The job is a launch agent of the user's, ~/Library/LaunchAgents/io.github.everlof.attrapp.plist, started at login and
every four hours. It is there while update.auto or stats.send is on and goes when both are off: `attrapp settings` puts
it in place or takes it away when either changes, and an update writes it again where its text changed. macOS tells
the user once that a background item was added and lists it in System Settings, General, Login Items. Turned off
there it no longer runs, and `attrapp health` says so once it has not run for two days. What each start did is kept
beside the journal in daily.json, which health reads.
"""
import json
import os
import pathlib
import plistlib
import subprocess
import sys
import time

import journal
import settings

ROOT = settings.ROOT
LABEL = "io.github.everlof.attrapp"
AGENTS = pathlib.Path.home() / "Library/LaunchAgents"
EVERY = 4 * 3600
# A little under a day and a week, so that a job started every four hours keeps its day.
DAY, WEEK = 20 * 3600, 6.5 * 86400
# What the job's errors may take beside the journal before the file starts again.
ERRORS = 2 ** 20


def plist_path():
    return AGENTS / f"{LABEL}.plist"


def job(python=None):
    """The launch agent as this copy writes it: this copy's command, run by the Python that runs this."""
    return dict(Label=LABEL, ProgramArguments=[python or sys.executable, str(ROOT / "bin/attrapp"), "daily"], StartInterval=EVERY, RunAtLoad=True,
                ProcessType="Background", LowPriorityIO=True, Nice=10, WorkingDirectory=str(ROOT), StandardOutPath="/dev/null",
                StandardErrorPath=str(journal.PLACES[0] / "daily.err"))


def wanted():
    """Whether this Mac's owner wants anything of the job."""
    return bool(settings.value("update.auto") or settings.value("stats.send"))


def launchctl(*arguments):
    try:
        return subprocess.run(["/bin/launchctl", *arguments], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as error:
        return subprocess.CompletedProcess(["launchctl", *arguments], 1, "", str(error))


def domain():
    return f"gui/{os.getuid()}"


def loaded():
    return launchctl("print", f"{domain()}/{LABEL}").returncode == 0


def owner():
    """The attrapp that the job in place runs, where it is another copy's that is still there; else None. A Mac has one
    job of this name, and each copy leaves another's alone."""
    try:
        program = plistlib.loads(plist_path().read_bytes())["ProgramArguments"][1]
    except (OSError, ValueError, KeyError, IndexError, TypeError, plistlib.InvalidFileException):
        return None
    return program if program != str(ROOT / "bin/attrapp") and pathlib.Path(program).exists() else None


def sync():
    """The job in place, as this copy writes it, while update.auto or stats.send is on; gone while both are off. The job of
    another copy of attrapp that is still there is left as it is."""
    path = plist_path()
    another = owner()
    if another:
        return dict(job=False, another=another, error=None if not wanted() else
                    f"the daily job in place runs the attrapp at {another}; turn update.auto and stats.send off there first")
    if not wanted():
        if path.exists() or loaded():
            launchctl("bootout", f"{domain()}/{LABEL}")
            path.unlink(missing_ok=True)
            return dict(job=False, removed=str(path))
        return dict(job=False)
    made = plistlib.dumps(job())
    same = path.exists() and path.read_bytes() == made
    if not same:
        journal.PLACES[0].mkdir(mode=0o700, parents=True, exist_ok=True)       # where launchd puts the job's errors
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f".{path.name}.{os.getpid()}")
        temporary.write_bytes(made)
        temporary.replace(path)
    if same and loaded():
        return dict(job=True, plist=str(path), loaded=True)
    launchctl("bootout", f"{domain()}/{LABEL}")       # the job as it was, where it was loaded
    for _ in range(10):
        # launchd may still be taking the old one away: "Bootstrap failed: 5: Input/output error" until it has.
        done = launchctl("bootstrap", domain(), str(path))
        if done.returncode == 0 or loaded():
            return dict(job=True, plist=str(path), loaded=True)
        time.sleep(0.5)
    return dict(job=True, plist=str(path), loaded=False,
                error=(done.stderr or done.stdout).strip()[-300:] + "; a sandboxed shell may not do this: run the same command in Terminal")


def read():
    """What daily.json holds: when the job last ran, and what it did."""
    try:
        found = json.loads((journal.PLACES[0] / "daily.json").read_text())
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def status():
    """For `attrapp health` and the bundle, from files only: whether the job is wanted and in place, and what it did."""
    try:
        want = wanted()
    except ValueError:
        want = None
    try:
        since = plist_path().stat().st_mtime
    except OSError:
        since = None
    return dict(read(), wanted=want, plist=since is not None, plistSince=since)


def run():
    """One start of the job. Each piece that is on and due, and what came of it, kept in daily.json."""
    import stats
    import update
    began, last = time.time(), read()
    last.pop("error", None)
    try:
        auto, send = settings.value("update.auto"), settings.value("stats.send")
    except ValueError as error:                        # settings that cannot be read: nothing is done until they can
        auto = send = False
        last["error"] = str(error)
    did = {}
    if auto and began - last.get("tried", 0) >= DAY:
        try:
            did["update"] = update.update(auto=True)
        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
            did["update"] = dict(done="nothing", why=f"{type(error).__name__}: {error}")
        if not str(did["update"].get("why", "")).startswith("git fetch"):    # offline: tried again at the next start
            last["tried"] = began
    if send and began - stats.last_sent() >= WEEK:
        did["stats"] = stats.send()
    trim(journal.PLACES[0] / "daily.err")
    # Each piece keeps what came of it last: a start that only sent the report must not lose the update it refused.
    record = dict(last, ran=began, did={**(last.get("did") or {}), **did})
    try:
        journal.PLACES[0].mkdir(mode=0o700, parents=True, exist_ok=True)
        temporary = journal.PLACES[0] / f"daily.json.{os.getpid()}"
        temporary.write_text(json.dumps(record, indent=2, default=str) + "\n")
        temporary.replace(journal.PLACES[0] / "daily.json")
    except OSError:
        pass
    return dict(ran=time.strftime("%Y-%m-%d %H:%M", time.localtime(began)), updateAuto=auto, statsSend=send, did=did)


def trim(path):
    try:
        if path.stat().st_size > ERRORS:
            path.write_text("")
    except OSError:
        pass
