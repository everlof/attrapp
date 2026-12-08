import Contacts
import Photos
import SwiftUI
import UserNotifications

// A notification asked for and sent ten seconds later, and what became of it: a tap on its banner opens the app.
final class Notifier: NSObject, ObservableObject, UNUserNotificationCenterDelegate {
    @Published var state = "not asked"

    override init() {
        super.init()
        UNUserNotificationCenter.current().delegate = self
    }

    func send() {
        state = "asked"
        let center = UNUserNotificationCenter.current()
        center.requestAuthorization(options: [.alert, .sound]) { granted, _ in
            guard granted else { return DispatchQueue.main.async { self.state = "denied" } }
            let content = UNMutableNotificationContent()
            content.title = "SystemProbe"
            content.body = "Time to look"
            // Ten seconds: a test sends the app home before it comes. A banner that came over the app was taken away by
            // SpringBoard with the press of the home button (notif-slim-2), and one that came at the press itself went at
            // once (notif-slim-4, where the test had waited 5 s for an Allow that was not asked).
            let trigger = UNTimeIntervalNotificationTrigger(timeInterval: 10, repeats: false)
            center.add(UNNotificationRequest(identifier: "probe", content: content, trigger: trigger)) { error in
                DispatchQueue.main.async { self.state = error == nil ? "scheduled" : "failed" }
            }
        }
    }

    func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification,
                                withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void) {
        completionHandler([.banner, .list])
    }

    func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse,
                                withCompletionHandler completionHandler: @escaping () -> Void) {
        DispatchQueue.main.async { self.state = "opened" }
        completionHandler()
    }
}

// A button that sends a notification, one that asks for the photo library and one that asks for the contacts, and what
// the app has been told; and how often it has gone to the background and come back, for the tests of the home button
// and of switching apps.
@main
struct SystemProbeApp: App {
    @Environment(\.scenePhase) private var phase
    @StateObject private var notifier = Notifier()
    @State private var photos = "not asked"
    @State private var contacts = "not asked"
    @State private var opened = "none"
    @State private var greeting = "none"
    @State private var backgrounded = 0
    @State private var returned = 0

    var body: some Scene {
        WindowGroup {
            // The contacts at the foot of the screen: the monitor's test taps the app in its middle, as such tests do.
            VStack(spacing: 24) {
                Spacer()
                Button("Notify me") { notifier.send() }
                    .accessibilityIdentifier("notify")
                Text("notification: \(notifier.state)").accessibilityIdentifier("notification")
                Button("Ask for photos") {
                    photos = "asked"
                    PHPhotoLibrary.requestAuthorization(for: .readWrite) { status in
                        let names: [PHAuthorizationStatus: String] = [.notDetermined: "not determined", .restricted: "restricted", .denied: "denied",
                                                                      .authorized: "granted", .limited: "limited"]
                        DispatchQueue.main.async { photos = names[status] ?? "unknown" }
                    }
                }
                .accessibilityIdentifier("ask")
                Text("photos: \(photos)").accessibilityIdentifier("photos")
                Text("backgrounded \(backgrounded), returned \(returned)").accessibilityIdentifier("life")
                Text("url: \(opened)").accessibilityIdentifier("url")
                // A value from the app's preferences, and one it writes: the same data whichever way the device runs.
                Text("greeting: \(greeting)").accessibilityIdentifier("greeting")
                Button("Mark") { UserDefaults.standard.set("by the test", forKey: "marked") }
                    .accessibilityIdentifier("mark")
                Spacer()
                Button("Ask for contacts") {
                    contacts = "asked"
                    CNContactStore().requestAccess(for: .contacts) { granted, error in
                        // By number: limited (4) came with iOS 18, and the app runs from iOS 17.
                        let status = CNContactStore.authorizationStatus(for: .contacts).rawValue
                        let names = [0: "not determined", 1: "restricted", 2: "denied", 3: "granted", 4: "limited"]
                        DispatchQueue.main.async { contacts = names[status] ?? (granted ? "granted" : "not granted") }
                    }
                }
                .accessibilityIdentifier("ask contacts")
                Text("contacts: \(contacts)").accessibilityIdentifier("contacts")
                    .padding(.bottom, 40)
            }
            .onOpenURL { url in opened = url.absoluteString }
            .onAppear { greeting = UserDefaults.standard.string(forKey: "greeting") ?? "none" }
            .onChange(of: phase) { old, new in
                if new == .background { backgrounded += 1 }
                if new == .active && old != .active && backgrounded > 0 { returned += 1 }
            }
        }
    }
}
