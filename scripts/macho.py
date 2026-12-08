"""Small, bounded Mach-O reader for unencrypted arm64 Simulator development builds."""
import hashlib
import struct

ARM64 = 0x100000C
DYLIB_COMMANDS = {0xC, 0x80000018, 0x8000001F, 0x80000023}


class UnsupportedBinary(ValueError):
    pass


def is_macho(data):
    return data[:4] in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf", b"\xce\xfa\xed\xfe")


def arm64_slice(data):
    if data[:4] in (b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"):
        wide = data[:4] == b"\xca\xfe\xba\xbf"
        if len(data) < 8:
            raise UnsupportedBinary("Truncated universal header")
        count = struct.unpack_from(">I", data, 4)[0]
        stride = 32 if wide else 20
        if not 0 < count <= 64 or 8 + count * stride > len(data):
            raise UnsupportedBinary("Invalid universal architecture table")
        for index in range(count):
            offset = 8 + index * stride
            cpu, subtype = struct.unpack_from(">II", data, offset)
            start, size = struct.unpack_from(">QQ" if wide else ">II", data, offset + 8)
            if start < 8 + count * stride or start + size > len(data):
                raise UnsupportedBinary("Universal slice outside file")
            if cpu == ARM64 and subtype & 0xFFFFFF == 0:
                return data[start:start + size]
        raise UnsupportedBinary("No plain arm64 slice; x86-only and arm64e builds are unsupported")
    return data


def inspect(data, allowed_platforms=(7, 6)):
    data = arm64_slice(data)
    if len(data) < 32 or data[:4] != b"\xcf\xfa\xed\xfe":
        raise UnsupportedBinary("Expected a 64-bit Mach-O executable or library")
    _, cpu, subtype, filetype, count, command_bytes, _, _ = struct.unpack_from("<8I", data)
    if cpu != ARM64 or subtype & 0xFFFFFF != 0 or filetype not in (2, 6, 8):
        raise UnsupportedBinary("Only plain arm64 executables, dylibs and loadable bundles are supported")
    end = 32 + command_bytes
    if end > len(data) or count > command_bytes // 8:
        raise UnsupportedBinary("Invalid load-command bounds")
    result = dict(platforms=[], platformOffsets=[], dependencies=[], rpaths=[], sections={}, filetype=filetype)
    cursor = 32
    for _ in range(count):
        if cursor + 8 > end:
            raise UnsupportedBinary("Truncated load command")
        command, size = struct.unpack_from("<II", data, cursor)
        if size < 8 or size % 8 or cursor + size > end:
            raise UnsupportedBinary("Invalid load-command size")
        if command == 0x32:
            if size < 24 or 24 + struct.unpack_from("<I", data, cursor + 20)[0] * 8 > size:
                raise UnsupportedBinary("Truncated build-version command")
            result["platforms"].append(struct.unpack_from("<I", data, cursor + 8)[0])
            result["platformOffsets"].append(cursor + 8)
        elif command in (0x21, 0x2C):
            if size < 20 or struct.unpack_from("<I", data, cursor + 16)[0]:
                raise UnsupportedBinary("Encrypted binaries cannot be converted")
        elif command in DYLIB_COMMANDS | {0x8000001C, 0xD}:
            header_size = 12 if command == 0x8000001C else 24
            if size < header_size:
                raise UnsupportedBinary("Truncated dependency command")
            start = struct.unpack_from("<I", data, cursor + 8)[0]
            if start < header_size or start >= size or b"\0" not in data[cursor + start:cursor + size]:
                raise UnsupportedBinary("Invalid dependency string")
            name = data[cursor + start:cursor + size].split(b"\0", 1)[0].decode()
            if command == 0x8000001C:
                result["rpaths"].append(name)
            elif command != 0xD:
                result["dependencies"].append(name)
        elif command == 0x19:
            if size < 72:
                raise UnsupportedBinary("Truncated segment")
            sections = struct.unpack_from("<I", data, cursor + 64)[0]
            if 72 + sections * 80 > size:
                raise UnsupportedBinary("Truncated section table")
            for index in range(sections):
                section = cursor + 72 + index * 80
                name = data[section:section + 16].split(b"\0", 1)[0].decode()
                segment = data[section + 16:section + 32].split(b"\0", 1)[0].decode()
                length = struct.unpack_from("<Q", data, section + 40)[0]
                start = struct.unpack_from("<I", data, section + 48)[0]
                kind = struct.unpack_from("<I", data, section + 64)[0] & 0xFF
                if kind in (1, 0xC, 0x12):
                    continue  # Zero-fill sections have no file bytes.
                if start + length > len(data):
                    raise UnsupportedBinary("Section outside file")
                result["sections"][segment + "/" + name] = hashlib.sha256(data[start:start + length]).hexdigest()
        cursor += size
    if cursor != end or len(result["platforms"]) != 1 or result["platforms"][0] not in allowed_platforms:
        raise UnsupportedBinary(f"Requires LC_BUILD_VERSION for platform(s) {allowed_platforms}; found {result['platforms']}")
    return result


def retarget(data):
    data = bytearray(arm64_slice(data))
    metadata = inspect(data)
    for offset in metadata["platformOffsets"]:
        struct.pack_into("<I", data, offset, 6)
    return data
