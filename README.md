<p align="center"><img src="docs/img/attrapp.svg" width="40" alt=""></p>

<h1 align="center">attrapp</h1>

<p align="center">
  <b>iPhone apps for coding agents, without booting all of iOS.</b><br>
  The same app, the same <code>xcrun simctl</code> and <code>xcodebuild test</code>, with almost nothing else running.
</p>

<p align="center"><a href="https://everlof.github.io/attrapp/">everlof.github.io/attrapp</a></p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/img/memory-dark.svg">
    <img src="docs/img/memory-light.svg" width="880" alt="Memory to show one iPhone app: a regular Simulator, SimSlim and attrapp, as bars to one scale">
  </picture>
</p>

A regular iOS Simulator boots all of iOS to show one app: SpringBoard, widgets, apps in the background
and some two hundred services. Give every coding agent one, and a Mac is out of memory after a handful.

attrapp makes the device that an agent gets from `xcrun simctl create` boot almost nothing: the app, a
small home screen in SpringBoard's place, and the iOS services the app asks for, started when it asks.
It is still a Simulator device with the iPhone's own UIKit, so agents go on using `simctl` and
`xcodebuild` as they do. Coding agents that were told nothing about it have built and tested whole
apps in such devices without a word about it.

<p align="center">
  <img src="docs/img/screens.webp" width="880" alt="Four screenshots from attrapp devices: the keyboard, a permission question, a banner and a camera">
</p>
<p align="center"><sub>
  Screenshots from attrapp devices: the iOS keyboard, a permission question, a banner from <code>simctl push</code>,<br>
  and a QR code read through attrapp's camera.
</sub></p>

> [!NOTE]
> This is a lab, not a product. It has run on one Mac, with Xcode 27.2 and the iOS 27.2 Simulator
> runtime, and it uses private API throughout, so a new Xcode can break it.

## Two ways to run an app

- **Device.** A real Simulator device that boots almost nothing. `xcodebuild test` runs in it, with the
  iOS keyboard, permission questions, banners, the share sheet and pickers. Any iPhone on iOS 27.2.
  Every `xcrun simctl create` makes one after `attrapp settings simctl.light empty`.
- **Shared device.** One nearly empty device, booted once, behind every device an agent names. Each app
  keeps its own data, and several copies of one app run side by side. A device boots for real only
  while `xcodebuild` tests in it. iPhone 18 Pro and 17 Pro so far. On with `attrapp simctl on` and
  `attrapp settings simctl.route shared`.
The first is what the lab's own Mac gives every agent today. The other is off until somebody turns
it on.

## The numbers

One app open in each, on an iPhone 18 Pro with iOS 27.2 and a 64 GB MacBook Pro.

<!-- numbers: written by site/build.py -->
| | Memory, one app | Processes |
| --- | ---: | ---: |
| Regular Simulator | 8.9 GB | 211 |
| SimSlim | 2.5 GB in the device | 70 |
| **attrapp device** | **792 MB** | 31 |
| **attrapp shared device** | **354 MB** | 14 |

In the shared device each app after the first added 34 to 44 MB: 5 copies of one app were 510 MB in all, where the device with none was 305 MB.
<!-- /numbers -->

Memory is the physical footprint of every process involved, added up: everything in the device, plus
CoreSimulator's helpers on the Mac. SimSlim's figure covers the device only.

These figures are read from recorded runs, not typed in. The landing page,
[site/index.html](site/index.html), has all of them, down to each process.

## What a device weighs as an agent uses it

One device, made with `xcrun simctl create` as an agent makes it, weighed at each step of an agent's work. The last
column names the largest parts of iOS that started or grew at that step.

<!-- costs: written by site/build.py -->
| Step | Memory | What started |
| --- | ---: | --- |
| Booted | 1.2 GB | asset downloads 106 MB, location 101 MB, dictation 88 MB |
| The app open | 792 MB | – |
| The app asks for location and notifications | 902 MB | notifications 64 MB |
| A UI test types | 1.9 GB | the UI test's runner 181 MB, sharing 110 MB, the keyboard 102 MB more |
| A minute later | 1.2 GB | – |

An iPhone 18 Pro on iOS 27.2, made with `xcrun simctl create`, measured on 2026-12-08.
<!-- /costs -->

These numbers, the ones above and the landing page's all come from [measurements/](measurements/README.md), which
`python3 site/build.py` turns into the page and these tables.

## What works in an attrapp device

- `xcrun simctl` as it is, since it is a Simulator device: install, launch, screenshots, `openurl`,
  `push`, `privacy`, `location`, `status_bar`.
- `xcodebuild test`, unit and UI tests. Another real app's 252 unit tests passed in one.
- Taps and typing with the iOS keyboard, sheets, alerts, the share sheet, the photo and contact pickers.
- Permission questions, shown as SpringBoard shows them for a UI test to tap. They wait for a tap, as in a
  regular Simulator; after `attrapp settings simctl.lightPermissionAnswer allow` one nobody answers within
  10 seconds is allowed.
- Notifications as banners: a tap opens the app, a swipe takes one away.
- Appium's XCUITest driver. A session whose `appium:language` changes the device's language also needs
  `appium:skipSyncUiDialogTranslation: true`: without it Appium restarts SpringBoard and akd, which an
  almost-empty device does not run, and the session fails as it starts.
- The home button, switching to Settings and back, opening a URL.

Not there: the home screen's icons and widgets, and the app switcher. `simctl openurl` sometimes asks
"Open in …?" first. The keychain, app groups and share extensions work; `simctl push` runs no notification
service extension, as in a Simulator, and other kinds of extension have not been tried. The landing page has the whole
comparison, with what was not tested.

### Agents that were told nothing

Sixteen coding agents have been given an app to build and test on a Mac with attrapp, with no word
about it. Each made its own device with `xcrun simctl create`, as agents do. Several built and tested
their app in an attrapp device without noticing: a notes app with a sheet, search and an alert, a
house-plants app with the photo picker and the share sheet, a habit tracker with contacts, reminder
banners and deep links. The others hit a gap or were stopped early, and most of those gaps are closed
now.

## Things no Simulator has

- **A camera.** An app finds a back and a front camera through AVFoundation, and the Mac decides what
  they see: a test pattern, QR and bar codes, text, a picture, a film, or another Simulator's screen.
  `attrapp camera show qr:hello`
- **Bluetooth.** A library in the app answers CoreBluetooth from peripherals that the Mac plays over
  TCP: a heart-rate strap from a few lines of JSON, or a watch whose own firmware runs on the Mac. The
  app is not changed. It has a folder and a README of its own, [bluetooth/](bluetooth/README.md), with
  [the protocol](bluetooth/PROTOCOL.md) and a checker, enough to write a peripheral in any language.
- **A notification studio.** A page on which a notification is edited and sent to the device as it is
  typed, with the banner as the device drew it. A Live Activity, on the Lock Screen and in the Dynamic
  Island, and a widget too, with the studio's library loaded. `attrapp studio DEVICE BUNDLE`

The camera and Bluetooth work in the lab's own test runs so far: a device that `simctl create` makes
does not have them yet.

## Quick start

An agent that sets this up for someone: read [AGENTS.md](AGENTS.md) first.

You need an Apple silicon Mac, Xcode 27.2 with its iOS 27.2 Simulator runtime, and Python 3.11 or later.
Light devices have run on no other runtime yet: on another, every device stays a whole Simulator.

```sh
git clone https://github.com/everlof/attrapp.git && cd attrapp
bin/attrapp setup                                         # light devices for every agent on the Mac
python3 -m unittest discover -s scripts -p 'test_*.py'   # optional: tests this copy with your Python
```

`setup` links `attrapp` into `~/.local/bin`, puts an xcrun stand-in there that writes each simctl call down and
hands it on, has every new iPhone boot almost empty, and says what is left to do. It writes into no shell file:
`~/.local/bin` has to come before `/usr/bin` on `PATH`. With zsh that takes a line in two files, since in Terminal
macOS's `path_helper` puts `/usr/bin` back in front of what `~/.zshenv` set:

```sh
echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.zshenv     # the shells agents start
echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.zprofile   # Terminal's
```

Open a new Terminal window and restart the app your agents run in; `attrapp health` should then say `well`.

Keeping it up to date and telling the project how it does are both off until you turn them on:

```sh
attrapp update                        # bring this copy up to date; the new one's unit tests run on this Mac first
attrapp settings update.auto true     # do that by itself, once a day
attrapp settings stats.send true      # send the project a weekly report: what `attrapp health --report` prints
```

A report holds counts and versions, no path, name or command line, and the collector it goes to keeps no IP address
([collector/](collector/README.md)). Either setting puts a daily job in place, which macOS lists under Login Items;
turning both off takes it away.

After that nothing changes for an agent, or for you:

```sh
xcrun simctl create "Notes iPhone" "iPhone 17 Pro"
xcodebuild test -scheme Notes -destination 'platform=iOS Simulator,name=Notes iPhone'
```

To see what happens:

```sh
attrapp health                        # how it gets on, on this Mac: findings, each with what to do about it
attrapp health --bundle               # the same and everything behind it in one zip on the Desktop, for a person you send it to
attrapp monitor                       # a page of what each running Simulator weighs, what runs in it, and when and why each process started
attrapp processes --page procs.html   # what each process in a device or on the Mac is, and how it comes to run
attrapp simctl calls                  # what was asked of simctl, by whom, and what became of it
attrapp light "Notes iPhone" off      # make one shut-down device a whole Simulator again
attrapp simctl uninstall              # take the stand-in away
```

**If you are an agent that was pointed here:** [AGENTS.md](AGENTS.md) is for you. Whoever sets attrapp up on a Mac
is the one who follows up on it, since the agents that use it are told nothing. `attrapp health` is how, and
`attrapp health --report` prints what `attrapp stats --send` sends this project when the Mac's owner says yes:
counts and versions, no path, name or command line.

## How it works

```
agent ─► xcrun simctl … ─► attrapp's stand-in ─┬─► a light device     a real device that boots almost nothing
                                   │           ├─► the shared device  one booted device behind many
                                   │           └─► the real simctl    everything else, unchanged
                                   └─► the journal: every call, who made it, how it ended
```

- **A device is made light while it is shut down.** A Simulator device keeps a list of the launch jobs
  that are off, and its launchd reads the list at every boot. attrapp writes that list, so the device is
  light whoever boots it: `simctl`, Xcode, or `xcodebuild` for its tests.
- **A small home screen stands in for SpringBoard.** It does what an app needs of SpringBoard: scenes,
  the status bar, permission alerts, banners, the home button. Each is the system's own piece switched
  on, never a drawing made to look like iOS.
- **Services start when asked for.** launchd starts a daemon when an app asks for it, and the home
  screen ends one that has been idle for a minute. The keyboard, dictation and notifications start with the
  device, before any app asks for them. An Apple Watch's companions stay off, as none is paired;
  `attrapp settings simctl.lightWatch true` turns them on for new devices.
- **The shared device runs many devices' apps.** Each device an agent names stays shut down, and its
  apps run in one booted device with containers of their own. When `xcodebuild` tests in a device, or a
  command needs all of it, the device boots for real with the same data.
- **The stand-in writes every call down**, and a stand-in that cannot be loaded runs the real `xcrun`.

## In this repository

| Path | What is there |
| --- | --- |
| [`bin/attrapp`](bin/attrapp) | The command. |
| [`scripts/`](scripts) | The launcher, the simctl stand-in, light devices, the shared device, the journal, the monitor, the journeys that validate them, and the unit tests. |
| [`bluetooth/`](bluetooth/README.md) | Bluetooth for an app in a Simulator: the library, a host that plays peripherals, the protocol between them and a checker. |
| [`experiments/`](experiments) | The home-screen process, the camera, the studio, `xcodebuild` in a light device, and the parity audit. |
| [`site/index.html`](site/index.html) | The landing page, with every measurement behind it. |

## The name

*attrapp* is Swedish for the dummy phones on display in shops.

## License

MIT, in [LICENSE](LICENSE). The launch jobs a slim device leaves off,
[profiles/light-slim.json](profiles/light-slim.json), are those of SimSlim's default profile. SimSlim is an
open-source tool by MobAI, at [github.com/MobAI-App/simslim](https://github.com/MobAI-App/simslim), under the
MIT licence too, and its notice is in LICENSE.

attrapp is an independent project and has not been authorized, sponsored or otherwise approved by Apple
Inc. Apple, iPhone, Mac, macOS and Xcode are trademarks of Apple Inc., registered in the U.S. and other
countries and regions. IOS is a trademark or registered trademark of Cisco in the U.S. and other countries
and is used under license.
