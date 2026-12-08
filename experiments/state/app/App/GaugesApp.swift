import OSLog
import SwiftUI
import UIKit

// What an app is told of the phone's state, written as any app asks: UIDevice's battery with monitoring on,
// ProcessInfo's Low Power Mode and thermal state, and UIApplication's memory warnings. Each line shows the value the
// getter gives and how many notifications of it came; each change is also in the log, for state_device.py.
@main
struct GaugesApp: App {
    @StateObject private var gauges = Gauges()

    var body: some Scene {
        WindowGroup {
            ContentView(gauges: gauges)
        }
    }
}

final class Gauges: ObservableObject {
    private let log = Logger(subsystem: "dev.scratch.simulacrum.gauges", category: "state")
    private var told = [String: Int]()

    @Published var battery = "battery: …"
    @Published var lowPower = "low power: …"
    @Published var thermal = "thermal: …"
    @Published var memory = "memory warnings: 0"

    init() {
        UIDevice.current.isBatteryMonitoringEnabled = true
        let center = NotificationCenter.default
        for name in [UIDevice.batteryLevelDidChangeNotification, UIDevice.batteryStateDidChangeNotification,
                     Notification.Name.NSProcessInfoPowerStateDidChange, ProcessInfo.thermalStateDidChangeNotification,
                     UIApplication.didReceiveMemoryWarningNotification] {
            center.addObserver(forName: name, object: nil, queue: .main) { [weak self] note in self?.heard(note.name) }
        }
        read(because: "launch")
    }

    private func heard(_ name: Notification.Name) {
        told[name.rawValue, default: 0] += 1
        read(because: name.rawValue)
    }

    private func count(_ name: Notification.Name) -> Int {
        told[name.rawValue, default: 0]
    }

    private func read(because reason: String) {
        let device = UIDevice.current
        let level = device.batteryLevel < 0 ? "unknown" : "\(Int((device.batteryLevel * 100).rounded()))%"
        let state = ["unknown", "unplugged", "charging", "full"][device.batteryState.rawValue]
        let told = count(UIDevice.batteryLevelDidChangeNotification) + count(UIDevice.batteryStateDidChangeNotification)
        battery = "battery: \(level) \(state), told \(told)"
        lowPower = "low power: \(ProcessInfo.processInfo.isLowPowerModeEnabled ? "on" : "off"), told \(count(Notification.Name.NSProcessInfoPowerStateDidChange))"
        let heat = ["nominal", "fair", "serious", "critical"][ProcessInfo.processInfo.thermalState.rawValue]
        thermal = "thermal: \(heat), told \(count(ProcessInfo.thermalStateDidChangeNotification))"
        memory = "memory warnings: \(count(UIApplication.didReceiveMemoryWarningNotification))"
        log.notice("gauges after \(reason, privacy: .public): \(self.battery, privacy: .public); \(self.lowPower, privacy: .public); \(self.thermal, privacy: .public); \(self.memory, privacy: .public)")
        // The same, where state_device.py reads it from the Mac without asking the log.
        let now = ["battery": battery, "lowPower": lowPower, "thermal": thermal, "memory": memory, "after": reason]
        if let data = try? JSONSerialization.data(withJSONObject: now, options: [.sortedKeys]),
           let folder = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first {
            try? data.write(to: folder.appendingPathComponent("gauges.json"), options: .atomic)
        }
    }
}

struct ContentView: View {
    @ObservedObject var gauges: Gauges

    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            Text("Gauges").font(.largeTitle.bold())
            Text(gauges.battery).accessibilityIdentifier("battery")
            Text(gauges.lowPower).accessibilityIdentifier("lowPower")
            Text(gauges.thermal).accessibilityIdentifier("thermal")
            Text(gauges.memory).accessibilityIdentifier("memory")
            Spacer()
        }
        .font(.title3.monospacedDigit())
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(24)
    }
}
