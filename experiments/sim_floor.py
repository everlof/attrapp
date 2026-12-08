#!/usr/bin/env python3
"""How few processes does a booted Simulator need for one app to launch and draw?

Works on the lab's own device only (evidence/device.json, "SIMULACRUM LAB"). It must be booted and have
the probe installed (dev.scratch.simulacrum.probe, built from src/Probe.swift). It boots nothing itself.

    sim_floor.py measure LABEL     the footprint of every process under the device's launchd_sim
    sim_floor.py minimize LABEL    pause the processes one at a time, largest first; one stays paused when
                                   the probe still launches and reaches its second display tick without it
    sim_floor.py cull LABEL FROM   end every process that the minimize run FROM found unnecessary, then say
                                   what the device starts again by itself and what it weighs with the probe up
    sim_floor.py disable LABEL FROM   the same, after telling the device's launchd not to start their jobs
                                   again (`simslim off UDID` enables everything again)
    sim_floor.py unload LABEL FROM    FROM is a disable run. Boot the slim device as it works, then unload those
                                   jobs for this boot only (`launchctl bootout`) and weigh the device
    sim_floor.py bisect LABEL FROM    FROM is a disable run. Restart the device with fewer and fewer of those
                                   jobs enabled again, to find the smallest set that must stay on for the
                                   device to finish booting and the probe to launch; then measure that

A paused process is not gone: whoever only asks it a question hangs instead of hearing "no". So the set
that comes out as needed is an upper bound, and it includes what `simctl launch` itself needs. Every
paused process is resumed at the end, and a separate guardian resumes them if this script dies.
"""
import ctypes
import json
import os
import pathlib
import signal
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
DEVICE = json.loads((ROOT / "evidence/device.json").read_text())
assert DEVICE["createdForThisExperiment"] and DEVICE["name"] == "SIMULACRUM LAB"
UDID = DEVICE["udid"]
BUNDLE = "dev.scratch.simulacrum.probe"
SIMCTL = ["/usr/bin/xcrun", "simctl"]
KEEP = {"SpringBoard", "backboardd"}        # LOG.md's pause experiments: a launch stalls without either
libproc = ctypes.CDLL("/usr/lib/libproc.dylib")


def footprint(pid):
    """phys_footprint in bytes, as Activity Monitor's Memory column; None when the process is gone."""
    buffer = ctypes.create_string_buffer(512)
    if libproc.proc_pid_rusage(pid, 2, buffer) != 0:
        return None
    return int.from_bytes(buffer.raw[72:80], "little")


def tree():
    """The device's launchd_sim and everything below it: {pid: executable name}."""
    listing = subprocess.check_output(["ps", "-axwwo", "pid=,args="], text=True, timeout=180)
    roots = [int(line.split(None, 1)[0]) for line in listing.splitlines() if "launchd_sim" in line and f"/Devices/{UDID}/" in line]
    assert len(roots) == 1, f"the lab device is not booted, or twice: {roots}"
    parents, names = {}, {}
    for line in subprocess.check_output(["ps", "-axwwo", "pid=,ppid=,comm="], text=True, timeout=180).splitlines():
        pid, parent, command = line.strip().split(None, 2)
        parents.setdefault(int(parent), []).append(int(pid))
        names[int(pid)] = pathlib.Path(command).name
    found, queue = {}, [roots[0]]
    while queue:
        for child in parents.get(queue.pop(), []):
            found[child] = names[child]
            queue.append(child)
    return roots[0], found


def table(processes):
    rows = [(footprint(pid) or 0, name, pid) for pid, name in processes.items()]
    return sorted(rows, reverse=True)


def megabytes(size):
    return round(size / 1e6, 1)


def launch(events, timeout):
    """Terminate and launch the probe: (True, milliseconds to its second display tick) or (False, why)."""
    try:
        subprocess.run(SIMCTL + ["terminate", UDID, BUNDLE], capture_output=True, timeout=min(timeout, 20))
    except subprocess.TimeoutExpired:
        return False, "terminate timed out"
    start = time.monotonic()
    try:
        run = subprocess.run(SIMCTL + ["launch", UDID, BUNDLE], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, "launch timed out"
    if run.returncode:
        return False, run.stderr.strip()[-160:]
    pid = int(run.stdout.strip().rsplit(":", 1)[1])
    while time.monotonic() - start < timeout:
        for line in events.read_text().splitlines() if events.exists() else []:
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if event.get("pid") == pid and event.get("event") == "second-display-tick":
                return True, round((time.monotonic() - start) * 1000)
        time.sleep(0.2)
    return False, "no second display tick"


def jobs():
    """Every launchd job the runtime and the device define: {label: executable name}."""
    import plistlib
    root = subprocess.check_output(SIMCTL + ["getenv", UDID, "SIMULATOR_ROOT"], text=True, timeout=60).strip()
    device = pathlib.Path.home() / "Library/Developer/CoreSimulator/Devices" / UDID / "data"
    found = {}
    for folder in (pathlib.Path(root) / "System/Library/LaunchDaemons", pathlib.Path(root) / "System/Library/LaunchAgents", device / "Library/LaunchDaemons"):
        for path in sorted(folder.glob("*.plist")) if folder.exists() else []:
            try:
                job = plistlib.loads(path.read_bytes())
            except Exception:
                continue
            program = job.get("Program") or (job.get("ProgramArguments") or [""])[0]
            if job.get("Label") and program:
                found[job["Label"]] = pathlib.Path(program).name
    return found


def cull(out, source, disable=False):
    """Not paused but gone: what the device is, and weighs, when the unnecessary processes are ended."""
    earlier = json.loads((ROOT / "evidence" / source / "result.json").read_text())
    unnecessary = {entry["name"] for entry in earlier["notNeeded"]} - {entry["name"] for entry in earlier["needed"]} - KEEP - {"SimulacrumProbe"}
    if disable:
        labels = sorted(label for label, name in jobs().items() if name in unnecessary)
        failed = []
        for label in labels:
            run = subprocess.run(SIMCTL + ["spawn", UDID, "launchctl", "disable", f"system/{label}"], capture_output=True, text=True, timeout=60)
            if run.returncode:
                failed.append(label)
        (out / "disabled-labels.json").write_text(json.dumps({"disabled": labels, "failed": failed}, indent=1) + "\n")
        print(f"told launchd not to start {len(labels) - len(failed)} jobs again ({len(failed)} refused)", flush=True)
    container = pathlib.Path(subprocess.check_output(SIMCTL + ["get_app_container", UDID, BUNDLE, "data"], text=True, timeout=120).strip())
    events = container / "Documents/SimulacrumLab/probe-events.ndjson"
    _, before = tree()
    ended = [pid for pid, name in before.items() if name in unnecessary]
    for pid in ended:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    result = {"ended": len(ended), "endedMegabytes": None, "stages": []}
    for wait in (15, 45, 120):
        time.sleep(wait)
        launches = [launch(events, 45) for _ in range(2)]
        _, now = tree()
        rows = table(now)
        back = sorted({name for pid, name in now.items() if name in unnecessary})
        stage = {"secondsAfter": sum(s["waited"] for s in result["stages"]) + wait if result["stages"] else wait, "waited": wait,
                 "processes": len(rows), "megabytes": megabytes(sum(size for size, _, _ in rows)), "launches": launches,
                 "startedAgain": back, "startedAgainMegabytes": megabytes(sum(size for size, name, _ in rows if name in unnecessary)),
                 "table": [{"name": name, "megabytes": megabytes(size)} for size, name, _ in rows]}
        result["stages"].append(stage)
        print(json.dumps({key: stage[key] for key in ("secondsAfter", "processes", "megabytes", "launches", "startedAgainMegabytes")}), flush=True)
        print("   started again:", " ".join(back)[:900], flush=True)
    try:
        subprocess.run(SIMCTL + ["io", UDID, "screenshot", str(out / "after-the-cull.png")], capture_output=True, timeout=60)
    except subprocess.TimeoutExpired:
        result["screenshot"] = "timed out"
    (out / "result.json").write_text(json.dumps(result, indent=1) + "\n")


STORE = pathlib.Path("/private/var/tmp") / f"com.apple.CoreSimulator.SimDevice.{UDID}" / "disabled.plist"


def restart(off):
    """Shut the device down, switch exactly these of the spike's jobs off, boot, and say whether it finished booting."""
    import plistlib
    subprocess.run(SIMCTL + ["shutdown", UDID], capture_output=True, timeout=120)
    store = plistlib.loads(STORE.read_bytes())
    for label, disabled in off.items():
        store[label] = disabled
    STORE.write_bytes(plistlib.dumps(store))
    subprocess.run(SIMCTL + ["boot", UDID], capture_output=True, timeout=120)
    try:
        return subprocess.run(SIMCTL + ["bootstatus", UDID], capture_output=True, timeout=60).returncode == 0
    except subprocess.TimeoutExpired:
        return False


def bisect(out, source):
    import glob
    universe = json.loads((ROOT / "evidence" / source / "disabled-labels.json").read_text())["disabled"]
    device = pathlib.Path.home() / "Library/Developer/CoreSimulator/Devices" / UDID / "data"
    tests, log = {}, []

    def works(enabled):
        """With only these of the spike's jobs enabled: does the device boot, and the probe launch and draw?"""
        key = tuple(sorted(enabled))
        if key not in tests:
            booted = restart({label: label not in enabled for label in universe})
            launched = (False, "did not finish booting")
            if booted:
                found = glob.glob(str(device / "Containers/Data/Application/*/Documents/SimulacrumLab/probe-events.ndjson"))
                events = pathlib.Path(max(found, key=lambda f: pathlib.Path(f).stat().st_mtime))
                launched = launch(events, 40)
            tests[key] = booted and launched[0]
            log.append({"enabled": len(enabled), "booted": booted, "launch": launched, "works": tests[key]})
            print(f"  {len(enabled):3d} enabled: {'works' if tests[key] else 'does not'} (booted {booted}, launch {launched})", flush=True)
        return tests[key]

    # Known ends: everything enabled is the slim device that works, nothing enabled did not finish booting.
    needed, parts = list(universe), 2
    assert works(needed), "the device does not work even with all of the spike's jobs enabled again"
    while len(needed) > 1 and len(tests) < 18:
        size = max(1, len(needed) // parts)
        chunks = [needed[i:i + size] for i in range(0, len(needed), size)]
        for chunk in chunks:
            if works(chunk):
                needed, parts = chunk, 2
                break
        else:
            for chunk in chunks:
                rest = [label for label in needed if label not in chunk]
                if len(chunks) > 2 and works(rest):
                    needed, parts = rest, max(parts - 1, 2)
                    break
            else:
                if parts >= len(needed):
                    break
                parts = min(len(needed), parts * 2)
    # The smallest set found: boot with it once more and weigh the device as it settles.
    assert works(needed) and restart({label: label not in needed for label in universe})
    found = glob.glob(str(device / "Containers/Data/Application/*/Documents/SimulacrumLab/probe-events.ndjson"))
    events = pathlib.Path(max(found, key=lambda f: pathlib.Path(f).stat().st_mtime))
    stages = []
    for wait in (20, 160):
        time.sleep(wait)
        launches = [launch(events, 40) for _ in range(2)]
        rows = table(tree()[1])
        stages.append({"waited": wait, "processes": len(rows), "megabytes": megabytes(sum(size for size, _, _ in rows)), "launches": launches,
                       "table": [{"name": name, "megabytes": megabytes(size)} for size, name, _ in rows]})
        print(json.dumps({key: stages[-1][key] for key in ("waited", "processes", "megabytes", "launches")}), flush=True)
    subprocess.run(SIMCTL + ["io", UDID, "screenshot", str(out / "smallest-working.png")], capture_output=True, timeout=60)
    result = {"mustStayOn": needed, "switchedOffBeyondSimSlim": [label for label in universe if label not in needed], "tests": log, "stages": stages}
    (out / "result.json").write_text(json.dumps(result, indent=1) + "\n")
    print("must stay on:", needed)


def unload(out, source):
    """Boot the slim device as it is known to work, then unload the unnecessary jobs for this boot and weigh it."""
    import glob
    universe = json.loads((ROOT / "evidence" / source / "disabled-labels.json").read_text())["disabled"]
    assert restart({label: False for label in universe}), "the slim device did not finish booting"
    device = pathlib.Path.home() / "Library/Developer/CoreSimulator/Devices" / UDID / "data"
    found = glob.glob(str(device / "Containers/Data/Application/*/Documents/SimulacrumLab/probe-events.ndjson"))
    events = pathlib.Path(max(found, key=lambda f: pathlib.Path(f).stat().st_mtime))
    time.sleep(30)
    before = table(tree()[1])
    first = launch(events, 60)
    unloaded = []
    for label in universe:
        run = subprocess.run(SIMCTL + ["spawn", UDID, "launchctl", "bootout", f"system/{label}"], capture_output=True, text=True, timeout=120)
        if run.returncode == 0:
            unloaded.append(label)
    print(f"slim and booted: {len(before)} processes, {megabytes(sum(size for size, _, _ in before))} MB, launch {first}; unloaded {len(unloaded)} of {len(universe)} jobs", flush=True)
    stages = []
    for wait in (20, 160):
        time.sleep(wait)
        launches = [launch(events, 40) for _ in range(2)]
        rows = table(tree()[1])
        stages.append({"waited": wait, "processes": len(rows), "megabytes": megabytes(sum(size for size, _, _ in rows)), "launches": launches,
                       "table": [{"name": name, "megabytes": megabytes(size)} for size, name, _ in rows]})
        print(json.dumps({key: stages[-1][key] for key in ("waited", "processes", "megabytes", "launches")}), flush=True)
    subprocess.run(SIMCTL + ["io", UDID, "screenshot", str(out / "after-unloading.png")], capture_output=True, timeout=60)
    (out / "result.json").write_text(json.dumps({"unloaded": unloaded, "stages": stages}, indent=1) + "\n")
    for row in stages[-1]["table"]:
        print(f"   {row['megabytes']:7.1f} MB  {row['name']}")


def main():
    two = sys.argv[1:2] in (["cull"], ["disable"], ["bisect"], ["unload"])
    if len(sys.argv) < 3 or sys.argv[1] not in ("measure", "minimize", "cull", "disable", "bisect", "unload") or len(sys.argv) != (4 if two else 3):
        raise SystemExit(__doc__)
    out = ROOT / "evidence" / sys.argv[2]
    out.mkdir(parents=True)                      # a label is used once
    if sys.argv[1] == "bisect":
        return bisect(out, sys.argv[3])
    if sys.argv[1] == "unload":
        return unload(out, sys.argv[3])
    if two:
        return cull(out, sys.argv[3], disable=sys.argv[1] == "disable")
    root, processes = tree()
    rows = table(processes)
    total = sum(size for size, _, _ in rows)
    (out / "processes.json").write_text(json.dumps([{"pid": pid, "name": name, "megabytes": megabytes(size)} for size, name, pid in rows], indent=1) + "\n")
    print(f"{len(rows)} processes under launchd_sim {root}, {megabytes(total)} MB in all")
    for size, name, pid in rows[:25]:
        print(f"  {megabytes(size):8.1f} MB  {name}")
    if sys.argv[1] == "measure":
        return

    container = pathlib.Path(subprocess.check_output(SIMCTL + ["get_app_container", UDID, BUNDLE, "data"], text=True, timeout=120).strip())
    events = container / "Documents/SimulacrumLab/probe-events.ndjson"
    baseline = [launch(events, 60) for _ in range(2)]
    assert all(ok for ok, _ in baseline), f"the probe does not launch before anything is paused: {baseline}"
    timeout = max(12.0, 4 * max(ms for _, ms in baseline) / 1000)
    print(f"baseline launches {[ms for _, ms in baseline]} ms; a launch gets {timeout:.0f} s")

    paused_file = out / "paused.json"
    paused_file.write_text("[]")
    guardian = subprocess.Popen([sys.executable, "-c",
                                 "import json,os,signal,sys,time\ntime.sleep(2400)\n"
                                 "for pid in json.load(open(sys.argv[1])):\n    try: os.kill(pid, signal.SIGCONT)\n    except OSError: pass\n",
                                 str(paused_file)], start_new_session=True)
    paused, needed, gone, log = [], [], [], []
    try:
        _, processes = tree()                    # the probe's own process is in it now
        for size, name, pid in table(processes):
            if name in KEEP or name == "SimulacrumProbe" or footprint(pid) is None:
                if name in KEEP:
                    needed.append({"name": name, "megabytes": megabytes(size), "why": "kept; known from the earlier pause experiments"})
                continue
            os.kill(pid, signal.SIGSTOP)
            paused.append(pid)
            paused_file.write_text(json.dumps(paused))
            ok, detail = launch(events, timeout)
            if ok:
                gone.append({"name": name, "megabytes": megabytes(size), "launchMs": detail})
            else:
                os.kill(pid, signal.SIGCONT)
                paused.remove(pid)
                paused_file.write_text(json.dumps(paused))
                recovered, after = launch(events, 90)
                needed.append({"name": name, "megabytes": megabytes(size), "why": detail, "recovered": recovered})
                if not recovered:
                    log.append(f"stopped at {name}: no launch after resuming it ({after})")
                    break
            print(f"  {'not needed' if ok else 'NEEDED    '}  {megabytes(size):7.1f} MB  {name}  ({detail})", flush=True)
        # What is running now, with everything that proved unnecessary still paused.
        final = [launch(events, timeout) for _ in range(3)]
        try:
            subprocess.run(SIMCTL + ["io", UDID, "screenshot", str(out / "with-the-rest-paused.png")], capture_output=True, timeout=60)
        except subprocess.TimeoutExpired:
            log.append("the screenshot timed out")
        _, now = tree()
        running = [(footprint(pid) or 0, name, pid) for pid, name in now.items() if pid not in paused]
        appeared = sorted({name for pid, name in now.items() if pid not in processes})
        result = {"needed": needed, "notNeeded": gone, "finalLaunches": final, "log": log,
                  "runningProcesses": len(running), "runningMegabytes": megabytes(sum(size for size, _, _ in running)),
                  "running": [{"name": name, "megabytes": megabytes(size)} for size, name, _ in sorted(running, reverse=True)],
                  "pausedProcesses": len(paused), "pausedMegabytes": megabytes(sum(footprint(pid) or 0 for pid in paused)),
                  "startedDuringTheRun": appeared}
        (out / "result.json").write_text(json.dumps(result, indent=1) + "\n")
        print(json.dumps({key: result[key] for key in ("runningProcesses", "runningMegabytes", "pausedProcesses", "pausedMegabytes", "finalLaunches", "log")}))
    finally:
        for pid in paused:
            try:
                os.kill(pid, signal.SIGCONT)
            except OSError:
                pass
        paused_file.write_text("[]")
        guardian.terminate()


if __name__ == "__main__":
    main()
