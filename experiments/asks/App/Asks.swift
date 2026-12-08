import Contacts
import CoreLocation
import EventKit
import AppTrackingTransparency
import Photos
import SwiftUI
import UIKit

// What the app has been told about each permission it asked for, and when: contacts, photos, calendars, location and
// tracking across apps (App Tracking Transparency). Every change is also written to
// Documents/state.json, which experiments/asks_device.py reads from the app's container on the Mac.
final class Asks: NSObject, ObservableObject, CLLocationManagerDelegate {
    static let shared = Asks()
    static let names = ["contacts", "photos", "calendars", "location", "tracking"]

    @Published var told: [String: String] = [:]
    private var record: [String: [String: Any]] = [:]
    private let began = Date()
    private let location = CLLocationManager()
    private let contacts = CNContactStore()
    private let events = EKEventStore()

    override init() {
        super.init()
        location.delegate = self
    }

    // All four at once, as an app may ask at launch; a whole device shows the questions one after another.
    func askAll() {
        Asks.names.forEach(asked)
        contacts.requestAccess(for: .contacts) { granted, error in
            self.answered("contacts", error.map { "error: \($0.localizedDescription)" } ?? (granted ? "granted" : "denied"))
        }
        PHPhotoLibrary.requestAuthorization(for: .readWrite) { status in
            let names: [PHAuthorizationStatus: String] = [.notDetermined: "not determined", .restricted: "restricted", .denied: "denied",
                                                          .authorized: "granted", .limited: "limited"]
            self.answered("photos", names[status] ?? "unknown")
        }
        events.requestFullAccessToEvents { granted, error in
            self.answered("calendars", error.map { "error: \($0.localizedDescription)" } ?? (granted ? "granted" : "denied"))
        }
        location.requestWhenInUseAuthorization()
        // The tracking question is shown only to an app that is active, which it is not yet while it launches.
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) {
            ATTrackingManager.requestTrackingAuthorization { status in
                let names: [ATTrackingManager.AuthorizationStatus: String] = [.notDetermined: "not determined", .restricted: "restricted", .denied: "denied",
                                                                              .authorized: "granted"]
                self.answered("tracking", names[status] ?? "unknown")
            }
        }
    }

    // Told once when the manager is made, before anything is asked; only a decided status after the question counts.
    func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        guard record["location"] != nil, manager.authorizationStatus != .notDetermined else { return }
        let names: [CLAuthorizationStatus: String] = [.restricted: "restricted", .denied: "denied", .authorizedAlways: "always",
                                                      .authorizedWhenInUse: "when in use"]
        answered("location", names[manager.authorizationStatus] ?? "unknown")
    }

    private func asked(_ name: String) {
        record[name] = ["asked": Date().timeIntervalSince(began)]
        told[name] = "asked"
        save()
    }

    private func answered(_ name: String, _ answer: String) {
        DispatchQueue.main.async {
            guard var entry = self.record[name], entry["answer"] == nil else { return }
            entry["answer"] = answer
            entry["seconds"] = ((Date().timeIntervalSince(self.began) - (entry["asked"] as? Double ?? 0)) * 100).rounded() / 100
            self.record[name] = entry
            self.told[name] = answer
            self.save()
        }
    }

    func save() {
        let state: [String: Any] = ["answers": record, "at": Date().timeIntervalSince1970]
        guard let folder = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first,
              let data = try? JSONSerialization.data(withJSONObject: state, options: [.prettyPrinted, .sortedKeys]) else { return }
        try? data.write(to: folder.appendingPathComponent("state.json"), options: .atomic)
    }
}

final class AppDelegate: NSObject, UIApplicationDelegate {
    func application(_ application: UIApplication, didFinishLaunchingWithOptions options: [UIApplication.LaunchOptionsKey: Any]? = nil) -> Bool {
        Asks.shared.save()
        // -autoAsk YES: ask for everything at launch, as a tool cannot tap.
        if UserDefaults.standard.bool(forKey: "autoAsk") {
            Asks.shared.askAll()
        }
        return true
    }
}

@main
struct AsksApp: App {
    @UIApplicationDelegateAdaptor(AppDelegate.self) var delegate
    @ObservedObject private var asks = Asks.shared

    var body: some Scene {
        WindowGroup {
            NavigationStack {
                List {
                    ForEach(Asks.names, id: \.self) { name in
                        LabeledContent(name.capitalized, value: asks.told[name] ?? "not asked")
                    }
                    Button("Ask for everything") { asks.askAll() }
                }
                .navigationTitle("Asks")
            }
        }
    }
}
