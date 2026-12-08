#!/usr/bin/env python3
"""What a lab device weighs over ten minutes, in both of the ways memory is counted: the memory its processes own,
as Activity Monitor counts it (phys_footprint: resident, compressed and swapped out alike, shared memory once), and
the sum of their resident sizes, which counts the system's shared libraries once for each process and so comes out
larger (13 GB against 30 GB for a whole Simulator, memory-whole-1). Another Mac's Simulator was reported at 3.6 GB
in some 200 processes where this lab weighs whole ones at 10 to 14 GB; this measurement is the lab's side of that
(6 December).

    memory_device.py run LABEL MODE [MINUTES]

MODE is `whole`, the lab's slim device booted with every launch job on, or `empty`, the almost-empty device as a
device made through the stand-in boots now (the keyboard, notifications, the frameworks' daemons on demand, idle
daemons ended after 60 s, the permission questions answered). The device is weighed every ten seconds from the
boot on; a minute after the boot the lab's probe app is installed and opened and left running. The samples, the
heaviest processes at the end and the Mac's free memory go to evidence/LABEL; the device is shut down again.
"""
import ctypes
import json
import subprocess
import sys
import time

import signals_device as signals
import xctest_device as xctest

ROOT = xctest.ROOT
LIBPROC = ctypes.CDLL("/usr/lib/libproc.dylib")
PROBE = ROOT / "build/simctl-probe-sim-2/SimulacrumProbe.app"


def free_percent():
    """How much of the Mac's memory macOS counts as free, in percent (kern.memorystatus_level)."""
    try:
        return int(subprocess.check_output(["sysctl", "-n", "kern.memorystatus_level"], text=True, timeout=30).strip())
    except (subprocess.SubprocessError, ValueError):
        return None


def resident(pid):
    """What of a process is in RAM now, in MB: proc_taskinfo's resident size, shared pages included; None when it is gone."""
    buffer = ctypes.create_string_buffer(96)
    if LIBPROC.proc_pidinfo(pid, 4, ctypes.c_uint64(0), buffer, 96) <= 0:   # PROC_PIDTASKINFO
        return None
    return round(int.from_bytes(buffer.raw[8:16], "little") / 1e6, 1)


def sample(udid, began):
    rows = xctest.tool.weigh(udid)["inTheDevice"]
    sizes = [resident(row["pid"]) or 0 for row in rows]
    return dict(seconds=round(time.time() - began), processes=len(rows), megabytes=round(sum(row["megabytes"] for row in rows), 1),
                resident=round(sum(sizes), 1))


def run(label, mode, minutes):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    name = xctest.NAMES["slim" if mode == "whole" else "empty"]
    udid, state = xctest.device(name)
    assert state == "Shutdown", f"{name} is {state}; shut it down first"
    result = dict(label=label, mode=mode, device=dict(name=name, udid=udid), freeBefore=free_percent(), samples=[], steps={})
    began = time.time()
    try:
        if mode == "whole":
            xctest.boot_real(udid, [], out)                # an empty list of jobs that are off: every job of the runtime on
            booted = xctest.simctl("boot", udid, limit=600)
            assert booted.returncode == 0, f"simctl boot exited {booted.returncode}: {booted.stderr.strip()[:300]}"
        else:
            xctest.boot_empty(udid, list(xctest.TEST_JOBS), out, keyboard=True, notifications="allow", lazy="copies", idle_exit=60, alerts="allow")
        opened = False
        while time.time() - began < minutes * 60:
            result["samples"].append(sample(udid, began))
            if not opened and time.time() - began >= 60:
                signals.step(result, "install", "install", udid, str(PROBE), limit=300)
                signals.step(result, "launch", "launch", udid, "dev.scratch.simulacrum.probe")
                result["appOpenedAt"], opened = round(time.time() - began), True
            last = result["samples"][-1]
            signals.say(f"{last['seconds']:4} s: {last['megabytes']:8.1f} MB held, {last['resident']:8.1f} MB in RAM, {last['processes']} processes")
            time.sleep(max(1, 10 - (time.time() - began) % 10))
        rows = xctest.tool.weigh(udid)["inTheDevice"]
        result["heaviestAtTheEnd"] = [dict(name=row["name"], held=row["megabytes"], resident=resident(row["pid"])) for row in rows[:25]]
    except (AssertionError, subprocess.SubprocessError, OSError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        signals.say("stopped:", result["stopped"])
    finally:
        result["freeAtTheEnd"] = free_percent()
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            result["shutdown"] = "timed out"
        xctest.leave_empty(udid)
        if mode == "whole":
            xctest.switches(udid).unlink(missing_ok=True)
        result["stateAtTheEnd"] = xctest.device(name)[1]
        (out / "result.json").write_text(json.dumps(result, indent=1) + "\n")
        signals.say(f"{name} is {result['stateAtTheEnd']}; evidence/{label}/result.json")
    return result


def main():
    arguments = sys.argv[1:]
    if arguments[:1] == ["run"] and len(arguments) in (3, 4) and arguments[2] in ("whole", "empty"):
        result = run(arguments[1], arguments[2], float(arguments[3]) if len(arguments) == 4 else 10)
        raise SystemExit(0 if "stopped" not in result else 1)
    raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
