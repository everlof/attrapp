import ActivityKit
import SwiftUI
import WidgetKit

@main
struct LeveransWidgets: WidgetBundle {
    var body: some Widget {
        DeliveryActivity()
        DeliveryWidget()
    }
}

// The Live Activity: on the Lock Screen, and in the Dynamic Island compact, minimal and expanded.
struct DeliveryActivity: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: DeliveryAttributes.self) { context in
            LockScreenView(attributes: context.attributes, state: context.state)
                .activityBackgroundTint(Color(red: 0.07, green: 0.09, blue: 0.12))
                .activitySystemActionForegroundColor(.white)
        } dynamicIsland: { context in
            DynamicIsland {
                DynamicIslandExpandedRegion(.leading) {
                    Image(systemName: "shippingbox.fill").font(.title2).foregroundStyle(.green).padding(.leading, 4)
                }
                DynamicIslandExpandedRegion(.trailing) {
                    Minutes(minutes: context.state.minutes).font(.title2.weight(.semibold)).padding(.trailing, 4)
                }
                DynamicIslandExpandedRegion(.center) {
                    Text(context.state.status).font(.headline).lineLimit(1)
                }
                DynamicIslandExpandedRegion(.bottom) {
                    VStack(alignment: .leading, spacing: 6) {
                        ProgressView(value: context.state.progress).tint(.green)
                        Text("\(context.state.driver) · order \(context.attributes.order)").font(.caption).foregroundStyle(.secondary)
                    }
                    .padding(.horizontal, 4)
                }
            } compactLeading: {
                Image(systemName: "shippingbox.fill").foregroundStyle(.green)
            } compactTrailing: {
                Minutes(minutes: context.state.minutes, short: true).foregroundStyle(.green)
            } minimal: {
                Image(systemName: "shippingbox.fill").foregroundStyle(.green)
            }
            .keylineTint(.green)
        }
    }
}

struct Minutes: View {
    var minutes: Int
    var short = false

    var body: some View {
        Text(minutes > 0 ? (short ? "\(minutes)m" : "\(minutes) min") : "Nu")
            .monospacedDigit()
            .contentTransition(.numericText(value: Double(minutes)))
    }
}

struct LockScreenView: View {
    var attributes: DeliveryAttributes
    var state: DeliveryAttributes.ContentState

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .firstTextBaseline) {
                Label(attributes.shop, systemImage: "shippingbox.fill").font(.headline).foregroundStyle(.white)
                Spacer()
                Minutes(minutes: state.minutes).font(.title2.weight(.bold)).foregroundStyle(.green)
            }
            Text(state.status).font(.subheadline.weight(.medium)).foregroundStyle(.white.opacity(0.85))
            ProgressView(value: state.progress).tint(.green)
            Text("Bud: \(state.driver) · order \(attributes.order)").font(.caption).foregroundStyle(.white.opacity(0.6))
        }
        .padding(16)
    }
}

// The home-screen widget, in every size an iPhone has.
struct DeliveryEntry: TimelineEntry {
    let date: Date
    let data: WidgetData
}

struct DeliveryProvider: TimelineProvider {
    func placeholder(in context: Context) -> DeliveryEntry { DeliveryEntry(date: .now, data: .example) }
    func getSnapshot(in context: Context, completion: @escaping (DeliveryEntry) -> Void) { completion(DeliveryEntry(date: .now, data: WidgetData.read())) }
    func getTimeline(in context: Context, completion: @escaping (Timeline<DeliveryEntry>) -> Void) {
        completion(Timeline(entries: [DeliveryEntry(date: .now, data: WidgetData.read())], policy: .never))
    }
}

struct DeliveryWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: WidgetData.kind, provider: DeliveryProvider()) { entry in
            DeliveryWidgetView(data: entry.data)
        }
        .configurationDisplayName("Leverans")
        .description("Var paketet är.")
        .supportedFamilies([.systemSmall, .systemMedium, .systemLarge, .accessoryCircular, .accessoryRectangular, .accessoryInline])
    }
}

struct DeliveryWidgetView: View {
    @Environment(\.widgetFamily) private var family
    var data: WidgetData

    var body: some View {
        content.containerBackground(for: .widget) { Color(red: 0.07, green: 0.09, blue: 0.12) }
    }

    @ViewBuilder private var content: some View {
        switch family {
        case .accessoryCircular:
            Gauge(value: data.progress) { Image(systemName: "shippingbox.fill") } currentValueLabel: { Text("\(data.minutes)") }
                .gaugeStyle(.accessoryCircular)
        case .accessoryRectangular:
            VStack(alignment: .leading) {
                Text(data.title).font(.headline).widgetAccentable()
                Text(data.status)
                Text(data.minutes > 0 ? "Om \(data.minutes) min" : "Nu")
            }
        case .accessoryInline:
            Label(data.minutes > 0 ? "\(data.status), \(data.minutes) min" : data.status, systemImage: "shippingbox.fill")
        default:
            VStack(alignment: .leading, spacing: family == .systemSmall ? 6 : 10) {
                Label(data.title, systemImage: "shippingbox.fill").font(.caption.weight(.semibold)).foregroundStyle(.green).lineLimit(1)
                Spacer(minLength: 0)
                Minutes(minutes: data.minutes).font(family == .systemSmall ? .system(size: 34, weight: .bold) : .largeTitle.weight(.bold)).foregroundStyle(.white)
                Text(data.status).font(.subheadline.weight(.medium)).foregroundStyle(.white.opacity(0.85)).lineLimit(2)
                if family != .systemSmall { ProgressView(value: data.progress).tint(.green) }
                if family == .systemLarge {
                    Spacer(minLength: 0)
                    Text("Senast ändrad \(Date.now.formatted(date: .omitted, time: .shortened))").font(.caption).foregroundStyle(.white.opacity(0.6))
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
        }
    }
}
