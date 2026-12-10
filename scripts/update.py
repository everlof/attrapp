"""Bringing this copy of attrapp up to date with the repository it was cloned from.

    attrapp update            the newest commit of the branch this copy follows, once its unit tests pass on this Mac;
                              then the stand-in and the daily job written again where their text changed, the light
                              devices that are shut down given the new home-screen process, and what came, by the
                              commits' subjects
    attrapp update --check    whether a newer one is out and what it brings; nothing is changed
    attrapp update --back     the commit this copy had before its last update; the daily job leaves it there until a
                              newer commit than the one it left comes out

A copy of attrapp is a git clone, and the public repository's main only moves forward: each publish is a commit on top of
the one before. So a copy that nobody changed is always brought forward by a fast-forward, and one with changes or
commits of its own is left as it is, with what is its own named. The new commit's unit tests run first, in a folder of
their own with this Mac's Python, and a commit whose tests fail here is not taken: the stand-in on PATH runs this
folder's code for every `xcrun simctl` on the Mac, and a copy that loads and is wrong would be in every agent's way.

What was done is kept beside the journal, in update.json: the last look at the repository, which `attrapp health` reads
so that it asks the network at most once a day, what the last update came to, and the updates, newest last, which
`--back` and the report read.
"""
import contextlib
import fcntl
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import time

import journal
import settings

ROOT = settings.ROOT
# How long a look at the repository holds for `attrapp health`, and how long health's own look may take.
FRESH, QUICK = 24 * 3600, 5
# How long the new commit's unit tests may take; on the lab's Mac they took 10 s.
TESTS = 900
# The updates kept in update.json.
KEPT = 20


def place():
    return journal.PLACES[0]


def remembered():
    """What update.json holds; {} where there is none."""
    try:
        found = json.loads((place() / "update.json").read_text())
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def remember(**values):
    """update.json with these values on top of what it held. A folder that cannot be written keeps nothing."""
    try:
        place().mkdir(mode=0o700, parents=True, exist_ok=True)
        # Health's look writes while an update may: each reads what the other wrote. Not update.lock, which an update
        # holds through the call, and which this process could not take again.
        with open(place() / "update.json.lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            found = {**remembered(), **values}
            temporary = place() / f"update.json.{os.getpid()}"
            temporary.write_text(json.dumps(found, indent=2) + "\n")
            temporary.replace(place() / "update.json")
    except OSError:
        found = {**remembered(), **values}
    return found


def git(root, *arguments, timeout=60):
    """git in `root`. It never waits for a password or a passphrase: a look that would have to ask fails instead."""
    environment = dict(os.environ, GIT_TERMINAL_PROMPT="0", LC_ALL="C")
    environment.setdefault("GIT_SSH_COMMAND", "ssh -o BatchMode=yes")
    try:
        return subprocess.run(["git", "-C", str(root), *arguments], capture_output=True, text=True, timeout=timeout, env=environment)
    except (OSError, subprocess.SubprocessError) as error:
        return subprocess.CompletedProcess(["git", *arguments], 1, "", str(error))


def followed(root):
    """The remote and the branch this copy follows: its upstream, else origin's main."""
    remote, _, branch = git(root, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}").stdout.strip().partition("/")
    return (remote, branch) if remote and branch else ("origin", "main")


def counted(root, there):
    """How many commits this copy has that `there` has not, and how many `there` has that this copy has not."""
    found = git(root, "rev-list", "--left-right", "--count", f"HEAD...{there}").stdout.split()
    return (int(found[0]), int(found[1])) if len(found) == 2 else (None, None)


def look(root=ROOT, fetch=True):
    """Where this copy stands against the branch it follows: what is newer there, and what is its own here."""
    remote, branch = followed(root)
    if fetch:
        fetched = git(root, "fetch", "--quiet", remote, branch)
        if fetched.returncode:
            return dict(remote=remote, branch=branch, error=f"git fetch {remote} {branch}: " + ((fetched.stderr or "").strip() or "failed")[-300:])
    head = git(root, "rev-parse", "--verify", "--quiet", "HEAD").stdout.strip()
    there = git(root, "rev-parse", "--verify", "--quiet", f"{remote}/{branch}^{{commit}}").stdout.strip()
    if not head or not there:
        return dict(remote=remote, branch=branch, error=f"this copy has no {remote}/{branch} to compare with" if head else "this folder is no git clone")
    ahead, behind = counted(root, there)
    coming = []
    for line in git(root, "log", "--format=%h %cs %s", "-30", f"HEAD..{there}").stdout.splitlines():
        commit, date, subject = (line.split(" ", 2) + ["", ""])[:3]
        coming.append(dict(commit=commit, date=date, subject=subject))
    changed = [line[3:] for line in git(root, "status", "--porcelain", "--untracked-files=no").stdout.splitlines()]
    return dict(remote=remote, branch=branch, head=head, there=there, behind=behind, ahead=ahead, changed=changed, coming=coming)


def looked(found):
    """What `attrapp health` keeps of a look: when, from which commit, and how far behind it was."""
    return dict(at=time.time(), head=found.get("head"), there=found.get("there"), behind=found.get("behind"), ahead=found.get("ahead"),
                newer=bool(found.get("behind")))


def quick(root=ROOT):
    """How new this copy is, for `attrapp health`: the last look while it is younger than a day and this copy has not
    moved since, else one that asks the repository for its newest commit only, in five seconds at the most. Offline,
    the last look or None."""
    known = remembered().get("looked")
    head = git(root, "rev-parse", "--verify", "--quiet", "HEAD").stdout.strip()
    if known and known.get("head") == head and time.time() - known.get("at", 0) < FRESH:
        return known
    remote, branch = followed(root)
    said = git(root, "ls-remote", remote, f"refs/heads/{branch}", timeout=QUICK)
    there = said.stdout.split()[0] if said.returncode == 0 and said.stdout.split() else None
    if not head or not there:
        return known
    if git(root, "cat-file", "-e", f"{there}^{{commit}}").returncode == 0:
        ahead, behind = counted(root, there)
        found = dict(at=time.time(), head=head, there=there, behind=behind, ahead=ahead, newer=bool(behind))
    else:
        # A commit this copy has never fetched is not one of its own: there is something newer, not yet counted.
        found = dict(at=time.time(), head=head, there=there, behind=None, ahead=None, newer=True)
    remember(looked=found)
    return found


def check(root=ROOT):
    """`attrapp update --check`: what a newer commit would bring, and whether `attrapp update` would take it."""
    found = look(root)
    if "error" not in found:
        remember(looked=looked(found))
    return dict(found, next=advice(found))


def advice(found):
    if "error" in found:
        return "Nothing can be said until the repository can be reached."
    if found["changed"]:
        return f"This copy has changes of its own in {len(found['changed'])} files; `attrapp update` leaves such a copy as it is."
    if found["ahead"]:
        return f"This copy has {found['ahead']} commits of its own; `attrapp update` leaves such a copy as it is."
    if found["behind"]:
        return f"`attrapp update` takes {commits(found['behind'], 'the newer')} once the unit tests pass on this Mac."
    return "Nothing: this copy is up to date."


def commits(number, which=""):
    """"1 commit", "3 commits", or with `which` "the newer commit", "the newer 3 commits"."""
    if number == 1:
        return f"{which} commit" if which else "1 commit"
    return f"{which} {number} commits" if which else f"{number} commits"


@contextlib.contextmanager
def alone():
    """One update at a time; a second one says so and does nothing."""
    place().mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(place() / "update.lock", "a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("another `attrapp update` is running") from None
        yield


def tests(root, commit):
    """The unit tests of `commit` as they would run in this copy once it were there: in a folder of their own, with this
    Mac's Python. They patch every tool of the Mac's that they reach, as this repository's tests must."""
    began = time.monotonic()
    archived = subprocess.run(["git", "-C", str(root), "archive", "--format=tar", commit], capture_output=True, timeout=120)
    if archived.returncode:
        return dict(passed=False, seconds=0, said=archived.stderr.decode(errors="replace").strip()[-300:])
    with tempfile.TemporaryDirectory(prefix="attrapp-update-") as folder:
        with tarfile.open(fileobj=io.BytesIO(archived.stdout)) as archive:
            try:
                archive.extractall(folder, filter="data")
            except TypeError:                        # a Python 3.11 from before the filters
                archive.extractall(folder)
        try:
            ran = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "scripts", "-p", "test_*.py"], cwd=folder,
                                 capture_output=True, text=True, timeout=TESTS)
        except subprocess.TimeoutExpired:
            return dict(passed=False, seconds=round(time.monotonic() - began), said=f"the tests took more than {TESTS} s")
    said = (ran.stderr or "").strip().splitlines()
    return dict(passed=ran.returncode == 0, seconds=round(time.monotonic() - began, 1),
                said="\n".join(said[-1:] if ran.returncode == 0 else said[-25:]))


def settle(root):
    """What the new code does once it is in place, run as the new code: the stand-in and the daily job written again where
    their text changed, and the light devices given its home-screen process (`settled`)."""
    try:
        done = subprocess.run([sys.executable, str(root / "bin/attrapp"), "update", "--settle"], capture_output=True, text=True, timeout=180)
    except (OSError, subprocess.SubprocessError) as error:
        return dict(error=str(error))
    if done.returncode:
        return dict(error=((done.stderr or done.stdout).strip() or f"exited {done.returncode}")[-300:])
    try:
        return json.loads(done.stdout)
    except ValueError:
        return dict(error="no answer")


def settled():
    """`attrapp update --settle`: the stand-in on PATH written again where it is this copy's and its script changed, the
    daily job and the recorder's as the settings want them, and the light devices that are shut down made light again
    with this copy's home-screen process where they have another (light_device.renew). That build is kept, for
    `attrapp health` to name the devices that were booted meanwhile."""
    import daily
    import light_device
    import recorder
    import simctl
    made = {}
    for name, step in (("standIn", simctl.refresh), ("daily", daily.sync), ("recorder", recorder.sync), ("light", light_device.renew)):
        try:
            made[name] = step()
        except (OSError, ValueError, RuntimeError, AssertionError, subprocess.SubprocessError) as error:
            made[name] = dict(error=str(error))
    if made["light"].get("home"):
        remember(home=made["light"]["home"])
    return made


def update(root=ROOT, auto=False):
    """`attrapp update`, and the daily job's: the newest commit, where this copy may be brought there. What came of it is
    kept as `last` in update.json, and an update also in `updates`."""
    with alone():
        found = look(root)
        if "error" not in found:
            remember(looked=looked(found))
        if "error" in found:
            result = dict(done="nothing", why=found["error"])
        elif found["changed"] or found["ahead"]:
            result = dict(done="refused", why=advice(found), changed=found["changed"][:20], ahead=found["ahead"])
        elif not found["behind"]:
            result = dict(done="nothing", why="up to date", commit=found["head"][:7])
        elif auto and remembered().get("held") == found["there"]:
            result = dict(done="nothing", why=f"held at {found['head'][:7]} by `attrapp update --back` until a newer commit than "
                                              f"{found['there'][:7]} comes out")
        else:
            result = forward(root, found, auto)
        remember(last=dict(result, at=time.time(), auto=auto))
        return result


def forward(root, found, auto):
    """The fast-forward itself, once the new commit's tests have passed here."""
    tested = tests(root, found["there"])
    if not tested["passed"]:
        return dict(done="refused", why=f"the unit tests of {found['there'][:7]} did not pass on this Mac", tests=tested)
    moved = git(root, "merge", "--ff-only", "--quiet", found["there"])
    if moved.returncode:
        return dict(done="refused", why="git merge --ff-only: " + (moved.stderr.strip() or "failed")[-300:])
    entry = dict(at=time.time(), day=time.strftime("%Y-%m-%d"), commit=found["head"], to=found["there"], commits=found["behind"], auto=auto)
    remember(updates=(remembered().get("updates") or [])[-(KEPT - 1):] + [entry], held=None)
    return dict(done="updated", commit=found["there"][:7], left=found["head"][:7], came=[f"{each['date']} {each['subject']}" for each in found["coming"]],
                tests=dict(seconds=tested["seconds"], said=tested["said"]), settled=settle(root),
                next=f"`attrapp update --back` returns to {found['head'][:7]}.")


def back(root=ROOT):
    """`attrapp update --back`: the commit before the last update, with the commit it left held, so that the daily job
    does not take it again."""
    with alone():
        updates = remembered().get("updates") or []
        if not updates:
            raise RuntimeError("this copy has not been updated by attrapp, so there is nothing to go back to")
        last = updates[-1]
        head = git(root, "rev-parse", "--verify", "--quiet", "HEAD").stdout.strip()
        if head != last["to"]:
            raise RuntimeError(f"this copy is at {head[:7]}, not at {last['to'][:7]}, where its last update left it; go back by hand with git")
        changed = git(root, "status", "--porcelain", "--untracked-files=no").stdout.splitlines()
        if changed:
            raise RuntimeError(f"this copy has changes of its own in {len(changed)} files; going back leaves such a copy as it is")
        moved = git(root, "reset", "--keep", "--quiet", last["commit"])
        if moved.returncode:
            raise RuntimeError("git reset --keep: " + (moved.stderr.strip() or "failed")[-300:])
        remember(updates=updates[:-1], held=last["to"], last=dict(done="back", at=time.time(), commit=last["commit"][:7], left=last["to"][:7]))
        return dict(done="back", commit=last["commit"][:7], left=last["to"][:7], settled=settle(root),
                    next=f"The daily job leaves this copy here until a newer commit than {last['to'][:7]} comes out; `attrapp update` takes it now.")
