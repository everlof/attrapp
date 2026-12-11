# Bluetooth for an app in the iOS Simulator

The iOS Simulator has no Bluetooth. CoreBluetooth answers "unsupported" there, so an app that talks to
a strap, a watch or a lock cannot be tried in one, by an agent or by anyone.

This folder is a stand-in. A library put into the app answers CoreBluetooth's central role from
peripherals that a program on the Mac plays, over TCP. The app is not changed and not rebuilt: its
`CBCentralManager`, its delegate calls and its error codes are what they are with a radio.

<p align="center">
  <img src="pulse.webp" width="440" alt="The same heart-rate app twice: saying that Bluetooth is not supported, and showing 80 beats per minute from a strap">
</p>
<p align="center"><sub>
  The same build of a heart-rate app in a Simulator device: as it is, and with the library and a strap played on the Mac.
</sub></p>

```
  your app                    its CoreBluetooth code, as it is written
     │
  attrapp-bluetooth.dylib     in the app's process: the central manager is the library's
     │
     │  JSON lines over TCP
     │
  a host on the Mac           peripherals.py     a strap from a JSON file
                              a bridge           a device's own firmware, run on the Mac
                              or one you write, in any language
```

> [!NOTE]
> Part of a lab. It has run in attrapp's almost-empty Simulator device, through the lab's own tools,
> with Xcode 27.2 and iOS 27.2. It has not been tried in a regular Simulator, and it does the central
> role only.

## Try it

From the top of the repository. The first two steps boot nothing.

```sh
# 1. The library, built for the Simulator: build/bluetooth-my-1/attrapp-bluetooth.dylib
python3 experiments/bluetooth_device.py build my-1

# 2. A heart-rate strap, played on 127.0.0.1:5810 until you stop it
python3 bluetooth/peripherals.py

# 3. Your app in a booted device, with the library in it
SIMCTL_CHILD_DYLD_INSERT_LIBRARIES="$PWD/build/bluetooth-my-1/attrapp-bluetooth.dylib" \
SIMCTL_CHILD_ATTRAPP_BLUETOOTH=127.0.0.1:5810 \
  xcrun simctl launch --terminate-running-process DEVICE com.example.app
```

The app scans and finds "Pulse Strap". `peripherals.py` writes every line that comes and goes to its
output, which is the record of what the app asked and what it was told.

`xcodebuild test` starts the app itself, so those two variables do not reach it. For tests the lab
boots its almost-empty device so that the home screen puts the library into every app it opens, and
that is how the tests below ran: `python3 experiments/bluetooth_device.py tests LABEL LIBRARY FIXTURE`.
It boots a Simulator device.

## A peripheral is a few lines of JSON

[heart-rate-strap.json](heart-rate-strap.json) is the strap in the picture:

```json
{"peripherals": [{
  "identifier": "7A6B2A2E-3C1F-4C7E-9C55-2F1E5D0B1A01", "name": "Pulse Strap", "rssi": -52,
  "advertisement": {"txPower": 4},
  "services": [
    {"uuid": "180D", "characteristics": [
      {"uuid": "2A37", "properties": ["notify"], "play": "heartRate", "from": 64, "to": 82, "every": 1.0},
      {"uuid": "2A38", "properties": ["read"], "value": "01"},
      {"uuid": "2A39", "properties": ["write"]}]},
    {"uuid": "180F", "characteristics": [
      {"uuid": "2A19", "properties": ["read", "notify"], "value": "5a"}]}]}]}
```

A characteristic has a value in hex, or plays one: `heartRate` is a rate that moves between `from` and
`to`, in the Heart Rate Measurement's form, sent every `every` seconds to a central that asked to be
notified. `python3 bluetooth/peripherals.py FILE --port=5810` plays the peripherals of another file.

## Or your real firmware

A host does not have to pretend. It can be a bridge to a device whose own firmware runs on the Mac
in its maker's simulator: the firmware's advertisement and table become the peripheral's, and every
request goes on to the firmware and its answer comes back. Such a bridge speaks the maker's own
protocol on its other side, so none is in this folder; [PROTOCOL.md](PROTOCOL.md) is all it needs on
this side.

With one for a watch, a shipping app, built as it is, was installed beside it and driven by a UI test
that taps "Add a watch". It scanned, connected, discovered the watch's services and showed it as
connected: 152 writes, 55 reads and 71 notifications, each to the firmware and back (`watch-flow-2`).

## Write your own host

[PROTOCOL.md](PROTOCOL.md) is version 1 of what the library and a host say to each other, and it is
enough to write a host in any language: a script, a bridge to real devices, a board on the network
that pretends to be the product. In short:

- One TCP connection for each app process. Each message is one JSON object on one line.
- The app's side sends an `op`: `hello`, `scan`, `stop`, `connect`, `disconnect`, `discover`, `read`,
  `write`, `notify`, `rssi`.
- The host sends an `event`: `hello`, `advertisement`, `connected`, `failed`, `disconnected`,
  `services`, `value`, `written`, `notifying`, `rssi`, and `problem` for what it cannot take.
- Characteristics are named by handle, as in GATT, so two may share a UUID. Errors are the ATT and
  `CBError` codes that CoreBluetooth hands an app.

```sh
python3 bluetooth/conformance.py 127.0.0.1:5810    # 18 checks against a running host; needs only Python
```

`peripherals.py` passes it, and so did the watch's bridge.

## How the library gets in between

[attrapp-bluetooth.m](attrapp-bluetooth.m) is loaded into the app with `DYLD_INSERT_LIBRARIES` and does
three things when it loads:

- `[CBCentralManager alloc]` makes one of the library's, a subclass of `CBCentralManager`. An app's own
  subclass is left alone.
- The peripherals, services and characteristics the app is handed are subclasses of `CBPeripheral`,
  `CBMutableService` and `CBMutableCharacteristic`, so code that reads their properties works as it is.
  CoreBluetooth's own initializers are never called, since they would ask the Simulator's `bluetoothd`.
- `CBManager.authorization` answers "allowed always": a Simulator has nobody to show the question.

An app may make several managers, and each is its own, as with CoreBluetooth: it is told of its own scan,
its own connections, the answers to its own requests and the notifications it subscribed to. They share
the process's one connection to the host, which is asked to scan for what any of them scans for and keeps
a peripheral connected while any of them is. With one manager, the host is sent what it always was.
`scripts/test_bluetooth_library.py` builds the library for the Mac and tries two managers against
`peripherals.py`, with no device.

The manager's state follows the host. It is unknown until the host has said hello, powered on after
that, and powered off when the connection cannot be made or closes, with every connected peripheral
disconnected. `ATTRAPP_BLUETOOTH=host:port` in the app's environment says where the host is;
`127.0.0.1:5810` without it. There is no security: a host listens on `127.0.0.1` unless it is meant to
be reached from elsewhere.

In the background the app is frozen as on a phone. In attrapp's light device an app with
`bluetooth-central` that iOS has suspended is woken when its host has something for it, and runs for
about ten seconds, as `bluetoothd` wakes it on a phone: the device's home-screen process sees the bytes
waiting in the app's connection and holds an assertion for it. The library waits for them with `poll()`
and reads them only once the app runs, since a read that is waiting takes them even in a frozen app.
An app without the mode gets its events when it next runs, where a phone keeps them for the front.

## What it has been through

| Run | What happened |
| --- | --- |
| `bt-2` | Pulse as it is says "Bluetooth is not supported here". With the library it is connected to "Pulse Strap", shows its rate, "Chest" and 90 %, and got three heart rates within seconds of its launch. |
| `bt-tests-3` | Pulse's own 4 unit tests and its UI test pass through `xcodebuild test`. The UI test waits for a rate, checks where the sensor sits, writes to the control point and waits for the answer. The device was at 0.74 GB at its heaviest. |
| a watch bridge | A bridge to a watch's firmware passes the conformance check. |
| `watch-flow-2` | A shipping app paired with that watch, nothing of the app changed. The device was at 1.32 GB at its heaviest. |
| `flight-bluetooth-1` | A flight of an app following the strap, recorded through a proxy between the app and its host, and played into new installations with the strap's host gone, and with another strap's host on its port: both replays were told the flight's rates in turn, within 0.015 s of its moments, by a host that answers from the recording ([flight_bluetooth.py](../experiments/flight_bluetooth.py)). |
| `flight-bluetooth-2` | The same, with the app opened again half way by `simctl launch`, which says nothing of Bluetooth: the flight's library gave the new process the proxy's address, both processes' connections were kept, and each process of each replay was told what the flight's same process was, within 0.018 s. |
| `lifecycle-audio-empty-9`, `-11` | A strap's measurements every 20 s for a frozen app with `bluetooth-central`: each of 8 woke it within 0.25 s, it ran 10.6 to 10.8 s and was frozen again. Before the library waited with `poll()`, 3 of 5 woke nothing (`-10`). |

The runs are folders under `evidence/` on the Mac that made them.

## Not there yet

- The peripheral role: an app that advertises gets nothing.
- Descriptors, L2CAP channels, restored state, Bluetooth turned off while an app runs, several apps on
  one peripheral.
- A bridge to real devices through the Mac's own radio.
- A device that `xcrun simctl create` makes does not have it: a setting beside `simctl.lightKeyboard`
  would put it there.
- A run in a regular Simulator, and an agent that was told nothing using it.

## In this folder

| File | What it is |
| --- | --- |
| [attrapp-bluetooth.m](attrapp-bluetooth.m) | The library that goes into the app. |
| [peripherals.py](peripherals.py) | A host that plays the peripherals of a JSON file. |
| [heart-rate-strap.json](heart-rate-strap.json) | A heart-rate strap with a battery. |
| [conformance.py](conformance.py) | Checks any host against the protocol. |
| [PROTOCOL.md](PROTOCOL.md) | The protocol, version 1. |
| [app/](app) | Pulse, a heart-rate monitor written as any is, with its unit and UI tests. |

The lab's journeys with it, which boot the lab's device, are in
[experiments/bluetooth_device.py](../experiments/bluetooth_device.py).
