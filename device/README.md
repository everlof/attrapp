# device

What attrapp runs in a light device, and how such a device is made and weighed. Unlike `experiments/`, this
is live: the stand-in (`scripts/simctl.py`), the recorder and the shared route load it on this Mac.

| File | What it is |
| --- | --- |
| `homescreen.m` | The lab's home-screen process, in SpringBoard's place in a light device. `scripts/shared_device.py` builds it into `build/homescreen-shared-HASH/` whenever its source changes, so an edit reaches the next light device or shared boot at once. Edit a compiled copy first. |
| `empty_device.py` | The device tool: the jobs a light device keeps, how the home-screen process is built, the frameworks' daemons started when asked for, weighing. Its command line (`python3 device/empty_device.py ACTION`) is the lab's research on the almost-empty device; the actions that boot a device are named in AGENTS.md. |
| `runtimes.py` | The installed iOS runtime, and the environment a program needs to run against it with no device booted. |

The display shapes `empty_device.display_shapes()` builds into the home-screen process are read once for each
runtime by `experiments/audit/disassemble.py`, a research tool, and kept in `build/display-shapes-ios-VERSION.json`.
