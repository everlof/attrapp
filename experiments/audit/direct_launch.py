#!/usr/bin/env python3
"""Start an unchanged Simulator build as a plain process against the runtime's frameworks and say how it ends.

    direct_launch.py LABEL APP_EXECUTABLE [SECONDS]

Nothing is booted. Every Mach lookup is denied by a sandbox, so the process cannot reach the Mac's own
window server, UIKitSystem or anything else whose name the Simulator's services share. What it printed,
what it logged and how it ended go to evidence/LABEL. A crash report, if one is written, appears in
~/Library/Logs/DiagnosticReports a little later and names the function that stopped.
"""
import json
import pathlib
import subprocess
import sys
import time

import ask_uikit


def main():
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    label, executable = sys.argv[1], sys.argv[2]
    seconds = int(sys.argv[3]) if len(sys.argv) > 3 else 30
    out = ask_uikit.ROOT / "evidence" / label
    out.mkdir(parents=True)                      # a label is used once
    started = time.time()
    with open(out / "stdout.txt", "w") as stdout, open(out / "stderr.txt", "w") as stderr:
        child = subprocess.Popen(["/usr/bin/sandbox-exec", "-p", "(version 1)(allow default)(deny mach-lookup)", executable],
                                 stdout=stdout, stderr=stderr, env=ask_uikit.environment(out))
        try:
            status, ended = child.wait(timeout=seconds), "exited"
        except subprocess.TimeoutExpired:
            child.kill()
            status, ended = child.wait(), f"still running after {seconds} s, stopped"
    elapsed = time.time() - started
    log = subprocess.run(["/usr/bin/log", "show", "--last", f"{int(elapsed) + 30}s", "--style", "compact", "--predicate",
                          f'processID == {child.pid} OR eventMessage CONTAINS "({child.pid})" OR eventMessage CONTAINS "[{child.pid}]"'],
                         capture_output=True, text=True, timeout=600).stdout
    (out / "log.txt").write_text(log)
    result = {"executable": executable, "pid": child.pid, "ended": ended, "status": status, "seconds": round(elapsed, 1),
              "stderr": (out / "stderr.txt").read_text()[-2000:], "stdout": (out / "stdout.txt").read_text()[-2000:]}
    (out / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({key: result[key] for key in ("pid", "ended", "status", "seconds")}))
    print(result["stderr"][-600:])
    for line in log.splitlines():
        if any(word in line for word in ("deny", "BUG", "assertion failed", "Corpse")):
            print(line[:240])


if __name__ == "__main__":
    main()
