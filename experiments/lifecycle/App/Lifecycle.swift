import BackgroundTasks
import CoreLocation
import UIKit
import UserNotifications

// Every callback of the app's life, one line of JSON each in Documents/life.ndjson: what it was, when (the Unix time,
// which the device shares with the Mac, and the system's uptime), in which launch and process, and the application's
// state then where it was on the main thread. experiments/lifecycle_device.py reads it from the app's container on the
// Mac (TODO T76). A line is written before the call returns, so that one of a process that is ended right after is kept.
final class Life {
    static let shared = Life()
    static let documents = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
    static let refresh = "dev.scratch.simulacrum.lifecycle.refresh"

    let launch: Int
    private let writing = DispatchQueue(label: "dev.scratch.simulacrum.lifecycle.write")
    private let beating = DispatchQueue(label: "dev.scratch.simulacrum.lifecycle.beat", qos: .userInitiated)
    private let lines: Int32
    private let beat: Int32
    private var lastBeat = (uptime: ProcessInfo.processInfo.systemUptime, at: Date().timeIntervalSince1970)
    private var timer: DispatchSourceTimer?
    private let clock: DateFormatter = {
        let format = DateFormatter()
        format.dateFormat = "HH:mm:ss.SSS"
        return format
    }()
    var recent: [String] = []
    var shown: (([String]) -> Void)?
    var task = UIBackgroundTaskIdentifier.invalid

    init() {
        launch = UserDefaults.standard.integer(forKey: "launches") + 1
        UserDefaults.standard.set(launch, forKey: "launches")
        lines = open(Life.documents.appendingPathComponent("life.ndjson").path, O_WRONLY | O_APPEND | O_CREAT, 0o644)
        beat = open(Life.documents.appendingPathComponent("beat").path, O_WRONLY | O_CREAT, 0o644)
    }

    func record(_ event: String, _ details: [String: Any] = [:]) {
        let now = Date()
        var line: [String: Any] = ["event": event, "at": now.timeIntervalSince1970, "uptime": ProcessInfo.processInfo.systemUptime,
                                   "launch": launch, "pid": Int(getpid())]
        if Thread.isMainThread { line["state"] = Life.name(of: UIApplication.shared.applicationState) }
        for (key, value) in details { line[key] = JSONSerialization.isValidJSONObject([value]) ? value : String(describing: value) }
        guard var data = try? JSONSerialization.data(withJSONObject: line, options: [.sortedKeys]) else { return }
        data.append(10)
        writing.sync { _ = data.withUnsafeBytes { write(self.lines, $0.baseAddress, $0.count) } }
        let shownLine = "\(clock.string(from: now)) \(event)"
        DispatchQueue.main.async {
            self.recent.append(shownLine)
            if self.recent.count > 60 { self.recent.removeFirst(self.recent.count - 60) }
            self.shown?(self.recent)
        }
    }

    // A beat every 100 ms, its time in Documents/beat for the Mac to read. A frozen process beats again when it is
    // let go, late: a beat more than 1.5 s after the one before writes the gap down, measured on the uptime clock,
    // which runs on while a process is stopped and which no change of the date moves.
    func startBeating() {
        let timer = DispatchSource.makeTimerSource(queue: beating)
        timer.schedule(deadline: .now(), repeating: .milliseconds(100), leeway: .milliseconds(10))
        timer.setEventHandler { [unowned self] in
            let now = (uptime: ProcessInfo.processInfo.systemUptime, at: Date().timeIntervalSince1970)
            if now.uptime - self.lastBeat.uptime > 1.5 {
                self.record("heartbeat.gap", ["from": self.lastBeat.at, "to": now.at, "seconds": now.uptime - self.lastBeat.uptime])
            }
            self.lastBeat = now
            let text = String(format: "%.3f\n", now.at)
            _ = text.withCString { pwrite(self.beat, $0, strlen($0), 0) }
        }
        timer.resume()
        self.timer = timer
    }

    // What the Mac asked of the app's time in the background, read as it goes there.
    func plan() -> [String: Any] {
        guard let data = try? Data(contentsOf: Life.documents.appendingPathComponent("plan.json")),
              let plan = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return [:] }
        return plan
    }

    func enteredBackground() {
        let plan = plan()
        if plan["backgroundTask"] as? Bool == true && task == .invalid {
            task = UIApplication.shared.beginBackgroundTask(withName: "lifecycle") { [unowned self] in
                self.record("backgroundTask.expired", ["remaining": Life.remaining()])
                self.endTask("expired")
            }
            record("backgroundTask.began", ["remaining": Life.remaining()])
        }
        if plan["refresh"] as? Bool ?? true {
            let request = BGAppRefreshTaskRequest(identifier: Life.refresh)
            request.earliestBeginDate = Date(timeIntervalSinceNow: 60)
            do {
                try BGTaskScheduler.shared.submit(request)
                record("refresh.submitted")
            } catch {
                let error = error as NSError
                record("refresh.refused", ["domain": error.domain, "code": error.code])
            }
        }
    }

    func endTask(_ why: String) {
        guard task != .invalid else { return }
        let ended = task
        task = .invalid
        record("backgroundTask.ended", ["why": why])
        UIApplication.shared.endBackgroundTask(ended)
    }

    static func remaining() -> Any {
        let seconds = UIApplication.shared.backgroundTimeRemaining
        return seconds < 1e6 ? seconds : "unlimited"
    }

    static func name(of state: UIApplication.State) -> String {
        switch state {
        case .active: return "active"
        case .inactive: return "inactive"
        case .background: return "background"
        @unknown default: return "unknown"
        }
    }

    static func plain(_ info: [AnyHashable: Any]?) -> [String: Any] {
        var found: [String: Any] = [:]
        for (key, value) in info ?? [:] {
            found[String(describing: key)] = JSONSerialization.isValidJSONObject([value]) ? value : String(describing: value)
        }
        return found
    }
}

// Questions the Mac has the app ask, by Darwin notifications that `notifyutil -p NAME` posts in the device: each puts
// one of the system's questions over the app, which on a phone makes it inactive while it is up.
final class Asking: NSObject, CLLocationManagerDelegate {
    static let shared = Asking()
    static let names = ["dev.scratch.simulacrum.lifecycle.ask-location", "dev.scratch.simulacrum.lifecycle.ask-notifications"]
    private let location = CLLocationManager()

    func listen() {
        location.delegate = self
        for name in Asking.names {
            CFNotificationCenterAddObserver(CFNotificationCenterGetDarwinNotifyCenter(), nil, { _, _, name, _, _ in
                guard let name = name?.rawValue as String? else { return }
                DispatchQueue.main.async { Asking.shared.asked(name) }
            }, name as CFString, nil, .deliverImmediately)
        }
    }

    func asked(_ name: String) {
        Life.shared.record("asked", ["name": name])
        if name.hasSuffix("ask-location") {
            location.requestWhenInUseAuthorization()
        } else {
            UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound]) { granted, error in
                Life.shared.record("notifications.answered", ["granted": granted, "error": error.map { String(describing: $0) } ?? NSNull()])
            }
        }
    }

    func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        Life.shared.record("location.authorization", ["status": Int(manager.authorizationStatus.rawValue)])
    }
}

@main
final class AppDelegate: UIResponder, UIApplicationDelegate {
    func application(_ application: UIApplication, willFinishLaunchingWithOptions options: [UIApplication.LaunchOptionsKey: Any]?) -> Bool {
        Life.shared.record("app.willFinishLaunching", ["options": (options ?? [:]).keys.map(\.rawValue).sorted()])
        Life.shared.startBeating()
        return true
    }

    func application(_ application: UIApplication, didFinishLaunchingWithOptions options: [UIApplication.LaunchOptionsKey: Any]?) -> Bool {
        Life.shared.record("app.didFinishLaunching", ["options": (options ?? [:]).keys.map(\.rawValue).sorted(),
                                                      "backgroundRefresh": application.backgroundRefreshStatus.rawValue])
        BGTaskScheduler.shared.register(forTaskWithIdentifier: Life.refresh, using: nil) { task in
            Life.shared.record("refresh.launched")
            task.setTaskCompleted(success: true)
        }
        let observed: [(Notification.Name, String)] = [
            (UIApplication.didBecomeActiveNotification, "app.didBecomeActive"),
            (UIApplication.willResignActiveNotification, "app.willResignActive"),
            (UIApplication.didEnterBackgroundNotification, "app.didEnterBackground"),
            (UIApplication.willEnterForegroundNotification, "app.willEnterForeground"),
            (UIApplication.didReceiveMemoryWarningNotification, "app.didReceiveMemoryWarning"),
            (UIApplication.significantTimeChangeNotification, "app.significantTimeChange"),
            (UIApplication.protectedDataWillBecomeUnavailableNotification, "app.protectedDataWillBecomeUnavailable"),
            (UIApplication.protectedDataDidBecomeAvailableNotification, "app.protectedDataDidBecomeAvailable"),
            (UIApplication.userDidTakeScreenshotNotification, "app.userDidTakeScreenshot"),
            (ProcessInfo.thermalStateDidChangeNotification, "process.thermalStateDidChange"),
            (Notification.Name.NSProcessInfoPowerStateDidChange, "process.powerStateDidChange"),
        ]
        for (name, event) in observed {
            NotificationCenter.default.addObserver(forName: name, object: nil, queue: nil) { _ in
                Life.shared.record(event, ["protectedData": Thread.isMainThread ? UIApplication.shared.isProtectedDataAvailable : NSNull()])
            }
        }
        Asking.shared.listen()
        Playing.shared.listen()
        Strap.shared.listen()
        application.registerForRemoteNotifications()
        return true
    }

    func application(_ application: UIApplication, configurationForConnecting session: UISceneSession,
                     options: UIScene.ConnectionOptions) -> UISceneConfiguration {
        Life.shared.record("app.configurationForConnecting", ["role": session.role.rawValue])
        let configuration = UISceneConfiguration(name: nil, sessionRole: session.role)
        configuration.delegateClass = SceneDelegate.self
        return configuration
    }

    func application(_ application: UIApplication, didDiscardSceneSessions sessions: Set<UISceneSession>) {
        Life.shared.record("app.didDiscardSceneSessions", ["sessions": sessions.map(\.persistentIdentifier)])
    }

    func applicationWillTerminate(_ application: UIApplication) {
        Life.shared.record("app.willTerminate")
    }

    func application(_ application: UIApplication, didRegisterForRemoteNotificationsWithDeviceToken token: Data) {
        Life.shared.record("push.registered", ["bytes": token.count])
    }

    func application(_ application: UIApplication, didFailToRegisterForRemoteNotificationsWithError error: Error) {
        Life.shared.record("push.registrationFailed", ["error": String(describing: error)])
    }

    // A push with content-available, which on a phone wakes an app in the background and gives it about 30 seconds.
    func application(_ application: UIApplication, didReceiveRemoteNotification info: [AnyHashable: Any],
                     fetchCompletionHandler completion: @escaping (UIBackgroundFetchResult) -> Void) {
        Life.shared.record("push.received", ["remaining": Life.remaining(), "payload": Life.plain(info)])
        DispatchQueue.main.asyncAfter(deadline: .now() + 1) {
            Life.shared.record("push.completed")
            completion(.newData)
        }
    }
}

final class SceneDelegate: UIResponder, UIWindowSceneDelegate {
    var window: UIWindow?

    func scene(_ scene: UIScene, willConnectTo session: UISceneSession, options: UIScene.ConnectionOptions) {
        var details: [String: Any] = ["session": session.persistentIdentifier, "urls": options.urlContexts.map(\.url.absoluteString),
                                      "activities": options.userActivities.map(\.activityType)]
        if let restored = session.stateRestorationActivity {
            details["restored"] = ["type": restored.activityType, "info": Life.plain(restored.userInfo)]
        }
        if let response = options.notificationResponse { details["notification"] = response.notification.request.identifier }
        if let item = options.shortcutItem { details["shortcut"] = item.type }
        if let source = options.sourceApplication { details["source"] = source }
        Life.shared.record("scene.willConnect", details)
        guard let scene = scene as? UIWindowScene else { return }
        let window = UIWindow(windowScene: scene)
        window.rootViewController = LifeView()
        window.makeKeyAndVisible()
        self.window = window
    }

    func sceneDidDisconnect(_ scene: UIScene) { Life.shared.record("scene.didDisconnect") }
    func sceneDidBecomeActive(_ scene: UIScene) { Life.shared.record("scene.didBecomeActive") }
    func sceneWillResignActive(_ scene: UIScene) { Life.shared.record("scene.willResignActive") }

    func sceneWillEnterForeground(_ scene: UIScene) {
        Life.shared.record("scene.willEnterForeground")
        Life.shared.endTask("foreground")
    }

    func sceneDidEnterBackground(_ scene: UIScene) {
        Life.shared.record("scene.didEnterBackground", ["remaining": Life.remaining()])
        Life.shared.enteredBackground()
    }

    func scene(_ scene: UIScene, openURLContexts contexts: Set<UIOpenURLContext>) {
        Life.shared.record("scene.openURL", ["urls": contexts.map(\.url.absoluteString)])
    }

    func scene(_ scene: UIScene, continue activity: NSUserActivity) {
        Life.shared.record("scene.continueActivity", ["type": activity.activityType])
    }

    // What UIKit keeps of the scene for when the system has ended the app and it is opened again.
    func stateRestorationActivity(for scene: UIScene) -> NSUserActivity? {
        let activity = NSUserActivity(activityType: "dev.scratch.simulacrum.lifecycle.restore")
        activity.userInfo = ["launch": Life.shared.launch, "at": Date().timeIntervalSince1970]
        Life.shared.record("scene.stateRestorationActivity")
        return activity
    }

    func windowScene(_ scene: UIWindowScene, performActionFor item: UIApplicationShortcutItem, completionHandler: @escaping (Bool) -> Void) {
        Life.shared.record("scene.shortcut", ["type": item.type])
        completionHandler(true)
    }
}

// The newest callbacks on the screen, so that a picture of the device shows what the app was told last.
final class LifeView: UIViewController {
    private let text = UILabel()

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .systemBackground
        text.numberOfLines = 0
        text.font = .monospacedSystemFont(ofSize: 12, weight: .regular)
        text.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(text)
        NSLayoutConstraint.activate([
            text.leadingAnchor.constraint(equalTo: view.safeAreaLayoutGuide.leadingAnchor, constant: 16),
            text.trailingAnchor.constraint(equalTo: view.safeAreaLayoutGuide.trailingAnchor, constant: -16),
            text.bottomAnchor.constraint(equalTo: view.safeAreaLayoutGuide.bottomAnchor, constant: -8),
            text.topAnchor.constraint(greaterThanOrEqualTo: view.safeAreaLayoutGuide.topAnchor, constant: 8),
        ])
        Life.shared.shown = { [weak self] lines in self?.text.text = lines.suffix(40).joined(separator: "\n") }
        Life.shared.shown?(Life.shared.recent)
    }
}
