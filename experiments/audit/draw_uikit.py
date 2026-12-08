#!/usr/bin/env python3
"""Draw a screen with the iPhone's UIKit in a plain process and keep the picture.

    draw_uikit.py LABEL cpu|gpu [alert] [window]

Builds uikitdraw.m for the Simulator runtime under build/uikitdraw-LABEL and runs it as one ordinary
process: no app and no device booted. The picture and what the tool said go to evidence/LABEL.

The process is sealed off from the Mac's services (a sandbox that denies every Mach lookup). The Mac
offers several under names the iPhone's frameworks ask for, its window server's render server among
them, and they are a generation apart. For `gpu` one name is let through,
com.apple.metal.simulator.uikitdraw: metalhost.m serves it with the Mac's graphics card, from a launchd
job that is loaded into this login session for the run and removed after it.
"""
import ctypes
import json
import os
import plistlib
import re
import subprocess
import sys

import ask_uikit

SEALED = "(version 1)(allow default)(deny mach-lookup)"
METAL = "com.apple.metal.simulator.uikitdraw"      # the runtime's Metal asks for NAME.PROGRAM before NAME


def footprint(pid):
    """phys_footprint in MB, as Activity Monitor counts it; None when the process is gone."""
    buffer = ctypes.create_string_buffer(512)
    if ctypes.CDLL("/usr/lib/libproc.dylib").proc_pid_rusage(pid, 2, buffer) != 0:
        return None
    return round(int.from_bytes(buffer.raw[72:80], "little") / 1e6, 1)


def build(folder):
    source = ask_uikit.SOURCE
    subprocess.run(["/usr/bin/xcrun", "--sdk", "iphonesimulator", "clang", "-target", "arm64-apple-ios17.0-simulator", "-fobjc-arc", "-Wall", "-Werror",
                    "-framework", "UIKit", "-framework", "QuartzCore", "-framework", "Metal", "-framework", "IOSurface", "-framework", "CoreGraphics",
                    "-framework", "ImageIO", "-framework", "Foundation", str(source.with_name("uikitdraw.m")), "-o", str(folder / "uikitdraw")], check=True)
    subprocess.run(["/usr/bin/xcrun", "clang", "-fobjc-arc", "-Wall", "-Werror", "-framework", "Foundation", "-framework", "Metal",
                    str(source.with_name("metalhost.m")), "-o", str(folder / "metalhost")], check=True)


def main():
    if len(sys.argv) < 3 or sys.argv[2] not in ("cpu", "gpu"):
        raise SystemExit(__doc__)
    label, mode, extra = sys.argv[1], sys.argv[2], sys.argv[3:]
    assert label.replace("-", "").isalnum()
    folder = ask_uikit.ROOT / "build" / f"uikitdraw-{label}"
    out = ask_uikit.ROOT / "evidence" / label
    folder.mkdir(parents=True)                   # a label is used once
    out.mkdir(parents=True)
    build(folder)
    picture = out / f"{mode}{'-' + '-'.join(extra) if extra else ''}.png"
    profile, job, domain = SEALED, f"dev.scratch.simulacrum.metalhost.{label}", f"gui/{os.getuid()}"
    loaded = False
    try:
        if mode == "gpu":
            description = {"Label": job, "ProgramArguments": [str(folder / "metalhost"), METAL], "MachServices": {METAL: True},
                           "StandardErrorPath": str(out / "metalhost.log"), "StandardOutPath": str(out / "metalhost.log")}
            (folder / "metalhost.plist").write_bytes(plistlib.dumps(description))
            load = subprocess.run(["/bin/launchctl", "bootstrap", domain, str(folder / "metalhost.plist")], capture_output=True, text=True)
            loaded = load.returncode == 0
            print(f"graphics helper: {'offered as ' + METAL if loaded else 'not loaded: ' + load.stderr.strip()}")
            profile += f'(allow mach-lookup (global-name "{METAL}"))'
        try:
            run = subprocess.run(["/usr/bin/sandbox-exec", "-p", profile, str(folder / "uikitdraw"), mode, str(picture), *extra],
                                 capture_output=True, text=True, env=ask_uikit.environment(folder), timeout=300)
            status, stdout, stderr = run.returncode, run.stdout, run.stderr
        except subprocess.TimeoutExpired as error:
            status, stdout, stderr = "timed out", (error.stdout or b"").decode(errors="replace"), (error.stderr or b"").decode(errors="replace")
        if loaded:
            state = subprocess.run(["/bin/launchctl", "print", f"{domain}/{job}"], capture_output=True, text=True).stdout
            pid = re.search(r"\bpid = (\d+)", state)
            print(f"graphics helper: {'weighed ' + str(footprint(int(pid[1]))) + ' MB after the run' if pid else 'was never started'}")
    finally:
        if loaded:
            subprocess.run(["/bin/launchctl", "bootout", f"{domain}/{job}"], capture_output=True, text=True)
    (out / "steps.ndjson").write_text(stdout)
    (out / "stderr.txt").write_text(stderr)
    for line in stdout.splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if record["step"] != "view":
            print(f"{record['step']}: {json.dumps(record['detail'], ensure_ascii=False)[:300]}")
    print(f"exit {status}; picture {'written to ' + str(picture) if picture.exists() else 'not written'}")
    if stderr.strip():
        print("stderr:", stderr.strip()[-900:])
    log = out / "metalhost.log"
    if log.exists() and log.read_text().strip():
        print("graphics helper said:", log.read_text().strip()[-600:])


if __name__ == "__main__":
    main()
