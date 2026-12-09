import Darwin
import MachO
import notify
import OSLog
import SQLite3
import SwiftUI

// How much room an app is told it has, and what saving gets when there is none, written as any app asks: statfs, the
// file manager's file-system attributes and the four volume keys of a URL, for the app's Documents folder; then a file
// written with write(2), the same with Data.write and with NSData's atomic write (Objective-C's way, which fails
// differently), a row in SQLite and a download with URLSession, each of a size given
// as the launch argument -write (1 MB if none) and each removed again. -download names what to download; without it
// there is no download. Everything is shown, written to the log, and written as JSON to -report if that is given (a
// journey puts it outside the app's container, which may be full) or else to Documents/room.json. A notification
// posted in the device with notifyutil, dev.scratch.simulacrum.room.again, does it all again without a tap.
@main
struct RoomApp: App {
    @StateObject private var room = Room()

    var body: some Scene {
        WindowGroup {
            ContentView(room: room)
        }
    }
}

@MainActor
final class Room: ObservableObject {
    private let log = Logger(subsystem: "dev.scratch.simulacrum.room", category: "room")
    private let defaults = UserDefaults.standard
    private var round = 0
    private var again: Int32 = 0
    private var report = [String: Any]()

    @Published var statfsLine = "statfs: …"
    @Published var attributes = "attributes: …"
    @Published var available = "available: …"
    @Published var important = "important: …"
    @Published var opportunistic = "opportunistic: …"
    @Published var total = "total: …"
    @Published var posix = "write(2): …"
    @Published var data = "Data.write: …"
    @Published var nsdata = "NSData atomic: …"
    @Published var sqlite = "SQLite: …"
    @Published var download = "download: …"

    init() {
        notify_register_dispatch("dev.scratch.simulacrum.room.again", &again, DispatchQueue.main) { [weak self] _ in
            Task { @MainActor in await self?.everything(because: "notified") }
        }
        Task { await everything(because: "launch") }
    }

    var size: Int { max(defaults.integer(forKey: "write"), 0) == 0 ? 1 << 20 : defaults.integer(forKey: "write") }
    private var folder: URL { FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0] }

    func everything(because reason: String) async {
        round += 1
        report = ["after": reason, "round": round, "home": NSHomeDirectory(), "size": size]
        read()
        await write()
    }

    // The room, as each API tells it.
    func read() {
        let path = folder.path
        var stats = statfs()
        if statfs(path, &stats) == 0 {
            let free = Int64(stats.f_bavail) * Int64(stats.f_bsize)
            let size = Int64(stats.f_blocks) * Int64(stats.f_bsize)
            let type = withUnsafeBytes(of: stats.f_fstypename) { String(cString: $0.bindMemory(to: CChar.self).baseAddress!) }
            statfsLine = "statfs: \(free) of \(size), \(type)"
            report["statfs"] = ["free": free, "size": size, "type": type, "blockSize": Int64(stats.f_bsize)]
        } else {
            statfsLine = "statfs: errno \(errno)"
            report["statfs"] = ["errno": errno]
        }
        do {
            let found = try FileManager.default.attributesOfFileSystem(forPath: path)
            let free = (found[.systemFreeSize] as? NSNumber)?.int64Value ?? -1
            let size = (found[.systemSize] as? NSNumber)?.int64Value ?? -1
            attributes = "attributes: \(free) of \(size)"
            report["attributes"] = ["systemFreeSize": free, "systemSize": size]
        } catch {
            attributes = "attributes: \(said(error))"
            report["attributes"] = ["error": said(error)]
        }
        var keys = [String: Any]()
        func ask(_ key: URLResourceKey, _ name: String, _ value: (URLResourceValues) -> Int64?) -> String {
            var url = folder
            url.removeAllCachedResourceValues()
            let began = Date()
            do {
                let number = value(try url.resourceValues(forKeys: [key]))
                keys[name] = ["value": number.map { $0 as Any } ?? NSNull(), "seconds": -began.timeIntervalSinceNow]
                return number.map { "\(name): \($0)" } ?? "\(name): none"
            } catch {
                keys[name] = ["error": said(error), "seconds": -began.timeIntervalSinceNow]
                return "\(name): \(said(error))"
            }
        }
        available = ask(.volumeAvailableCapacityKey, "available") { $0.volumeAvailableCapacity.map(Int64.init) }
        important = ask(.volumeAvailableCapacityForImportantUsageKey, "important") { $0.volumeAvailableCapacityForImportantUsage }
        opportunistic = ask(.volumeAvailableCapacityForOpportunisticUsageKey, "opportunistic") { $0.volumeAvailableCapacityForOpportunisticUsage }
        total = ask(.volumeTotalCapacityKey, "total") { $0.volumeTotalCapacity.map(Int64.init) }
        report["keys"] = keys
        // Whether asking for the two usage keys brought in CacheDelete, the framework that would ask its daemon: for the
        // journey's record only.
        report["cacheDeleteLoaded"] = (0..<_dyld_image_count()).contains { String(cString: _dyld_get_image_name($0)).contains("/CacheDelete.framework/") }
        log.notice("room after \(self.report["after"] as? String ?? "", privacy: .public): \(self.statfsLine, privacy: .public); \(self.attributes, privacy: .public); \(self.available, privacy: .public); \(self.important, privacy: .public); \(self.opportunistic, privacy: .public); \(self.total, privacy: .public)")
    }

    // Saving, four ways, each of `size` bytes and each removed again.
    func write() async {
        let size = self.size
        let label = size % (1 << 20) == 0 ? "\(size >> 20) MB" : "\(size) B"
        posix = "write(2) \(label): " + writePosix(size)
        data = "Data.write \(label): " + writeData(size)
        nsdata = "NSData atomic \(label): " + writeNSData(size)
        sqlite = "SQLite \(label): " + writeSQLite(size)
        if let address = defaults.string(forKey: "download"), let url = URL(string: address) {
            download = "download: …"
            download = "download: " + (await downloadFile(url))
        } else {
            download = "download: not asked"
        }
        report["writes"] = ["posix": posix, "data": data, "nsdata": nsdata, "sqlite": sqlite, "download": download]
        log.notice("room wrote: \(self.posix, privacy: .public); \(self.data, privacy: .public); \(self.nsdata, privacy: .public); \(self.sqlite, privacy: .public); \(self.download, privacy: .public)")
        save()
    }

    private func writePosix(_ size: Int) -> String {
        let path = folder.appendingPathComponent("room-posix.bin").path
        defer { unlink(path) }
        let descriptor = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0o644)
        if descriptor < 0 {
            return "open: \(posixName(errno))"
        }
        let chunk = [UInt8](repeating: 7, count: 1 << 16)
        var written = 0
        var failure: Int32 = 0
        while written < size {
            let count = chunk.withUnsafeBytes { Darwin.write(descriptor, $0.baseAddress, min($0.count, size - written)) }
            if count < 0 {
                failure = errno
                break
            }
            written += count
        }
        let synced = fsync(descriptor) == 0 ? 0 : errno
        close(descriptor)
        if failure != 0 {
            return "\(posixName(failure)) after \(written)"
        }
        return synced == 0 ? "ok" : "fsync: \(posixName(synced))"
    }

    private func writeData(_ size: Int) -> String {
        let url = folder.appendingPathComponent("room-data.bin")
        defer { try? FileManager.default.removeItem(at: url) }
        do {
            try Data(count: size).write(to: url, options: .atomic)
            return "ok"
        } catch {
            return said(error)
        }
    }

    private func writeNSData(_ size: Int) -> String {
        let url = folder.appendingPathComponent("room-nsdata.bin")
        defer { try? FileManager.default.removeItem(at: url) }
        do {
            try (Data(count: size) as NSData).write(to: url, options: .atomic)
            return "ok"
        } catch {
            return said(error)
        }
    }

    private func writeSQLite(_ size: Int) -> String {
        let path = folder.appendingPathComponent("room.sqlite").path
        defer {
            for suffix in ["", "-journal", "-wal", "-shm"] {
                unlink(path + suffix)
            }
        }
        var database: OpaquePointer?
        var statement: OpaquePointer?
        var code = sqlite3_open(path, &database)
        if code == SQLITE_OK {
            code = sqlite3_exec(database, "CREATE TABLE IF NOT EXISTS t (b BLOB)", nil, nil, nil)
        }
        if code == SQLITE_OK {
            code = sqlite3_prepare_v2(database, "INSERT INTO t VALUES (zeroblob(?))", -1, &statement, nil)
        }
        if code == SQLITE_OK {
            sqlite3_bind_int64(statement, 1, Int64(size))
            code = sqlite3_step(statement)
            if code == SQLITE_DONE {
                code = SQLITE_OK
            }
        }
        sqlite3_finalize(statement)
        sqlite3_close(database)
        return code == SQLITE_OK ? "ok" : "\(String(cString: sqlite3_errstr(code))) (\(code))"
    }

    private func downloadFile(_ url: URL) async -> String {
        let target = folder.appendingPathComponent("room-download.bin")
        defer { try? FileManager.default.removeItem(at: target) }
        do {
            let (temporary, response) = try await URLSession.shared.download(from: url)
            try? FileManager.default.removeItem(at: target)
            try FileManager.default.moveItem(at: temporary, to: target)
            let length = (try? FileManager.default.attributesOfItem(atPath: target.path)[.size] as? NSNumber)?.intValue ?? -1
            return "\((response as? HTTPURLResponse)?.statusCode ?? 0), \(length) bytes"
        } catch {
            return said(error)
        }
    }

    private func save() {
        var whole = report
        whole["lines"] = lines
        guard let data = try? JSONSerialization.data(withJSONObject: whole, options: [.sortedKeys]) else {
            return
        }
        let target = defaults.string(forKey: "report").map(URL.init(fileURLWithPath:)) ?? folder.appendingPathComponent("room.json")
        do {
            try data.write(to: target, options: .atomic)
        } catch {
            log.error("room could not save its report: \(self.said(error), privacy: .public)")
        }
    }

    var lines: [String] {
        [statfsLine, attributes, available, important, opportunistic, total, posix, data, nsdata, sqlite, download]
    }

    private func posixName(_ code: Int32) -> String {
        "\(String(cString: strerror(code))) (\(code))"
    }

    private func said(_ error: Error) -> String {
        let error = error as NSError
        let under = (error.userInfo[NSUnderlyingErrorKey] as? NSError).map { ", \($0.domain) \($0.code)" } ?? ""
        return "\(error.domain) \(error.code)\(under)"
    }
}

struct ContentView: View {
    @ObservedObject var room: Room

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                Text("Room").font(.largeTitle.bold())
                Group {
                    Text(room.statfsLine).accessibilityIdentifier("statfs")
                    Text(room.attributes).accessibilityIdentifier("attributes")
                    Text(room.available).accessibilityIdentifier("available")
                    Text(room.important).accessibilityIdentifier("important")
                    Text(room.opportunistic).accessibilityIdentifier("opportunistic")
                    Text(room.total).accessibilityIdentifier("total")
                }
                Divider()
                Group {
                    Text(room.posix).accessibilityIdentifier("posix")
                    Text(room.data).accessibilityIdentifier("data")
                    Text(room.nsdata).accessibilityIdentifier("nsdata")
                    Text(room.sqlite).accessibilityIdentifier("sqlite")
                    Text(room.download).accessibilityIdentifier("download")
                }
                HStack(spacing: 16) {
                    Button("Read") { room.read() }.accessibilityIdentifier("read")
                    Button("Write") { Task { await room.everything(because: "tapped") } }.accessibilityIdentifier("write")
                }
                .buttonStyle(.borderedProminent)
                .padding(.top, 8)
            }
            .font(.callout.monospacedDigit())
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(20)
        }
    }
}
