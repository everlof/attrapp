#!/usr/bin/env python3
"""Whether what a session set in the almost-empty device outlives the daemon that holds it, when the home-screen
process ends idle daemons (HOMESCREEN_IDLE_EXIT, TODO T38).

    idle_exit_device.py status-bar LABEL [SECONDS]

Boots the lab's almost-empty device with lazy start and idle exit after SECONDS (30 unless given), opens the lab's
probe app, sets the status bar with `simctl status_bar override`, takes a picture, waits until the home-screen
process has ended systemstatusd, which holds those values, or two minutes have passed, takes another and counts
the pixels of the bar that differ. Both pictures, the home-screen process's log and result.json go to
evidence/LABEL; the device is shut down again.
"""
import json
import subprocess
import sys
import time

import signals_device as signals
import xctest_device as xctest

ROOT = xctest.ROOT
PROBE = ROOT / "build/simctl-probe-sim-2/SimulacrumProbe.app"


def ended(out, name):
    """The daemons the home-screen process has ended by now whose names start with `name`."""
    lines = (out / "home.ndjson").read_text(errors="replace").splitlines()
    return [json.loads(line)["detail"] for line in lines if '"idle daemon ended"' in line and f'"name":"{name}' in line]


def status_bar(label, seconds):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    udid, state = xctest.device(xctest.NAMES["empty"])
    assert state == "Shutdown", f"{xctest.NAMES['empty']} is {state}; shut it down first"
    result = dict(label=label, idleExit=seconds, steps={})
    began = time.time()
    try:
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out, lazy="services", idle_exit=seconds)
        signals.step(result, "install", "install", udid, str(PROBE), limit=300)
        signals.step(result, "launch", "launch", udid, "dev.scratch.simulacrum.probe")
        signals.step(result, "override", "status_bar", udid, "override", "--time", "9:41", "--batteryLevel", "42", "--cellularBars", "2")
        time.sleep(3)
        xctest.simctl("io", udid, "screenshot", str(out / "set.png"), limit=60)
        settled = signals.until(lambda: ended(out, "systemstatusd"), 120, step_seconds=2)
        result["systemstatusdEnded"] = ended(out, "systemstatusd")
        time.sleep(5)
        xctest.simctl("io", udid, "screenshot", str(out / "after.png"), limit=60)
        whole, under = xctest.tool.differing(out / "set.png", out / "after.png"), xctest.tool.differing_under_bar(out / "set.png", out / "after.png")
        result["barPixelsDiffering"] = None if whole is None or under is None else whole - under
        signals.say(f"systemstatusd {'ended' if settled else 'not ended in 120 s'}; the bar differs in {result['barPixelsDiffering']} pixels")
    except (AssertionError, subprocess.SubprocessError, OSError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        signals.say("stopped:", result["stopped"])
    finally:
        xctest.simctl("shutdown", udid, limit=300)
        xctest.leave_empty(udid)
        result["secondsUp"] = round(time.time() - began, 1)
        (out / "result.json").write_text(json.dumps(result, indent=1) + "\n")
    return result


def main():
    arguments = sys.argv[1:]
    if arguments[:1] == ["status-bar"] and len(arguments) in (2, 3):
        result = status_bar(arguments[1], int(arguments[2]) if len(arguments) == 3 else 30)
        raise SystemExit(0 if "stopped" not in result else 1)
    raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
