"""What the processes of a Simulator device are, why each runs, and when it started and ended (TODO T57).

    attrapp processes [--page FILE]     the catalog, as JSON or as a page of its own

The catalog is processes.json beside this file: for each process the lab knows, in a device or on the Mac, a line on
what it is, a paragraph on what it does, and how it comes to run in an attrapp device. To that it adds what the
runtime's own launch jobs say of each program: whether it starts by itself (RunAtLoad, KeepAlive), which Mach
services it answers, on which events it is started, and whether it may be ended while idle. The device's own launchd
log, beside the device, says when each process was started and why ("Successfully spawned NAME[PID] because REASON")
and when and how it ended; `attrapp monitor` reads it for its timeline.
"""
import json
import os
import pathlib
import plistlib
import re
import time

HERE = pathlib.Path(__file__).resolve().parent
CATALOG = HERE / "processes.json"

# Why launchd started a job, in its own words in the device's launchd.log, and what that means.
REASONS = {
    "speculative": "started with the device: its job asks to run at load or to be kept alive",
    "ipc (mach)": "something looked up a Mach service it answers",
    "launch job demand": "something asked launchd to start it",
    "ipc (socket)": "something connected to its socket",
    "event publisher": "an event it waits for came",
    "xpc event": "an XPC event it is registered for came",
    "interval": "its timer came round (StartInterval)",
}
# Keys of a launch job that make launchd start it by itself, rather than when something asks for it.
SELF_STARTING = ("RunAtLoad", "KeepAlive", "StartInterval", "StartCalendarInterval", "WatchPaths", "QueueDirectories")
FOLDERS = (("LaunchDaemons", "daemon"), ("LaunchAgents", "agent"), ("LaunchAngels", "angel"))

_catalog = None


def catalog():
    """{name: entry} from processes.json: where it runs, a line, a paragraph, how it comes to run, where that is known."""
    global _catalog
    if _catalog is None:
        _catalog = {entry["name"]: entry for entry in json.loads(CATALOG.read_text(encoding="utf-8"))["processes"]}
    return _catalog


def known(name):
    """The catalog's entry for a process by its name as ps gives it; an app's or a test runner's by its kind."""
    entries = catalog()
    if name in entries:
        return entries[name]
    for entry in entries.values():
        if any(name.startswith(prefix) for prefix in entry.get("prefixes", ())):
            return entry
    return None


def jobs(runtime_root, device_data=None):
    """What each program's launch jobs say of it: {program name: [job, …]}, a job being its label, the folder it is in
    (daemon, agent, angel, or the device's own), which of SELF_STARTING it has, the Mach services it answers, the
    launch events that start it, and whether it may be ended while idle (EnablePressuredExit)."""
    found = {}
    folders = [(pathlib.Path(runtime_root) / "System/Library" / folder, kind) for folder, kind in FOLDERS]
    if device_data:
        folders.append((pathlib.Path(device_data) / "Library/LaunchDaemons", "device"))
    for folder, kind in folders:
        for path in sorted(folder.glob("*.plist")) if folder.exists() else []:
            try:
                job = plistlib.loads(path.read_bytes())
            except Exception:
                continue
            if not job.get("Label"):
                continue
            program = pathlib.Path(job.get("Program") or (job.get("ProgramArguments") or ["?"])[0]).name
            keep = job.get("KeepAlive")
            found.setdefault(program, []).append(dict(
                label=job["Label"], folder=kind,
                starts=[key for key in SELF_STARTING if job.get(key) and not (key == "KeepAlive" and isinstance(keep, dict) and not keep)],
                services=sorted(job.get("MachServices") or {}),
                events=sorted(job.get("LaunchEvents") or {}),
                idleExit=bool(job.get("EnablePressuredExit"))))
    return found


def log_folder(udid):
    """Where CoreSimulator keeps a booted device's launchd.log, beside its sockets."""
    return pathlib.Path("/private/var/tmp") / f"com.apple.CoreSimulator.SimDevice.{udid}"


# A job's label may itself hold brackets, as an app's does: "UIKitApplication:dev.app[327a][rb-legacy] [96572]".
LINE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d(?:\.\d+)?) \((?:system|user/\d+|gui/\d+|pid)/(.+?)(?: \[(\d+)\])?\) <\w+>: (.*)$")
SPAWNED = re.compile(r"^Successfully spawned (.+?)\[(\d+)\] because (.+)$")
EXITED = re.compile(r"^exited due to (.+?)(?:, ran for (\d+)ms)?$")


def moment(stamp):
    """A launchd.log time, which is the Mac's local time, as seconds since 1970."""
    whole, _, fraction = stamp.partition(".")
    return time.mktime(time.strptime(whole, "%Y-%m-%d %H:%M:%S")) + (float("0." + fraction) if fraction else 0)


def events(lines):
    """The starts and ends in launchd.log lines: [{"at", "event": "started" or "ended", "label", "pid", and for a start
    "name" and "reason", for an end "how" and "ranSeconds"}], in the order of the lines."""
    found = []
    for line in lines:
        matched = LINE.match(line.rstrip("\n"))
        if not matched:
            continue
        stamp, label, pid, said = matched.groups()
        spawned, exited = SPAWNED.match(said), EXITED.match(said)
        if spawned:
            found.append(dict(at=moment(stamp), event="started", label=label.strip(), pid=int(spawned.group(2)), name=spawned.group(1),
                              reason=spawned.group(3)))
        elif exited and pid:
            found.append(dict(at=moment(stamp), event="ended", label=label.strip(), pid=int(pid), how=exited.group(1),
                              ranSeconds=round(int(exited.group(2)) / 1000, 1) if exited.group(2) else None))
    return found


class Log:
    """A booted device's launchd.log read as it grows: each call to `new()` gives the events written since the last.
    The first call also reads the two older logs launchd keeps (launchd.log.1 and .2, about 7 MB each), so that a
    process that started hours ago still has its reason. A log that was rotated is read again from its start."""

    def __init__(self, udid):
        self.path, self.inode, self.offset, self.rest = log_folder(udid) / "launchd.log", None, 0, ""

    def new(self):
        try:
            stat = self.path.stat()
        except OSError:
            return []
        older = []
        if self.inode is None:
            for path in (self.path.with_name("launchd.log.2"), self.path.with_name("launchd.log.1")):
                try:
                    older += events(path.read_text(encoding="utf-8", errors="replace").split("\n"))
                except OSError:
                    pass
        if stat.st_ino != self.inode or stat.st_size < self.offset:
            self.inode, self.offset, self.rest = stat.st_ino, 0, ""
        if stat.st_size == self.offset:
            return older
        with self.path.open("rb") as handle:
            handle.seek(self.offset)
            data = handle.read(stat.st_size - self.offset)
        self.offset += len(data)
        lines = (self.rest + data.decode("utf-8", "replace")).split("\n")
        self.rest = lines.pop()                          # a line still being written
        return older + events(lines)


def described(names, runtime_root=None, device_data=None):
    """The catalog's entries for these names, each with its launch jobs when the runtime is given."""
    programs = jobs(runtime_root, device_data) if runtime_root else {}
    result = {}
    for name in sorted(set(names)):
        entry = dict(known(name) or {})
        if programs.get(name):
            entry["jobs"] = programs[name]
        if entry:
            result[name] = entry
    return result


def in_script(value):
    """`value` as JSON fit to stand in a page's <script> element. As json.dumps writes it, a string holding `</script>`
    ends the element there and what follows is read as the page's own HTML, and a device's name, which goes into
    attrapp monitor's snapshots and from there into support bundles, is whatever its maker chose. Escaped as \\u, the
    characters mean the same to JavaScript and nothing to HTML."""
    text = json.dumps(value)
    for character in "&<>\u2028\u2029":
        text = text.replace(character, f"\\u{ord(character):04x}")
    return text


def page(path=None):
    """The catalog as a page that needs nothing else; written to `path` when given, else returned."""
    entries = sorted(catalog().values(), key=lambda entry: (entry.get("where") != "device", entry["name"].lower()))
    text = PAGE.replace("/*ENTRIES*/[]", in_script(entries)).replace("/*REASONS*/{}", in_script(REASONS))
    if path:
        pathlib.Path(path).write_text(text, encoding="utf-8")
        return str(pathlib.Path(path).resolve())
    return text


PAGE = """<!doctype html>
<html lang="sv">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Processer i attrapp</title>
<style>
:root {
  color-scheme: light;
  --page: #f9f9f7; --surface: #fcfcfb; --ink: #0b0b0b; --ink-2: #52514e; --muted: #898781; --grid: #e1e0d9; --ring: rgba(11,11,11,0.10);
  --device: #1baf7a; --mac: #6e6d68;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    color-scheme: dark;
    --page: #0d0d0d; --surface: #1a1a19; --ink: #f0efec; --ink-2: #c3c2b7; --muted: #898781; --grid: #2c2c2a; --ring: rgba(255,255,255,0.10);
    --device: #199e70; --mac: #a3a29b;
  }
}
:root[data-theme="dark"] {
  color-scheme: dark;
  --page: #0d0d0d; --surface: #1a1a19; --ink: #f0efec; --ink-2: #c3c2b7; --muted: #898781; --grid: #2c2c2a; --ring: rgba(255,255,255,0.10);
  --device: #199e70; --mac: #a3a29b;
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--page); color: var(--ink); font: 15px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; }
main { max-width: 980px; margin: 0 auto; padding: 28px 16px 48px; }
h1 { font-size: 22px; font-weight: 600; margin: 0 0 6px; }
.sub { color: var(--ink-2); margin: 0 0 18px; max-width: 70ch; }
input { width: 100%; font: inherit; padding: 9px 12px; border-radius: 10px; border: 0; box-shadow: inset 0 0 0 1px var(--ring);
        background: var(--surface); color: var(--ink); margin-bottom: 16px; }
details { background: var(--surface); border-radius: 10px; box-shadow: 0 0 0 1px var(--ring); margin-bottom: 8px; }
summary { cursor: pointer; padding: 10px 14px; display: flex; flex-wrap: wrap; gap: 4px 12px; align-items: baseline; list-style: none; }
summary::-webkit-details-marker { display: none; }
summary b { font-weight: 600; overflow-wrap: anywhere; }
summary .brief { color: var(--ink-2); flex: 1 1 320px; }
.where { font-size: 12px; font-weight: 600; padding: 1px 8px; border-radius: 999px; color: var(--page); white-space: nowrap; }
.body { padding: 0 14px 12px; color: var(--ink); }
.body p { margin: 6px 0; max-width: 75ch; }
.body .runs { color: var(--ink-2); }
.body .label { color: var(--muted); font-size: 13px; }
.empty { color: var(--ink-2); }
</style>
</head>
<body>
<main>
  <h1>Processerna vi känner till</h1>
  <p class="sub">Vad varje process i en enhet eller på Macen är, vad den gör, och hur den kommer att köra i en attrapp-enhet.
  Det som står här kommer från labbets egna mätningar och läsningar; det som inte är känt står inte här.</p>
  <input id="filter" type="search" placeholder="Sök på namn eller ord" aria-label="Sök">
  <section id="list"></section>
</main>
<script>
const ENTRIES = /*ENTRIES*/[];
const REASONS = /*REASONS*/{};
const esc = text => String(text ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
function draw() {
  const words = document.getElementById("filter").value.toLowerCase().split(/\\s+/).filter(Boolean);
  const shown = ENTRIES.filter(e => words.every(w => JSON.stringify(e).toLowerCase().includes(w)));
  document.getElementById("list").innerHTML = shown.length ? shown.map(e => `<details>
    <summary><b>${esc(e.name)}</b><span class="where" style="background:var(--${e.where === "mac" ? "mac" : "device"})">${e.where === "mac" ? "på Macen" : "i enheten"}</span>
      <span class="brief">${esc(e.brief)}</span></summary>
    <div class="body"><p>${esc(e.detail)}</p><p class="runs">${esc(e.runs)}</p>
      ${e.job ? `<p class="label">Launch job: ${esc(e.job)}</p>` : ""}${e.sources ? `<p class="label">Källor: ${esc(e.sources.join(", "))}</p>` : ""}</div>
  </details>`).join("") : `<p class="empty">Inget matchar.</p>`;
}
document.getElementById("filter").addEventListener("input", draw);
draw();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    import sys
    if sys.argv[1:2] == ["--page"] and len(sys.argv) > 2:
        print(page(sys.argv[2]))
    else:
        print(json.dumps(catalog(), indent=1))
