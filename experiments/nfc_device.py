#!/usr/bin/env python3
"""NFC for an app in a Simulator: its reader sessions answered from tags that are put near it in a file (TODO T52).

    nfc_device.py build LABEL               attrapp's NFC library (experiments/nfc/attrapp-nfc.m), its Swift half
                                            (attrapp-nfc-swift.swift, .m, .h) and the probe tools (probe.m, and
                                            probe-swift.swift for Swift's tag session), built for the iOS Simulator, into
                                            build/nfc-LABEL. Boots nothing
    nfc_device.py probe LABEL LIBRARY       build LIBRARY's probe tools run against the Simulator runtime as ordinary
                                            processes with no device: once as built, then with the library and tags put
                                            in a field of its own, each kind of session and each way it ends checked,
                                            Swift's tag session too; into evidence/LABEL. Boots nothing
    nfc_device.py DEVICE present TAG …      put tags near a booted device: a tag file (experiments/nfc/tags/*.json),
                                            url:https://… or text:… (a sticker that holds that one record). Several
                                            are several tags at once; each is a tag that has just come near, so a
                                            session that polls is told of it. The newest library is put where the
                                            device's home screen puts it into every app it opens
    nfc_device.py DEVICE remove             no tag near any more
    nfc_device.py DEVICE cancel             what a tap on the sheet's Cancel does: the session that runs ends with
                                            NFCError 200
    nfc_device.py DEVICE seconds N          how long a session begun from now on lasts before it times out with
                                            NFCError 201 (60, as on a phone, when not set)
    nfc_device.py DEVICE show               the tags near, what written tags hold, each session with its alert
                                            message and how it ended, and the last events
    nfc_device.py DEVICE clear              no tag near, written tags forgotten, events gone
    nfc_device.py run LABEL LIBRARY FIXTURE boot the lab's almost-empty device "SIMULACRUM NFC", install FIXTURE's app
                                            (a build of experiments/nfc/app by `xctest_device.py build`), open it as
                                            built and with build LIBRARY's library, and take it through reading,
                                            writing, a card, a cancel and a timeout with tags put near it. What the app
                                            said after each step, a picture, the events and the device's weight go to
                                            evidence/LABEL; the device is shut down again
    nfc_device.py tests LABEL FIXTURE       boot the same device, put the poster near as `attrapp nfc DEVICE present
                                            poster` does, and let `xcodebuild` run the app's UI test, which reads it;
                                            into evidence/LABEL, the device shut down again

`attrapp nfc DEVICE …` is `command` here.

The Simulator's CoreNFC is the phone's with its way out stubbed: `readingAvailable` is NO, every initializer returns
nil, and a session that begins anyway ends with NFCError 1; there is no nfcd. The library replaces those three and
plays nfcd for each session, so that the rest is CoreNFC's own code (experiments/nfc/attrapp-nfc.m says what was read
where). Nothing is drawn: a phone's scanning sheet is iOS's, and its words are written down in the events.

The field is the file Library/attrapp/nfc/field.json in the device's data folder, written here in one move:
    {"serial": N, "next": N, "tags": [TAG, …], "cancel": N, "sessionSeconds": 60}
with each tag as experiments/nfc/tags/ has it, its records made into NDEF bytes ("ndef": {"message": HEX, "capacity":
BYTES, "locked": false}) and the number it came near with ("presented"). What apps write to a tag is kept beside it in
memory.json, and what the sessions did in events.ndjson.
"""
import hashlib
import json
import os
import pathlib
import plistlib
import queue
import shutil
import subprocess
import sys
import threading
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import xctest_device as xctest                     # the almost-empty device and how it is booted, weighed and shut down

ROOT = xctest.ROOT
LIBRARY = "attrapp-nfc.dylib"
# Its Swift half, beside it in a build, which it loads into an app that has CoreNFC (attrapp-nfc-swift.swift says why).
SWIFT_HALF = "attrapp-nfc-swift.dylib"
SOURCE = HERE / "nfc" / "attrapp-nfc.m"
SOURCES = [SOURCE] + [HERE / "nfc" / f"attrapp-nfc-swift.{kind}" for kind in ("swift", "m", "h")]
TAGS = HERE / "nfc" / "tags"
# A lab device of its own, made like xctest_device's almost-empty one.
DEVICE = "SIMULACRUM NFC"
NOTIFY = "dev.scratch.simulacrum.tags."
COMPILE = ["/usr/bin/xcrun", "--sdk", "iphonesimulator", "clang", "-target", "arm64-apple-ios17.0-simulator", "-fobjc-arc", "-Wall", "-Werror"]
CLANG = COMPILE + ["-framework", "Foundation"]
SWIFTC = ["/usr/bin/xcrun", "--sdk", "iphonesimulator", "swiftc", "-target", "arm64-apple-ios17.0-simulator", "-O"]
TYPES = ("mifare-ultralight", "mifare-plus", "mifare-desfire", "mifare", "iso7816")
ACTIONS = ("present", "remove", "cancel", "seconds", "show", "clear")


def say(*words):
    print(time.strftime("%H:%M:%S"), *words, flush=True, file=sys.stderr)


def until(test, limit, step=0.5):
    """Waits for a condition with a limit: this Mac is busy, and a launch can take half a minute."""
    end = time.time() + limit
    while time.time() < end:
        if test():
            return True
        time.sleep(step)
    return test()


def build(label):
    folder = ROOT / "build" / f"nfc-{label}"
    folder.mkdir(parents=True)                       # a label is used once
    nfc, plist = HERE / "nfc", ["-sectcreate", "__TEXT", "__info_plist", str(HERE / "nfc" / "probe-Info.plist")]

    def run(command):
        return subprocess.run(command, capture_output=True, text=True, timeout=600)

    steps = dict(library=run(CLANG + ["-dynamiclib", str(SOURCE), "-o", str(folder / LIBRARY)]))
    # The Swift half: its C first, then the Swift with it, as module AttrappNFC, the name its C calls the initializers by.
    steps["swift half's C"] = run(COMPILE + ["-c", str(nfc / "attrapp-nfc-swift.m"), "-o", str(folder / "attrapp-nfc-swift-c.o")])
    steps["swift half"] = run(SWIFTC + ["-module-name", "AttrappNFC", "-parse-as-library", "-import-objc-header", str(nfc / "attrapp-nfc-swift.h"),
                                        "-emit-library", str(nfc / "attrapp-nfc-swift.swift"), str(folder / "attrapp-nfc-swift-c.o"),
                                        "-o", str(folder / SWIFT_HALF), "-Xlinker", "-install_name", "-Xlinker", f"@rpath/{SWIFT_HALF}"])
    steps["probe"] = run(CLANG + ["-framework", "CoreNFC", *plist, str(nfc / "probe.m"), "-o", str(folder / "probe")])
    steps["Swift probe"] = run(SWIFTC + ["-swift-version", "5", str(nfc / "probe-swift.swift"), "-o", str(folder / "probe-swift"),
                                         *[word for each in plist for word in ("-Xlinker", each)]])
    (folder / "build.txt").write_text("".join(f"== {name}: exited {done.returncode}\n{done.stdout}{done.stderr}" for name, done in steps.items()))
    say("; ".join(f"{name} {done.returncode}" for name, done in steps.items()) + f"; build/nfc-{label}")
    return next((done.returncode for done in steps.values() if done.returncode), 0)


def newest():
    """The newest build of the library and its Swift half, built now if there is none or a source is newer."""
    builds = sorted((path for path in (ROOT / "build").glob(f"nfc-*/{LIBRARY}") if (path.parent / SWIFT_HALF).exists()),
                    key=lambda path: path.stat().st_mtime)
    if builds and builds[-1].stat().st_mtime >= max(source.stat().st_mtime for source in SOURCES):
        return builds[-1]
    label = time.strftime("auto-%Y%m%d-%H%M%S")
    if build(label):
        raise RuntimeError(f"the NFC library did not build; build/nfc-{label}/build.txt says why")
    return ROOT / "build" / f"nfc-{label}" / LIBRARY


def in_apps(udid, library=None):
    """The library where the device's home-screen process puts it into every app it opens, or what to do where the
    home screen is not attrapp's."""
    return xctest.into_apps(udid, library or newest())


def unlink_library(udid):
    """The library taken out of the device's folder of libraries; what the link led to, or None."""
    link = xctest.SIMULATORS / udid / "data/Library/attrapp/insert" / LIBRARY
    if not link.is_symlink():
        return None
    target = os.readlink(link)
    link.unlink()
    return target


# NDEF, as the NFC Forum's record format has it.

URI_PREFIXES = ("", "http://www.", "https://www.", "http://", "https://", "tel:", "mailto:", "ftp://anonymous:anonymous@", "ftp://ftp.",
                "ftps://", "sftp://", "smb://", "nfs://", "ftp://", "dav://", "news:", "telnet://", "imap:", "rtsp://", "urn:", "pop:", "sip:",
                "sips:", "tftp:", "btspp://", "btl2cap://", "btgoep://", "tcpobex://", "irdaobex://", "file://", "urn:epc:id:", "urn:epc:tag:",
                "urn:epc:pat:", "urn:epc:raw:", "urn:epc:", "urn:nfc:")


def record_parts(record):
    """A record as a tag file gives it: (type name format, type, payload)."""
    if "url" in record:
        url = record["url"]
        code = max(range(len(URI_PREFIXES)), key=lambda index: len(URI_PREFIXES[index]) if url.startswith(URI_PREFIXES[index]) else -1)
        return 1, b"U", bytes([code]) + url[len(URI_PREFIXES[code]):].encode()
    if "text" in record:
        language = record.get("language", "en").encode()
        return 1, b"T", bytes([len(language)]) + language + record["text"].encode()
    if "mime" in record:
        data = bytes.fromhex(record["dataHex"]) if "dataHex" in record else record.get("data", "").encode()
        return 2, record["mime"].encode(), data
    if "tnf" in record:
        return int(record["tnf"]), record.get("type", "").encode(), bytes.fromhex(record.get("payloadHex", ""))
    raise ValueError(f"a record is url, text, mime or tnf with type and payloadHex, not {sorted(record)}")


def encode(records):
    """The NDEF message of these records, as the tag holds it; no records is an empty message."""
    out = bytearray()
    for index, record in enumerate(records):
        tnf, kind, payload = record_parts(record)
        short = len(payload) < 256
        out.append((0x80 if index == 0 else 0) | (0x40 if index == len(records) - 1 else 0) | (0x10 if short else 0) | tnf)
        out.append(len(kind))
        out += bytes([len(payload)]) if short else len(payload).to_bytes(4, "big")
        out += kind + payload
    return bytes(out)


def decode(data):
    """The records of an NDEF message, as words: a link, a text, a MIME record or what it is in hexadecimal."""
    records, at = [], 0
    while at < len(data):
        header = data[at]
        kind_length = data[at + 1]
        at += 2
        if header & 0x10:
            length = data[at]
            at += 1
        else:
            length = int.from_bytes(data[at:at + 4], "big")
            at += 4
        identifier_length = 0
        if header & 0x08:
            identifier_length = data[at]
            at += 1
        kind = data[at:at + kind_length]
        at += kind_length + identifier_length
        payload = data[at:at + length]
        at += length
        tnf = header & 0x07
        if tnf == 1 and kind == b"U" and payload:
            prefix = URI_PREFIXES[payload[0]] if payload[0] < len(URI_PREFIXES) else ""
            records.append(dict(url=prefix + payload[1:].decode(errors="replace")))
        elif tnf == 1 and kind == b"T" and payload:
            status = payload[0]
            language = payload[1:1 + (status & 0x3f)].decode(errors="replace")
            body = payload[1 + (status & 0x3f):]
            records.append(dict(text=body.decode("utf-16" if status & 0x80 else "utf-8", errors="replace"), language=language))
        elif tnf == 2:
            try:
                records.append(dict(mime=kind.decode(), data=payload.decode()))
            except UnicodeDecodeError:
                records.append(dict(mime=kind.decode(errors="replace"), dataHex=payload.hex().upper()))
        else:
            records.append(dict(tnf=tnf, type=kind.decode(errors="replace"), payloadHex=payload.hex().upper()))
        if header & 0x40:
            break
    return records


def plain_hex(text):
    value = str(text).replace(" ", "").upper()
    bytes.fromhex(value)                             # refuses what is not hexadecimal
    return value


def tag_from(given):
    """A tag as the field holds it, from a tag file, url:… or text:…"""
    if given.startswith(("url:", "text:")):
        kind, _, value = given.partition(":")
        if not value:
            raise ValueError(f"{kind}: needs what the tag holds, as in {kind}:{'https://example.com' if kind == 'url' else 'Hello'}")
        # The same words are the same sticker, so that what was written to it is there when it comes again.
        identifier = "04" + hashlib.sha256(given.encode()).hexdigest()[:12].upper()
        spec = dict(name=given, type="mifare-ultralight", identifier=identifier, records=[{kind: value}], capacity=137)
    else:
        path = pathlib.Path(given)
        if not path.exists() and (TAGS / f"{given}.json").exists():
            path = TAGS / f"{given}.json"
        try:
            spec = json.loads(path.read_text())
        except (OSError, ValueError) as error:
            raise ValueError(f"{given} is not a tag file, url:… or text:… ({error})")
        spec.setdefault("name", path.stem)
    tag = {key: value for key, value in spec.items() if key not in ("records", "capacity", "locked", "about")}
    tag["type"] = spec.get("type", "mifare-ultralight")
    if tag["type"] not in TYPES:
        raise ValueError(f"a tag's type is one of {', '.join(TYPES)}, not {tag['type']}")
    tag["identifier"] = plain_hex(spec.get("identifier", ""))
    if not tag["identifier"]:
        raise ValueError(f"{given} has no identifier")
    if "records" in spec:
        message = encode(spec["records"])
        tag["ndef"] = dict(message=message.hex().upper(), capacity=int(spec.get("capacity", max(len(message), 137))), locked=bool(spec.get("locked")))
    for key in ("historicalBytes", "applicationData", "otherwise"):
        if key in tag:
            tag[key] = plain_hex(tag[key])
    if "aids" in tag:
        tag["aids"] = [plain_hex(each) for each in tag["aids"]]
    if "exchanges" in tag:
        tag["exchanges"] = [dict(command=plain_hex(each["command"].rstrip("*")) + ("*" if each["command"].endswith("*") else ""),
                                 response=plain_hex(each["response"])) for each in tag["exchanges"]]
    return tag


# The field, in a device or in a folder of the probe's.

def folder(udid):
    return xctest.SIMULATORS / udid / "data/Library/attrapp/nfc"


def read_field(home):
    try:
        held = json.loads((home / "field.json").read_text())
        return held if isinstance(held, dict) else {}
    except (OSError, ValueError):
        return {}


def keep_field(home, field):
    """The field written in one move, so that the library never reads half a file."""
    home.mkdir(parents=True, exist_ok=True)
    field = dict(field, serial=int(field.get("serial", 0)) + 1)
    temporary = home / "field.json.new"
    temporary.write_text(json.dumps(field, indent=1) + "\n")
    os.replace(temporary, home / "field.json")
    return field


def present(home, given):
    """Tags come near: the ones given, and no other."""
    if not given:
        raise ValueError("present takes a tag file, url:… or text:…, or several")
    field = read_field(home)
    following = int(field.get("next", 1))
    tags = []
    for each in given:
        tags.append(dict(tag_from(each), presented=following))
        following += 1
    return keep_field(home, dict(field, tags=tags, next=following))


def remove(home):
    return keep_field(home, dict(read_field(home), tags=[]))


def cancel(home):
    field = read_field(home)
    return keep_field(home, dict(field, cancel=int(field.get("cancel", 0)) + 1))


def seconds(home, value):
    field = read_field(home)
    if value is None:
        field.pop("sessionSeconds", None)
        return keep_field(home, field)
    if value <= 0:
        raise ValueError("seconds takes a number above 0")
    return keep_field(home, dict(field, sessionSeconds=value))


def clear(home):
    """No tag near and nothing remembered; the cancel count stays, so that a session that runs is not cancelled."""
    field = read_field(home)
    for name in ("memory.json", "events.ndjson"):
        (home / name).unlink(missing_ok=True)
    return keep_field(home, {key: field[key] for key in ("serial", "next", "cancel") if key in field} | dict(tags=[]))


def events(home):
    try:
        lines = (home / "events.ndjson").read_text().splitlines()
    except OSError:
        return []
    found = []
    for line in lines:
        try:
            found.append(json.loads(line))
        except ValueError:
            pass
    return found


def sessions(listed):
    """Each session from its events: the app, what kind, the alert message it shows now, the tags it was told of and
    how it ended."""
    found = {}
    for event in listed:
        key = (event.get("pid"), event.get("session"))
        session = found.setdefault(key, dict(app=event.get("app"), pid=event.get("pid"), session=event.get("session"), state="begun", tags=[]))
        kind = event.get("event")
        if kind == "begun":
            session.update(kind=event.get("kind"), delegate=event.get("delegate"), alert=event.get("alert"), entitlement=event.get("entitlement"))
        elif kind == "alert":
            session["alert"] = event.get("text")
        elif kind == "active":
            session["state"] = "active"
        elif kind == "detected":
            session["tags"] += event.get("tags", [])
        elif kind == "invalidated":
            session.update(state="ended", code=event.get("code"), description=event.get("description"))
        elif kind == "ended" and session["state"] != "ended":
            session["why"] = event.get("why")
    return list(found.values())


def describe_tag(tag, memory):
    """A tag near, in words: what it holds now, with what was written to it."""
    words = dict(name=tag.get("name"), type=tag.get("type"), identifier=tag.get("identifier"))
    ndef = tag.get("ndef")
    if ndef is not None:
        written = memory.get(tag["identifier"].upper(), {})
        held = dict(ndef, **written)
        words.update(records=decode(bytes.fromhex(held.get("message", ""))), capacity=held.get("capacity"), locked=bool(held.get("locked")),
                     written=bool(written))
    else:
        words["ndef"] = "not formatted"
    if tag.get("aids"):
        words["aids"] = tag["aids"]
    return words


def show(home, last=20):
    field = read_field(home)
    try:
        memory = json.loads((home / "memory.json").read_text())
    except (OSError, ValueError):
        memory = {}
    listed = events(home)
    return dict(near=[describe_tag(tag, memory) for tag in field.get("tags", [])], sessionSeconds=field.get("sessionSeconds", 60),
                written={identifier: dict(records=decode(bytes.fromhex(held.get("message", ""))), locked=bool(held.get("locked")))
                         for identifier, held in memory.items()},
                sessions=sessions(listed)[-10:], events=listed[-last:])


def booted(device):
    """The UDID of the booted Simulator device of that UDID or name."""
    listing = xctest.simctl("list", "devices", "-j", limit=180)
    found = [each for group in json.loads(listing.stdout or "{}").get("devices", {}).values() for each in group
             if device in (each["udid"], each["name"])]
    running = [each for each in found if each["state"] == "Booted"]
    if not found:
        raise ValueError(f"no Simulator device is called {device}")
    if not running:
        raise ValueError(f"{device} is not booted: the field is the device's own, so it has to be running")
    if len(running) > 1:
        raise ValueError(f"{len(running)} booted devices are called {device}; give its UDID")
    return running[0]["udid"]


def command(device, action, what=(), library=None, place=True):
    """`attrapp nfc DEVICE ACTION …` for a booted device: what it did, and what is near now. Putting tags near puts
    the newest library where the device's home screen puts it into every app it opens (unless `place` is false); an
    app that is running has to be opened again to get it."""
    what = list(what)
    if action not in ACTIONS:
        raise ValueError(f"{action} is none of {', '.join(ACTIONS)}")
    if action in ("remove", "cancel", "show", "clear") and what:
        raise ValueError(f"{action} takes nothing more")
    if action == "seconds" and (len(what) != 1 or not what[0].replace(".", "", 1).isdigit()):
        raise ValueError("seconds takes one number, as in `seconds 5`")
    udid = booted(device)
    home = folder(udid)
    if action == "show":
        return dict(device=udid, **show(home))
    if action == "present":
        present(home, what)
    elif action == "remove":
        remove(home)
    elif action == "cancel":
        cancel(home)
    elif action == "seconds":
        seconds(home, float(what[0]))
    else:
        clear(home)
    done = dict(device=udid, action=action, **{key: value for key, value in show(home, last=0).items() if key in ("near", "sessionSeconds")})
    if action == "cancel":
        done["running"] = [each for each in sessions(events(home)) if each["state"] != "ended"]
    if action == "present" and place:
        done["library"] = in_apps(udid, library)
    return done


# The library with no device.

class Tool:
    """The probe tool, running, and its lines as they come."""

    def __init__(self, path, environment, errors):
        self.process = subprocess.Popen([str(path)], env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors, text=True)
        self.lines = queue.Queue()
        threading.Thread(target=lambda: [self.lines.put(line) for line in self.process.stdout], daemon=True).start()

    def send(self, word):
        self.process.stdin.write(word + "\n")
        self.process.stdin.flush()

    def until(self, test, limit):
        """The lines until one passes the test, or until the limit."""
        found, end = [], time.time() + limit
        while time.time() < end:
            try:
                found.append(json.loads(self.lines.get(timeout=0.2)))
            except queue.Empty:
                continue
            except ValueError:
                continue
            if test(found[-1]):
                break
        return found

    def stop(self):
        self.process.stdin.close()
        try:
            self.process.wait(timeout=30)
        except subprocess.TimeoutExpired:
            self.process.kill()


def ended(line):
    return line.get("event") == "invalidated"


def probe(label, build_label):
    """The probe tool against the Simulator runtime with no device, as built and with the library."""
    sys.path.insert(0, str(HERE / "audit"))
    import ask_uikit                                 # what a process needs to find the runtime's frameworks
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    built = ROOT / "build" / f"nfc-{build_label}"
    assert (built / LIBRARY).exists() and (built / "probe").exists(), f"build/nfc-{build_label} has no library and probe; run `build` first"
    home = out / "field"
    result = dict(label=label, library=f"build/nfc-{build_label}", checks=[], steps=[])

    def check(what, passed, saw):
        result["checks"].append(dict(what=what, passed=bool(passed), saw=saw))
        say(("ok   " if passed else "FAIL ") + what + ("" if passed else f": {json.dumps(saw)[:400]}"))

    def step(tool, name, word, during=None, limit=10):
        """One session: begun, `during` done once it is active, and its lines until it ends."""
        tool.send(word)
        lines = tool.until(lambda line: line.get("event") in ("active", "invalidated"), 15)
        if during:
            during()
        if not lines or not ended(lines[-1]):
            lines += tool.until(ended, limit)
        result["steps"].append(dict(step=name, said=lines))
        return lines

    def records(lines, event):
        return [record for line in lines if line.get("event") == event for message in line.get("messages", [line.get("records", [])])
                for record in message]

    # As built: no library, no field.
    with open(out / "as-built-stderr.txt", "w") as errors:
        tool = Tool(built / "probe", dict(ask_uikit.environment(out / "as-built"), ATTRAPP_NFC=str(home)), errors)
        tool.send("available")
        available = tool.until(lambda line: line.get("event") == "available", 30)
        tool.send("messages")
        begun = tool.until(lambda line: line.get("event") == "begun", 30)
        later = tool.until(lambda line: False, 5)
        tool.stop()
    result["asBuilt"] = dict(available=available, begun=begun, within5Seconds=later)
    check("as built, no kind of session is available", available and not any(available[-1].get(key) for key in ("ndef", "tag", "base")), available)
    check("as built, an NDEF session is nil and its delegate is told nothing", begun and begun[-1].get("session") is None and not later, begun + later)

    # Swift's own initializers of NFCTagReaderSession, as built: the polling option's is nil, the configuration's stops the
    # process (fatalError).
    with open(out / "as-built-swift-stderr.txt", "w") as errors:
        tool = Tool(built / "probe-swift", dict(ask_uikit.environment(out / "as-built-swift"), ATTRAPP_NFC=str(home)), errors)
        tool.send("card")
        begun = tool.until(lambda line: line.get("event") == "begun", 30)
        tool.stop()
    with open(out / "as-built-swift-configured-stderr.txt", "w") as errors:
        tool = Tool(built / "probe-swift", dict(ask_uikit.environment(out / "as-built-swift-configured"), ATTRAPP_NFC=str(home)), errors)
        tool.send("configured F0010203040506")
        lines = tool.until(lambda line: False, 5)
        try:
            code = tool.process.wait(timeout=30)
        except subprocess.TimeoutExpired:
            code = None
        tool.stop()
    stopped = dict(lines=lines, exit=code, stderr=(out / "as-built-swift-configured-stderr.txt").read_text()[-2000:])
    result["asBuiltSwift"] = dict(card=begun, configured=stopped)
    check("as built, Swift's NFCTagReaderSession(pollingOption:) is nil", begun and begun[-1].get("session") is None, begun)
    check("as built, Swift's NFCTagReaderSession(configuration:) stops the process", code not in (None, 0) and not lines, stopped)

    with open(out / "probe-stderr.txt", "w") as errors:
        tool = Tool(built / "probe", dict(ask_uikit.environment(out / "with-library"), ATTRAPP_NFC=str(home), DYLD_INSERT_LIBRARIES=str(built / LIBRARY)),
                    errors)
        tool.send("available")
        available = tool.until(lambda line: line.get("event") == "available", 30)
        check("with the library, NDEF and tag sessions are available", available and available[-1].get("ndef") and available[-1].get("tag"), available)

        lines = step(tool, "a tag comes near while the session waits", "messages", during=lambda: (time.sleep(1.5), present(home, [str(TAGS / "poster.json")])))
        check("messages: active, then the poster's link and text, then 204 (first read)",
              {"begun", "active"} <= {line.get("event") for line in lines} and
              [record.get("url") for record in records(lines, "messages")][:1] == ["https://example.com/poster"] and
              any(record.get("text") == "Spring concert, 20:00" for record in records(lines, "messages")) and lines[-1].get("code") == 204, lines)

        present(home, [str(TAGS / "label.json")])
        lines = step(tool, "read: connect, status, read", "read")
        status = next((line for line in lines if line.get("event") == "status"), {})
        check("read: read-write with the label's capacity, its text and JSON record, then 200",
              status.get("status") == 2 and status.get("capacity") == 492 and
              {record.get("type") for record in records(lines, "read")} == {"T", "application/json"} and lines[-1].get("code") == 200, lines)

        present(home, [str(TAGS / "blank.json")])
        lines = step(tool, "write and read back", "write")
        check("write: written and read back from the same session", any(line.get("event") == "written" for line in lines) and
              [record.get("url") for record in records(lines, "read")][:1] == ["https://example.com/written"], lines)

        present(home, [str(TAGS / "blank.json")])
        lines = step(tool, "the written tag comes again", "read")
        check("the blank tag holds what was written when it comes again", [record.get("url") for record in records(lines, "read")][:1] ==
              ["https://example.com/written"], lines)

        present(home, [str(TAGS / "locked.json")])
        lines = step(tool, "a locked tag", "write")
        check("write to a locked tag: read-only, NFCError 400", any(line.get("status") == 3 for line in lines) and
              any(line.get("event") == "write failed" and line.get("code") == 400 for line in lines), lines)

        present(home, [str(TAGS / "card.json")])
        lines = step(tool, "a card", "card")
        card = next((line for line in lines if line.get("event") == "card"), {})
        answers = [line for line in lines if line.get("event") == "apdu"]
        check("card: ISO 7816 with the selected AID, a READ BINARY answered, an unknown command 6D00",
              card.get("aid") == "F0010203040506" and card.get("historicalBytes") == "8031C073" and
              [(each.get("command"), each.get("sw")) for each in answers] == [("00B0000010", "9000"), ("80CA9F7F00", "6D00")], lines)

        remove(home)
        lines = step(tool, "cancelled from the field", "messages", during=lambda: (time.sleep(1), cancel(home)))
        check("cancel: NFCError 200", lines and lines[-1].get("code") == 200, lines)

        lines = step(tool, "invalidated by the app", "keep", during=lambda: (time.sleep(1), tool.send("cancel")))
        check("the app's own invalidate: NFCError 200, told once", lines and lines[-1].get("code") == 200 and
              sum(ended(line) for line in lines + tool.until(ended, 2)) == 1, lines)

        seconds(home, 3)
        began = time.time()
        lines = step(tool, "timed out", "messages", limit=20)
        took = round(time.time() - began, 1)
        seconds(home, None)
        check("timeout after the field's 3 seconds: NFCError 201", lines and lines[-1].get("code") == 201 and 2.5 <= took <= 15, dict(lines=lines, took=took))
        tool.stop()

    # Swift's own initializers with the library, whose Swift half answers them on CoreNFC's initializer for a Swift delegate.
    def card_talked(lines):
        card = next((line for line in lines if line.get("event") == "card"), {})
        return (next((line.get("kinds") for line in lines if line.get("event") == "tags"), None) == ["iso7816"] and
                card.get("aid") == "F0010203040506" and card.get("connectedTag") == "iso7816" and
                [(each.get("command"), each.get("sw")) for each in lines if each.get("event") == "apdu"] == [("00B0000010", "9000"), ("80CA9F7F00", "6D00")]
                and lines[-1].get("code") == 200)

    with open(out / "probe-swift-stderr.txt", "w") as errors:
        tool = Tool(built / "probe-swift", dict(ask_uikit.environment(out / "with-library-swift"), ATTRAPP_NFC=str(home),
                                                 DYLD_INSERT_LIBRARIES=str(built / LIBRARY)), errors)
        present(home, [str(TAGS / "card.json")])
        lines = step(tool, "a card, from Swift", "card")
        check("Swift's init?(pollingOption:): a session, its delegate given [.iso7816], connect(to:) and connectedTag, both commands answered, "
              "then 200", card_talked(lines), lines)
        present(home, [str(TAGS / "card.json")])
        lines = step(tool, "a card, from Swift with a configuration", "configured A0000002471001 F0010203040506")
        check("Swift's init(configuration:): the same, with the card's AID of the configuration's two", card_talked(lines), lines)
        present(home, [str(TAGS / "card.json")])
        lines = step(tool, "a card that answers none of a configuration's AIDs", "configured A0000002471001",
                     during=lambda: (time.sleep(2), tool.send("cancel")))
        check("a card that answers none of the configuration's AIDs is not given to the app; the app's own end is 200",
              not any(line.get("event") == "tags" for line in lines) and lines and lines[-1].get("code") == 200, lines)
        tool.stop()
    events = [json.loads(line) for line in (home / "events.ndjson").read_text().splitlines() if line.strip()]
    swift = [event for event in events if event.get("event") == "begun" and event.get("delegate") == "tags, from Swift"]
    passed_over = [event for event in events if event.get("event") == "passed over"]
    check("the Swift sessions are CoreNFC's for a Swift delegate, each with its own AIDs in its order, and the card passed over in the last",
          [event.get("selectIdentifiers") for event in swift] == [["F0010203040506", "A0000002471001"], ["A0000002471001", "F0010203040506"],
                                                                   ["A0000002471001"]] and
          bool(swift) and [event.get("session") for event in passed_over] == [swift[-1].get("session")], dict(swift=swift, passedOver=passed_over))
    check("the Swift half says in the log where it answered", "Swift's NFCTagReaderSession initializers answered in" in
          (out / "probe-swift-stderr.txt").read_text(), (out / "probe-swift-stderr.txt").read_text()[-1000:])

    # The app's own invalidate from a Swift task, as the first session of a fresh process each time: before the library
    # waited for the session's lock, 2 such sessions of 15 were told twice (nfc-7).
    told = []
    with open(out / "probe-swift-fresh-stderr.txt", "w") as errors:
        for _ in range(10):
            tool = Tool(built / "probe-swift", dict(ask_uikit.environment(out / "with-library-swift-fresh"), ATTRAPP_NFC=str(home),
                                                     DYLD_INSERT_LIBRARIES=str(built / LIBRARY)), errors)
            present(home, [str(TAGS / "card.json")])
            tool.send("card")
            lines = tool.until(ended, 30)
            lines += tool.until(lambda line: False, 0.5)    # anything more this session is told
            told.append(sum(ended(line) for line in lines))
            tool.stop()
    check("the app's own invalidate from a Swift task, in ten fresh processes: each delegate told once", told == [1] * 10, told)
    shutil.copyfile(home / "events.ndjson", out / "events.ndjson")
    result["show"] = show(home)
    result["passed"] = bool(result["checks"]) and all(each["passed"] for each in result["checks"])
    (out / "result.json").write_text(json.dumps(result, indent=1) + "\n")
    say(f"{sum(each['passed'] for each in result['checks'])} of {len(result['checks'])} checks passed; evidence/{label}/result.json")
    return result


# The journey in a device.

def fixture_app(fixture):
    app = next(iter(sorted((ROOT / "build" / fixture / "DerivedData/Build/Products/Debug-iphonesimulator").glob("*.app"))), None)
    assert app, f"build/{fixture} has no app; run `xctest_device.py build {fixture} experiments/nfc/app` first"
    return app


def said(udid, bundle):
    container = xctest.simctl("get_app_container", udid, bundle, "data", limit=60).stdout.strip()
    try:
        return json.loads((pathlib.Path(container) / "Documents/tags.json").read_text()) if container else None
    except (OSError, ValueError):
        return None


def run(label, build_label, fixture):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    dylib = ROOT / "build" / f"nfc-{build_label}" / LIBRARY
    assert dylib.exists(), f"build/nfc-{build_label} has no {LIBRARY}; run `build` first"
    app = fixture_app(fixture)
    bundle = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleIdentifier"]
    name = DEVICE
    udid, state = xctest.device(name)
    assert state == "Shutdown", f"{name} is {state}; shut it down first"
    home = folder(udid)
    # As built means without the library, and with it means with this build's alone: a link that `attrapp nfc DEVICE
    # present` left in the device's folder of libraries puts another build into every app opened there (nfc-5).
    unlinked = unlink_library(udid)
    result = dict(label=label, fixture=fixture, app=bundle, library=f"build/nfc-{build_label}", device=dict(name=name, udid=udid), weights={}, steps=[],
                  unlinkedFromTheDevice=unlinked)
    before, began = set(xctest.tool.processes()), time.time()

    def state_of(step):
        return ((said(udid, bundle) or {}).get("steps") or {}).get(step) or {}

    def launch(library):
        environment = dict(os.environ, SIMCTL_CHILD_DYLD_INSERT_LIBRARIES=str(library)) if library else None
        container = xctest.simctl("get_app_container", udid, bundle, "data", limit=60).stdout.strip()
        if container:
            (pathlib.Path(container) / "Documents/tags.json").unlink(missing_ok=True)
        launched = subprocess.run(xctest.SIMCTL + ["launch", "--terminate-running-process", udid, bundle], env=environment, capture_output=True,
                                  text=True, timeout=120)
        assert launched.returncode == 0, f"launch exited {launched.returncode}: {launched.stderr.strip()[:300]}"
        assert until(lambda: said(udid, bundle) is not None, 60), "the app wrote nothing"

    def go(title, step, expected, code, before_step=None, during=None, limit=40):
        """The app's step begun without a tap, `during` done once its session is active, and what it said by the end."""
        if before_step:
            before_step()
        count = state_of(step).get("count", 0)
        xctest.simctl("spawn", udid, "notifyutil", "-p", NOTIFY + step, limit=60)
        assert until(lambda: state_of(step).get("count", 0) > count, 30), f"{title}: the app did not begin {step}"
        def over():
            return state_of(step).get("ended") is not None or "no session" in state_of(step).get("said", [])

        active = until(lambda: "active" in state_of(step).get("said", []) or over(), 30)
        waited = None
        if during and active:
            time.sleep(1.5)
            waited = list(state_of(step).get("said", []))      # what it had before anything came near
            during()
        until(over, limit)
        now = state_of(step)
        time.sleep(1)                                # the labels are drawn after the file is written
        picture = f"{len(result['steps']) + 1:02d}-{step}.png"
        xctest.simctl("io", udid, "screenshot", str(out / picture), limit=60)
        lines = now.get("said", [])
        passed = now.get("ended") == code and all(any(line.startswith(each) for line in lines) for each in expected)
        result["steps"].append(dict(step=title, app=step, said=lines, ended=now.get("ended"), expected=expected, code=code, beforeTheTag=waited,
                                    passed=passed, picture=picture))
        say(f"{'ok   ' if passed else 'FAIL '}{title}: {'; '.join(lines)}; ended {now.get('ended')}")

    try:
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out)
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        installed = xctest.simctl("install", udid, str(app), limit=300)
        assert installed.returncode == 0, f"install exited {installed.returncode}: {installed.stderr.strip()[:300]}"
        clear(home)
        # As built: CoreNFC's own answers in a Simulator.
        launch(None)
        count = state_of("messages").get("count", 0)
        xctest.simctl("spawn", udid, "notifyutil", "-p", NOTIFY + "messages", limit=60)
        until(lambda: state_of("messages").get("count", 0) > count, 30)
        until(lambda: state_of("messages").get("ended") is not None, 10)
        xctest.simctl("io", udid, "screenshot", str(out / "00-as-built.png"), limit=60)
        result["asBuilt"] = said(udid, bundle)
        say(f"as built: {result['asBuilt']}")
        # With the library.
        launch(dylib)
        result["withLibrary"] = said(udid, bundle).get("available")
        go("a tag comes near while the session waits", "messages", ["active", "url https://example.com/poster", "text Spring concert, 20:00 (en)"], 204,
           during=lambda: present(home, [str(TAGS / "poster.json")]))
        go("read with async/await", "tags", ["status read-write 492", "text Shelf 14 (en)", 'mime application/json {"shelf":14,"items":3}'], 200,
           before_step=lambda: present(home, [str(TAGS / "label.json")]))
        go("write and read back", "write", ["status read-write 137", "written", "read back url https://example.com/written-by-tags",
                                            "read back text written by Tags (en)"], 200,
           before_step=lambda: present(home, [str(TAGS / "blank.json")]))
        go("the written tag comes again", "tags", ["url https://example.com/written-by-tags"], 200,
           before_step=lambda: present(home, [str(TAGS / "blank.json")]))
        go("a locked tag", "write", ["status read-only", "write failed 400"], 200, before_step=lambda: present(home, [str(TAGS / "locked.json")]))
        # Swift's NFCTagReaderSession(pollingOption:delegate:queue:), a stub of its own in the Simulator's CoreNFC, answered
        # by the library's Swift half: the card connected to with async/await, its AID from the app's Info.plist.
        go("a card, from Swift", "card", ["begun", "active", "card 08AABBCC aid F0010203040506",
                                          "sent 00B0000010 got 48656C6C6F2066726F6D207468652063617264 9000", "sent 80CA9F7F00 got  6D00"], 200,
           before_step=lambda: present(home, [str(TAGS / "card.json")]))
        go("cancelled", "messages", ["active"], 200, before_step=lambda: remove(home), during=lambda: cancel(home))
        go("timed out", "messages", ["active"], 201, before_step=lambda: seconds(home, 5))
        seconds(home, None)
        result["weights"]["withTheApp"] = xctest.weight(udid, before)
        result["show"] = show(home, last=200)
        if (home / "events.ndjson").exists():
            shutil.copyfile(home / "events.ndjson", out / "events.ndjson")
        log = xctest.simctl("spawn", udid, "log", "show", "--last", f"{int(time.time() - began) + 30}s", "--style", "compact", "--predicate",
                            'eventMessage CONTAINS "attrapp-nfc" OR subsystem == "com.apple.nfc"', limit=600)
        (out / "log.txt").write_text(log.stdout[-5_000_000:])
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, TypeError, ValueError, AttributeError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            result["shutdown"] = "timed out"
        xctest.leave_empty(udid)
        result["secondsUp"] = round(time.time() - began, 1)
        result["stateAtTheEnd"] = xctest.device(name)[1]
        result["passed"] = "stopped" not in result and len(result["steps"]) == 8 and all(each["passed"] for each in result["steps"])
        (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
        say(f"{name} is {result['stateAtTheEnd']} after {result['secondsUp']} s; {sum(each['passed'] for each in result['steps'])} of "
            f"{len(result['steps'])} steps passed; evidence/{label}/result.json")
    return result


def tests(label, fixture):
    """A tag as a fixture for an app's UI test: the poster put near before the test runs, as `attrapp nfc DEVICE present
    poster` puts it, which also puts the library where the device's home-screen process puts it into the app XCTest
    opens. The test taps and reads the app's own labels; nothing here hands the app anything."""
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    app = fixture_app(fixture)
    xctestrun = next(iter(sorted((ROOT / "build" / fixture / "DerivedData/Build/Products").glob("*.xctestrun"))), None)
    assert xctestrun, f"build/{fixture} has nothing built for testing"
    bundle = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleIdentifier"]
    udid, state = xctest.device(DEVICE)
    assert state == "Shutdown", f"{DEVICE} is {state}; shut it down first"
    home = folder(udid)
    result = dict(label=label, fixture=fixture, app=bundle, device=dict(name=DEVICE, udid=udid), weights={}, tests=[])
    before, began = set(xctest.tool.processes()), time.time()
    try:
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out)
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        installed = xctest.simctl("install", udid, str(app), limit=300)
        assert installed.returncode == 0, f"install exited {installed.returncode}: {installed.stderr.strip()[:300]}"
        clear(home)
        result["present"] = command(udid, "present", ["poster"])
        assert result["present"]["library"]["inApps"].startswith("those opened"), f"the home screen takes no libraries: {result['present']['library']}"
        watcher = xctest.Watch(udid, before, xctest.HEAVIEST["empty"])
        watcher.start()
        outcome = xctest.xcodebuild(out, "ui", xctestrun, udid, 420, watcher)
        watcher.stop()
        outcome["heaviestDuring"] = watcher.heaviest
        result["tests"].append(outcome)
        say(f"ui: {outcome['verdict']} in {outcome['seconds']} s; {[(case['test'].split()[-1], case['result']) for case in outcome['cases']]}; "
            f"heaviest {watcher.heaviest and watcher.heaviest['megabytesInTheDevice']} MB")
        if (out / "ui.xcresult").exists():
            subprocess.run(["/usr/bin/xcrun", "xcresulttool", "export", "attachments", "--path", str(out / "ui.xcresult"),
                            "--output-path", str(out / "attachments")], capture_output=True, timeout=300)
        result["show"] = show(home, last=50)
        result["passed"] = outcome["verdict"] == "succeeded" and [case["result"] for case in outcome["cases"]] == ["passed"]
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, ValueError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        if (home / "events.ndjson").exists():
            shutil.copyfile(home / "events.ndjson", out / "events.ndjson")
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            result["shutdown"] = "timed out"
        xctest.leave_empty(udid)
        result["secondsUp"] = round(time.time() - began, 1)
        result["stateAtTheEnd"] = xctest.device(DEVICE)[1]
        result.setdefault("passed", False)
        (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
        say(f"{DEVICE} is {result['stateAtTheEnd']} after {result['secondsUp']} s; {'passed' if result['passed'] else 'not passed'}; "
            f"evidence/{label}/result.json")
    return result


def main():
    arguments = [a for a in sys.argv[1:] if not a.startswith("--")]
    if arguments[:1] == ["build"] and len(arguments) == 2:
        raise SystemExit(build(arguments[1]))
    if arguments[:1] == ["probe"] and len(arguments) == 3:
        raise SystemExit(0 if probe(arguments[1], arguments[2])["passed"] else 1)
    if arguments[:1] == ["run"] and len(arguments) == 4:
        raise SystemExit(0 if run(arguments[1], arguments[2], arguments[3])["passed"] else 1)
    if arguments[:1] == ["tests"] and len(arguments) == 3:
        raise SystemExit(0 if tests(arguments[1], arguments[2])["passed"] else 1)
    if len(arguments) >= 2 and arguments[1] in ACTIONS:
        try:
            print(json.dumps(command(arguments[0], arguments[1], arguments[2:]), indent=1))
        except ValueError as error:
            raise SystemExit(f"nfc: {error}")
        return
    raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
