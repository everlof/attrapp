# The parity audit's research tools

What the audit of 28 November 2026 was measured with. They lived in a session's scratch folder until
they were moved here, so that the measurements can be repeated and the dead ends are not walked again.
None of it is in the default driver. The audit's report and what it taught are in the lab's notes,
which stay private.

## AuditResearch.m: a look inside a running preview

It is part of the preview's driver, which stays in the private lab with `scripts/build_driver.py`: a
public copy has neither.

`python3 scripts/build_driver.py LABEL --audit` builds a driver with it in place of the other research
modules. Run a fixture with `--driver build/LocalDriver-LABEL.dylib` and send the `research` command:

```sh
attrapp run build/imported-audit-ui-1/SimulacrumProbe.app --label NEW --driver build/LocalDriver-LABEL.dylib \
  --seconds 120 --app-env VISUAL_PROBE_CASE=uikit
attrapp command NEW '{"id":"a","operation":"research","audit":"all","capture":false}' > audit.json
python3 experiments/audit/summarize_audit.py audit.json
```

It was checked against the current sources on 28 November (`LocalDriver-audit-research-1`,
`evidence/audit-tool-check-1`).

| `audit` | What it returns |
| --- | --- |
| `fonts` | Line height and the width of a sample line for the system font at seven sizes and five text styles, through UIKit and through CoreText. This is where 277.44 against 266.99 points came from. |
| `screen` | `UIScreen` bounds, native bounds, corner radius, and the device's model, system name and version. |
| `layout` | Every UIKit window: bounds, safe area, layout margins, traits, view controllers with their system minimum margins, sliders with their value, scroll views. |
| `probe` | Assorted single facts: accent colour, display gamut, whether a font answers `_isUIFont`, and lists of methods and classes whose names contain given words. |
| `windows` | Every AppKit window of the process: class, frame, level, parent, whether it ignores the mouse, its shadow. |
| `shot` | A PNG of the process's own windows **as the window server composites them**, with `name`. No screen-recording permission is needed for one's own windows. Blank while the display sleeps. This is the method for TODO T12. |
| `drag` | Moves the preview without a pointer. `mode: functions` calls the frame's drag entry points with `dx` and `dy`; `mode: events` sends a mouse-down and mouse-up at `x`, `y` to the frame panel and reports what was hit. |
| `slider` | Sets every `UISlider` to `value` and reads it back. |
| `press` | Presses a control of the preview's strip by its title. |
| `tfont` | CoreText's internal record for a font, read at the offsets that build's own accessors use. Tied to one CoreText build. |
| `modal` | What UIKit decided about each presented controller: its presentation controller, style, detents, traits, and every dimming view with its colour as set and as it resolves. Also the methods of the modal classes whose names contain `words`. |
| `get` | Calls a list of getters (`selectors`) on the presentation controller, the presented controller, the first dimming view, a class, or the Nth view of a class (`target`: `presentation`, `presented`, `dimming`, `class:NAME`, `view:CLASS:N`), optionally after walking through `path`. A colour comes back as set and as it resolves under the object's traits. A new question does not need a new build. |
| `call` | Sends messages with at most one BOOL, integer or double argument to the presented controller or what `path` leads to, to try a setting on a live object before writing a hook. |
| `all` | The first four and `windows`. |

**Experiments.** `--app-env AUDIT_FIX=NAME` turns one on at launch; the result's `fixes` says what it
did. They are the attempts behind the corrections in `src/PhoneParity.m`, kept so that nobody has to
repeat them:

| `AUDIT_FIX` | What it does | What came of it |
| --- | --- | --- |
| `scale` | `+[_UIiOSMacIdiomManager sceneScaleFactor]` answers 1 for everyone. | Gave the iOS line width (266.99) before the tracking correction existed. Not kept: it changes a value that UIKit uses for more than fonts. |
| `ctscale` | Gives CoreText a chosen scale (`AUDIT_SCALE`) for the one read that it caches, then restores UIKit's answer. | 267.28 against 266.99 in the one saved run, with `scale` and `idiom` also on. Depends on being first to ask. Replaced by answering `_isUIFont` to CoreText alone. |
| `idiom` | `+[_UIiOSMacIdiomManager sceneUserInterfaceIdiom]` answers phone for everyone. | No change in line width, margins or safe areas by itself. |
| `alert` | `-[UIAlertController _bridgeAlertToHostIfPossibleOnWindow:]` answers no. | UIKit presents the alert in the app's window and the driver keeps answering. Became a correction in `src/PhoneParity.m` on 28 November. |
| `alertlog`, `alertplain` | Logs each `+[UIAlertController registerPlatformStyleProvider:forIdiom:]`; `alertplain` also drops them. | Nothing is registered after the driver loads, and an alert's `_styleProvider` is nil. The Mac's look does not come from a registered provider. |
| `notcatalyst` | `-[NSProcessInfo isMacCatalystApp]` answers no for everyone. A probe only. | The alert's button style stayed `UIInterfaceActionConcreteVisualStyle_iOSMacAlert`: UIKit does not ask NSProcessInfo. |
| `alertios` | `+[UIInterfaceActionConcreteVisualStyleFactory_iOS styleForTraitCollection:presentationStyle:]` hands back the iPhone's own class, `…_iOSAlert`, in place of its `_iOSMac` subclass. | The class changed and the picture did not (`evidence/modal-alert-ios-1/alert-simulator-preview-forced.png`). The Mac's design is made of more pieces than the button style. |
| `alerthorizontal` | `-[UIAlertControllerVisualStyleAlert permittedActionLayoutDirection]` answers 3 where the Mac's build has the constant 1. | Two actions side by side, in the Mac's panel. The first sign that the design is a set of compiled answers. |
| `styleprofile` | Applies a profile written by `ask_uikit.py` (below); `AUDIT_STYLE_PROFILE` names the file. | With `ios-27.2-alert.json`: the iPhone's alert, view for view (`evidence/modal-alert-profile-8`). Not in the default driver; TODO T13 says what is left. |
| `alertdim` | Lets the Mac's alert presentation animation run and then shows the dimming view that it hid. | The page behind the alert is dimmed as in the Simulator, 204 against 204. The iPhone's fade is not reproduced. |
| `screen` | `UIScreen` `bounds`, `_referenceBounds`, `_unjailedReferenceBounds`, `_mainSceneReferenceBounds`, `_interfaceOrientedMainSceneBounds`, `nativeBounds` and three corner-radius getters answer an iPhone 18 Pro for everyone. | In the audit's run the safe areas came out as zero, and that run had `scale` on as well, with the driver of that day. On 28 November, with the current driver and the UIKit gallery, `screen`, `scale` and `idiom` each alone left them at 62/0/34/0 (`evidence/audit-tool-check-screen-1`, `-scale-1`, `-idiom-1`). The combination was not run again. See TODO T1. |

## Asking both builds of UIKit

How the alert's design was taken apart on 28 November; the lab's notes (techniques.md) have what was
learnt.

| File | What it is |
| --- | --- |
| `uikitask.m` | One small program, built for the iPhone's UIKit (the Simulator runtime's, run as a plain process with no device booted) and for the Mac's. It lists a class's own methods, answers every getter of an instance, or does that for the style object of a real alert. `classes` lists every class of UIKitCore or of the images named, and `UIKITASK_LOAD=Name,Name` loads more frameworks of the runtime first. |
| `ask_uikit.py` | Builds both under `build/uikitask-LABEL/`, runs them and prints where the answers differ. `alert-profile FILE` writes the differences as a profile and checks, by applying it in the Mac's build, how alike the two then answer: 86 of 87 getters with the profile below. `classes FRAMEWORK …` lists the classes of any framework of the iPhone's runtime with their methods (SystemStatusUI, FrontBoard), one line of JSON each. |
| `StyleAnswers.h` | Applies a profile: a getter answers the iPhone's value, an override that only the Mac's build has gives way to the superclass, a Mac-only action style class gives way to the iPhone's. Shared by `AuditResearch.m` and `uikitask.m`. |
| `ios-27.2-alert.json` | The profile for an alert with a title, a message and two actions at the default text size, as iOS 27.2 answered: 8 answers, 5 overrides removed, 1 class replaced, and what could not be given. Written by the tool; do not edit. |
| `disassemble.py` | Reads methods of either build as code, through lldb on a throwaway process. `--calls` prints calls and branches only; `--refs` prints the calls with the class each message goes to, strings and constants, and takes a C function's name too. |
| `lldb_refs.py` | The lldb command behind `--refs`. lldb names a message's selector and leaves its receiver a number; this reads the image's slots in the live process and names what is in them. How FrontBoard's and SpringBoard's start-up was read on 3 December. `callers SELECTOR IMAGE` lists the functions of an image that send a message, by reading every one of them: seconds for SystemStatusUI, nine minutes for UIKitCore. |
| `read_daemon.py` | Reads a stripped program of the runtime, such as `usr/libexec/backboardd`, which is not in the shared cache: names its methods from its class data and prints what each calls. Nothing is run. |
| `direct_launch.py` | Starts an unchanged Simulator build as a plain process against the runtime, with every Mach lookup denied, and records how it ends. A UIKit app traps in `BKSDisplayServicesStart`. |
| `uikitdraw.m`, `draw_uikit.py` | Builds a screen of UIKit views with the iPhone's UIKit in a plain process and draws it into a PNG. `cpu` goes through CoreGraphics and works, without glass or blur; `gpu` goes through `CARenderer` and stops, because a process has no GPU and no shared surfaces without a booted device. With `window` the process is first given a mock iPhone display through UIKit's own launch classes, and UIKit makes its screen, window scene and window from it. |
| `hidtap.m` | Sends a tap to the screen of the device it is spawned in, as a digitizer event dispatched into the compositor's HID event system. `empty_device.py tap LABEL X Y` builds and runs it. Taps only. |
| `homescreen.m` | The lab's home-screen process for a device that runs almost nothing: FrontBoard's own start (`FBSystemShellInitialize`, `UIApplicationMain` with `UISystemShellApplication`), UIKitServices' answer to an app's request for its launch context, and for every app that connects a scene from FrontBoard's scene manager in UIKit's view for a hosted scene. It draws the status bar over the app as well: UIKit's own bar, made as SpringBoard makes its own, with the values SpringBoard's held in a whole Simulator. `empty_device.py app LABEL APP` builds it with its identity, its entitlements, service domains and the display shapes, installs it as a launch job of the device and starts the app. Several apps can run under it at once, copies of one app among them: every scene stays in the foreground and the screen shows the one on top. It takes requests from the Mac on a socket (one line of JSON each way): `apps` lists the processes with a scene, `front` puts one on top, `picture` writes FrontBoard's own picture of a scene, which needs no screen and has no status bar in it. Each app has a status bar of its own, and with `"whole": true` a picture is of the app's scene and bar together, drawn by the compositor into a surface (`CARenderServerSnapshot` in its layer mode); `stream` has that drawn again and again into one surface that a process on the Mac opens by its number. For the simctl stand-in's shared route (`scripts/shared_device.py`, which builds it and makes it a job of the lab's shared device) it has three things more since the evening of 4 December, all seen at work that night (`shared-validate-2`): `appearance` gives one app's scene light or dark, `url` sends an app's scene UIKit's action for a URL, and with `HOMESCREEN_HEAVY` set it ends an app that has grown past that many megabytes. A whole picture is written with an opaque alpha channel, as a Simulator's screenshot has. Since 5 December it also opens an application when CoreSimulator asks (FrontBoard's system service gets a delegate here, and the app is started through RunningBoard, on the screen or off it), and posts the accessibility notification by which SpringBoard says that a process runs; `xcodebuild test` needs both (TODO T35). |
| `ticker.m` | A test app that shows the number of each of its frames as a row of squares and a row of their opposites, so that a reader of a picture knows which frame it is and whether it is a whole one. `empty_device.py stream` builds it as `Ticker.app`. |
| `prefsask.m` | Reads a key of its own preferences as an app does, and sets it when given a value. `empty_device.py preferences LABEL` builds it with a bundle identifier and starts it in the device with a home of its own and with the device's, to ask the preferences daemon where an app's values are kept: under its own home, and a key it has not set is read from the device's own file for the same bundle identifier. |
| `ask_statusbar.py` | Asks the lab's booted device about its status bar with the debugger: what the home-screen process's bars hold and how they are styled, and what the app's scene was told and asked for. Works on SpringBoard in a whole boot of the device (`referee … --hold`) and on `homescreen` alike; `--overrides` sets four groups of values with `simctl status_bar` and keeps a screenshot of each. How SpringBoard's values were read on 4 December. |
| `metalhost.m` | What CoreSimulator's SimMetalHost does, in 30 lines: it hands a listener to the Mac's `MTLSimImplementation`. `draw_uikit.py … gpu` loads it as a launchd job for the run. The job loads, and a process outside a device cannot find it, so the helper has never served a client and is untested beyond that. Kept for the day a process needs a graphics card of its own. |

`device/empty_device.py`, in the lab's live `device/` folder, runs these tools inside a booted device that has every launch job switched off but the ones named; `uikitdraw` then needs no mock. Its `home` action builds `uikitdraw` with a bundle identifier and two entitlements and starts it as the device's home-screen process (`window root app checkin unveil`): the window is then on the device's own screenshot, glass included. The lab's notes have how (techniques.md, "An empty booted device"). Its `app` action puts a real app on that device's screen through `homescreen.m`, under the status bar; `--status-bar="--time 9:41"` sets the bar's values the built-in way and `--against=PNG` compares the screenshot with a whole Simulator's; `--no-status-bar-overrides` leaves out the three jobs that command needs, 94 MB, and the bar and its clock stay. `referee` boots the same device as a whole Simulator with the same app and says where the two screenshots differ; `--hold=SECONDS` keeps it up for `ask_statusbar.py`. `installations LABEL APP APP …` starts several apps in the one device, the same app as often as it is named, each from a folder and with a home of its own: it weighs after each start, has the home-screen process put each in front in turn and keeps the screenshot, asks for each scene's own picture, and says where each one's files and preferences went (TODO T32). `stream LABEL APP …` puts the ticker behind the apps, has it streamed, opens the surface on the Mac and says how many of the ticker's frames arrived, at what cost. `preferences LABEL` asks the device's preferences daemon where an app's values go, with `prefsask.m`.

`ask_uikit.py LABEL map FILE` lists what only one build of UIKitCore has, class by class: 53 Mac
variants of shared classes and 456 Mac-only overrides on 28 November. That comparison and the two class
lists it was made from are kept in `data/`, one line of JSON per class, gzipped; the Mac's is of
UIKitCore 9126.6.8 on macOS 26.7.2. `modal_tree.py FILE` prints the part of a `visualInspect` tree that
a sheet or an alert consists of.

```sh
python3 experiments/audit/ask_uikit.py NEW alert                      # what differs
python3 experiments/audit/ask_uikit.py NEW alert-profile /tmp/a.json  # the profile, checked
python3 experiments/audit/disassemble.py NEW ios --calls '-[UIAlertControllerVisualStyleAlert permittedActionLayoutDirection]'
python3 scripts/build_driver.py NEW-DRIVER --audit
attrapp run build/imported-audit-ui-1/SimulacrumProbe.app --label NEW-RUN --driver build/LocalDriver-NEW-DRIVER.dylib \
  --app-env VISUAL_PROBE_CASE=alert --app-env AUDIT_FIX=styleprofile,alertdim \
  --app-env AUDIT_STYLE_PROFILE=$PWD/experiments/audit/ios-27.2-alert.json
```

`AUDIT_FIX` is matched by substring, so `styleprofile,alertdim` also turns `alert` on; that one is in
the default driver anyway.

## Comparing view trees

`compare_trees.py REFERENCE.json RUN.json NAME …` takes the output of the `visualInspect` command and
says how many views sit where the reference has them, paired by class and order, within a third of a
point. `-v` lists the first differences. The Simulator side of the audit came from the lab's reference
capture scripts.

## Fixtures that build controls after launch

`LateControlsProbe.swift` is the visual probe plus a sheet whose controls are created when it opens;
`LATE_PROBE_CASE` picks one of `toggle`, `slider`, `stepper`, `picker`, `textfield`, `button`, `text`, or
`all`. `stepper` is the case that crashes without the parity corrections. `LateSectionProbe.swift` adds
a whole section late instead.

```sh
python3 scripts/build.py simulator LABEL --source=experiments/audit/LateControlsProbe.swift
attrapp run build/LABEL/SimulacrumProbe.app --label NEW --app-env VISUAL_PROBE_CASE=sheet \
  --app-env LATE_PROBE_CASE=stepper --app-env SIMULACRUM_PHONE_PARITY=0     # exits with -11
```

The copies LOG.md names, `build/imported-audit-late-controls-1` and `-late-section-1`, were built
from these two files.

## Small tools

Each is one file; the first lines say what it needs. Build with, for example,
`xcrun clang -fobjc-arc -framework AppKit -framework CoreText fontwidth.m -o fontwidth`.

| File | What it answered |
| --- | --- |
| `fontwidth.m` | The width of four sample lines in the host's system font at nine sizes, and in any font files given as arguments. Run on the Mac, outside any app, it shows what CoreText does without UIKit's scale. |
| `opsz.m` | Whether the extra width was the optical-size axis. It prints the axes, the widths at several optical sizes, and what a 13.09-point font scaled back to 17 would measure: the 0.77 that turned out to be the cause. |
| `chrome_profile.m` | Where the edges, corners and buttons are in the Simulator's bezel artwork. Give it a chrome's `Contents/Resources` folder under `/Library/Developer/DeviceKit/Chrome`. The frame's insets in `src/DeviceSkin.m` came from it. |
| `chrome_fit.m` | Which font size and weight, and which symbol sizes, reproduce the status bar measured on a Simulator screenshot: time 42.00 × 12.67 points, Wi-Fi 18.33 × 13.33, battery 27.67 × 13.00. |
| `readsel.c` | Reads C strings out of CoreText at addresses taken from its disassembly, to see which selectors it sends. That is how `_isUIFont` was found. |
| `symcheck.c` | Which SwiftUI symbols can be looked up at run time and which image each is in. `View`'s protocol descriptor is in SwiftUICore and `List`'s metadata in SwiftUI; the idiom correction finds both images that way. |

The disassembly of CoreText and the debugger sessions behind two of these were not kept: they are
Apple's code and can be produced again from the tools above.
