import SwiftUI
import WidgetKit

// The widget: its timeline says in the app group when the system asked for it. A device with no home screen that shows
// widgets never asks; the run lists whether the system knows the extension (pluginkit).
struct ProbeEntry: TimelineEntry {
    let date: Date
}

struct ProbeProvider: TimelineProvider {
    func placeholder(in context: Context) -> ProbeEntry { ProbeEntry(date: Date()) }

    func getSnapshot(in context: Context, completion: @escaping (ProbeEntry) -> Void) {
        Probe.note("widget", "snapshot asked for")
        completion(ProbeEntry(date: Date()))
    }

    func getTimeline(in context: Context, completion: @escaping (Timeline<ProbeEntry>) -> Void) {
        Probe.note("widget", "timeline asked for")
        completion(Timeline(entries: [ProbeEntry(date: Date())], policy: .never))
    }
}

struct ProbeWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "ProbeWidget", provider: ProbeProvider()) { entry in
            Text(entry.date, style: .time).containerBackground(.fill.tertiary, for: .widget)
        }
        .configurationDisplayName("ExtProbe")
        .description("The lab's probe for app extensions.")
    }
}

@main
struct ProbeWidgets: WidgetBundle {
    var body: some Widget { ProbeWidget() }
}
