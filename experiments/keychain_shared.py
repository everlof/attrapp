#!/usr/bin/env python3
"""The keychain on the stand-in's shared route (TODO T44): one app in two served devices.

    keychain_shared.py LABEL [APP]

Through a temporary stand-in with ATTRAPP_SIMCTL=1 and ATTRAPP_ROUTE=shared, as validate_shared.py goes: the lab's
devices "SIMULACRUM AGENT ONE" and "TWO" are booted (served, so the shared device comes up), the extension probe
(experiments/extprobe, built with xctest_device.py build) is installed in both, and started with launch arguments:
in ONE it writes a keychain item, in TWO it reads it, and in ONE it reads it again after a relaunch. The app says what
the keychain answered in its own Documents/keychain.txt. A Simulator keeps a keychain for each device, so TWO should
find nothing (-25300). It boots the shared device for a few minutes. Results: evidence/LABEL.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import shared_device                                 # noqa: E402
import simctl                                        # noqa: E402

BUNDLE = "dev.scratch.simulacrum.extprobe"
DEVICES = ("SIMULACRUM AGENT ONE", "SIMULACRUM AGENT TWO")


def device(name):
    listing = json.loads(subprocess.check_output([simctl.XCRUN, "simctl", "list", "devices", "-j"], timeout=180))
    found = [each for group in listing["devices"].values() for each in group if each["name"] == name]
    if not found:
        return subprocess.check_output([simctl.XCRUN, "simctl", "create", name, shared_device.MODEL, shared_device.RUNTIME], text=True, timeout=300).strip()
    assert len(found) == 1 and found[0]["state"] == "Shutdown", f"{name} has to be one device that is shut down: {found}"
    return found[0]["udid"]


def main():
    label = sys.argv[1]
    app = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "build/extprobe-4/DerivedData/Build/Products/Debug-iphonesimulator/ExtProbe.app"
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    assert not shared_device.standing(), "the shared device is up already: somebody is using it"
    environment = dict(os.environ, PATH=f"{out / 'bin'}:{os.environ['PATH']}", ATTRAPP_SIMCTL="1", ATTRAPP_ROUTE="shared")
    report = {"app": str(app), "steps": [], "found": {}}

    def xcrun(*arguments, limit=300):
        done = subprocess.run(["xcrun", "simctl", *arguments], capture_output=True, text=True, env=environment, timeout=limit)
        report["steps"].append({"command": " ".join(arguments), "exit": done.returncode, "said": (done.stdout + done.stderr).strip()[-500:]})
        print(" ".join(arguments[:4]), "->", done.returncode, (done.stdout + done.stderr).strip()[-200:], flush=True)
        return done

    def said(udid, name, arguments):
        xcrun("launch", "--terminate-running-process", udid, BUNDLE, *arguments)
        folder = Path(xcrun("get_app_container", udid, BUNDLE, "data").stdout.strip()) / "Documents"
        for _ in range(30):
            if (folder / "keychain.txt").exists():
                break
            time.sleep(1)
        text = (folder / "keychain.txt").read_text() if (folder / "keychain.txt").exists() else None
        (folder / "keychain.txt").unlink(missing_ok=True)
        report["found"][name] = text
        print(name, "=>", text, flush=True)
        return text

    ONE, TWO = (device(name) for name in DEVICES)
    report["devices"] = {"ONE": ONE, "TWO": TWO, "standIn": simctl.manage("install", out / "bin")["standIn"]}
    try:
        for udid in (ONE, TWO):
            xcrun("boot", udid)
            xcrun("install", udid, str(app))
        said(ONE, "ONE writes", ["-keychain-write", "written in ONE"])
        said(TWO, "TWO reads", ["-keychain-read"])
        said(ONE, "ONE reads after a relaunch", ["-keychain-read"])
        host = shared_device.record()
        report["sharedDeviceJobs"] = sorted(host.get("left", [])) if host else None
    finally:
        for udid in (ONE, TWO):
            xcrun("uninstall", udid, BUNDLE)
            xcrun("shutdown", udid)
        (out / "result.json").write_text(json.dumps(report, indent=1) + "\n")
    print(json.dumps(report["found"], indent=1))


if __name__ == "__main__":
    main()
