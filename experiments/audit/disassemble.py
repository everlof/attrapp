#!/usr/bin/env python3
"""Read methods of either build of UIKit as machine code, with the names of what they call.

    disassemble.py LABEL ios|mac [--calls|--refs] '-[Class selector]' … ['!debugger command' …]

It starts `uikitask wait` (ask_uikit.py builds it under LABEL), attaches lldb to that throwaway process,
and ends the process afterwards. The debugger names the methods and the selectors in both builds. Do
not attach it to a preview instead: lldb stops at the first command that fails and takes the process
with it when it quits.

--calls prints only the calls and branches of each method, which is usually enough to compare two builds.
--refs prints the calls with what each is handed: the class a message goes to, strings, constants
(lldb_refs.py reads them out of the live process; lldb leaves a class as a number). A C function's name
works in place of a method's, and a framework that UIKit does not load is loaded first with
'!expr (void*)dlopen("/System/Library/PrivateFrameworks/FrontBoard.framework/FrontBoard", 2)'.
An argument that starts with ! goes to lldb as it is, for example
'!image lookup -r -n "_dimmingView\\]$" UIKitCore' to find which classes implement a selector.
"""
import json
import pathlib
import re
import subprocess
import sys
import tempfile

import ask_uikit


def main():
    arguments = [a for a in sys.argv[1:] if a not in ("--calls", "--refs")]
    with_refs = "--refs" in sys.argv
    if len(arguments) < 3 or arguments[1] not in ("ios", "mac"):
        raise SystemExit(__doc__)
    folder, build, names = ask_uikit.tools(arguments[0]), arguments[1], arguments[2:]
    classes = sorted({name[2:].split(" ")[0] for name in names if not name.startswith("!")}) or ["UIView"]
    env = ask_uikit.environment(folder) if build == "ios" else None
    child = subprocess.Popen([str(folder / f"uikitask-{build}"), "wait", *classes], stdout=subprocess.PIPE, text=True, env=env)
    try:
        for line in child.stdout:
            if "waiting" in json.loads(line):
                break
        lines = [f"command script import {pathlib.Path(__file__).with_name('lldb_refs.py')}"] if with_refs else []
        for name in names:
            if with_refs and not name.startswith("!"):
                lines.append(f"refs {name}")         # prints its own heading
                continue
            command = name[1:] if name.startswith("!") else f"disassemble -n '{name}'"
            lines += [f"script print('=== {name.lstrip('!')}')", command]
        with tempfile.NamedTemporaryFile("w", suffix=".lldb", delete=False) as commands:
            commands.write("\n".join(lines) + "\nprocess detach\n")
        run = subprocess.run(["/usr/bin/lldb", "-b", "-p", str(child.pid), "-o", f"command source -e 0 {commands.name}"],
                             capture_output=True, text=True, timeout=900)
        pathlib.Path(commands.name).unlink()
    finally:
        child.kill()
    for line in run.stdout.splitlines():
        line = line.rstrip()
        if "--calls" not in sys.argv:
            if not line.startswith("(lldb)"):
                print(line)
            continue
        if line.startswith("===") or "error:" in line:
            print(line)
            continue
        found = re.search(r"<\+(\d+)>:\s+(\S+)\s+(.*)", line)
        if not found:
            continue
        offset, operation, rest = found.groups()
        if operation in ("bl", "b") and ";" in rest:
            print(f"   +{offset:>4} {operation:5} {rest.split(';', 1)[1].strip()}")
        elif operation.startswith(("cb", "tb", "b.")) or operation in ("ret", "retab"):
            print(f"   +{offset:>4} {operation:5} {rest}")


if __name__ == "__main__":
    main()
