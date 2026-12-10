#!/usr/bin/env python3
"""Ask the lab's booted device about its status bar: the home-screen process, and the app in front.

    ask_statusbar.py OUT SHELL APP [--overrides]

The device is the lab's own, "SIMULACRUM EMPTY", already booted and kept up: as a whole Simulator by
`empty_device.py referee LABEL APP --hold=SECONDS` (SHELL is then SpringBoard), or as the lab's by
`HOME_KEEP=SECONDS empty_device.py app LABEL APP` (SHELL is homescreen). APP is the app's process name.
OUT is a new folder; into it go

    default.png           the device's screenshot as it is
    shell-1.txt           what was posted to UIKit's status bar server, the overrides in force, the windows
                          of the home-screen process and every view in them
    shell-2.txt           each status bar found there: where it is, its style, what it avoids, its data
    app-1.txt             the app's scene: the settings the home-screen process gave it, and what it asked for
    override-NAME.png     with --overrides: the screenshot after `simctl status_bar DEVICE override …` for
                          four groups of values ("time" is the time alone, set to 9:41), each with the
                          command's own list beside it, and after-clear.png at the end

This is how the values a whole Simulator's SpringBoard shows were read (docs/knowledge/techniques.md, "The
status bar"), and the override screenshots of the two kinds of boot are what was compared pixel for pixel.
The questions are debugger expressions: lldb attaches to the home-screen process and to the app for some
seconds each (SpringBoard stood still for half a minute per attach at a load of 50). Only processes under
this device's own launchd are touched; another booted Simulator's SpringBoard has the same name and is not.
"""
import pathlib
import re
import subprocess
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "device"))
import empty_device

C = lambda name: f'(Class)NSClassFromString(@"{name}")'       # the debugger knows no class by name in these processes
WINDOWS = f'[{C("UIWindow")} allWindowsIncludingInternalWindows:YES onlyVisibleWindows:YES]'
OVERRIDES = (("time", ["--time", "9:41"]),
             ("all", ["--time", "9:41", "--batteryLevel", "50", "--batteryState", "charging", "--wifiBars", "1", "--cellularMode", "active", "--cellularBars", "3",
                      "--operatorName", "attrapp", "--dataNetwork", "lte"]),
             ("low", ["--time", "9:41", "--cellularMode", "notSupported", "--wifiMode", "failed", "--batteryState", "discharging", "--batteryLevel", "15"]),
             # Searching is drawn moving, and SpringBoard's Dynamic Island comes out for a battery that is charged:
             # this one cannot be compared by one screenshot.
             ("searching", ["--time", "9:41", "--cellularMode", "searching", "--dataNetwork", "5g", "--wifiMode", "searching", "--batteryState", "charged", "--batteryLevel", "100"]))


def limited(command, seconds):
    """A command's output, ended when it takes longer: simctl waits for ever when the device's bridge does not answer."""
    child = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        return child.communicate(timeout=seconds)[0]
    except subprocess.TimeoutExpired:
        child.kill()
        return (child.communicate()[0] or "") + f"\n[no answer in {seconds} s: ended]\n"


def main():
    if len(sys.argv) < 4:
        raise SystemExit(__doc__)
    out, shell, app = pathlib.Path(sys.argv[1]), sys.argv[2], sys.argv[3]
    udid, state = empty_device.device()
    assert state == "Booted", f"{empty_device.NAME} is {state}"
    out.mkdir(parents=True)                      # a label is used once
    started = time.time()
    inside = {row["name"]: row["pid"] for row in reversed(empty_device.weigh(udid)["inTheDevice"])}

    def ask(pid, name, expressions, seconds=120):
        """One debugger session on a process: each expression, then detach and let the process go on."""
        script = out / f"{name}.lldb"
        script.write_text("\n".join(expressions) + "\nprocess detach\n")
        began = time.time()
        text = limited(["/usr/bin/lldb", "-b", "-p", str(pid), "-o", f"command source -e 0 {script}"], seconds)
        subprocess.run(["kill", "-CONT", str(pid)], capture_output=True)       # a process lldb has left can be left stopped
        (out / f"{name}.txt").write_text(text)
        print(f"{name}: {len(text)} characters in {time.time() - began:.1f} s", flush=True)
        return text

    def shot(name):
        limited(empty_device.SIMCTL + ["io", udid, "screenshot", str(out / f"{name}.png")], 60)
        print(f"{name}.png at {time.strftime('%H:%M:%S')}", flush=True)

    def status_bar(*arguments):
        text = limited(empty_device.SIMCTL + ["status_bar", udid, *arguments], 60).strip()
        print(f"simctl status_bar {' '.join(arguments)[:90]}: {text[:300] or 'done'}", flush=True)
        return text

    print(f"{shell} {inside.get(shell)}, {app} {inside.get(app)}", flush=True)
    assert inside.get(shell), f"no {shell} runs in {empty_device.NAME}"
    shot("default")
    first = ask(inside[shell], "shell-1", [
        f'expr -l objc -O -- [{C("STUIStatusBarDataConverter")} convertData:(void *)[{C("UIStatusBarServer")} getStatusBarData] fromReferenceData:nil]',
        f'expr -l objc -O -- [[{C("STUIStatusBarDataBroadcaster")} sharedInstance] currentData]',
        f"expr -l objc -O -- {WINDOWS}",
        f'expr -l objc -O -- [(id){WINDOWS} valueForKey:@"windowLevel"]',
        f'expr -l objc -O -- [(id)[{C("UIApplication")} sharedApplication] statusBar]',
        f'expr -l objc -O -- [(id){WINDOWS} valueForKey:@"recursiveDescription"]'])
    bars = sorted(set(re.findall(r"<STUIStatusBar_Wrapper: (0x[0-9a-f]+)", first)))
    print(f"status bars in {shell}: {bars}", flush=True)
    questions = []
    for bar in bars:
        inner = f"[(id){bar} statusBar]"
        questions += [f"script print('=== bar {bar}')", f"expr -l objc -O -- (id){bar}", f"expr -l objc -O -- [(id){bar} window]", f"expr -l objc -O -- [(id){bar} superview]",
                      f"expr -l objc -O -- [(id)[(id){bar} superview] superview]", f"expr -l objc -- (bool)[(id){bar} isHidden]", f"expr -l objc -- (double)[(id){bar} alpha]",
                      f"expr -l objc -O -- [(id){bar} styleRequest]", f"expr -l objc -- (long)[(id){bar} currentResolvedStyle]", f"expr -l objc -- (long)[(id){bar} _requestedResolvedStyle]",
                      f"expr -l objc -- (long)[(id){bar} currentStyle]", f"expr -l objc -- (long)[(id){bar} legibilityStyle]", f"expr -l objc -O -- [(id){bar} foregroundColor]",
                      f"expr -l objc -O -- [(id){bar} styleDelegate]", f"expr -l objc -O -- [(id){bar} enabledPartIdentifiers]", f"expr -l objc -O -- [(id){bar} disabledPartIdentifiers]",
                      f'expr -l objc -O -- [(id){bar} valueForKey:@"avoidanceFrame"]', f"expr -l objc -- (long)[(id){bar} orientation]", f"expr -l objc -- (long)[(id){bar} mode]",
                      f"expr -l objc -O -- [(id){inner} currentData]", f"expr -l objc -O -- [(id){inner} currentAggregatedData]", f"expr -l objc -O -- [(id){inner} styleAttributes]",
                      f"expr -l objc -O -- [(id){inner} displayItemStates]"]
    if questions:
        ask(inside[shell], "shell-2", questions)
    if inside.get(app):
        scene = f'[(id)[(id)[{C("UIApplication")} sharedApplication] connectedScenes] anyObject]'
        ask(inside[app], "app-1", [f"expr -l objc -O -- [(id)[(id){scene} _FBSScene] settings]", f"expr -l objc -O -- [(id)[(id){scene} _FBSScene] clientSettings]",
                                   f'expr -l objc -O -- [(id)[{C("UIScreen")} mainScreen] valueForKey:@"_exclusionArea"]',
                                   f'expr -l objc -O -- [(id)[(id){scene} statusBarManager] valueForKey:@"statusBarFrame"]'])
    if "--overrides" in sys.argv:
        for name, arguments in OVERRIDES:
            status_bar("clear")
            status_bar("override", *arguments)
            time.sleep(2.5)                      # the bar animates a change
            shot(f"override-{name}")
            (out / f"override-{name}-list.txt").write_text(status_bar("list") + "\n")
        status_bar("clear")                      # SpringBoard keeps overrides over a restart
        time.sleep(2.5)
        shot("after-clear")
    print(f"asking took {time.time() - started:.0f} s", flush=True)


if __name__ == "__main__":
    main()
