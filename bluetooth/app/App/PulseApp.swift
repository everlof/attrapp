import SwiftUI

@main
struct PulseApp: App {
    var body: some Scene {
        WindowGroup {
            ContentView()
        }
    }
}

struct ContentView: View {
    @StateObject private var monitor = HeartRateMonitor()

    var body: some View {
        NavigationStack {
            List {
                Section {
                    VStack(spacing: 6) {
                        Image(systemName: "heart.fill")
                            .font(.system(size: 40))
                            .foregroundStyle(.red)
                        Text(monitor.beatsPerMinute.map(String.init) ?? "–")
                            .font(.system(size: 72, weight: .bold, design: .rounded))
                            .monospacedDigit()
                            .accessibilityIdentifier("bpm")
                        Text("beats per minute")
                            .foregroundStyle(.secondary)
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 8)
                }
                Section("Strap") {
                    LabeledContent("Bluetooth") {
                        Text(monitor.bluetooth).accessibilityIdentifier("bluetooth")
                    }
                    LabeledContent("Connected to") {
                        Text(monitor.connected ?? "Nothing yet").accessibilityIdentifier("connected")
                    }
                    LabeledContent("Sensor on") {
                        Text(monitor.location ?? "–").accessibilityIdentifier("location")
                    }
                    LabeledContent("Battery") {
                        Text(monitor.battery.map { "\($0) %" } ?? "–").accessibilityIdentifier("battery")
                    }
                }
                Section {
                    Button("Reset energy expended") { monitor.resetEnergy() }
                        .disabled(!monitor.canReset)
                        .accessibilityIdentifier("reset")
                    if let status = monitor.resetStatus {
                        Text(status).accessibilityIdentifier("resetStatus")
                    }
                }
                Section("Found") {
                    if monitor.found.isEmpty {
                        Text("Looking for heart-rate straps").foregroundStyle(.secondary)
                    }
                    ForEach(monitor.found) { strap in
                        LabeledContent(strap.name, value: "\(strap.rssi) dBm")
                    }
                }
            }
            .navigationTitle("Pulse")
        }
    }
}
