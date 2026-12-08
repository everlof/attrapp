import CoreLocation
import SwiftUI
import UIKit
import UserNotifications

// What the app has been told about where it is and about notifications. Every change is also written to
// Documents/state.json, which experiments/signals_device.py reads from the app's container on the Mac.
final class Signals: NSObject, ObservableObject, CLLocationManagerDelegate, UNUserNotificationCenterDelegate {
    static let shared = Signals()

    @Published var locationAuthorization = "not asked"
    @Published var coordinates: String?
    @Published var locationError: String?
    @Published var notificationAuthorization = "not asked"
    @Published var token: String?
    @Published var registrationError: String?
    @Published var pushes: [String] = []

    private let location = CLLocationManager()

    override init() {
        super.init()
        location.delegate = self
        UNUserNotificationCenter.current().delegate = self
    }

    func askForLocation() {
        location.requestWhenInUseAuthorization()
        location.startUpdatingLocation()
    }

    func askForNotifications() {
        notificationAuthorization = "asked"
        save()
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .badge, .sound]) { granted, error in
            DispatchQueue.main.async {
                self.notificationAuthorization = error.map { "error: \($0.localizedDescription)" } ?? (granted ? "granted" : "denied")
                self.save()
            }
        }
        UIApplication.shared.registerForRemoteNotifications()
    }

    func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        let names: [CLAuthorizationStatus: String] = [.notDetermined: "not determined", .restricted: "restricted", .denied: "denied",
                                                      .authorizedAlways: "always", .authorizedWhenInUse: "when in use"]
        locationAuthorization = names[manager.authorizationStatus] ?? "unknown"
        save()
    }

    func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]) {
        guard let last = locations.last else { return }
        coordinates = String(format: "%.4f, %.4f", last.coordinate.latitude, last.coordinate.longitude)
        save()
    }

    func locationManager(_ manager: CLLocationManager, didFailWithError error: Error) {
        locationError = error.localizedDescription
        save()
    }

    // A notification that comes while the app is in front.
    func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification,
                                withCompletionHandler completion: @escaping (UNNotificationPresentationOptions) -> Void) {
        received(notification.request.content)
        completion([.banner, .list, .sound])
    }

    func received(_ content: UNNotificationContent) {
        pushes.append(content.title.isEmpty ? content.body : "\(content.title): \(content.body)")
        save()
    }

    func save() {
        let state: [String: Any] = ["locationAuthorization": locationAuthorization, "coordinates": coordinates ?? NSNull(),
                                    "locationError": locationError ?? NSNull(), "notificationAuthorization": notificationAuthorization,
                                    "token": token ?? NSNull(), "registrationError": registrationError ?? NSNull(), "pushes": pushes,
                                    "at": Date().timeIntervalSince1970]
        guard let folder = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first,
              let data = try? JSONSerialization.data(withJSONObject: state, options: [.prettyPrinted, .sortedKeys]) else { return }
        try? data.write(to: folder.appendingPathComponent("state.json"), options: .atomic)
    }
}

final class AppDelegate: NSObject, UIApplicationDelegate {
    func application(_ application: UIApplication, didFinishLaunchingWithOptions options: [UIApplication.LaunchOptionsKey: Any]? = nil) -> Bool {
        Signals.shared.save()
        // -autoAsk YES: ask for both at launch, as a tool cannot tap.
        if UserDefaults.standard.bool(forKey: "autoAsk") {
            Signals.shared.askForLocation()
            Signals.shared.askForNotifications()
        }
        return true
    }

    func application(_ application: UIApplication, didRegisterForRemoteNotificationsWithDeviceToken deviceToken: Data) {
        Signals.shared.token = deviceToken.map { String(format: "%02x", $0) }.joined()
        Signals.shared.save()
    }

    func application(_ application: UIApplication, didFailToRegisterForRemoteNotificationsWithError error: Error) {
        Signals.shared.registrationError = error.localizedDescription
        Signals.shared.save()
    }
}

@main
struct SignalsApp: App {
    @UIApplicationDelegateAdaptor(AppDelegate.self) var delegate
    @ObservedObject private var signals = Signals.shared

    var body: some Scene {
        WindowGroup {
            NavigationStack {
                List {
                    Section("Location") {
                        LabeledContent("Allowed", value: signals.locationAuthorization)
                        LabeledContent("Here", value: signals.coordinates ?? "–")
                        if let error = signals.locationError { Text(error).foregroundStyle(.red) }
                        Button("Ask for location") { signals.askForLocation() }
                    }
                    Section("Notifications") {
                        LabeledContent("Allowed", value: signals.notificationAuthorization)
                        LabeledContent("Token", value: signals.token.map { String($0.prefix(16)) + "…" } ?? signals.registrationError ?? "–")
                        Button("Ask for notifications") { signals.askForNotifications() }
                    }
                    Section("Received") {
                        if signals.pushes.isEmpty { Text("No notification yet").foregroundStyle(.secondary) }
                        ForEach(Array(signals.pushes.enumerated()), id: \.offset) { _, push in Text(push) }
                    }
                }
                .navigationTitle("Signals")
            }
        }
    }
}
