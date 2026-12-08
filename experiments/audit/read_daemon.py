#!/usr/bin/env python3
"""Read a stripped program of the Simulator runtime as code with names: backboardd, for one.

    read_daemon.py PROGRAM --classes [PATTERN …]    its Objective-C classes and their methods
    read_daemon.py PROGRAM [--all] PATTERN …        each method whose name matches a pattern: the calls it
                                                    makes and the strings it uses; --all prints every
                                                    instruction

PROGRAM is a path below the runtime's root (usr/libexec/backboardd) or an absolute one. A pattern is a
regular expression matched against names like "-[BKBootUIPresenter _queue_updateOverlayForReason:]".

The frameworks of the runtime are in its shared cache, and disassemble.py reads them through lldb. A
daemon is a file of its own with its symbols stripped. Its methods are still named in its class data,
and its message sends go through one stub a selector; both are resolved here from the file, around
`otool`. Nothing is run and nothing is attached to.
"""
import pathlib
import re
import struct
import subprocess
import sys

import ask_uikit

QUIET = re.compile(r"_objc_(retain|release|autorelease|storeStrong|destroyWeak|copyWeak|loadWeak|storeWeak|initWeak|opt_self|opt_class|"
                   r"claimAutoreleasedReturnValue|unsafeClaim|setProperty|getProperty|copyStruct|enumerationMutation|sync)|___stack_chk|"
                   r"__Block_object|_os_unfair_lock_(un)?lock$|_os_log_type_enabled")


class Program:
    def __init__(self, path):
        self.path = str(path)
        self.data = pathlib.Path(path).read_bytes()
        self.sections = []
        for block in subprocess.check_output(["otool", "-l", self.path], text=True).split("Section\n")[1:]:
            field = lambda key: re.search(rf"^\s*{key} (\S+)", block, re.M).group(1)
            self.sections.append((field("sectname"), int(field("addr"), 16), int(field("size"), 16), int(field("offset"))))
        self.base = min(start for _, start, _, _ in self.sections) & ~0xFFFFFFF
        self.methods = self.named_methods()
        self.stubs = self.named_stubs()

    def offset(self, address):
        for _, start, size, fileoff in self.sections:
            if start <= address < start + size:
                return fileoff + address - start
        return None

    def string(self, address):
        at = self.offset(address)
        return self.data[at:self.data.index(b"\0", at)].decode(errors="replace")

    def pointer(self, address):
        """A pointer in the file is a chained fixup: its low 36 bits are the target, as an address or an offset."""
        target = struct.unpack_from("<Q", self.data, self.offset(address))[0] & 0xFFFFFFFFF
        return target if target >= self.base else target + self.base

    def named_methods(self):
        """{address: "-[Class selector]"}: otool lists the classes; a method's name is a reference it leaves unread."""
        found, cls, meta, selector = {}, None, False, None
        for line in subprocess.run(["otool", "-ov", self.path], capture_output=True, text=True, errors="replace").stdout.splitlines():
            text = line.strip()
            if text.startswith("Meta Class"):
                meta = True
            elif not line.startswith(" ") and re.match(r"[0-9a-f]{16} 0x[0-9a-f]+", text):
                meta = False
            if (name := re.match(r"name\s+0x[0-9a-f]+ ([A-Za-z_][\w.$]*)$", text)) and not meta:
                cls = name.group(1)
            elif reference := re.match(r"name\s+0x[0-9a-f]+ \(0x([0-9a-f]+)\)", text):
                try:
                    selector = self.string(self.pointer(int(reference.group(1), 16)))
                except (TypeError, ValueError, struct.error):
                    selector = None
            elif (imp := re.match(r"imp\s+0x[0-9a-f]+ \(0x([0-9a-f]+)\)", text)) and selector and cls:
                found[int(imp.group(1), 16)] = f"{'+' if meta else '-'}[{cls} {selector}]"
                selector = None
        return found

    def named_stubs(self):
        """{address: selector} for the objc_msgSend stubs: adrp x1, page; ldr x1, [x1, offset]; and on to objc_msgSend."""
        found = {}
        for name, start, size, fileoff in self.sections:
            if name != "__objc_stubs":
                continue
            words = struct.unpack_from(f"<{size // 4}I", self.data, fileoff)
            for index in range(len(words) - 1):
                first, second = words[index], words[index + 1]
                if first & 0x9F00001F == 0x90000001 and second & 0xFFC003FF == 0xF9400021:
                    address = start + index * 4
                    page = ((first >> 5) & 0x7FFFF) << 2 | ((first >> 29) & 3)
                    page -= (1 << 21) if page & (1 << 20) else 0
                    try:
                        found[address] = self.string(self.pointer((address & ~0xFFF) + (page << 12) + ((second >> 10) & 0xFFF) * 8))
                    except (TypeError, ValueError, struct.error):
                        pass
        return found

    def instructions(self):
        """{address: text} for the whole program, as otool prints it."""
        listing = subprocess.run(["otool", "-tV", self.path], capture_output=True, text=True, errors="replace").stdout
        return {int(m.group(1), 16): m.group(2) for m in re.finditer(r"^([0-9a-f]{16})\t(.*)$", listing, re.M)}


def main():
    arguments = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not arguments:
        raise SystemExit(__doc__)
    path = pathlib.Path(arguments[0])
    program = Program(path if path.is_absolute() else pathlib.Path(ask_uikit.runtime()[0]) / path)
    patterns = arguments[1:]
    wanted = lambda name: not patterns or any(re.search(pattern, name) for pattern in patterns)
    if "--classes" in sys.argv:
        classes = {}
        for name in program.methods.values():
            classes.setdefault(name[2:].split(" ")[0], []).append(name[0] + name.split(" ", 1)[1][:-1])
        for cls in sorted(classes):
            if wanted(cls):
                print(f"{cls}: {' '.join(sorted(classes[cls]))}")
        return
    if not patterns:
        raise SystemExit("a pattern for the methods to read, please, or --classes")
    code, starts = program.instructions(), sorted(program.methods)
    for position, start in enumerate(starts):
        name = program.methods[start]
        if not wanted(name):
            continue
        print(f"=== {name}")
        end = starts[position + 1] if position + 1 < len(starts) else start + 4000
        for address in range(start, end, 4):
            text = code.get(address)
            if text is None:
                break
            operation, note = text.split("\t")[0], (text.split(";", 1)[1].strip() if ";" in text else "")
            target = re.match(r"bl?\t(0x[0-9a-f]+)$", text.strip())
            if target and int(target.group(1), 16) in program.stubs:
                note = "message " + program.stubs[int(target.group(1), 16)]
            elif target and operation == "bl":
                note = "its own " + program.methods.get(int(target.group(1), 16), "function at " + target.group(1))
            note = note.replace("symbol stub for: ", "").replace("literal pool for: ", "")
            if "--all" in sys.argv:
                print(f"   +{address - start:5d} {text.split(';')[0].rstrip():44s} {note}"[:190])
            elif note and not QUIET.search(note) and "bad cfstring" not in note and "bad class ref" not in note and "___stack_chk_guard" not in note \
                    and (operation in ("bl", "b") or note.startswith('"') or "literal pool symbol address" in note):
                print(f"   +{address - start:5d} {note.replace('literal pool symbol address: ', '')}"[:190])


if __name__ == "__main__":
    main()
