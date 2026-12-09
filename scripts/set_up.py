"""`attrapp setup`: attrapp put in place on this Mac in one command, as the README's Quick start does by hand.

    bin/attrapp setup [--directory DIR]

It links `attrapp` into the folder the xcrun stand-in goes to, ~/.local/bin unless given, puts the stand-in there,
and has every new iPhone device boot almost empty unless this Mac has chosen a level already. Then it says what stands
in the way, from `attrapp health`: Apple's tools that cannot run, a Mac without the runtime light devices run on, a
PATH that finds Apple's xcrun first, with the lines for the user's shell. It writes into no shell file; a user adds
those lines, and `attrapp health` says `well` once they hold. Run again, it changes nothing that is in place, and it
replaces nothing that is not attrapp's.
"""
from pathlib import Path

import health
import settings
import simctl


def link(folder):
    """`attrapp` in the folder, a link to this copy's: what was found there and what became of it."""
    ours, there = settings.ROOT / "bin/attrapp", folder / "attrapp"
    if there.is_symlink() and there.resolve() == ours.resolve():
        return dict(done="in place", at=str(there))
    if there.is_symlink() or there.exists():
        # Another copy's, or something of the user's: theirs to move, not this command's.
        return dict(done="left", at=str(there), why=f"it is {there.resolve() if there.is_symlink() else 'a file'}, not this copy's attrapp",
                    do=f"`rm {there}` and run setup again, if this copy is the one to use")
    folder.mkdir(parents=True, exist_ok=True)
    there.symlink_to(ours)
    return dict(done="linked", at=str(there), to=str(ours))


def stand_in(directory):
    """The xcrun stand-in in the folder: put there, written again as this copy writes it, or left where something
    else has the name."""
    try:
        status = simctl.manage("install", directory)
    except ValueError as error:                       # an xcrun there that is not attrapp's
        return dict(done="left", why=str(error))
    return dict(done="in place", at=status["standIn"])


def light():
    """simctl.light: empty, unless this Mac has a level of its own in settings.local.json, which is kept."""
    chosen = settings.read(settings.LOCAL).get("simctl", {}).get("light")
    if chosen is not None:
        return dict(done="kept", level=chosen)
    return dict(done="set", level=settings.store("simctl.light", "empty"))


def setup(directory=None):
    folder = Path(directory).expanduser().resolve() if directory else simctl.STAND_IN
    did = dict(link=link(folder), standIn=stand_in(directory), light=light())
    found = health.findings(directory=directory)
    return dict(did=did, verdict=found["verdict"],
                findings=[dict(weight=each["weight"], seen=each["seen"], do=each["do"], **({"calls": each["calls"]} if each.get("calls") else {}))
                          for each in found["findings"] if each["weight"] != "note"],
                next="Do what each finding says, then open a new Terminal window, start the app your agents run in again, and run "
                     "`attrapp health`, which says `well` once nothing stands in the way. Setup wrote into no shell file."
                     if found["verdict"] != "well" else "Nothing stands in the way. `attrapp health` says how it goes from now on.")
