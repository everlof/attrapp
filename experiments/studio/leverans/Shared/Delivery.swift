import ActivityKit
import Foundation

// A delivery on its way: what does not change while it is (the attributes) and what does (the content state). The
// content state is what an ActivityKit push carries as "content-state", in this JSON:
// {"status": "På väg", "minutes": 12, "progress": 0.4, "driver": "Sara"}.
struct DeliveryAttributes: ActivityAttributes {
    public struct ContentState: Codable, Hashable {
        var status: String
        var minutes: Int
        var progress: Double
        var driver: String
    }

    var shop: String
    var order: String
}

// What the home-screen widget shows. The app writes it to the app group's container, where the widget reads it.
struct WidgetData: Codable, Hashable {
    var title: String
    var status: String
    var minutes: Int
    var progress: Double

    static let group = "group.dev.scratch.simulacrum.leverans"
    static let kind = "Leverans"
    static let example = WidgetData(title: "Paket från Lådan", status: "På väg", minutes: 12, progress: 0.4)

    static var file: URL? {
        FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: group)?.appendingPathComponent("widget.json")
    }

    static func read() -> WidgetData {
        guard let file, let data = try? Data(contentsOf: file), let found = try? JSONDecoder().decode(WidgetData.self, from: data) else { return example }
        return found
    }
}
