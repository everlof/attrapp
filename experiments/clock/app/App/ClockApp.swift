import Darwin
import Dispatch
import notify
import OSLog
import QuartzCore
import SwiftUI
import UIKit

// What an app is told of the time, written as any app asks: the date and time in the system time zone, the day, the
// time zone and its offset, and the four notifications iOS posts when the time changes, counted. It also reads every
// clock it can, the wall clock's and the monotonic ones, times three timers set by the wall clock, and fetches a page
// over https when it is given one (-fetch URL), at launch and each time a journey posts dev.scratch.simulacrum.clock.fetch
// in the device. All of it goes into
// the labels that the UI test reads, and into Documents/clock.json, which clock_device.py reads from the Mac.
@main
struct ClockApp: App {
    @UIApplicationDelegateAdaptor(Delegate.self) private var delegate
    @StateObject private var clock = Watch.shared

    var body: some Scene {
        WindowGroup {
            ContentView(clock: clock)
        }
    }
}

final class Delegate: NSObject, UIApplicationDelegate {
    func applicationSignificantTimeChange(_ application: UIApplication) {
        Watch.shared.heard(Notification.Name("delegate"))
    }
}

final class Watch: ObservableObject {
    static let shared = Watch()

    private let log = Logger(subsystem: "dev.scratch.simulacrum.clock", category: "clock")
    private var counts = [String: Int]()
    private let launched = Date()
    private let launchedUptime = ProcessInfo.processInfo.systemUptime
    private var ticker: Timer?
    private var timerResults = [String: Double]()
    private var fetches = 0
    private var again: Int32 = 0
    var timelineDate: Date?

    @Published var date = "date: …"
    @Published var day = "day: …"
    @Published var zone = "zone: …"
    @Published var told = "told: …"
    @Published var uptime = "uptime: …"
    @Published var fetch = "fetch: none asked"
    @Published var timers = "timers: …"

    private static let names: [(String, Notification.Name)] = [
        ("significant", UIApplication.significantTimeChangeNotification), ("day", .NSCalendarDayChanged),
        ("clock", .NSSystemClockDidChange), ("zone", .NSSystemTimeZoneDidChange)]

    private init() {
        for (_, name) in Self.names {
            NotificationCenter.default.addObserver(forName: name, object: nil, queue: .main) { [weak self] note in self?.heard(note.name) }
        }
        ticker = Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] _ in self?.read(because: "tick") }
        startTimers()
        fetchIfAsked()
        notify_register_dispatch("dev.scratch.simulacrum.clock.fetch", &again, DispatchQueue.main) { [weak self] _ in self?.fetchIfAsked() }
        read(because: "launch")
    }

    func heard(_ name: Notification.Name) {
        let key = Self.names.first { $0.1 == name }?.0 ?? name.rawValue
        counts[key, default: 0] += 1
        read(because: key)
    }

    // Three timers set by the wall clock, each for three seconds from now as the wall clock tells it; how long each took
    // by the monotonic clock. Each is given an absolute time on the wall clock: libdispatch's, from a Date; RunLoop's
    // Timer, from a Date; and POSIX's pthread_cond_timedwait, from gettimeofday, as C code waits.
    private func startTimers() {
        let start = ContinuousClock.now
        func done(_ name: String) {
            let took = start.duration(to: .now).components
            timerResults[name] = ((Double(took.seconds) + Double(took.attoseconds) / 1e18) * 10).rounded() / 10
            read(because: "timer \(name)")
        }
        let then = Date().addingTimeInterval(3).timeIntervalSince1970
        let wall = timespec(tv_sec: Int(then), tv_nsec: Int((then - then.rounded(.down)) * 1e9))
        DispatchQueue.main.asyncAfter(wallDeadline: DispatchWallTime(timespec: wall)) { done("wall") }
        RunLoop.main.add(Timer(fire: Date().addingTimeInterval(3), interval: 0, repeats: false) { _ in done("date") }, forMode: .common)
        Thread.detachNewThread {
            let mutex = UnsafeMutablePointer<pthread_mutex_t>.allocate(capacity: 1)
            let condition = UnsafeMutablePointer<pthread_cond_t>.allocate(capacity: 1)
            pthread_mutex_init(mutex, nil)
            pthread_cond_init(condition, nil)
            var now = timeval()
            gettimeofday(&now, nil)
            var deadline = timespec(tv_sec: now.tv_sec + 3, tv_nsec: Int(now.tv_usec) * 1000)
            pthread_mutex_lock(mutex)
            _ = pthread_cond_timedwait(condition, mutex, &deadline)
            pthread_mutex_unlock(mutex)
            DispatchQueue.main.async { done("condition") }
        }
    }

    private func fetchIfAsked() {
        guard let text = UserDefaults.standard.string(forKey: "fetch"), let url = URL(string: text) else { return }
        fetches += 1
        let round = fetches, start = ContinuousClock.now
        URLSession(configuration: .ephemeral).dataTask(with: url) { [weak self] _, response, error in
            let took = start.duration(to: .now).components.seconds
            let said: String
            if let error = error as NSError? {
                said = "fetch \(round): error \(error.code) \(error.localizedDescription)"
            } else {
                said = "fetch \(round): \((response as? HTTPURLResponse)?.statusCode ?? 0) in \(took) s"
            }
            DispatchQueue.main.async {
                self?.fetch = said
                self?.read(because: "fetch")
            }
        }.resume()
    }

    func format(_ date: Date) -> String {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = TimeZone.current
        formatter.dateFormat = "yyyy-MM-dd HH:mm:ss"
        return formatter.string(from: date)
    }

    private static func seconds(_ spec: timespec) -> Double {
        Double(spec.tv_sec) + Double(spec.tv_nsec) / 1e9
    }

    private static func seconds(_ duration: Duration) -> Double {
        Double(duration.components.seconds) + Double(duration.components.attoseconds) / 1e18
    }

    // Every clock the app can read, as Unix seconds for the wall clock's and seconds since boot for the others.
    private func readers() -> [String: Double] {
        var value = timeval()
        gettimeofday(&value, nil)
        var real = timespec(), monotonic = timespec(), raw = timespec(), uptime = timespec()
        clock_gettime(CLOCK_REALTIME, &real)
        clock_gettime(CLOCK_MONOTONIC, &monotonic)
        clock_gettime(CLOCK_MONOTONIC_RAW, &raw)
        clock_gettime(CLOCK_UPTIME_RAW, &uptime)
        var base = mach_timebase_info_data_t()
        mach_timebase_info(&base)
        var found: [String: Double] = [
            "Date()": Date().timeIntervalSince1970,
            "Date.now": Date.now.timeIntervalSince1970,
            "NSDate()": NSDate().timeIntervalSince1970,
            "CFAbsoluteTimeGetCurrent": CFAbsoluteTimeGetCurrent() + kCFAbsoluteTimeIntervalSince1970,
            "gettimeofday": Double(value.tv_sec) + Double(value.tv_usec) / 1e6,
            "time": Double(time(nil)),
            "clock_gettime(REALTIME)": Self.seconds(real),
            "clock_gettime_nsec_np(REALTIME)": Double(clock_gettime_nsec_np(CLOCK_REALTIME)) / 1e9,
            "systemUptime": ProcessInfo.processInfo.systemUptime,
            "CACurrentMediaTime": CACurrentMediaTime(),
            "mach_absolute_time": Double(mach_absolute_time()) * Double(base.numer) / Double(base.denom) / 1e9,
            "clock_gettime(MONOTONIC)": Self.seconds(monotonic),
            "clock_gettime(MONOTONIC_RAW)": Self.seconds(raw),
            "clock_gettime(UPTIME_RAW)": Self.seconds(uptime),
            "ContinuousClock": Self.seconds(unsafeBitCast(ContinuousClock.now, to: Duration.self)),
            "SuspendingClock": Self.seconds(unsafeBitCast(SuspendingClock.now, to: Duration.self)),
        ]
        if let timelineDate {
            found["TimelineView"] = timelineDate.timeIntervalSince1970
        }
        return found
    }

    func read(because reason: String) {
        let now = Date()
        let current = TimeZone.current
        let offset = current.secondsFromGMT(for: now)
        let sign = offset < 0 ? "-" : "+"
        let dayFormatter = DateFormatter()
        dayFormatter.locale = Locale(identifier: "en_US_POSIX")
        dayFormatter.timeZone = current
        dayFormatter.dateFormat = "EEEE"
        date = format(now)
        day = dayFormatter.string(from: now)
        zone = "\(current.identifier) \(current.abbreviation(for: now) ?? "?") \(sign)\(String(format: "%02d:%02d", abs(offset) / 3600, abs(offset) % 3600 / 60))"
            + (current.isDaylightSavingTime(for: now) ? " summer" : "")
        told = "told: " + ["significant", "day", "clock", "zone", "delegate"].map { "\($0) \(counts[$0, default: 0])" }.joined(separator: ", ")
        let up = ProcessInfo.processInfo.systemUptime - launchedUptime
        uptime = String(format: "uptime: %.0f s since launch; the date says %.0f s", up, now.timeIntervalSince(launched))
        timers = "timers: " + ["wall", "date", "condition"].map { "\($0) \(timerResults[$0].map { String($0) } ?? "…") s" }.joined(separator: ", ")
        if reason != "tick" {
            log.notice("clock after \(reason, privacy: .public): \(self.date, privacy: .public) \(self.day, privacy: .public) \(self.zone, privacy: .public); \(self.told, privacy: .public); \(self.fetch, privacy: .public)")
        }
        // The same, where clock_device.py reads it from the Mac without asking the log.
        let written: [String: Any] = [
            "date": date, "day": day, "zone": zone, "told": told, "uptime": uptime, "fetch": fetch, "timers": timers,
            "counts": counts, "timerSeconds": timerResults, "after": reason, "readers": readers(),
            "timeZone": ["identifier": current.identifier, "abbreviation": current.abbreviation(for: now) ?? "",
                         "secondsFromGMT": offset, "summer": current.isDaylightSavingTime(for: now)],
            "environmentTZ": ProcessInfo.processInfo.environment["TZ"] ?? "",
            "launched": launched.timeIntervalSince1970,
        ]
        if let data = try? JSONSerialization.data(withJSONObject: written, options: [.sortedKeys]),
           let folder = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first {
            try? data.write(to: folder.appendingPathComponent("clock.json"), options: .atomic)
        }
    }
}

struct ContentView: View {
    @ObservedObject var clock: Watch

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Clock").font(.largeTitle.bold())
            Text(clock.date).font(.title2.monospacedDigit()).accessibilityIdentifier("date")
            Text(clock.day).accessibilityIdentifier("day")
            Text(clock.zone).accessibilityIdentifier("zone")
            TimelineView(.periodic(from: .now, by: 1)) { context in
                Text("timeline: " + clock.format(context.date))
                    .accessibilityIdentifier("timeline")
                    .onChange(of: context.date, initial: true) { _, date in clock.timelineDate = date }
            }
            Text(clock.told).accessibilityIdentifier("told")
            Text(clock.uptime).accessibilityIdentifier("uptime")
            Text(clock.timers).accessibilityIdentifier("timers")
            Text(clock.fetch).accessibilityIdentifier("fetch")
            Spacer()
        }
        .font(.body.monospacedDigit())
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(24)
    }
}
