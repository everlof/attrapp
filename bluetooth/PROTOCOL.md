# The Bluetooth protocol, version 1

An app in a Simulator has no Bluetooth. attrapp puts a library into the app that takes the place of
CoreBluetooth's central manager (TODO T36), and that library talks this protocol over TCP to a **host**: a
program that plays one or more Bluetooth peripherals. The host can be the lab's script on the Mac, a bridge
to real devices, a board on the network that pretends to be the product, or anything else that speaks it.
This page is enough to write one, in any language. `conformance.py HOST:PORT` checks a
host against it.

## Roles and transport

- **The central** is attrapp's library in one app process ([attrapp-bluetooth.m](attrapp-bluetooth.m)).
  It opens one TCP connection when the app makes its first `CBCentralManager` and keeps it for the life of the
  process. It finds the host in the app's environment, `ATTRAPP_BLUETOOTH=host:port`, and uses
  `127.0.0.1:5810` without it. The app's other managers share that connection: the library scans for what any
  of them scans for, stops when none does, disconnects a peripheral when none of them is connected to it, and
  tells each manager only of what it asked for. To the host it is one central.
- **The host** listens on TCP and plays peripherals ([peripherals.py](peripherals.py)
  plays those of a JSON file). Every connection is a central of its own, with its own scan, connections and
  subscriptions; in version 1 no central sees what another does.
- **Framing:** each message is one JSON object in UTF-8 on one line, ending with a line feed. A message from the
  central has an `op`, one from the host an `event`. Both sides ignore fields this page does not name, so either
  can add its own. A host answers an `op` it does not know with a `problem`.
- **Security:** there is none. A host listens on `127.0.0.1` unless it is meant to be reached from elsewhere,
  and then anyone who can reach the port can use its peripherals.

## Values

| What | How it is written |
| --- | --- |
| Bytes | hex, two digits a byte, no separators: `"0048"`; `""` for none. Either case. |
| UUID | as CoreBluetooth writes them: `"180D"` (16-bit, assigned by the Bluetooth SIG), `"0000180D"` (32-bit), or the full `"6E400001-B5A3-F393-E0A9-E50E24DCCA9E"`. Either case. A full UUID on the Bluetooth base (`xxxxxxxx-0000-1000-8000-00805F9B34FB`) is the same UUID as its short form, and the app is given the short form, as CoreBluetooth gives it. |
| Peripheral | a UUID string the host chooses for each peripheral, the same every time: the app sees it as `CBPeripheral.identifier` and may keep it. |
| Handle | an integer from 1 to 65535 that the host gives each service and each characteristic in a peripheral's table: unique in the peripheral, the same as long as the central is connected to it. Requests and their answers name a characteristic by its handle, so a peripheral can have two characteristics with the same UUID, as GATT allows. |
| Properties | the names of `CBCharacteristicProperties`: `broadcast`, `read`, `writeWithoutResponse`, `write`, `notify`, `indicate`, `authenticatedSignedWrites`, `extendedProperties`. |

**Errors.** No `error` means success. In the answer to a request about a characteristic, `error` is an ATT error
code, which is what CoreBluetooth hands the app as a `CBATTError`:

| Code | Meaning |
| --- | --- |
| 1 | invalid handle: the peripheral has no such characteristic |
| 2 | read not permitted |
| 3 | write not permitted |
| 5 | insufficient authentication |
| 6 | request not supported |
| 8 | insufficient authorization |
| 13 | invalid attribute value length |
| 14 | unlikely error: the host could not do it and has no better word |
| 15 | insufficient encryption |

In `failed` and `disconnected`, `error` is a `CBError` code: 6 connection timeout, 7 peripheral disconnected,
10 connection failed, 12 unknown device.

## The session

The central speaks first: `{"op": "hello", "version": 1, "app": "dev.scratch.simulacrum.pulse", "process": 4242}`.
The host answers `{"event": "hello", "version": 1, "host": "peripherals.py"}` before any other event. A host of
another version answers with its own `version` and closes the connection. Until the host's `hello` comes, the
app's central manager is in the unknown state; with it, it is powered on. When the connection cannot be made, or
closes, it is powered off, and every peripheral the app was connected to is disconnected with error 7.

## Requests

| `op` | Fields | Answered by |
| --- | --- | --- |
| `hello` | `version`, `app`, `process` | `hello` |
| `scan` | `services`: UUIDs, none for every peripheral; `duplicates`: whether the app asked for each advertisement | `advertisement`s for as long as the central scans |
| `stop` | | nothing; the advertisements stop |
| `connect` | `peripheral` | `connected`, or `failed` |
| `disconnect` | `peripheral` | `disconnected` |
| `discover` | `peripheral` | `services` |
| `read` | `peripheral`, `handle` | `value` |
| `write` | `peripheral`, `handle`, `value`, `response`: whether the app wrote with response | `written` when `response` is true; nothing otherwise |
| `notify` | `peripheral`, `handle`, `on` | `notifying`, and from then on `value`s with `notification` for as long as `on` |
| `rssi` | `peripheral` | `rssi` |

`discover`, `read`, `write`, `notify` and `rssi` are only sent about a peripheral the central is connected to; a
host answers one about any other with a `problem`.

## Events

| `event` | Fields | When |
| --- | --- | --- |
| `hello` | `version`, `host` | first, in answer to the central's `hello` |
| `advertisement` | `peripheral`, `name`, `rssi`, `services`, `connectable`; may have `manufacturerData` (bytes), `serviceData` (an object of UUID to bytes), `txPower` | for each peripheral that offers one of the services scanned for, soon after `scan` and about every second after that while the central scans. The central hands a peripheral to the app once in a scan unless the app asked for duplicates. |
| `connected` | `peripheral` | the connection is made |
| `failed` | `peripheral`, `error` | it could not be made |
| `disconnected` | `peripheral`, `error` when the central did not ask | in answer to `disconnect`, or at any time the peripheral goes away (error 7) |
| `services` | `peripheral`, `services`: `[{"uuid", "handle", "primary", "characteristics": [{"uuid", "handle", "properties"}]}]` | the whole table, in answer to `discover`; the central gives the app the part it asked to discover |
| `value` | `peripheral`, `handle`, `value` or `error`; `notification`: true for one the central did not read | in answer to `read`, and for each notification or indication |
| `written` | `peripheral`, `handle`, `error` | in answer to `write` with `response` |
| `notifying` | `peripheral`, `handle`, `on`, `error` | in answer to `notify` |
| `rssi` | `peripheral`, `rssi` | in answer to `rssi` |
| `problem` | `message`, `op`; `error`, a CBError code (1 a field of the wrong kind, 3 not connected, 12 a peripheral it does not have, 13 an unknown `op`); and the request's own `peripheral`, `handle` and `response` where it had them | a request the host could not take: an unknown `op`, a missing field, a peripheral it does not have or is not connected to. It stands in the request's answer: the central writes it to the app's log and gives the app's call its answer with that error (CBErrorUnknown without one), to the manager that made the request. That is the oldest request waiting for that answer about that peripheral and handle, as the host answers in order; of a host that names no peripheral, the oldest waiting for that answer about any. |

**Order.** The host answers a central's requests about one peripheral in the order they came. Notifications and
advertisements may come between the answers.

## A session, line by line

```
→ {"op": "hello", "version": 1, "app": "dev.scratch.simulacrum.pulse", "process": 4242}
← {"event": "hello", "version": 1, "host": "peripherals.py"}
→ {"op": "scan", "services": ["180D"], "duplicates": false}
← {"event": "advertisement", "peripheral": "7A6B2A2E-3C1F-4C7E-9C55-2F1E5D0B1A01", "name": "Pulse Strap", "rssi": -52, "services": ["180D", "180F"], "connectable": true}
→ {"op": "stop"}
→ {"op": "connect", "peripheral": "7A6B2A2E-3C1F-4C7E-9C55-2F1E5D0B1A01"}
← {"event": "connected", "peripheral": "7A6B2A2E-3C1F-4C7E-9C55-2F1E5D0B1A01"}
→ {"op": "discover", "peripheral": "7A6B2A2E-…"}
← {"event": "services", "peripheral": "7A6B2A2E-…", "services": [{"uuid": "180D", "handle": 1, "primary": true, "characteristics": [{"uuid": "2A37", "handle": 2, "properties": ["notify"]}, {"uuid": "2A38", "handle": 3, "properties": ["read"]}, {"uuid": "2A39", "handle": 4, "properties": ["write"]}]}, {"uuid": "180F", "handle": 5, "primary": true, "characteristics": [{"uuid": "2A19", "handle": 6, "properties": ["read", "notify"]}]}]}
→ {"op": "notify", "peripheral": "7A6B2A2E-…", "handle": 2, "on": true}
← {"event": "notifying", "peripheral": "7A6B2A2E-…", "handle": 2, "on": true}
← {"event": "value", "peripheral": "7A6B2A2E-…", "handle": 2, "value": "0048", "notification": true}
→ {"op": "read", "peripheral": "7A6B2A2E-…", "handle": 3}
← {"event": "value", "peripheral": "7A6B2A2E-…", "handle": 3, "value": "01"}
→ {"op": "write", "peripheral": "7A6B2A2E-…", "handle": 4, "value": "01", "response": true}
← {"event": "written", "peripheral": "7A6B2A2E-…", "handle": 4}
→ {"op": "disconnect", "peripheral": "7A6B2A2E-…"}
← {"event": "disconnected", "peripheral": "7A6B2A2E-…"}
```

## Not in version 1

The peripheral role (an app that advertises with `CBPeripheralManager`), descriptors, included services, long and
reliable writes, the MTU (the central tells the app it may write 512 bytes), L2CAP channels, pairing and
encryption, connection events, state restoration, and turning Bluetooth off from the host's side other than by
closing the connection. A version that adds any of them as new `op`s and `event`s, or new fields, keeps the number
1; one that changes what a field here means is version 2.
