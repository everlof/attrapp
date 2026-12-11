#!/usr/bin/env python3
"""NFC for an app in a Simulator: its reader sessions answered from tags that are put near it in a file (TODO T52).

    nfc_device.py build LABEL               attrapp's NFC library (experiments/nfc/attrapp-nfc.m), its Swift half
                                            (attrapp-nfc-swift.swift, .m, .h) and the probe tools (probe.m, and
                                            probe-swift.swift for Swift's tag session), built for the iOS Simulator, into
                                            build/nfc-LABEL. Boots nothing
    nfc_device.py probe LABEL LIBRARY       build LIBRARY's probe tools run against the Simulator runtime as ordinary
                                            processes with no device: once as built, then with the library and tags put
                                            in a field of its own, each kind of session and each way it ends checked,
                                            Swift's tag session too, and NTAG, FeliCa and ISO 15693 tags; into
                                            evidence/LABEL. Boots nothing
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
BYTES, "locked": false}), or an NTAG's and an ISO 15693 tag's into its pages or blocks as the NFC Forum's type 2 and
type 5 tags hold them, and the number it came near with ("presented"). What apps write to a tag, its NDEF, pages or
blocks, is kept beside it in memory.json, and what the sessions did in events.ndjson. A command here changes the field,
and the library what tags hold, with field.lock beside them locked, one at a time.
"""
import contextlib
import fcntl
import hashlib
import json
import os
import pathlib
import plistlib
import queue
import shutil
import subprocess
import sys
import tempfile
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
TYPES = ("mifare-ultralight", "mifare-plus", "mifare-desfire", "mifare", "iso7816", "felica", "iso15693")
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
    # Entitlements where a Simulator build that was signed keeps them: NDEF and TAG, as an app with the capability has
    # them; for the refusals, NDEF alone, and none at all, as a build with signing off.
    entitled = lambda name: ["-sectcreate", "__TEXT", "__entitlements", str(nfc / name)]

    def run(command):
        return subprocess.run(command, capture_output=True, text=True, timeout=600)

    steps = dict(library=run(CLANG + ["-dynamiclib", str(SOURCE), "-o", str(folder / LIBRARY)]))
    # The Swift half: its C first, then the Swift with it, as module AttrappNFC, the name its C calls the initializers by.
    steps["swift half's C"] = run(COMPILE + ["-c", str(nfc / "attrapp-nfc-swift.m"), "-o", str(folder / "attrapp-nfc-swift-c.o")])
    steps["swift half"] = run(SWIFTC + ["-module-name", "AttrappNFC", "-parse-as-library", "-import-objc-header", str(nfc / "attrapp-nfc-swift.h"),
                                        "-emit-library", str(nfc / "attrapp-nfc-swift.swift"), str(folder / "attrapp-nfc-swift-c.o"),
                                        "-o", str(folder / SWIFT_HALF), "-Xlinker", "-install_name", "-Xlinker", f"@rpath/{SWIFT_HALF}"])
    steps["probe"] = run(CLANG + ["-framework", "CoreNFC", *plist, *entitled("probe-entitlements.plist"), str(nfc / "probe.m"), "-o", str(folder / "probe")])
    steps["probe, NDEF alone"] = run(CLANG + ["-framework", "CoreNFC", *plist, *entitled("probe-ndef-entitlements.plist"), str(nfc / "probe.m"),
                                              "-o", str(folder / "probe-ndef")])
    steps["probe, no entitlements"] = run(CLANG + ["-framework", "CoreNFC", *plist, str(nfc / "probe.m"), "-o", str(folder / "probe-unsigned")])
    steps["Swift probe"] = run(SWIFTC + ["-swift-version", "5", str(nfc / "probe-swift.swift"), "-o", str(folder / "probe-swift"),
                                         *[word for each in plist + entitled("probe-entitlements.plist") for word in ("-Xlinker", each)]])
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
    tag = {key: value for key, value in spec.items() if key not in ("records", "capacity", "locked", "about", "blockCount")}
    tag["type"] = spec.get("type", "mifare-ultralight")
    if tag["type"] not in TYPES:
        raise ValueError(f"a tag's type is one of {', '.join(TYPES)}, not {tag['type']}")
    tag["identifier"] = plain_hex(spec.get("identifier", ""))
    if not tag["identifier"]:
        raise ValueError(f"{given} has no identifier")
    if tag["type"] == "mifare-ultralight" and len(tag["identifier"]) != 14:
        raise ValueError(f"{given}: an NTAG's or a MIFARE Ultralight's identifier is seven bytes, as 04A224B2C35E80")
    if tag["type"] in ("felica", "iso15693") and len(tag["identifier"]) != 16:
        raise ValueError(f"{given}: a {'FeliCa card' if tag['type'] == 'felica' else 'ISO 15693 tag'}'s identifier is eight bytes")
    if "records" in spec:
        message = encode(spec["records"])
        tag["ndef"] = dict(message=message.hex().upper(), capacity=int(spec.get("capacity", max(len(message), 137))), locked=bool(spec.get("locked")))
    if tag["type"] == "mifare-ultralight":
        ultralight(tag, spec, given)
    if tag["type"] == "felica":
        felica(tag, spec, given)
    if tag["type"] == "iso15693":
        vicinity(tag, spec, given)
    for key in ("historicalBytes", "applicationData", "otherwise"):
        if key in tag:
            tag[key] = plain_hex(tag[key])
    if "aids" in tag:
        tag["aids"] = [plain_hex(each) for each in tag["aids"]]
    if "exchanges" in tag:
        tag["exchanges"] = [dict(command=plain_hex(each["command"].rstrip("*")) + ("*" if each["command"].endswith("*") else ""),
                                 response=plain_hex(each["response"])) for each in tag["exchanges"]]
    return tag


# NTAG21x as NXP's data sheet has them: pages in all, the configuration's first page (MIRROR, RFUI, MIRROR_PAGE, AUTH0;
# then ACCESS's page, PWD and PACK), how many pages a dynamic lock bit locks, GET_VERSION's answer, and the data area
# its capability container names, in bytes.
NTAGS = {
    "ntag213": dict(pages=45, config=0x29, group=2, version="0004040201000F03", area=144),
    "ntag215": dict(pages=135, config=0x83, group=16, version="0004040201001103", area=496),
    "ntag216": dict(pages=231, config=0xE3, group=16, version="0004040201001303", area=872),
}


def ultralight(tag, spec, given):
    """An NTAG's pages, made by type2() from its records or given as its file has them, and what the library answers it
    by: its configuration's page, how far its dynamic lock bits reach, GET_VERSION's answer, its signature and its NFC
    counter. The model is the file's `model`, else the smallest NTAG that holds the message and the capacity asked for.
    The password (`password`, 4 bytes, and `pack`, 2), the first page it guards (`protectFrom`), whether it guards reads
    too (`protectReads`) and the NFC counter's being on (`counting`) are in its configuration's pages."""
    for key in ("model", "password", "pack", "protectFrom", "protectReads", "counting", "pages"):
        tag.pop(key, None)
    ndef = tag.pop("ndef", None)
    message = bytes.fromhex(ndef["message"]) if ndef else None
    wanted = max(int(spec.get("capacity", 0)), len(message or b""))
    model = spec.get("model") or next((name for name in NTAGS if ndef_held(dict(pages=type2(b"", name, "04" + "00" * 6)))["capacity"] >= wanted),
                                      None)
    if model not in NTAGS:
        raise ValueError(f"{given}: an NTAG is one of {', '.join(NTAGS)}" if spec.get("model") else
                         f"{given}: a message of {wanted} bytes is more than an NTAG216 holds")
    made = NTAGS[model]
    if "pages" in spec:
        tag["pages"] = [plain_hex(page) for page in spec["pages"]]
        if len(tag["pages"]) != made["pages"] or any(len(page) != 8 for page in tag["pages"]):
            raise ValueError(f"{given}: an {model.upper()} has {made['pages']} pages of 4 bytes")
    else:
        password, pack = plain_hex(spec.get("password", "FFFFFFFF")), plain_hex(spec.get("pack", "0000"))
        if len(password) != 8 or len(pack) != 4:
            raise ValueError(f"{given}: an NTAG's password is 4 bytes and its PACK 2")
        protect = int(spec.get("protectFrom", 0xFF))
        if not 0 <= protect <= 0xFF:
            raise ValueError(f"{given}: protectFrom is a page, 0 to 255 (255 guards none)")
        tag["pages"] = type2(message, model, tag["identifier"], locked=bool(spec.get("locked")), password=password, pack=pack,
                             protect_from=protect, protect_reads=bool(spec.get("protectReads")), counting=bool(spec.get("counting")))
    signature = plain_hex(spec.get("signature", "00" * 32))
    if len(signature) != 64:
        raise ValueError(f"{given}: an NTAG's signature is 32 bytes")
    tag.update(configPage=made["config"], lockGroup=made["group"], version=plain_hex(spec.get("version", made["version"])),
               signature=signature, counter=int(spec.get("counter", 0)))


def type2(message, model, identifier, locked=False, password="FFFFFFFF", pack="0000", protect_from=0xFF, protect_reads=False,
          counting=False):
    """Pages as an NTAG holds a message, NDEF formatted as it leaves the factory: the UID with its check bytes, the static
    lock bytes, the capability container (E1, version 1.0, the data area in 8-byte units, then 00, or 0F read only), on an
    NTAG213 the lock control TLV of its data sheet, the message's TLV (03) and the end (FE); then the dynamic lock bytes
    and the configuration: AUTH0, the first page the password guards (FF none), ACCESS (PROT 80 to guard reads too,
    NFC_CNT_EN 10), PWD and PACK. A locked tag has all its lock bits set. With `message` None the tag is not NDEF
    formatted: its capability container and data area are zeros."""
    made, uid = NTAGS[model], bytes.fromhex(identifier)
    held = bytearray(made["pages"] * 4)
    held[0:4] = uid[0:3] + bytes([0x88 ^ uid[0] ^ uid[1] ^ uid[2]])
    held[4:8] = uid[3:7]
    held[8:12] = bytes([uid[3] ^ uid[4] ^ uid[5] ^ uid[6], 0x48, 0xFF if locked else 0, 0xFF if locked else 0])
    if message is not None:
        held[12:16] = bytes([0xE1, 0x10, made["area"] // 8, 0x0F if locked else 0x00])
        head = bytes([0x03, len(message)]) if len(message) < 255 else bytes([0x03, 0xFF]) + len(message).to_bytes(2, "big")
        data = (bytes.fromhex("0103A00C34") if model == "ntag213" else b"") + head + message
        if len(data) > made["area"]:
            raise ValueError(f"a message of {len(message)} bytes does not fit in an {model.upper()}")
        data += b"\xFE" if len(data) < made["area"] else b""
        held[16:16 + len(data)] = data
    config = made["config"]
    held[(config - 1) * 4:config * 4] = bytes([0xFF, 0xFF, 0xFF, 0xBD] if locked else [0, 0, 0, 0xBD])
    held[config * 4:(config + 1) * 4] = bytes([0x04, 0x00, 0x00, protect_from])
    held[(config + 1) * 4:(config + 2) * 4] = bytes([(0x80 if protect_reads else 0) | (0x10 if counting else 0), 0x05, 0x00, 0x00])
    held[(config + 2) * 4:(config + 3) * 4] = bytes.fromhex(password)
    held[(config + 3) * 4:(config + 4) * 4] = bytes.fromhex(pack) + bytes(2)
    return [held[at:at + 4].hex().upper() for at in range(0, len(held), 4)]


# A type 2 or type 5 tag's NDEF in its memory, found as the library finds it (attrapp-nfc.m, LayoutOf()).

def contents(tag, written=None):
    """A tag's pages or blocks as one run of bytes, with what apps wrote over them (memory.json's "pages" or "blocks")."""
    key, size = ("pages", 4) if "pages" in tag else ("blocks", int(tag.get("blockSize", 4)))
    over = (written or {}).get(key, {})
    return b"".join(bytes.fromhex(over.get(str(number), unit)).ljust(size, b"\0")[:size] for number, unit in enumerate(tag[key]))


def layout(data, type5):
    """Where the NDEF is: None when the capability container does not say NDEF, else the TLV's place, the message's
    place and length, the data area's end and whether it is read only. Without a message's TLV, an empty message where
    one would go, after the others."""
    cc = 0 if type5 else 12
    area = cc + 4
    if len(data) < area or not (data[cc] == 0xE1 or (type5 and data[cc] == 0xE2)):
        return None
    size = data[cc + 2] * 8
    if type5 and not data[cc + 2] and len(data) >= cc + 8:
        area, size = cc + 8, int.from_bytes(data[cc + 6:cc + 8], "big") * 8
    locked = (data[cc + 1] & 3) == 3 if type5 else data[cc + 3] == 0x0F
    end = min(len(data), area + size)
    at = place = area
    while at < end:
        kind = data[at]
        if kind == 0x00:
            at += 1
            continue
        if kind == 0xFE or at + 1 >= end:
            break
        length, head = data[at + 1], 2
        if length == 0xFF:
            if at + 3 >= end:
                break
            length, head = int.from_bytes(data[at + 2:at + 4], "big"), 4
        if kind == 0x03:
            message = min(at + head, end)
            return dict(tlv=at, message=message, length=min(length, end - message), end=end, locked=locked)
        at += head + length
        place = at
    place = min(place, end)
    return dict(tlv=place, message=place, length=0, end=end, locked=locked)


def ndef_held(tag, written=None):
    """A type 2 or type 5 tag's NDEF as its memory holds it now: its message, capacity (with a one-byte length up to 254
    bytes, else three) and whether it is read only; None when it is not NDEF formatted. A type 3 tag's is type3_held()'s."""
    data = contents(tag, written)
    found = layout(data, tag.get("type") == "iso15693")
    if found is None:
        return None
    room = found["end"] - found["tlv"]
    return dict(message=data[found["message"]:found["message"] + found["length"]].hex().upper(), locked=found["locked"],
                capacity=0 if room < 2 else room - 2 if room - 2 < 255 else max(254, room - 4))


def felica(tag, spec, given):
    """A FeliCa card's PMm, systems, services and blocks as plain hex: a system's code two bytes, as is a service's,
    which is written as people write it (090F) and goes on the air the other way round; a block 16 bytes at most. A
    service can name another of its system instead of having blocks, and reads and writes that one's, as a type 3 tag's
    000B does 0009's. A card with records and no system 12FC holds them in one, as an NFC Forum type 3 tag does
    (type3(), `blockCount` blocks in all, 14 if not given); its NDEF is what that system's blocks hold (type3_held())."""
    tag["pmm"] = plain_hex(tag.get("pmm", "00" * 8))
    systems = []
    for system in tag.get("systems", []):
        made = dict(code=plain_hex(system.get("code", "")), services={})
        if len(made["code"]) != 4:
            raise ValueError(f"{given}: a FeliCa system's code is two bytes, as 0003")
        if "idm" in system:
            made["idm"] = plain_hex(system["idm"])
        for service, blocks in system.get("services", {}).items():
            if isinstance(blocks, str):
                made["services"][plain_hex(service)] = plain_hex(blocks)
                continue
            if len(plain_hex(service)) != 4 or any(len(plain_hex(block)) > 32 for block in blocks):
                raise ValueError(f"{given}: a FeliCa service's code is two bytes, as 090F, and each of its blocks 16 bytes at most")
            made["services"][plain_hex(service)] = [plain_hex(block) for block in blocks]
        for service, other in made["services"].items():
            if isinstance(other, str) and not isinstance(made["services"].get(other), list):
                raise ValueError(f"{given}: the FeliCa service {service} names {other}, whose blocks its system does not have")
        systems.append(made)
    if "ndef" in tag and not any(system["code"] == NDEF_SYSTEM for system in systems):
        blocks = type3(bytes.fromhex(tag["ndef"]["message"]), int(spec.get("blockCount", 14)), locked=tag["ndef"]["locked"])
        systems.append(dict(code=NDEF_SYSTEM, services={NDEF_SERVICE: blocks, NDEF_READ: NDEF_SERVICE}))
    if any(system["code"] == NDEF_SYSTEM for system in systems):
        tag.pop("ndef", None)
    if not systems:
        raise ValueError(f'{given}: a FeliCa card has a system at least, as {{"code": "0003", "services": {{"090F": [BLOCK, …]}}}}, or records')
    tag["systems"] = systems


# The NFC Forum's type 3 tag: a FeliCa card's NDEF in the service 0009 of the system 12FC, read and written without a
# key, whose blocks 000B reads too.
NDEF_SYSTEM, NDEF_SERVICE, NDEF_READ = "12FC", "0009", "000B"


def type3(message, count=14, locked=False):
    """COUNT blocks as an NFC Forum type 3 tag holds a message: the attribute information block (version 1.0; four
    blocks read at once and one written, as a FeliCa Lite-S; the other blocks for the message; no write under way;
    written unless locked; the message's length; the sum of the bytes before it), then the message, 16 bytes a block."""
    if not 2 <= count <= 0xFFFF or len(message) > (count - 1) * 16:
        raise ValueError(f"a message of {len(message)} bytes does not fit in {count - 1} blocks of 16 bytes")
    head = bytes([0x10, 4, 1]) + (count - 1).to_bytes(2, "big") + bytes(5) + bytes([0x00 if locked else 0x01]) + len(message).to_bytes(3, "big")
    head += (sum(head) & 0xFFFF).to_bytes(2, "big")
    data = message.ljust((count - 1) * 16, b"\0")
    return [head.hex().upper()] + [data[at:at + 16].hex().upper() for at in range(0, len(data), 16)]


def type3_held(tag, written=None):
    """A FeliCa card's NDEF as its system 12FC's blocks hold it now, with what apps wrote over them (memory.json's
    "blocks"): its message, capacity and whether it is read only; None where it has no such system, or its attribute
    information block is not one of version 1 with the right sum. The message is as long as that block says, as far as
    the blocks go."""
    for system in tag.get("systems", []):
        services = system.get("services", {}) if system.get("code") == NDEF_SYSTEM else {}
        name = next((each if isinstance(services[each], list) else services[each] for each in (NDEF_READ, NDEF_SERVICE) if each in services), None)
        if not name or not services.get(name):
            continue
        over = (written or {}).get("blocks", {})
        data = [bytes.fromhex(over.get(f"{NDEF_SYSTEM}/{name}/{number}", block)).ljust(16, b"\0")[:16] for number, block in enumerate(services[name])]
        head = data[0]
        if head[0] >> 4 != 1 or sum(head[:14]) & 0xFFFF != int.from_bytes(head[14:16], "big"):
            return None
        room = min(int.from_bytes(head[3:5], "big"), len(data) - 1) * 16
        return dict(message=b"".join(data[1:])[:min(int.from_bytes(head[11:14], "big"), room)].hex().upper(), locked=head[10] == 0, capacity=room)
    return None


def vicinity(tag, spec, given):
    """An ISO 15693 tag's blocks as plain hex, its locked blocks' numbers, its DSFID, AFI and IC reference, and the
    answers to its maker's own commands by their code. A tag with records and no blocks holds them as an NFC Forum type
    5 tag does; one with neither has blocks of nothing. Its NDEF is what its blocks hold (ndef_held())."""
    size, count = int(spec.get("blockSize", 4)), int(spec.get("blockCount", 28))
    tag["blockSize"] = size
    if "blocks" in spec:
        tag["blocks"] = [plain_hex(block) for block in spec["blocks"]]
    elif "ndef" in tag:
        tag["blocks"], _ = type5(bytes.fromhex(tag["ndef"]["message"]), size, count, locked=tag["ndef"]["locked"])
    else:
        tag["blocks"] = ["00" * size] * count
    tag.pop("ndef", None)
    if any(len(block) > 2 * size for block in tag["blocks"]):
        raise ValueError(f"{given}: a block of this tag is {size} bytes at most")
    tag["lockedBlocks"] = sorted({int(number) for number in spec.get("lockedBlocks", [])})
    for key in ("dsfid", "afi", "icReference"):
        if key in tag:
            tag[key] = plain_hex(tag[key])
    if "custom" in tag:
        tag["custom"] = {plain_hex(code): plain_hex(answer) for code, answer in tag["custom"].items()}


def type5(message, size, count, locked=False):
    """Blocks as an NFC Forum type 5 tag holds a message: the capability container (E1; version 1.0 with read access,
    and write access unless locked; the data area in 8-byte units; several blocks read at once), the message's TLV (03)
    and the end (FE). With the largest message its data area holds."""
    data = (count * size - 4) // 8 * 8
    if not 3 <= data <= 255 * 8:
        raise ValueError(f"{count} blocks of {size} bytes are not a type 5 tag with the short capability container")
    head = bytes([0x03, len(message)]) if len(message) < 255 else bytes([0x03, 0xFF]) + len(message).to_bytes(2, "big")
    held = bytes([0xE1, 0x43 if locked else 0x40, data // 8, 0x01]) + head + message + bytes([0xFE])
    if len(held) > count * size:
        raise ValueError(f"a message of {len(message)} bytes does not fit in {count} blocks of {size} bytes")
    held += bytes(count * size - len(held))
    return [held[at:at + size].hex().upper() for at in range(0, len(held), size)], data - 2 if data - 2 < 255 else data - 4


# The field, in a device or in a folder of the probe's.

def folder(udid):
    return xctest.SIMULATORS / udid / "data/Library/attrapp/nfc"


def read_field(home):
    try:
        held = json.loads((home / "field.json").read_text())
        return held if isinstance(held, dict) else {}
    except (OSError, ValueError):
        return {}


@contextlib.contextmanager
def changing(home):
    """One change of the field, or of what written tags hold, at a time: each command reads the field, changes it and
    writes it back, and two at once, a cancel and a `seconds`, lost one of them or found the other's file gone. The
    library takes the same lock to keep what an app wrote to a tag (Remember in attrapp-nfc.m)."""
    home.mkdir(parents=True, exist_ok=True)
    with (home / "field.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def keep_field(home, field):
    """The field written in one move, so that the library never reads half a file, through a file of its own name.
    A change takes `changing` around reading the field and keeping it."""
    home.mkdir(parents=True, exist_ok=True)
    field = dict(field, serial=int(field.get("serial", 0)) + 1)
    descriptor, temporary = tempfile.mkstemp(dir=home, prefix="field.json.", suffix=".new")
    try:
        with os.fdopen(descriptor, "w") as file:
            file.write(json.dumps(field, indent=1) + "\n")
        os.chmod(temporary, 0o644)
        os.replace(temporary, home / "field.json")
    finally:
        pathlib.Path(temporary).unlink(missing_ok=True)
    return field


def present(home, given):
    """Tags come near: the ones given, and no other."""
    if not given:
        raise ValueError("present takes a tag file, url:… or text:…, or several")
    tags = [tag_from(each) for each in given]
    with changing(home):
        field = read_field(home)
        following = int(field.get("next", 1))
        tags = [dict(tag, presented=following + index) for index, tag in enumerate(tags)]
        return keep_field(home, dict(field, tags=tags, next=following + len(tags)))


def remove(home):
    with changing(home):
        return keep_field(home, dict(read_field(home), tags=[]))


def cancel(home):
    with changing(home):
        field = read_field(home)
        return keep_field(home, dict(field, cancel=int(field.get("cancel", 0)) + 1))


def seconds(home, value):
    if value is not None and value <= 0:
        raise ValueError("seconds takes a number above 0")
    with changing(home):
        field = read_field(home)
        if value is None:
            field.pop("sessionSeconds", None)
            return keep_field(home, field)
        return keep_field(home, dict(field, sessionSeconds=value))


def clear(home):
    """No tag near and nothing remembered; the cancel count stays, so that a session that runs is not cancelled."""
    with changing(home):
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
    """Each session from its events: the app, what kind, the alert message it shows now, the tags it was told of, how it
    ended, and why it was refused where the app's entitlement did not name its kind."""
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
        elif kind == "refused":
            session["refused"] = event.get("why")
        elif kind == "detected":
            session["tags"] += event.get("tags", [])
        elif kind == "invalidated":
            session.update(state="ended", code=event.get("code"), description=event.get("description"))
        elif kind == "ended" and session["state"] != "ended":
            session["why"] = event.get("why")
    return list(found.values())


def records_of(message):
    """A message's records, or what it is when they cannot be read, as after an app wrote over them."""
    try:
        return decode(bytes.fromhex(message))
    except (ValueError, IndexError) as error:
        return f"not an NDEF message ({error}): {message}"


def describe_tag(tag, memory):
    """A tag near, in words: what it holds now, with what was written to it."""
    words = dict(name=tag.get("name"), type=tag.get("type"), identifier=tag.get("identifier"))
    written = memory.get(tag["identifier"].upper(), {})
    if any(system.get("code") == NDEF_SYSTEM for system in tag.get("systems", [])):
        held, changed = type3_held(tag, written), any(name.startswith(NDEF_SYSTEM + "/") for name in written.get("blocks", {}))
    elif "pages" in tag or "blocks" in tag:
        held, changed = ndef_held(tag, written), "pages" in written or "blocks" in written
    elif tag.get("ndef") is not None:
        held = dict(tag["ndef"], **{key: written[key] for key in ("message", "locked", "capacity") if key in written})
        changed = "message" in written
    else:
        held = None
    if held is not None:
        words.update(records=records_of(held.get("message", "")), capacity=held.get("capacity"), locked=bool(held.get("locked")),
                     written=changed)
    else:
        words["ndef"] = "not formatted"
    if tag.get("aids"):
        words["aids"] = tag["aids"]
    if tag.get("systems"):
        words["systems"] = [system.get("code") for system in tag["systems"]]
    if "blocks" in tag:
        words["blocks"] = len(tag["blocks"])
    if written.get("blocks"):
        words["blocksWritten"] = sorted(written["blocks"], key=lambda name: (len(name), name))
    if "pages" in tag:
        words["pages"] = len(tag["pages"])
    if written.get("pages"):
        words["pagesWritten"] = sorted(written["pages"], key=lambda name: (len(name), name))
    if "counter" in written:
        words["counter"] = written["counter"]
    return words


def held_words(held):
    """What apps did to a tag, in words: the NDEF they wrote or locked, the pages or blocks they wrote and what they
    locked, an NTAG's counter."""
    words = {}
    if "message" in held:
        words.update(records=records_of(held.get("message", "")), locked=bool(held.get("locked")))
    words.update({key: held[key] for key in ("pages", "blocks", "lockedBlocks", "afi", "afiLocked", "dsfid", "dsfidLocked", "counter")
                  if key in held})
    return words


def show(home, last=20):
    field = read_field(home)
    try:
        memory = json.loads((home / "memory.json").read_text())
    except (OSError, ValueError):
        memory = {}
    listed = events(home)
    return dict(near=[describe_tag(tag, memory) for tag in field.get("tags", [])], sessionSeconds=field.get("sessionSeconds", 60),
                written={identifier: held_words(held) for identifier, held in memory.items() if isinstance(held, dict)},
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

    # FeliCa and ISO 15693, in a field of their own so that the sessions above are counted as they were.
    other = out / "field-2"
    elsewhere = out / "elsewhere.json"               # a card of a system that the probe's Info.plist does not list
    elsewhere.write_text(json.dumps(dict(name="elsewhere", type="felica", identifier="0101010012345678", pmm="0120220427674EFF",
                                         systems=[dict(code="8008", services={"0117": ["00" * 16]})])) + "\n")
    felica_card, iso_label = tag_from(str(TAGS / "transit.json")), tag_from(str(TAGS / "vicinity.json"))
    history = felica_card["systems"][0]["services"]["090F"][:2]
    written = "5772697474656E2062792070726F6265"         # "Written by probe", the probe's block

    def by_event(lines):
        return {line.get("event"): line for line in lines}

    def answered(told, event):
        """The probe was told EVENT, with no error."""
        return event in told and "code" not in told[event]

    with open(out / "probe-felica-stderr.txt", "w") as errors:
        tool = Tool(built / "probe", dict(ask_uikit.environment(out / "with-library-felica"), ATTRAPP_NFC=str(other),
                                          DYLD_INSERT_LIBRARIES=str(built / LIBRARY)), errors)
        present(other, [str(elsewhere), str(TAGS / "transit.json")])
        lines = step(tool, "a FeliCa card", "felica", limit=30)
        told = by_event(lines)
        check("FeliCa: the card of the app's system code 0003, with that system's IDm; its two systems; the key versions of two services "
              "it has and one it has not",
              told.get("tags", {}).get("count") == 1 and (told.get("felica", {}).get("idm"), told.get("felica", {}).get("systemCode")) ==
              ("0114B3A1C2D3E4F5", "0003") and told.get("system codes", {}).get("codes") == ["0003", "FE00"] and
              told.get("services", {}).get("keyVersions") == ["0000", "0000", "FFFF"], lines)
        check("FeliCa: two blocks of its history read without a key, a block written and read back beside a block of another service, "
              "a service that needs a key refused with status 01 A5",
              (told.get("read", {}).get("status"), told.get("read", {}).get("blocks")) == ([0, 0], history) and
              told.get("written", {}).get("status") == [0, 0] and told.get("read back", {}).get("blocks") == [written, history[1]] and
              told.get("read with a key", {}).get("status") == [1, 0xA5], lines)
        check("FeliCa: Polling for the common area gives the PMm and FE00; Request Response, the app's own packet (its answer with the "
              "length byte) and Reset Mode answered; Request Specification Version, which this card does not know, 102; then 200",
              (told.get("polled", {}).get("pmm"), told.get("polled", {}).get("requestData")) == (felica_card["pmm"], "FE00") and
              told.get("mode", {}).get("mode") == 0 and told.get("packet", {}).get("response") == "0F0D0114B3A1C2D3E4F5020003FE00" and
              told.get("reset", {}).get("status") == [0, 0] and told.get("version", {}).get("code") == 102 and lines[-1].get("code") == 200,
              lines)

        present(other, [str(TAGS / "vicinity.json")])
        lines = step(tool, "an ISO 15693 tag", "vicinity", limit=30)
        told = by_event(lines)
        info = {key: told.get("system info", {}).get(key) for key in ("uid", "dsfid", "afi", "blockSize", "blockCount", "icReference")}
        check("ISO 15693: the UID as written, E0 first, with the maker (04) and serial; system information: the UID on the air, DSFID 0, "
              "AFI 0, 28 blocks of 4 bytes, IC reference 1",
              (told.get("vicinity", {}).get("identifier"), told.get("vicinity", {}).get("maker"), told.get("vicinity", {}).get("serial")) ==
              ("E004015012345678", 4, "015012345678") and
              info == dict(uid="78563412500104E0", dsfid=0, afi=0, blockSize=4, blockCount=28, icReference=1), lines)
        check("ISO 15693: blocks read one and four at a time, the type 5 capability container first; one written, read back by a 16-bit "
              "number, locked, then refused with the tag's error 12; the security status of three blocks",
              told.get("block 0", {}).get("data") == iso_label["blocks"][0] and told.get("blocks 0-3", {}).get("data") == iso_label["blocks"][:4] and
              answered(told, "written 20") and told.get("block 20, extended", {}).get("data") == "CAFEF00D" and
              answered(told, "locked 20") and told.get("written 20 again", {}).get("tagError") == 0x12 and
              told.get("security 19-21", {}).get("status") == [0, 1, 0], lines)
        check("ISO 15693: the AFI written, locked and then refused (12), the system information showing it; a block the tag has not (10); "
              "the maker's command A1 answered from the tag's file; Stay Quiet taken as quiet; then 200",
              answered(told, "afi written") and answered(told, "afi locked") and
              told.get("afi written again", {}).get("tagError") == 0x12 and told.get("system info again", {}).get("afi") == 7 and
              told.get("block 200", {}).get("tagError") == 0x10 and told.get("custom A1", {}).get("response") == "C0FFEE" and
              answered(told, "quiet") and lines[-1].get("code") == 200, lines)

        present(other, [str(TAGS / "vicinity.json")])
        lines = step(tool, "an ISO 15693 tag's NDEF", "read")
        status = next((line for line in lines if line.get("event") == "status"), {})
        check("ISO 15693: an NDEF session reads the tag's link, read-write with the capacity of its blocks, then 200",
              (status.get("status"), status.get("capacity")) == (2, ndef_held(iso_label)["capacity"]) and
              [record.get("url") for record in records(lines, "read")] == ["https://example.com/vicinity"] and lines[-1].get("code") == 200,
              lines)

        present(other, [str(TAGS / "vicinity.json")])
        result["iOS11Session"] = step(tool, "iOS 11's NFCISO15693ReaderSession", "old-vicinity")
        tool.stop()

    with open(out / "probe-swift-felica-stderr.txt", "w") as errors:
        tool = Tool(built / "probe-swift", dict(ask_uikit.environment(out / "with-library-swift-felica"), ATTRAPP_NFC=str(other),
                                                 DYLD_INSERT_LIBRARIES=str(built / LIBRARY)), errors)
        present(other, [str(TAGS / "transit.json")])
        lines = step(tool, "a FeliCa card, from Swift", "felica", limit=30)
        told = by_event(lines)
        check("Swift: a FeliCa card given as .feliCa, connect(to:) and connectedTag, its systems, two blocks read, the common area polled, "
              "then 200",
              told.get("tags", {}).get("kinds") == ["feliCa"] and told.get("felica", {}).get("connectedTag") == "feliCa" and
              told.get("system codes", {}).get("codes") == ["0003", "FE00"] and told.get("read", {}).get("blocks") == history and
              told.get("polled", {}).get("requestData") == "FE00" and lines[-1].get("code") == 200, lines)
        present(other, [str(TAGS / "transit.json")])
        lines = step(tool, "a FeliCa card, from Swift with a configuration", "configured-felica FE00", limit=30)
        told = by_event(lines)
        check("Swift with a configuration's system code FE00: the card found by its common area, with that system's own IDm; a service of "
              "the other system refused with status FF A6",
              (told.get("felica", {}).get("idm"), told.get("felica", {}).get("systemCode")) == ("1114B3A1C2D3E4F5", "FE00") and
              told.get("read", {}).get("status") == [0xFF, 0xA6] and lines[-1].get("code") == 200, lines)
        present(other, [str(TAGS / "vicinity.json")])
        lines = step(tool, "an ISO 15693 tag, from Swift", "vicinity", limit=30)
        told = by_event(lines)
        check("Swift: an ISO 15693 tag given as .iso15693, its UID, maker and serial, its system information, four blocks, one written "
              "and read back, a block it has not (10), then 200",
              told.get("tags", {}).get("kinds") == ["iso15693"] and told.get("vicinity", {}).get("identifier") == "E004015012345678" and
              told.get("vicinity", {}).get("maker") == 4 and told.get("system info", {}).get("blocks") == 28 and
              told.get("blocks 0-3", {}).get("data") == iso_label["blocks"][:4] and told.get("block 21", {}).get("data") == "53776966" and
              told.get("vicinity failed", {}).get("tagError") == 0x10 and lines[-1].get("code") == 200, lines)
        tool.stop()

    events = [json.loads(line) for line in (other / "events.ndjson").read_text().splitlines() if line.strip()]
    begun = [event for event in events if event.get("event") == "begun" and event.get("kind") == "tag"]
    check("each FeliCa session polled by FeliCa's bit (16) with the system codes of its configuration, else of the app's Info.plist, "
          "and the card of another system was passed over; each ISO 15693 session by bit 4",
          [(event.get("pollingOption"), event.get("systemCodes")) for event in begun if event.get("pollingOption") == 16] ==
          [(16, ["0003", "88B4", "12FC"]), (16, ["0003", "88B4", "12FC"]), (16, ["FE00"])] and
          [event.get("pollingOption") for event in begun if event.get("pollingOption") != 16] == [4, 4, 4] and
          [tag.get("tag") for event in events if event.get("event") == "passed over" for tag in event.get("tags", [])] == ["elsewhere"],
          dict(begun=begun))
    memory = json.loads((other / "memory.json").read_text())
    check("what the sessions wrote stays with the tags: the FeliCa block by system, service and number; the ISO 15693 blocks, the "
          "blocks locked, the AFI and its lock",
          memory.get(felica_card["identifier"], {}).get("blocks") == {"0003/1009/0": written} and
          {key: memory.get(iso_label["identifier"], {}).get(key) for key in ("blocks", "lockedBlocks", "afi", "afiLocked")} ==
          dict(blocks={"20": "CAFEF00D", "21": "53776966"}, lockedBlocks=[0, 20], afi="07", afiLocked=True), memory)
    shutil.copyfile(other / "events.ndjson", out / "events-felica-iso15693.ndjson")
    result["showFeliCaISO15693"] = show(other)

    # An NTAG: its commands, its password, and its NDEF and pages as one memory.
    third = out / "field-3"
    sticker = tag_from(str(TAGS / "sticker.json"))

    def response(told, event):
        return told.get(event, {}).get("response")

    def tlv_records(pages):
        """The records of the NDEF TLV that these pages begin with, as hex."""
        data = bytes.fromhex(pages or "")
        return records_of(data[2:2 + data[1]].hex()) if len(data) > 2 and data[0] == 0x03 else None

    with open(out / "probe-ntag-stderr.txt", "w") as errors:
        tool = Tool(built / "probe", dict(ask_uikit.environment(out / "with-library-ntag"), ATTRAPP_NFC=str(third),
                                          DYLD_INSERT_LIBRARIES=str(built / LIBRARY)), errors)
        present(third, [str(TAGS / "sticker.json")])
        lines = step(tool, "an NTAG", "ntag", limit=40)
        told = by_event(lines)
        check("NTAG: an NTAG215 as a MIFARE tag of the Ultralight family: its version, its UID's pages with their check bytes and "
              "its capability container, its link's TLV in pages 4 to 15, its signature, and its NFC counter counted once by this "
              "connection's reads",
              told.get("ntag", {}).get("identifier") == sticker["identifier"] and told.get("ntag", {}).get("family") == 2 and
              response(told, "version") == "0004040201001103" and response(told, "page 0") == "".join(sticker["pages"][0:4]) and
              response(told, "pages 4-15") == "".join(sticker["pages"][4:16]) and
              tlv_records(response(told, "pages 4-15")) == [{"url": "https://example.com/sticker"}] and
              response(told, "signature") == sticker["signature"] and response(told, "count") == "2A0000", lines)
        check("NTAG: its pages from 16 on refused without the password (NAK 00), a wrong password refused, the right one answered "
              "with its PACK, then page 20 written (ACK 0A) and read back; the UID's page and a page past the end refused; a command "
              "it does not know not answered (102)",
              [response(told, event) for event in ("write 20 without the password", "a wrong password", "the password", "write 20")] ==
              ["00", "00", "8080", "0A"] and response(told, "page 20") == "DEADBEEF" + "00" * 12 and
              response(told, "write the UID's page") == "00" and response(told, "a page past the end") == "00" and
              told.get("an unknown command", {}).get("code") == 102, lines)
        check("NTAG: its NDEF and its pages are one memory: a link written with writeNDEF is in pages 4 to 15 as its TLV, and a text "
              "written into pages 4 to 7 is what readNDEF reads; then 200",
              answered(told, "ndef written") and
              tlv_records(response(told, "pages 4-15 after")) == [{"url": "https://example.com/written-by-probe"}] and
              [response(told, f"raw page {page}") for page in range(4, 8)] == ["0A"] * 4 and
              (told.get("ndef read", {}).get("records"), told.get("ndef read", {}).get("payload")) == (1, "02656E526177") and
              lines[-1].get("code") == 200, lines)
        tool.stop()
        tool = Tool(built / "probe-swift", dict(ask_uikit.environment(out / "with-library-swift-ntag"), ATTRAPP_NFC=str(third),
                                                DYLD_INSERT_LIBRARIES=str(built / LIBRARY)), errors)
        present(third, [str(TAGS / "sticker.json")])
        lines = step(tool, "an NTAG, from Swift", "ntag", limit=30)
        told = by_event(lines)
        check("Swift: an NTAG given as .miFare of the family .ultralight, its version, page 4 with the text the Objective-C probe "
              "wrote, which readNDEF() reads, and its UID's page refused with 00; then 200",
              told.get("tags", {}).get("kinds") == ["miFare"] and told.get("ntag", {}).get("family") == "ultralight" and
              response(told, "version") == "0004040201001103" and (response(told, "page 4") or "").startswith("030AD101") and
              told.get("ndef read", {}).get("payload") == "02656E526177" and response(told, "write the UID's page") == "00" and
              lines[-1].get("code") == 200, lines)
        tool.stop()
    held = json.loads((third / "memory.json").read_text()).get(sticker["identifier"], {})
    check("what the sessions wrote stays with the NTAG: its pages written as NDEF and one by one, page 20, and its NFC counter at "
          "43, once for each connection that read",
          held.get("pages", {}).get("4") == "030AD101" and held.get("pages", {}).get("20") == "DEADBEEF" and held.get("counter") == 43,
          held)
    shutil.copyfile(third / "events.ndjson", out / "events-ntag.ndjson")
    result["showNTAG"] = show(third)

    # FeliCa's own NDEF: a sticker that holds it as an NFC Forum type 3 tag, read in an NDEF session, then in a tag
    # session as NDEF and as blocks, written each way and read the other, and made read only.
    type3_field, lite = out / "field-type3", tag_from(str(TAGS / "lite.json"))
    ndef_blocks = next(system for system in lite["systems"] if system["code"] == NDEF_SYSTEM)["services"][NDEF_SERVICE]

    def type3_of(blocks):
        """What the attribute information block among BLOCKS says, and the records of the message the blocks hold."""
        held = type3_held(dict(type="felica", systems=[dict(code=NDEF_SYSTEM, services={NDEF_SERVICE: blocks})])) if blocks else None
        return held and dict(locked=held["locked"], records=[{key: value for key, value in record.items() if key in ("url", "text")}
                                                              for record in decode(bytes.fromhex(held["message"]))])

    def kept(records):
        return [{key: value for key, value in record.items() if key in ("url", "text")} for record in records or []]

    present(type3_field, [str(TAGS / "lite.json")])
    with open(out / "type3-stderr.txt", "w") as errors:
        tool = Tool(built / "probe", dict(ask_uikit.environment(out / "with-library-type3"), ATTRAPP_NFC=str(type3_field),
                                          DYLD_INSERT_LIBRARIES=str(built / LIBRARY)), errors)
        lines = step(tool, "an NDEF session, a type 3 tag near", "messages")
        check("an NDEF session reads the FeliCa sticker's link and text from its system 12FC's blocks, then 204",
              [kept(message) for line in lines if line.get("event") == "messages" for message in line.get("messages", [])] ==
              [[{"url": "https://example.com/lite"}, {"text": "Type 3"}]] and lines and lines[-1].get("code") == 204, lines)
        present(type3_field, [str(TAGS / "lite.json")])
        lines = step(tool, "a tag session, a type 3 tag", "type3", limit=30)
        told = by_event(lines)
        check("type 3: the sticker found by the system 12FC, read-write with 13 blocks of room (208 bytes), its link and text read as "
              "NDEF, and its attribute information block and first blocks read through 000B as the field holds them",
              (told.get("felica", {}).get("idm"), told.get("felica", {}).get("systemCode")) == (lite["identifier"], NDEF_SYSTEM) and
              (told.get("status", {}).get("status"), told.get("status", {}).get("capacity")) == (2, 208) and
              kept(told.get("ndef read", {}).get("records")) == [{"url": "https://example.com/lite"}, {"text": "Type 3"}] and
              (told.get("blocks 0-3", {}).get("status"), told.get("blocks 0-3", {}).get("blocks")) == ([0, 0], ndef_blocks[:4]), lines)
        check("type 3: a link written with writeNDEF is in the blocks, its length in the attribute information block; a text written "
              "into blocks 1 and 0 through 0009 is what readNDEF reads",
              answered(told, "ndef written") and
              type3_of((told.get("blocks 0-3 after") or {}).get("blocks")) == dict(locked=False, records=[{"url": "https://example.com/written-by-the-probe"}])
              and (told.get("blocks 0-3 after") or {}).get("blocks", [""])[0][22:28] == "000025"
              and [told.get(f"raw block {number}", {}).get("status") for number in (1, 0)] == [[0, 0], [0, 0]] and
              kept(told.get("ndef read raw", {}).get("records")) == [{"text": "Raw"}], lines)
        check("type 3: made read only, its attribute information block says so (00) and it is read only; writeNDEF refused with "
              "NFCError 400, the text still there; 000B refuses a write (01 A5); then 200",
              answered(told, "locked") and (told.get("status locked", {}).get("status"), told.get("status locked", {}).get("capacity")) == (3, 208)
              and told.get("ndef written locked", {}).get("code") == 400 and
              type3_of((told.get("blocks 0-3 locked") or {}).get("blocks")) == dict(locked=True, records=[{"text": "Raw"}]) and
              told.get("written through 000B", {}).get("status") == [1, 0xA5] and lines and lines[-1].get("code") == 200, lines)
        tool.stop()
    held = json.loads((type3_field / "memory.json").read_text()).get(lite["identifier"], {}).get("blocks", {})
    check("what the sessions wrote stays with the sticker, by its system 12FC, the service 0009 and the block, written as NDEF or "
          "through either service", sorted(held) == [f"{NDEF_SYSTEM}/{NDEF_SERVICE}/{number}" for number in range(4)] and
          type3_of([held.get(f"{NDEF_SYSTEM}/{NDEF_SERVICE}/{number}", block) for number, block in enumerate(ndef_blocks)]) ==
          dict(locked=True, records=[{"text": "Raw"}]), held)
    result["showType3"] = show(type3_field)
    shutil.copyfile(type3_field / "events.ndjson", out / "events-type3.ndjson")

    # The entitlement, as a phone's nfcd asks for it: a build whose entitlements name NDEF alone is refused a tag session
    # with NFCError 2 and has its NDEF session; a build with no entitlements at all, as one built with signing off, has
    # its tag session.
    fourth = out / "field-entitlement"
    present(fourth, [str(TAGS / "poster.json")])
    events_of = lambda home: [json.loads(line) for line in (home / "events.ndjson").read_text().splitlines() if line.startswith("{")]
    with open(out / "entitlement-stderr.txt", "w") as errors:
        tool = Tool(built / "probe-ndef", dict(ask_uikit.environment(out / "with-library-ndef"), ATTRAPP_NFC=str(fourth),
                                               DYLD_INSERT_LIBRARIES=str(built / LIBRARY)), errors)
        refused = step(tool, "a tag session, NDEF alone entitled", "card")
        check("NDEF alone entitled: a tag session is refused, never active, its delegate told NFCError 2, Missing required entitlement",
              refused and not any(line.get("event") == "active" for line in refused) and refused[-1].get("code") == 2
              and "entitlement" in (refused[-1].get("description") or refused[-1].get("error") or json.dumps(refused[-1])), refused)
        lines = step(tool, "an NDEF session, NDEF alone entitled", "messages", limit=15)
        check("and its NDEF session reads the poster", any(line.get("event") == "active" for line in lines) and lines and lines[-1].get("code") == 204,
              lines)
        tool.stop()
        fifth = out / "field-unsigned"                # nothing near, so that the session waits until the tool cancels it
        remove(fifth)
        tool = Tool(built / "probe-unsigned", dict(ask_uikit.environment(out / "with-library-unsigned"), ATTRAPP_NFC=str(fifth),
                                                   DYLD_INSERT_LIBRARIES=str(built / LIBRARY)), errors)
        lines = step(tool, "a tag session, no entitlements in the build", "card", during=lambda: tool.send("cancel"))
        check("no entitlements in the build: its tag session begins, and the library writes down that the build has none",
              any(line.get("event") == "active" for line in lines) and lines and lines[-1].get("code") == 200
              and any(event.get("event") == "begun" and event.get("entitlement") == "none in the build" for event in events_of(fifth)), lines)
        tool.stop()
    shutil.copyfile(fourth / "events.ndjson", out / "events-entitlement.ndjson")
    shutil.copyfile(fifth / "events.ndjson", out / "events-unsigned.ndjson")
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
