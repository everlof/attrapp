"""A page that shows what each Simulator that runs on this Mac weighs, and what runs in it.

    attrapp monitor [--port 8766]       serves the page on http://127.0.0.1:PORT/ and weighs the devices every five
                                        seconds until it is stopped
    attrapp monitor --snapshot FILE     writes one picture of it to FILE, a page that needs nothing else

A device is found by its launchd_sim among the Mac's processes, and its name, model and iOS in its own files;
nothing is asked of CoreSimulator or simctl, and nothing is started or stopped. Its processes are those under that
launchd_sim, weighed as Activity Monitor weighs them (phys_footprint: the memory a process owns, whether it is in
RAM, compressed or swapped out, shared memory counted once), and sorted into apps, tests, the system's interface
and background services. Resident sizes are not shown: summed over a device they count the system's shared
libraries once for each process, 30 GB for a whole Simulator of 13 GB (memory-whole-1). Whether it is a whole Simulator, a slim one or almost empty is read from what
the lab wrote for it. The page keeps the last ten minutes of each device's weight.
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
    return "slim" if light_device.switches(udid).exists() else "whole"


def kind(name, arguments):
    if name.endswith("-Runner") or name in TESTS:
        return "tests"
    if "/Containers/Bundle/Application/" in arguments or f"{ROOT}/devices/" in arguments and "/apps/" in arguments:
        return "apps"
    if name in INTERFACE or "Poster" in name or "Widget" in name:
        return "interface"
    return "services"


def weigh(tool):
    """Every device that runs now: its name and kind, and each of its processes with its weight and kind."""
    everything = tool.processes()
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
        rows.sort(key=lambda row: -row["megabytes"])
        devices.append(dict(udid=udid, name=device.get("name", udid), model=model(device), runtime=runtime(device), level=level(udid, folder),
                            megabytes=round(sum(row["megabytes"] for row in rows), 1), processes=len(rows), rows=rows,
                            kinds={each: round(sum(row["megabytes"] for row in rows if row["kind"] == each), 1)
                                   for each in ("apps", "tests", "interface", "services")}))
    devices.sort(key=lambda device: -device["megabytes"])
    return devices


class Monitor:
    """The latest weighing and the history behind it, kept fresh by a thread of its own."""

    def __init__(self):
        self.tool, self.history, self.latest, self.lock = shared_device.lab(), collections.defaultdict(lambda: collections.deque(maxlen=KEPT)), None, threading.Lock()

    def take(self):
        devices, at = weigh(self.tool), time.time()
        with self.lock:
            for device in devices:
                self.history[device["udid"]].append((round(at), device["megabytes"]))
            for device in devices:
                device["history"] = list(self.history[device["udid"]])
            self.latest = dict(at=at, devices=devices, megabytes=round(sum(device["megabytes"] for device in devices), 1),
                               processes=sum(device["processes"] for device in devices))
        return self.latest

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
    return PAGE.replace("/*DATA*/null", json.dumps(data) if data else "null")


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
  --apps: #2a78d6; --tests: #eb6834; --interface: #1baf7a; --services: #eda100;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    color-scheme: dark;
    --page: #0d0d0d; --surface: #1a1a19; --ink: #f0efec; --ink-2: #c3c2b7; --muted: #898781;
    --grid: #2c2c2a; --axis: #383835; --ring: rgba(255,255,255,0.10);
    --apps: #3987e5; --tests: #d95926; --interface: #199e70; --services: #c98500;
  }
}
:root[data-theme="dark"] {
  color-scheme: dark;
  --page: #0d0d0d; --surface: #1a1a19; --ink: #f0efec; --ink-2: #c3c2b7; --muted: #898781;
  --grid: #2c2c2a; --axis: #383835; --ring: rgba(255,255,255,0.10);
  --apps: #3987e5; --tests: #d95926; --interface: #199e70; --services: #c98500;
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
</style>
</head>
<body>
<main>
  <header>
    <h1>Simulatorer just nu</h1>
    <span class="hero" id="total">–</span>
    <span class="sub" id="summary"></span>
    <span class="when" id="when"></span>
  </header>
  <section class="devices" id="devices"></section>
</main>
<script>
const GIVEN = /*DATA*/null;
const KINDS = [["apps", "Appar"], ["tests", "Tester"], ["interface", "Systemets gränssnitt"], ["services", "Bakgrundstjänster"]];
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
  document.getElementById("devices").innerHTML = data.devices.length ? data.devices.map(card).join("")
    : `<p class="empty">Ingen Simulator är igång på den här Macen.</p>`;
}

document.addEventListener("click", event => {
  const button = event.target.closest("button.more");
  if (!button) return;
  const udid = button.dataset.udid;
  opened.has(udid) ? opened.delete(udid) : opened.add(udid);
  draw(latest);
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
