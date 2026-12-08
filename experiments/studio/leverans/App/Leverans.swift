import ActivityKit
import SwiftUI
import UIKit
import WidgetKit

// What the studio wants, as it writes it to Documents/studio.json: the activity's content state, or that it ends,
// and the widget's data. The app reads the file as soon as the folder changes, and twice a second besides.
struct Wish: Decodable {
    var activity: ActivityWish?
    var widget: WidgetData?
}

struct ActivityWish: Decodable {
    var state: DeliveryAttributes.ContentState?
    var shop: String?
    var order: String?
    var end: Bool?
    var alert: String?
    var staleSeconds: Double?
}

// What the app has done, written to Documents/state.json at every change, for the studio to read from the Mac: the
// activity's content and the widget's data among it, so that the studio's editor starts from what the device shows.
@MainActor
final class Studio: ObservableObject {
    static let shared = Studio()

    @Published var activity: Activity<DeliveryAttributes>?
    @Published var token: String?
    @Published var said: [String] = []
    @Published var widget = WidgetData.read()

    private var seen: Data?
    private var content: DeliveryAttributes.ContentState?   // the activity's, as the system last told the app of it
    private var timer: Timer?
    private var watcher: DispatchSourceFileSystemObject?
    private let documents = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]

    func begin(start: Bool) {
        activity = Activity<DeliveryAttributes>.activities.first(where: { $0.activityState == .active })
        if let activity { follow(activity) }
        // The studio writes the file whole and renames it into place, which changes the folder.
        let folder = open(documents.path, O_EVTONLY)
        if folder >= 0 {
            let source = DispatchSource.makeFileSystemObjectSource(fileDescriptor: folder, eventMask: .write, queue: .main)
            source.setEventHandler { Task { @MainActor in Studio.shared.look() } }
            source.setCancelHandler { close(folder) }
            source.resume()
            watcher = source
        }
        timer = Timer.scheduledTimer(withTimeInterval: 0.5, repeats: true) { _ in Task { @MainActor in Studio.shared.look() } }
        if start && activity == nil { startActivity(DeliveryAttributes.ContentState(status: "Packas", minutes: 25, progress: 0.1, driver: "Sara"), shop: nil, order: nil) }
        save()
    }

    func note(_ words: String) {
        said.append("\(Date.now.formatted(date: .omitted, time: .standard)) \(words)")
        if said.count > 30 { said.removeFirst(said.count - 30) }
        save()
    }

    func look() {
        guard let data = try? Data(contentsOf: documents.appendingPathComponent("studio.json")), data != seen else { return }
        seen = data
        do {
            apply(try JSONDecoder().decode(Wish.self, from: data))
        } catch {
            note("studio.json: \(error)")
        }
    }

    func apply(_ wish: Wish) {
        if let widget = wish.widget { setWidget(widget) }
        guard let wanted = wish.activity else { return }
        if wanted.end == true {
            endActivity()
        } else if let state = wanted.state {
            if let activity, activity.activityState == .active {
                let content = ActivityContent(state: state, staleDate: wanted.staleSeconds.map { Date.now.addingTimeInterval($0) })
                let alert = wanted.alert.map { AlertConfiguration(title: "\($0)", body: "\(state.status)", sound: .default) }
                Task {
                    await activity.update(content, alertConfiguration: alert)
                    Studio.shared.note("updated: \(state.status), \(state.minutes) min")
                }
            } else {
                startActivity(state, shop: wanted.shop, order: wanted.order, staleSeconds: wanted.staleSeconds)
            }
        }
    }

    func startActivity(_ state: DeliveryAttributes.ContentState, shop: String?, order: String?, staleSeconds: Double? = nil) {
        let attributes = DeliveryAttributes(shop: shop ?? "Lådan", order: order ?? "A-1042")
        let content = ActivityContent(state: state, staleDate: staleSeconds.map { Date.now.addingTimeInterval($0) })
        do {
            // With a push token, as an app that is updated by ActivityKit pushes asks for it; without, where the
            // device gives none.
            let started: Activity<DeliveryAttributes>
            if let withToken = try? Activity.request(attributes: attributes, content: content, pushType: .token) {
                started = withToken
            } else {
                started = try Activity.request(attributes: attributes, content: content, pushType: nil)
            }
            activity = started
            self.content = nil
            follow(started)
            note("started \(started.id)")
        } catch {
            note("not started: \(error)")
        }
    }

    func endActivity() {
        guard let activity else { return note("no activity to end") }
        Task {
            await activity.end(nil, dismissalPolicy: .immediate)
            Studio.shared.note("ended \(activity.id)")
        }
        self.activity = nil
        content = nil
        save()
    }

    func follow(_ activity: Activity<DeliveryAttributes>) {
        Task {
            for await data in activity.pushTokenUpdates {
                Studio.shared.token = data.map { String(format: "%02x", $0) }.joined()
                Studio.shared.note("push token")
            }
        }
        Task {
            for await state in activity.activityStateUpdates {
                Studio.shared.note("activity \(state)")
            }
        }
        // When `update` returns, `activity.content` still has the content from before, and the state written then said
        // so until the next change (studio-demo-12). The system tells of the new content here.
        Task {
            for await update in activity.contentUpdates where Studio.shared.activity?.id == activity.id {
                Studio.shared.content = update.state
                Studio.shared.save()
            }
        }
    }

    func setWidget(_ data: WidgetData) {
        guard let file = WidgetData.file else { return note("no app group container for the widget") }
        do {
            try JSONEncoder().encode(data).write(to: file, options: .atomic)
            widget = data
            WidgetCenter.shared.reloadTimelines(ofKind: WidgetData.kind)
            note("widget: \(data.status), \(data.minutes) min")
        } catch {
            note("widget not written: \(error)")
        }
    }

    func save() {
        let state: [String: Any] = [
            "activity": activity.map { activity in
                let state = content ?? activity.content.state
                return ["id": activity.id, "state": "\(activity.activityState)", "status": state.status, "minutes": state.minutes,
                        "progress": state.progress, "driver": state.driver] as [String: Any]
            } ?? NSNull(),
            "widget": ["title": widget.title, "status": widget.status, "minutes": widget.minutes, "progress": widget.progress],
            "activitiesEnabled": ActivityAuthorizationInfo().areActivitiesEnabled,
            "token": token ?? NSNull(), "said": said, "widgetFolder": WidgetData.file?.deletingLastPathComponent().path ?? NSNull(),
            "at": Date.now.timeIntervalSince1970]
        guard let data = try? JSONSerialization.data(withJSONObject: state, options: [.prettyPrinted, .sortedKeys]) else { return }
        try? data.write(to: documents.appendingPathComponent("state.json"), options: .atomic)
    }
}

final class AppDelegate: NSObject, UIApplicationDelegate {
    func application(_ application: UIApplication, didFinishLaunchingWithOptions options: [UIApplication.LaunchOptionsKey: Any]? = nil) -> Bool {
        // -autoStart YES: a Live Activity at launch, as a tool cannot tap.
        Task { @MainActor in Studio.shared.begin(start: UserDefaults.standard.bool(forKey: "autoStart")) }
        return true
    }
}

@main
struct LeveransApp: App {
    @UIApplicationDelegateAdaptor(AppDelegate.self) var delegate
    @ObservedObject private var studio = Studio.shared

    var body: some Scene {
        WindowGroup {
            NavigationStack {
                List {
                    Section("Live Activity") {
                        LabeledContent("Status", value: studio.activity.map { "\($0.content.state.status), \($0.content.state.minutes) min" } ?? "ingen")
                        LabeledContent("Push-token", value: studio.token.map { String($0.prefix(16)) + "…" } ?? "–")
                        Button("Starta") {
                            studio.startActivity(DeliveryAttributes.ContentState(status: "Packas", minutes: 25, progress: 0.1, driver: "Sara"), shop: nil, order: nil)
                        }
                        Button("Avsluta", role: .destructive) { studio.endActivity() }
                    }
                    Section("Widget") {
                        LabeledContent("Visar", value: "\(studio.widget.status), \(studio.widget.minutes) min")
                    }
                    Section("Logg") {
                        ForEach(Array(studio.said.suffix(8).reversed().enumerated()), id: \.offset) { _, line in
                            Text(line).font(.caption.monospaced())
                        }
                    }
                }
                .navigationTitle("Leverans")
            }
        }
    }
}
