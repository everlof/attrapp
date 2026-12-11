"""A page that shows what each Simulator that runs on this Mac weighs, and what runs in it.

    attrapp monitor [--port 8766]       serves the page on http://127.0.0.1:PORT/ and weighs the devices every five
                                        seconds until it is stopped
    attrapp monitor --snapshot FILE     writes one picture of it to FILE, a page that needs nothing else

A device is found by its launchd_sim among the Mac's processes, and its name, model and iOS in its own files;
nothing is asked of CoreSimulator or simctl, and nothing is started or stopped. Its processes are those under that
launchd_sim, weighed as Activity Monitor weighs them (phys_footprint: the memory a process owns, whether it is in
RAM, compressed or swapped out, shared memory counted once), and sorted into apps, tests, the system's interface
and background services; beside them its launchd_sim and the helpers CoreSimulator started on the Mac for it, a render
server and three Metal hosts, which are known to be its own by when they started (empty_device.owners). A helper that
is no running device's is shown on its own. Resident sizes are not shown: summed over a device they count the system's
shared libraries once for each process, 30 GB for a whole Simulator of 13 GB (memory-whole-1). Whether it is a whole
Simulator, a slim one or almost empty is read from what the lab wrote for it.

The page keeps the last ten minutes of each device: its weight, and when each of its processes started and ended,
why it was started and how it ended, as the device's own launchd log says (TODO T57), with what the catalog of
processes says of each (processes.py, also on /processes).
"""
import collections
import http.server
import json
import pathlib
import plistlib
import re
import threading
import time

import light_device
import processes
import shared_device

ROOT = pathlib.Path(__file__).resolve().parents[1]
DEVICE = re.compile(r"(/[^ ]*?/(?:CoreSimulator/Devices|XCTestDevices)/([0-9A-F]{8}-(?:[0-9A-F]{4}-){3}[0-9A-F]{12}))/")
# The system's own interface: what SpringBoard, or the lab's home-screen process in its place, draws and hosts.
INTERFACE = ("SpringBoard", "homescreen", "backboardd", "InputUI", "PosterBoard", "Spotlight", "AccessibilityUIServer", "SystemStatusUI")
TESTS = ("testmanagerd", "XCTRunner", "xctest", "XCTestAgent")
EVERY, KEPT = 5, 120                                  # seconds between weighings; weighings kept, ten minutes


def model(device):
    """iPhone-18-Pro from the device type's identifier, as people write it."""
    return str(device.get("deviceType", "")).rsplit(".", 1)[-1].replace("-", " ")


def runtime(device):
    found = re.search(r"SimRuntime\.(\w+)-(\d+)-(\d+)", str(device.get("runtime", "")))
    return f"{found.group(1)} {found.group(2)}.{found.group(3)}" if found else ""


def level(udid, folder):
    """What the lab made of the device: almost empty, slim or as Apple made it."""
    record = light_device.state(udid)
    if record:
        return record.get("level")
    if (folder / "data/Library/LaunchDaemons" / f"{shared_device.lab().HOME_IDENTIFIER}.plist").exists():
        return "empty"
    # CoreSimulator writes this list for every device, a whole one too; slim is one that turns the lab's jobs off
    try:
        off = {label for label, disabled in plistlib.loads(light_device.switches(udid).read_bytes()).items() if disabled is True}
    except (OSError, ValueError, AttributeError):
        off = set()
    return "slim" if off & set(light_device.slim_jobs()) else "whole"


def kind(name, arguments, label=""):
    if name.endswith("-Runner") or name in TESTS:
        return "tests"
    if "/Containers/Bundle/Application/" in arguments or f"{ROOT}/devices/" in arguments and "/apps/" in arguments \
            or label.startswith("UIKitApplication:"):
        return "apps"
    if name in INTERFACE or "Poster" in name or "Widget" in name:
        return "interface"
    return "services"


def weigh(tool):
    """Every device that runs now, with its processes and its helpers on the Mac, each with its weight and kind; and
    the helpers that are no running device's."""
    everything = tool.processes()
    whose = tool.owners(everything)
    children = collections.defaultdict(list)
    for pid, (parent, _, _) in everything.items():
        children[parent].append(pid)
    devices = []
    for pid, (_, name, arguments) in everything.items():
        found = DEVICE.search(arguments) if name.startswith("launchd_sim") else None
        if not found:
            continue
        folder, udid = pathlib.Path(found.group(1)), found.group(2)
        try:
            device = plistlib.loads((folder / "device.plist").read_bytes())
        except (OSError, ValueError):
            device = {}
        rows, queue = [], list(children[pid])
        while queue:
            child = queue.pop()
            queue.extend(children[child])
            megabytes = tool.footprint(child)
            if megabytes is not None:
                child_name, child_arguments = everything[child][1], everything[child][2]
                rows.append(dict(pid=child, name=child_name, megabytes=megabytes, kind=kind(child_name, child_arguments)))
        for helper in [pid, *(other for other, owner in whose.items() if owner == udid)]:
            megabytes = tool.footprint(helper)
            if megabytes is not None:
                rows.append(dict(pid=helper, name=everything[helper][1], megabytes=megabytes, kind="mac"))
        rows.sort(key=lambda row: -row["megabytes"])
        devices.append(dict(udid=udid, name=device.get("name", udid), model=model(device), runtime=runtime(device), level=level(udid, folder),
                            booted=tool.started(pid), megabytes=round(sum(row["megabytes"] for row in rows), 1), processes=len(rows), rows=rows,
                            kinds={each: round(sum(row["megabytes"] for row in rows if row["kind"] == each), 1)
                                   for each in ("apps", "tests", "interface", "services", "mac")}))
    devices.sort(key=lambda device: -device["megabytes"])
    loose = [dict(pid=helper, name=everything[helper][1], megabytes=tool.footprint(helper) or 0)
             for helper, owner in sorted(whose.items()) if owner is None]
    return devices, loose


class Monitor:
    """The latest weighing and the history behind it, kept fresh by a thread of its own."""

    def __init__(self):
        self.tool, self.history, self.latest, self.lock = shared_device.lab(), collections.defaultdict(lambda: collections.deque(maxlen=KEPT)), None, threading.Lock()
        self.lives, self.logs, self.jobs = collections.defaultdict(dict), {}, None

    def take(self):
        (devices, loose), at = weigh(self.tool), time.time()
        with self.lock:
            for device in devices:
                self.history[device["udid"]].append((round(at), device["megabytes"]))
            for device in devices:
                device["history"] = list(self.history[device["udid"]])
                device["timeline"] = self.follow(device, at)
            for gone in set(self.lives) - {device["udid"] for device in devices}:
                del self.lives[gone]
                self.logs.pop(gone, None)
            names = {life["name"] for device in devices for life in device["timeline"]} | {helper["name"] for helper in loose}
            self.latest = dict(at=at, window=KEPT * EVERY, devices=devices, loose=loose, megabytes=round(sum(device["megabytes"] for device in devices), 1),
                               processes=sum(device["processes"] for device in devices), catalog=self.described(names))
        return self.latest

    def follow(self, device, at):
        """When each of the device's processes started and ended within the window, and why: from its launchd log, which
        has every start with its reason and every end with how it came, also of a process that came and went between two
        weighings; and from the weighings, which have the weight, and the start of a process that started before."""
        lives = self.lives[device["udid"]]
        log = self.logs.setdefault(device["udid"], processes.Log(device["udid"]))
        for event in log.new():
            life = lives.setdefault(event["pid"], dict(pid=event["pid"], name=event.get("name") or event["label"], start=None, end=None))
            if event["event"] == "started":
                life.update(start=event["at"], name=event["name"], reason=event["reason"], label=event["label"],
                            kind=life.get("kind") or kind(event["name"], "", event["label"]))
            else:
                life.update(end=event["at"], how=event["how"], label=event["label"])
                life.setdefault("kind", kind(life["name"], "", event["label"]))
        here = set()
        for row in device["rows"]:
            here.add(row["pid"])
            life = lives.setdefault(row["pid"], dict(pid=row["pid"], name=row["name"], start=None, end=None))
            if life["start"] is None:
                life["start"] = self.tool.started(row["pid"]) or at
            life.update(name=row["name"], kind=row["kind"], megabytes=row["megabytes"], peak=max(life.get("peak", 0), row["megabytes"]), seen=at, end=None)
        for pid, life in list(lives.items()):
            if life["start"] is None:                     # an end whose start was before the log was read
                del lives[pid]
                continue
            if pid not in here and life["end"] is None:
                # Gone: when it was last weighed, or, if it never was, when it started; its log may still say exactly.
                life["end"] = life.get("seen") or life["start"]
            if life["end"] is not None and life["end"] < at - KEPT * EVERY:
                del lives[pid]
        return sorted(({key: value for key, value in life.items() if key != "seen"} for life in lives.values()), key=lambda life: life["start"])

    def described(self, names):
        """The catalog's entries for these names, each with what its launch jobs in the runtime say of it."""
        if self.jobs is None:
            try:
                self.jobs = processes.jobs(self.tool.runtimes.newest()[0])
            except Exception:                             # no runtime mounted: the catalog alone
                self.jobs = {}
        described = {}
        for name in names:
            entry = dict(processes.known(name) or {})
            if self.jobs.get(name):
                entry["jobs"] = self.jobs[name]
            if entry:
                described[name] = entry
        return described

    def keep_taking(self):
        """Weighs again every EVERY seconds, the first time EVERY seconds after the weighing the server started with."""
        while True:
            time.sleep(EVERY)
            try:
                self.take()
            except Exception as error:                # a process that left while it was being looked at
                print(f"monitor: {type(error).__name__}: {error}", flush=True)


def serve(port=8766):
    monitor = Monitor()
    monitor.take()
    threading.Thread(target=monitor.keep_taking, daemon=True).start()

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.split("?")[0] == "/data.json":
                with monitor.lock:
                    body, kind_of = json.dumps(monitor.latest).encode(), "application/json"
            elif self.path.split("?")[0] in ("/", "/index.html"):
                body, kind_of = page(None).encode(), "text/html; charset=utf-8"
            elif self.path.split("?")[0] == "/processes":
                body, kind_of = processes.page().encode(), "text/html; charset=utf-8"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", kind_of)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"http://127.0.0.1:{port}/", flush=True)
    server.serve_forever()


def snapshot(path):
    """One weighing written into a page of its own."""
    pathlib.Path(path).write_text(page(Monitor().take()), encoding="utf-8")
    return str(pathlib.Path(path).resolve())


def page(data):
    """The page; with `data` it shows that weighing and asks for no other, without it it asks the server every few seconds."""
    return PAGE.replace("/*DATA*/null", processes.in_script(data) if data else "null")


PAGE = """<!doctype html>
<html lang="sv">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Simulatorer just nu</title>
<style>
:root {
  color-scheme: light;
  --page: #f9f9f7; --surface: #fcfcfb; --ink: #0b0b0b; --ink-2: #52514e; --muted: #898781;
  --grid: #e1e0d9; --axis: #c3c2b7; --ring: rgba(11,11,11,0.10);
  --apps: #2a78d6; --tests: #eb6834; --interface: #1baf7a; --services: #eda100; --mac: #8a8981;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    color-scheme: dark;
    --page: #0d0d0d; --surface: #1a1a19; --ink: #f0efec; --ink-2: #c3c2b7; --muted: #898781;
    --grid: #2c2c2a; --axis: #383835; --ring: rgba(255,255,255,0.10);
    --apps: #3987e5; --tests: #d95926; --interface: #199e70; --services: #c98500; --mac: #9c9b93;
  }
}
:root[data-theme="dark"] {
  color-scheme: dark;
  --page: #0d0d0d; --surface: #1a1a19; --ink: #f0efec; --ink-2: #c3c2b7; --muted: #898781;
  --grid: #2c2c2a; --axis: #383835; --ring: rgba(255,255,255,0.10);
  --apps: #3987e5; --tests: #d95926; --interface: #199e70; --services: #c98500; --mac: #9c9b93;
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--page); color: var(--ink); font: 15px/1.45 system-ui, -apple-system, "Segoe UI", sans-serif; }
main { max-width: 1180px; margin: 0 auto; padding: 28px 16px 48px; }
header { display: flex; flex-wrap: wrap; align-items: baseline; gap: 8px 28px; margin-bottom: 22px; }
h1 { font-size: 20px; font-weight: 600; margin: 0; flex-basis: 100%; }
.hero { font-size: 40px; font-weight: 600; letter-spacing: -0.02em; }
.sub { color: var(--ink-2); }
.when { color: var(--muted); font-size: 13px; margin-left: auto; }
.devices { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 520px), 1fr)); gap: 16px; }
.card { background: var(--surface); border-radius: 12px; box-shadow: 0 0 0 1px var(--ring); padding: 18px 18px 14px; min-width: 0; }
.title { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 10px; }
.title h2 { font-size: 16px; font-weight: 600; margin: 0; overflow-wrap: anywhere; }
.title .what { color: var(--ink-2); font-size: 13px; }
.badge { font-size: 12px; font-weight: 600; padding: 2px 8px; border-radius: 999px; box-shadow: inset 0 0 0 1px var(--ring); color: var(--ink-2); white-space: nowrap; }
.numbers { display: flex; align-items: baseline; gap: 14px; margin: 10px 0 12px; }
.numbers .big { font-size: 30px; font-weight: 600; letter-spacing: -0.01em; }
.stack { display: flex; gap: 2px; height: 14px; margin: 0 0 8px; }
.stack span { border-radius: 4px; min-width: 2px; }
.legend { display: flex; flex-wrap: wrap; gap: 4px 16px; font-size: 13px; color: var(--ink-2); margin-bottom: 14px; }
.legend i, .dot { display: inline-block; width: 9px; height: 9px; border-radius: 50%; margin-right: 6px; vertical-align: 0; }
.legend b { color: var(--ink); font-weight: 600; font-variant-numeric: tabular-nums; }
.spark { position: relative; margin-bottom: 12px; }
.spark svg { display: block; width: 100%; height: 56px; overflow: visible; }
.spark .label { display: block; font-size: 12px; color: var(--muted); margin-bottom: 4px; }
.tip { position: absolute; pointer-events: none; background: var(--surface); color: var(--ink); font-size: 12px; padding: 4px 8px; border-radius: 6px;
       box-shadow: 0 0 0 1px var(--ring), 0 2px 8px rgba(0,0,0,0.12); white-space: nowrap; transform: translate(-50%, -110%); display: none; }
.apps { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 12px; }
.apps span { font-size: 13px; padding: 3px 9px; border-radius: 999px; box-shadow: inset 0 0 0 1px var(--ring); }
.apps span b { font-weight: 600; font-variant-numeric: tabular-nums; margin-left: 4px; }
table { width: 100%; border-collapse: collapse; font-size: 13px; }
td { padding: 4px 0; border-top: 1px solid var(--grid); vertical-align: middle; }
td.name { overflow-wrap: anywhere; padding-right: 10px; }
td.mb { width: 42%; }
.bar { display: flex; align-items: center; gap: 8px; }
.bar span { height: 8px; border-radius: 0 4px 4px 0; }
.bar b { font-weight: 500; font-variant-numeric: tabular-nums; color: var(--ink-2); white-space: nowrap; }
button.more { margin-top: 8px; background: none; border: 0; color: var(--ink-2); font: inherit; font-size: 13px; cursor: pointer; padding: 4px 0; }
button.more:hover { color: var(--ink); text-decoration: underline; }
.empty { color: var(--ink-2); padding: 40px 0; }
header a { color: var(--ink-2); font-size: 13px; }
.loose { color: var(--ink-2); font-size: 13px; margin: -8px 0 18px; }
.timeline { margin-top: 16px; }
.timeline .label { display: block; font-size: 12px; color: var(--muted); margin-bottom: 6px; }
.lane { display: grid; grid-template-columns: minmax(90px, 32%) 1fr; align-items: center; gap: 10px; min-height: 18px; font-size: 12px; }
.lane .who { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--ink-2); }
.lane .who em { font-style: normal; color: var(--muted); }
.lane .track { position: relative; height: 10px; border-radius: 3px; background: var(--grid); }
.lane .run { position: absolute; top: 0; bottom: 0; min-width: 3px; border-radius: 3px; cursor: default; }
.lane .run:hover { outline: 2px solid var(--ink); outline-offset: 1px; }
.lanetip { position: fixed; z-index: 2; pointer-events: none; max-width: min(420px, 90vw); background: var(--surface); color: var(--ink); font-size: 12px;
           line-height: 1.45; padding: 8px 10px; border-radius: 8px; box-shadow: 0 0 0 1px var(--ring), 0 4px 14px rgba(0,0,0,0.16); display: none; }
.lanetip b { font-weight: 600; }
.lanetip p { margin: 3px 0 0; color: var(--ink-2); }
</style>
</head>
<body>
<main>
  <header>
    <h1>Simulatorer just nu</h1>
    <span class="hero" id="total">–</span>
    <span class="sub" id="summary"></span>
    <span class="when" id="when"></span>
    <a id="catalog" href="/processes" hidden>Processerna vi känner till</a>
  </header>
  <p class="loose" id="loose" hidden></p>
  <section class="devices" id="devices"></section>
</main>
<div class="lanetip" id="lanetip"></div>
<script>
const GIVEN = /*DATA*/null;
const KINDS = [["apps", "Appar"], ["tests", "Tester"], ["interface", "Systemets gränssnitt"], ["services", "Bakgrundstjänster"],
               ["mac", "CoreSimulator på Macen"]];
const REASONS = {"speculative": "med enheten från start: jobbet ska köra direkt eller hållas igång",
                 "ipc (mach)": "något frågade efter en Mach-tjänst den svarar på",
                 "launch job demand": "något bad launchd starta den",
                 "ipc (socket)": "något kopplade upp sig mot dess socket",
                 "event publisher": "en händelse den väntar på kom",
                 "xpc event": "en XPC-händelse den är anmäld för kom",
                 "interval": "dess timer slog till (StartInterval)"};
const LANES = 14;
const openedLanes = new Set();
const LEVELS = {empty: "◌ Nästan tom", slim: "◐ Slim", whole: "● Hel Simulator"};
const opened = new Set();
const gb = mb => mb >= 1000 ? (mb / 1000).toLocaleString("sv-SE", {maximumFractionDigits: 2, minimumFractionDigits: 2}) + " GB"
                            : Math.round(mb).toLocaleString("sv-SE") + " MB";
const esc = text => String(text).replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
const clock = seconds => new Date(seconds * 1000).toLocaleTimeString("sv-SE");
const minutes = seconds => Math.round(seconds / 60) <= 1 ? "den senaste minuten" : `de senaste ${Math.round(seconds / 60)} minuterna`;

function spark(device) {
  const points = device.history;
  if (points.length < 2 || points[points.length - 1][0] - points[0][0] < 1)
    return `<div class="spark"><span class="label">Vikten över tid visas efter några mätningar</span></div>`;
  const width = 1000, height = 56, top = Math.max(...points.map(p => p[1])) * 1.1 || 1;
  const t0 = points[0][0], t1 = points[points.length - 1][0] || t0 + 1;
  const x = t => (t - t0) / Math.max(1, t1 - t0) * width, y = mb => height - mb / top * (height - 4);
  const line = points.map((p, i) => `${i ? "L" : "M"}${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join(" ");
  return `<div class="spark" data-udid="${device.udid}">
    <span class="label">Vikt ${minutes(t1 - t0)}, högst ${gb(Math.max(...points.map(p => p[1])))}</span>
    <svg viewBox="0 0 ${width} ${height}" preserveAspectRatio="none" aria-hidden="true">
      <line x1="0" x2="${width}" y1="${height}" y2="${height}" stroke="var(--axis)" stroke-width="1" vector-effect="non-scaling-stroke"/>
      <path d="${line} L${width},${height} L0,${height} Z" fill="var(--apps)" fill-opacity="0.08"/>
      <path d="${line}" fill="none" stroke="var(--apps)" stroke-width="2" vector-effect="non-scaling-stroke" stroke-linejoin="round"/>
      <line class="cross" y1="0" y2="${height}" stroke="var(--muted)" stroke-width="1" vector-effect="non-scaling-stroke" style="display:none"/>
    </svg>
    <div class="tip"></div>
  </div>`;
}

// One lane per process name, a bar for each time it ran within the window: when it started and ended, and why, as the
// device's launchd log says, with what the catalog says of it on hover.
function timeline(device, data) {
  const lives = device.timeline || [];
  if (!lives.length) return "";
  // The window, or the device's life when it booted within it, so that a boot fills the lanes.
  const t1 = data.at, since = device.booted && device.booted > t1 - data.window, t0 = since ? device.booted - 1 : t1 - data.window;
  const span = Math.max(1, t1 - t0);
  // A process that comes back keeps its lane; copies that run at once (three Metal hosts) get one each.
  const lanes = new Map();
  for (const life of lives) {
    const ends = (lanes.get(life.name) || []);
    let lane = ends.find(runs => { const last = runs[runs.length - 1]; return last.end != null && last.end <= life.start; });
    if (!lane) { lane = []; ends.push(lane); lanes.set(life.name, ends); }
    lane.push(life);
  }
  const all = [...lanes.entries()].flatMap(([name, copies]) => copies.map((runs, i) => [i ? `${name} (${i + 1})` : name, runs]))
                                  .sort((a, b) => a[1][0].start - b[1][0].start);
  const shown = openedLanes.has(device.udid) ? all : all.slice(0, LANES);
  const rows = shown.map(([name, runs]) => {
    const bars = runs.map(life => {
      const start = Math.max(t0, life.start), end = life.end == null ? t1 : Math.max(start, Math.min(t1, life.end));
      return `<span class="run" style="left:${((start - t0) / span * 100).toFixed(2)}%;width:${((end - start) / span * 100).toFixed(2)}%;` +
             `background:var(--${life.kind || "services"})" data-udid="${device.udid}" data-pid="${life.pid}"></span>`;
    }).join("");
    return `<div class="lane"><span class="who" title="${esc(name)}">${esc(name)}${runs.length > 1 ? ` <em>×${runs.length}</em>` : ""}</span>` +
           `<span class="track">${bars}</span></div>`;
  }).join("");
  const when = since ? `sedan enheten startade ${clock(device.booted)}` : minutes(data.window);
  return `<div class="timeline"><span class="label">Vad som kört ${when}, i den ordning det startade · håll över en stapel</span>
    ${rows}
    ${all.length > LANES ? `<button class="more lanes" data-udid="${device.udid}">${openedLanes.has(device.udid) ? "Visa färre" : `Visa alla ${all.length}`}</button>` : ""}
  </div>`;
}

function described(life) {
  const entry = (latest.catalog || {})[life.name] || {};
  const lines = [`<b>${esc(life.name)}</b> · pid ${life.pid}`];
  if (entry.brief) lines.push(`<p>${esc(entry.brief)}</p>`);
  lines.push(`<p>Startade ${clock(life.start)}${life.reason ? ` · ${esc(REASONS[life.reason] || life.reason)}` : ""}</p>`);
  lines.push(`<p>${life.end == null ? "Kör fortfarande" : `Slutade ${clock(life.end)}${life.how ? ` · ${esc(life.how)}` : ""}`}</p>`);
  if (life.megabytes != null) lines.push(`<p>Väger ${gb(life.megabytes)}${life.peak > life.megabytes ? `, som mest ${gb(life.peak)}` : ""}</p>`);
  if (entry.runs) lines.push(`<p>${esc(entry.runs)}</p>`);
  else if (entry.jobs) lines.push(`<p>${esc(entry.jobs.map(job => job.label + (job.starts.length ? " startar själv (" + job.starts.join(", ") + ")"
                                                         : job.services.length ? " startar när dess Mach-tjänst efterfrågas" : "")).join("; "))}</p>`);
  return lines.join("");
}

function card(device) {
  const total = device.megabytes || 1;
  const stack = KINDS.filter(([k]) => device.kinds[k] > 0)
    .map(([k, label]) => `<span style="flex:${device.kinds[k]};background:var(--${k})" title="${label}: ${gb(device.kinds[k])}"></span>`).join("");
  const legend = KINDS.map(([k, label]) => `<span><i style="background:var(--${k})"></i>${label} <b>${gb(device.kinds[k])}</b></span>`).join("");
  const apps = device.rows.filter(r => r.kind === "apps");
  const shown = opened.has(device.udid) ? device.rows : device.rows.slice(0, 12);
  const heaviest = device.rows.length ? device.rows[0].megabytes : 1;
  const rows = shown.map(r => `<tr><td class="name"><span class="dot" style="background:var(--${r.kind})"></span>${esc(r.name)}</td>
    <td class="mb"><div class="bar"><span style="width:${Math.max(2, r.megabytes / heaviest * 70)}%;background:var(--${r.kind})"></span><b>${gb(r.megabytes)}</b></div></td></tr>`).join("");
  return `<article class="card">
    <div class="title"><h2>${esc(device.name)}</h2><span class="what">${esc(device.model)} · ${esc(device.runtime)}</span>
      <span class="badge">${LEVELS[device.level] || esc(device.level)}</span></div>
    <div class="numbers"><span class="big">${gb(device.megabytes)}</span>
      <span class="sub">minne, som Aktivitetskontroll räknar · ${device.processes} processer</span></div>
    <div class="stack" role="img" aria-label="Fördelning av minnet">${stack}</div>
    <div class="legend">${legend}</div>
    ${spark(device)}
    ${apps.length ? `<div class="apps">${apps.map(a => `<span>${esc(a.name)}<b>${gb(a.megabytes)}</b></span>`).join("")}</div>` : ""}
    <table>${rows}</table>
    ${device.rows.length > 12 ? `<button class="more" data-udid="${device.udid}">${opened.has(device.udid) ? "Visa färre" : `Visa alla ${device.rows.length} processer`}</button>` : ""}
    ${timeline(device, latest)}
  </article>`;
}

let latest = null;
function draw(data) {
  latest = data;
  document.getElementById("total").textContent = data.devices.length ? gb(data.megabytes) : "0 MB";
  document.getElementById("summary").textContent = data.devices.length
    ? `${data.devices.length} ${data.devices.length === 1 ? "Simulator" : "Simulatorer"} igång · ${data.processes} processer`
    : "";
  document.getElementById("when").textContent = (GIVEN ? "Mätt " : "Uppdaterad ") + clock(data.at);
  document.getElementById("catalog").hidden = Boolean(GIVEN);
  const loose = data.loose || [], looseBox = document.getElementById("loose");
  looseBox.hidden = !loose.length;
  looseBox.innerHTML = loose.length ? `CoreSimulator på Macen utan en enhet som kör, eller delat av flera: ` +
    loose.map(h => `<span title="${esc(((data.catalog || {})[h.name] || {}).brief || "")}">${esc(h.name)} ${gb(h.megabytes)}</span>`).join(", ") : "";
  document.getElementById("devices").innerHTML = data.devices.length ? data.devices.map(card).join("")
    : `<p class="empty">Ingen Simulator är igång på den här Macen.</p>`;
}

document.addEventListener("click", event => {
  const button = event.target.closest("button.more");
  if (!button) return;
  const udid = button.dataset.udid, which = button.classList.contains("lanes") ? openedLanes : opened;
  which.has(udid) ? which.delete(udid) : which.add(udid);
  draw(latest);
});

document.addEventListener("mouseover", event => {
  const run = event.target.closest(".run"), tip = document.getElementById("lanetip");
  if (!run || !latest) { tip.style.display = "none"; return; }
  const device = latest.devices.find(d => d.udid === run.dataset.udid);
  const life = device && (device.timeline || []).find(l => String(l.pid) === run.dataset.pid);
  if (!life) { tip.style.display = "none"; return; }
  tip.innerHTML = described(life);
  tip.style.display = "block";
  const box = run.getBoundingClientRect(), width = tip.offsetWidth, height = tip.offsetHeight;
  tip.style.left = Math.max(8, Math.min(window.innerWidth - width - 8, box.left + box.width / 2 - width / 2)) + "px";
  tip.style.top = (box.top - height - 8 > 8 ? box.top - height - 8 : box.bottom + 8) + "px";
});

document.addEventListener("mousemove", event => {
  document.querySelectorAll(".spark").forEach(box => {
    const svg = box.querySelector("svg"), tip = box.querySelector(".tip"), cross = svg && svg.querySelector(".cross");
    if (!svg || !latest) return;
    const device = latest.devices.find(d => d.udid === box.dataset.udid);
    const rect = svg.getBoundingClientRect();
    const inside = event.clientX >= rect.left && event.clientX <= rect.right && event.clientY >= rect.top - 8 && event.clientY <= rect.bottom + 8;
    if (!inside || !device || device.history.length < 2) { tip.style.display = "none"; cross.style.display = "none"; return; }
    const points = device.history, t0 = points[0][0], t1 = points[points.length - 1][0];
    const at = t0 + (event.clientX - rect.left) / rect.width * (t1 - t0);
    const nearest = points.reduce((best, p) => Math.abs(p[0] - at) < Math.abs(best[0] - at) ? p : best);
    const x = (nearest[0] - t0) / Math.max(1, t1 - t0);
    cross.setAttribute("x1", x * 1000); cross.setAttribute("x2", x * 1000); cross.style.display = "";
    tip.style.display = "block"; tip.style.left = (x * rect.width) + "px"; tip.style.top = "8px";
    tip.textContent = `${clock(nearest[0])} · ${gb(nearest[1])}`;
  });
});

async function refresh() {
  try {
    const response = await fetch("/data.json", {cache: "no-store"});
    if (response.ok) draw(await response.json());
  } catch (error) {
    document.getElementById("when").textContent = "Servern svarar inte";
  }
}

if (GIVEN) draw(GIVEN); else { refresh(); setInterval(refresh, 5000); }
</script>
</body>
</html>
"""
