import SwiftUI
import UIKit
import UserNotifications
import WidgetKit

// The app: what it and its extensions found, a line each with an identifier the UI tests read, and the buttons that
// start each part. Launch arguments: -keychain-write VALUE (deletes the item for "relaunch" and writes VALUE),
// -keychain-read (reads it), -keychain-share VALUE (writes VALUE for "shared" in the group the extensions share),
// -reset-notes (forgets what the extensions wrote before).
@main
struct ExtProbeApp: App {
    @UIApplicationDelegateAdaptor(Delegate.self) var delegate
    var body: some Scene { WindowGroup { ProbeView() } }
}

final class Delegate: NSObject, UIApplicationDelegate, UNUserNotificationCenterDelegate {
    func application(_ application: UIApplication, didFinishLaunchingWithOptions options: [UIApplication.LaunchOptionsKey: Any]? = nil) -> Bool {
        UNUserNotificationCenter.current().delegate = self
        return true
    }

    // A notification that comes while the app is in front: its title as the service extension left it, and a banner.
    func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification,
                                withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void) {
        Probe.note("presented", notification.request.content.title)
        completionHandler([.banner, .list])
    }

    func application(_ application: UIApplication, didRegisterForRemoteNotificationsWithDeviceToken deviceToken: Data) {
        Probe.note("registered", "token of \(deviceToken.count) bytes")
    }

    func application(_ application: UIApplication, didFailToRegisterForRemoteNotificationsWithError error: Error) {
        Probe.note("registered", "failed: \(error.localizedDescription)")
    }
}

struct ProbeView: View {
    @State private var keychain = "keychain: none"
    @State private var notifications = "notifications: none"
    @State private var share = "share: none"
    @State private var service = "service: none"
    @State private var presented = "presented: none"
    @State private var action = "action: none"
    private let ticks = Timer.publish(every: 1, on: .main, in: .common).autoconnect()

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Extension probe").font(.title)          // not "ExtProbe": the share sheet names the extension so
            Button("share") { Self.presentShareSheet() }
            Button("ask notifications") { askForNotifications() }
            Button("push now") {
                Probe.note("push-now", ISO8601DateFormatter().string(from: Date()))
                notifications = "notifications: push asked for"
            }
            Button("reload widget") { WidgetCenter.shared.reloadAllTimelines() }
            line(keychain, "keychain")
            line(notifications, "notifications")
            line(share, "share")
            line(service, "service")
            line(presented, "presented")
            line(action, "action")
        }
        .padding()
        .onAppear(perform: start)
        .onReceive(ticks) { _ in refresh() }
    }

    private func line(_ text: String, _ identifier: String) -> some View {
        Text(text).font(.footnote.monospaced()).accessibilityIdentifier(identifier)
    }

    private func argument(after name: String) -> String? {
        let arguments = ProcessInfo.processInfo.arguments
        guard let index = arguments.firstIndex(of: name), index + 1 < arguments.count else { return nil }
        return arguments[index + 1]
    }

    private func start() {
        let arguments = ProcessInfo.processInfo.arguments
        if arguments.contains("-reset-notes") { Probe.forget(["share", "service", "presented", "push-now", "widget", "action", "content"]) }
        if let value = argument(after: "-keychain-write") {
            Probe.remove(account: "relaunch", shared: false)
            keychain = "keychain: wrote \(Probe.store(value, account: "relaunch", shared: false))"
        }
        if arguments.contains("-keychain-read") {
            let (status, value) = Probe.load(account: "relaunch", shared: false)
            keychain = "keychain: read \(status) \(value ?? "nil")"
        }
        if let value = argument(after: "-keychain-share") {
            keychain = "keychain: shared \(Probe.store(value, account: "shared", shared: true))"
        }
        // Also in the app's own Documents, for the Mac to read where no UI test runs (the shared route, TODO T44).
        let documents = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
        try? FileManager.default.createDirectory(at: documents, withIntermediateDirectories: true)
        try? keychain.write(to: documents.appendingPathComponent("keychain.txt"), atomically: true, encoding: .utf8)
        refresh()
    }

    private func refresh() {
        share = "share: " + (Probe.read("share") ?? "none")
        service = "service: " + (Probe.read("service") ?? "none")
        presented = "presented: " + (Probe.read("presented") ?? "none")
        action = "action: " + (Probe.read("action") ?? "none")
    }

    private func askForNotifications() {
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound, .badge]) { granted, error in
            DispatchQueue.main.async {
                notifications = "notifications: " + (granted ? "granted" : "denied \(error?.localizedDescription ?? "")")
                UIApplication.shared.registerForRemoteNotifications()
            }
        }
    }

    private static func presentShareSheet() {
        let window = UIApplication.shared.connectedScenes.compactMap { ($0 as? UIWindowScene)?.keyWindow }.first
        var top = window?.rootViewController
        while let presented = top?.presentedViewController { top = presented }
        top?.present(UIActivityViewController(activityItems: ["Shared by ExtProbe"], applicationActivities: nil), animated: true)
    }
}
