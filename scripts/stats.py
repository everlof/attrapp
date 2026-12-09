"""The weekly report, sent where this Mac's owner said yes: what `attrapp health --report` prints, and nothing else.

    attrapp stats             whether reports are sent and where to, when the last one went, and what it held
    attrapp stats --send      one sent now, whatever the setting says: whoever types it says yes to this one

A report holds counts, versions and words from the lists in health.py, and a random number for the installation;
`fit` there holds every report to that before it leaves. With stats.send on, the daily job (daily.py) sends one a week
to the address in stats.to, the project's collector, which takes only a report made of those words and keeps no IP
address (collector/README.md). A copy of each report that went is kept beside the journal, in sent/, the latest
eight, so that what left the Mac can always be read again.

How often each of attrapp's own commands ran is part of a report: this file counts them by name, a day at a time,
in commands.json beside the journal. Nothing else of a command is kept.
"""
import fcntl
import json
import os
import subprocess
import time

import journal
import settings

# The days commands.json keeps, and the reports sent/ keeps.
DAYS, COPIES = 35, 8


def place():
    return journal.PLACES[0]


def count(operation):
    """One more run of an attrapp command, by its name. A folder that cannot be written keeps nothing."""
    try:
        place().mkdir(mode=0o700, parents=True, exist_ok=True)
        with open(place() / "commands.json", "a+") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            handle.seek(0)
            try:
                days = json.loads(handle.read() or "{}")
            except ValueError:
                days = {}
            today = days.setdefault(time.strftime("%Y-%m-%d"), {})
            today[operation] = today.get(operation, 0) + 1
            for day in sorted(days)[:-DAYS]:
                del days[day]
            handle.seek(0)
            handle.truncate()
            handle.write(json.dumps(days, sort_keys=True))
    except (OSError, ValueError, TypeError, AttributeError):
        pass


def commands(hours=168.0):
    """How often each command ran on the days these hours reach back to, by name."""
    try:
        days = json.loads((place() / "commands.json").read_text())
    except (OSError, ValueError):
        return {}
    first = time.strftime("%Y-%m-%d", time.localtime(time.time() - hours * 3600))
    found = {}
    for day, counts in days.items() if isinstance(days, dict) else ():
        if day >= first and isinstance(counts, dict):
            for name, number in counts.items():
                if isinstance(number, int):
                    found[name] = found.get(name, 0) + number
    return found


def remembered():
    """What stats.json holds: when a report last went and where, and the last error."""
    try:
        found = json.loads((place() / "stats.json").read_text())
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def remember(**values):
    found = {**remembered(), **values}
    try:
        place().mkdir(mode=0o700, parents=True, exist_ok=True)
        temporary = place() / f"stats.json.{os.getpid()}"
        temporary.write_text(json.dumps(found, indent=2) + "\n")
        temporary.replace(place() / "stats.json")
    except OSError:
        pass
    return found


def last_sent():
    return remembered().get("sent", 0)


def send(hours=168.0, to=None):
    """One report sent to `to`, else to stats.to, with curl, whose certificates are the Mac's own whatever Python this
    is. What went is kept in sent/. It never raises: what went wrong is kept and returned."""
    import health
    try:
        to = to or settings.value("stats.to")
    except ValueError as error:
        remember(error=str(error), failed=time.time())
        return dict(sent=False, why=str(error))
    if not to:
        return dict(sent=False, why="stats.to is empty: there is no address to send to yet")
    try:
        made = health.report(hours)
        body = json.dumps(made, separators=(",", ":"))
        done = subprocess.run(["/usr/bin/curl", "--silent", "--show-error", "--fail-with-body", "--max-time", "30", "--request", "POST",
                               "--header", "Content-Type: application/json", "--user-agent", f"attrapp/{(made.get('attrapp') or {}).get('commit') or 'unknown'}",
                               "--data-binary", "@-", to], input=body, capture_output=True, text=True, timeout=60)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        remember(error=f"{type(error).__name__}: {error}"[:300], failed=time.time())
        return dict(sent=False, why=f"{type(error).__name__}: {error}"[:300])
    if done.returncode:
        why = ((done.stdout or "").strip() + " " + (done.stderr or "").strip()).strip()[:300] or f"curl exited {done.returncode}"
        remember(error=why, failed=time.time())
        return dict(sent=False, why=why)
    stamp = time.strftime("%Y-%m-%d-%H%M%S")
    try:
        (place() / "sent").mkdir(mode=0o700, parents=True, exist_ok=True)
        (place() / "sent" / f"{stamp}.json").write_text(json.dumps(made, indent=2) + "\n")
        for old in sorted((place() / "sent").glob("*.json"))[:-COPIES]:
            old.unlink()
    except OSError:
        pass
    remember(sent=time.time(), to=to, error=None, failed=None)
    return dict(sent=True, to=to, copy=str(place() / "sent" / f"{stamp}.json"), answer=(done.stdout or "").strip()[:200])


def copies():
    return sorted((place() / "sent").glob("*.json"))


def status():
    """`attrapp stats`: the setting, the address, the last report that went and what it held, and the last error."""
    try:
        on, to = settings.value("stats.send"), settings.value("stats.to")
    except ValueError as error:
        on, to = None, str(error)
    known, kept = remembered(), copies()
    when = known.get("sent")
    return dict(send=on, to=to, lastSent=when and time.strftime("%Y-%m-%d %H:%M", time.localtime(when)),
                nextDue=on and to and time.strftime("%Y-%m-%d", time.localtime(max(when or 0, time.time() - 7 * 86400) + 7 * 86400)),
                error=known.get("error"), copies=[str(path) for path in kept],
                lastReport=json.loads(kept[-1].read_text()) if kept else None,
                next="`attrapp health --report` prints what the next report would hold. `attrapp settings stats.send true` sends one a week, "
                     "`false` stops it; `attrapp stats --send` sends one now.")
