# Measurements

Every number the landing page and the README's tables show, as data: [landing.json](landing.json), and the page's
screenshots in [pictures/](pictures).

- `python3 site/build.py` makes [site/index.html](../site/index.html)'s data, the README's tables and its charts from
  this folder and nothing else, so they can be made again wherever the repository is.
- `scripts/test_site.py`, which runs with the other unit tests, fails when the page or the README differs from what
  this folder says.
- This folder is written by `python3 site/collect.py` on the Mac that made the runs, from their records there. The test
  fails on that Mac as well when a newer journey has passed than this folder has, of the two kinds it takes new each
  time: [experiments/costs_device.py](../experiments/costs_device.py), what a device weighs as an agent uses it, and
  `scripts/validate_shared.py`, two agents' devices on one shared device, which runs the lab's own probe and stays in
  the lab's repository.

Memory is each process's physical footprint, what Activity Monitor shows, in MB.

| In landing.json | What it is |
| --- | --- |
| `runs` | Each option's measurements, with every process in the device and CoreSimulator's helpers on the Mac. The first is the one the page leads with. |
| `costs` | The journey of `costs_device.py`, step by step, with what started and stopped at each step. |
| `installations` | One shared device with none to five copies of an app. |
| `blind` | Coding agents that were told nothing about attrapp, and their devices at the heaviest. |
| `bluetooth` | The Bluetooth stand-in's runs. |
| `pictures` | Which run each screenshot came from. |
| `chosen` | The runs taken new each time, as `collect.py` took them. |
