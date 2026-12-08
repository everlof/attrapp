// The studio as a window on the Mac (TODO T43): a notification, a Live Activity or a widget changed with the Mac's own
// controls, and beside them what the device shows, as the device draws it.
//
//     Studio --server=http://127.0.0.1:8767/ [--tab=notis|activity|widget] [--behind]
//            [--picture=FILE [--after=SECONDS]] [--try=activity|widget|drag]
//
// The window asks the studio's server (experiments/studio_page.py) for what the page asks it for, but for no pictures.
// It asks which surfaces the device draws into, opens them by their numbers, and gives the one that holds the newest
// whole picture to a layer as its contents: a device's processes are the Mac's, and their surfaces are too. So what is
// in the window is the memory the device's compositor drew into, as many pixels as the window shows it with and as
// often as the display shows a frame. Nothing is packed, sent or unpacked on the way, and the window draws nothing of
// iOS. The first window showed the one surface the device drew into again and again, and so also pictures that were
// half drawn: the screen flickered (studio-window-3). The studio's library now draws into four surfaces in turn, and
// never into the one the window shows (livehost.m, "Whole pictures").
//
// A change to a Live Activity or a widget goes to the device as soon as it is made, and no more than 12 go in a
// second; what was changed meanwhile goes as one. The system took 27 a second without falling behind and not 43
// (studio-window-1), but it also counts them: after some 240 updates liveactivitiesd calls an activity chatty and
// hands on one a second at the most (studio-window-5), so a hand on a slider has twenty seconds at this pace and
// would have ten at twice it. The window says when that has happened; a new activity starts free. The system animates each change for most of a second, so the time to a change's first new
// pixels is told only of a change that was made while the picture was at rest. A notification is the exception, and
// iOS's own: a banner's words are never changed, the changed notification comes as a new banner two seconds after the
// one before at the earliest (TODO T43, "Found" 3), so one waits until the typing has stopped for a moment.
//
// --behind opens the window under the others and takes no focus; --picture writes the window as a PNG after that many
// seconds and ends; --try changes that thing eight times first, each from rest, and says how long the device took to
// draw each, or with `drag` moves the activity's minutes as a hand on the slider does, 60 times a second for three
// seconds, and says how many changes went and when the picture came to rest. They are for checking the window without
// a person at the Mac.
import AppKit
import IOSurface
import QuartzCore
import SwiftUI

// MARK: The server

struct Server {
    let address: URL
    private static let session: URLSession = {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.timeoutIntervalForRequest = 30
        configuration.httpMaximumConnectionsPerHost = 12
        return URLSession(configuration: configuration)
    }()

    private func url(_ path: String) -> URL {
        URL(string: String(path.drop(while: { $0 == "/" })), relativeTo: address) ?? address
    }

    /// One request and its answer: a POST when there is something to send. What went wrong is an "error" in the answer.
    func ask(_ path: String, _ body: [String: Any]? = nil) async -> [String: Any] {
        var request = URLRequest(url: url(path))
        if let body {
            request.httpMethod = "POST"
            request.httpBody = try? JSONSerialization.data(withJSONObject: body)
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        do {
            let (data, _) = try await Self.session.data(for: request)
            return (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] ?? ["error": "svaret gick inte att läsa"]
        } catch {
            return ["error": error.localizedDescription, "unreachable": true]
        }
    }

    func picture(_ path: String) async -> NSImage? {
        guard let (data, _) = try? await Self.session.data(from: url(path)) else { return nil }
        return NSImage(data: data)
    }

    /// What happens in the device, as the server tells every page (Server-Sent Events); asked for again when it ends.
    func events(_ connected: @escaping @MainActor (Bool) -> Void, _ handle: @escaping @MainActor ([String: Any]) -> Void) -> Task<Void, Never> {
        Task {
            while !Task.isCancelled {
                do {
                    let (bytes, _) = try await Self.session.bytes(from: url("/events"))
                    await connected(true)
                    for try await line in bytes.lines where line.hasPrefix("data: ") {
                        if let event = (try? JSONSerialization.jsonObject(with: Data(line.dropFirst(6).utf8))) as? [String: Any] {
                            await handle(event)
                        }
                    }
                } catch {}
                await connected(false)
                try? await Task.sleep(nanoseconds: 1_000_000_000)
            }
        }
    }
}

// MARK: The device's pictures

/// The whole pictures of one thing of the device's: the four surfaces the studio's library draws into in turn, opened
/// on the Mac by their numbers, and the words of memory in which the library says which of them holds the newest whole
/// picture and the window which one it shows (livehost.m, "Whole pictures").
@Observable @MainActor final class Surface {
    let what: String                                     // "screen", "activity", "island" or "widget", as the server names them
    private(set) var pixels = CGSize.zero
    private(set) var live = false                        // whether a whole picture has come
    var missing: String?                                 // why there are none, as the server said it
    // What changes with every picture is nothing a view is made of.
    @ObservationIgnored var wanted = 0                   // how many pixels wide the window shows it
    @ObservationIgnored private var numbers: [UInt32] = []
    @ObservationIgnored private var places: [IOSurfaceRef] = []
    @ObservationIgnored private var control: IOSurfaceRef?
    @ObservationIgnored private var words: UnsafeMutablePointer<UInt32>?
    @ObservationIgnored private var seen: UInt32 = 0
    @ObservationIgnored private var shown = -1
    @ObservationIgnored private let watched: Bool        // whether the pixels are compared at every picture: a small surface
    @ObservationIgnored private var last = Data()        // the pixels as they last were, where they are watched
    @ObservationIgnored private(set) var changed = Date.distantPast    // when they were last others than in the picture before
    @ObservationIgnored var changes: [Date]?             // each such moment, while somebody keeps count (--try=drag)
    @ObservationIgnored private var landed: (() -> Void)?
    @ObservationIgnored private(set) var frames = 0      // the whole pictures taken

    init(_ what: String, watched: Bool = false) {
        self.what = what
        self.watched = watched
    }

    /// The picture shown now, for a view that comes to it later.
    var current: IOSurfaceRef? { shown >= 0 && shown < places.count ? places[shown] : nil }

    func open(_ numbers: [UInt32], control number: UInt32) {
        guard numbers + [number] != self.numbers else { return }
        close()
        let opened = numbers.compactMap { IOSurfaceLookup($0) }
        guard !opened.isEmpty, opened.count == numbers.count, let control = IOSurfaceLookup(number) else { return }
        IOSurfaceLock(control, [], nil)                  // mapped, and from here on read and written as memory
        words = IOSurfaceGetBaseAddress(control).assumingMemoryBound(to: UInt32.self)
        IOSurfaceUnlock(control, [], nil)
        self.numbers = numbers + [number]
        self.control = control
        places = opened
        pixels = CGSize(width: IOSurfaceGetWidth(opened[0]), height: IOSurfaceGetHeight(opened[0]))
    }

    /// The surfaces let go of; a view goes on showing the picture it has until another comes.
    func close() {
        if let words {
            words[1] = 0
            words[2] = 0
        }
        numbers = []
        places = []
        control = nil
        words = nil
        seen = 0
        shown = -1
        if live { live = false }
    }

    /// `landed` is called at the next picture that has other pixels, if the picture is at rest now. While the system
    /// still animates the change before, a new change's first pixels cannot be told from that one's, and nothing is
    /// said: false.
    func expect(_ landed: @escaping () -> Void) -> Bool {
        let rests = watched && live && Date().timeIntervalSince(changed) > 0.2
        self.landed = rests ? landed : nil
        return rests
    }

    /// At every frame of the display: the newest whole picture, when it is another than the one shown. The window says
    /// which one it takes before it reads once more which is the newest, and the library reads what the window shows
    /// after it has said which is the newest; so a picture that the library has begun to draw over is never taken. The
    /// one shown until now is left alone for a frame more, as the window server may still have it on the screen.
    func tick() -> IOSurfaceRef? {
        guard let words else { return nil }
        var word = words[0]
        guard word != seen, word != 0 else { return nil }
        words[2] = UInt32(shown + 1)
        for _ in 0..<4 {
            words[1] = (word & 0xff) + 1
            OSMemoryBarrier()
            let now = words[0]
            if now == word { break }
            word = now
        }
        let place = Int(word & 0xff)
        guard place < places.count else { return nil }
        seen = word
        shown = place
        frames += 1
        if !live { live = true }
        if watched && differs(places[place]) {
            changed = Date()
            changes?.append(changed)
            if let landed {
                self.landed = nil
                landed()
            }
        }
        return places[place]
    }

    /// Whether a picture's pixels are others than when this was last asked; they are kept for the next time.
    private func differs(_ surface: IOSurfaceRef) -> Bool {
        IOSurfaceLock(surface, .readOnly, nil)
        defer { IOSurfaceUnlock(surface, .readOnly, nil) }
        let pixels = IOSurfaceGetBaseAddress(surface), size = IOSurfaceGetAllocSize(surface)
        if last.count == size && last.withUnsafeBytes({ memcmp($0.baseAddress, pixels, size) }) == 0 { return false }
        last = Data(bytes: pixels, count: size)
        return true
    }
}

/// The view a thing of the device's is shown in. Its layer's contents are the surface that holds the newest whole
/// picture, changed at a frame of the display when the device has another. `share` is the part of the picture's height
/// that is shown, from its top: a Live Activity's is as tall as the view may get, and the system's renderer says how
/// much of it the view takes. With `measures`, the view says how many pixels wide it shows the picture, which is how
/// many the device is asked to draw.
final class SurfaceView: NSView {
    private let picture = CALayer()
    private var link: CADisplayLink?
    var surface: Surface? { didSet { if picture.contents == nil, let whole = surface?.current { picture.contents = whole } } }
    var share: CGFloat = 1 { didSet { needsLayout = true } }
    var corner: CGFloat = 0 { didSet { layer?.cornerRadius = corner } }
    var measures = false
    /// The pixels to a point of the display the window is on, as the views of it last found it: what the device is
    /// asked to draw is for that display, and a window can be moved to another.
    static var pixelsToAPoint: CGFloat = NSScreen.main?.backingScaleFactor ?? 2

    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        layer?.masksToBounds = true
        layer?.cornerCurve = .continuous
        picture.contentsGravity = .resize
        picture.minificationFilter = .trilinear
        picture.actions = ["contents": NSNull(), "bounds": NSNull(), "position": NSNull()]
        layer?.addSublayer(picture)
    }

    required init?(coder: NSCoder) {
        fatalError("not made from a file")
    }

    override func layout() {
        super.layout()
        let whole = bounds.height / max(share, 0.01)
        picture.frame = CGRect(x: 0, y: bounds.height - whole, width: bounds.width, height: whole)    // y grows upwards
        if let window { Self.pixelsToAPoint = window.backingScaleFactor }
        if measures, bounds.width > 0 { surface?.wanted = Int((bounds.width * Self.pixelsToAPoint).rounded()) }
    }

    override func viewDidChangeBackingProperties() {
        super.viewDidChangeBackingProperties()
        needsLayout = true                               // on another display now: another number of pixels
    }

    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        link?.invalidate()
        link = nil
        guard window != nil else { return }
        link = displayLink(target: self, selector: #selector(frame(_:)))
        link?.add(to: .main, forMode: .common)
    }

    @objc private func frame(_ link: CADisplayLink) {
        if let whole = surface?.tick() { picture.contents = whole }
    }
}

struct SurfaceShow: NSViewRepresentable {
    let surface: Surface
    var share: CGFloat = 1
    var corner: CGFloat = 0
    var measures = false

    func makeNSView(context: Context) -> SurfaceView {
        SurfaceView(frame: .zero)
    }

    func updateNSView(_ view: SurfaceView, context: Context) {
        view.measures = measures
        view.surface = surface
        if view.share != share { view.share = share }
        if view.corner != corner { view.corner = corner }
    }
}

// MARK: What the window knows

struct Line: Equatable {
    enum Kind { case plain, busy, good, bad }
    var text: String
    var kind = Kind.plain
}

struct Still: Identifiable, Equatable {
    let id: Int
    let taken: Double
    let identifier: String
    let after: Double?
    var picture: NSImage?
}

struct Entry: Identifiable {
    let id = UUID()
    var text: String
    var milliseconds: Int?
}

enum Part: String, CaseIterable, Identifiable {
    case notis, activity, widget
    var id: String { rawValue }
    var title: String { self == .notis ? "Notis" : self == .activity ? "Live Activity" : "Widget" }
}

let hours: DateFormatter = {
    let formatter = DateFormatter()
    formatter.locale = Locale(identifier: "sv_SE")
    formatter.dateFormat = "HH:mm:ss"
    return formatter
}()

func hms(_ seconds: Double) -> String {
    hours.string(from: Date(timeIntervalSince1970: seconds))
}

/// Changes on their way to the device, one at a time and `gap` apart at the least; of the ones made meanwhile only the
/// last goes.
@MainActor final class Pace {
    private var waiting: [String: Any]?
    private var busy = false
    private(set) var sent = 0
    private let gap: TimeInterval
    private let send: @MainActor ([String: Any]) async -> Bool
    private let surface: Surface
    var drawn: ((Int) -> Void)?                          // the milliseconds from a change's going to its first new pixels

    init(surface: Surface, gap: TimeInterval = 1.0 / 12, send: @escaping @MainActor ([String: Any]) async -> Bool) {
        self.surface = surface
        self.gap = gap
        self.send = send
    }

    func change(_ wanted: [String: Any]) {
        waiting = wanted
        go()
    }

    private func go() {
        guard !busy, let wanted = waiting else { return }
        waiting = nil
        busy = true
        let began = Date()
        _ = surface.expect { [weak self] in
            self?.drawn?(Int((Date().timeIntervalSince(began) * 1000).rounded()))
        }
        sent += 1
        Task {
            _ = await send(wanted)
            let rest = gap - Date().timeIntervalSince(began)
            if rest > 0 { try? await Task.sleep(nanoseconds: UInt64(rest * 1_000_000_000)) }
            busy = false
            go()
        }
    }
}

// Observed property by property: a view is made again only when something it reads has changed. As one object that
// said "something changed", every step of a slider made the whole window again, 7 ms and more of the main thread for
// each (studio-window-5), and the slider fell behind the hand.
@Observable @MainActor final class Studio {
    let server: Server
    let screen = Surface("screen")
    let lock = Surface("activity", watched: true)
    let island = Surface("island")                       // the top of the screen, as far down as the Dynamic Island is
    let shelf = Surface("widget", watched: true)
    var device = ""
    var bundle = ""
    var activities = false
    var connected = false
    var tab = Part.notis { didSet { chose() } }

    // The notification. A field that is set to what it was is not a change: the form writes each as it comes on.
    var title = "Paketet är på väg" { didSet { if title != oldValue { notisChanged() } } }
    var subtitle = "" { didSet { if subtitle != oldValue { notisChanged() } } }
    var body = "Leveransen kommer mellan 14 och 16." { didSet { if body != oldValue { notisChanged() } } }
    var identifier = "studio-1" { didSet { if identifier != oldValue { notisChanged() } } }
    var badge = "" { didSet { if badge != oldValue { notisChanged() } } }
    var sound = "default" { didSet { if sound != oldValue { notisChanged() } } }
    var thread = "" { didSet { if thread != oldValue { notisChanged() } } }
    var level = "" { didSet { if level != oldValue { notisChanged() } } }
    var json = "" { didSet { jsonChanged() } }
    var handmade = false
    var style: String?
    var notisLine = Line(text: "Inget skickat än.")
    var stills: [Still] = []
    var shown: Int?                           // the banner that is looked at, by its number
    @ObservationIgnored private var written = ""
    @ObservationIgnored private var waitingToSend: Task<Void, Never>?
    @ObservationIgnored private var sending = false
    @ObservationIgnored private var again = false
    @ObservationIgnored private var styleChosen = false
    @ObservationIgnored private var sentAt: [String: Double] = [:]

    // The Live Activity.
    var aStatus = "På väg" { didSet { if aStatus != oldValue { activityChanged() } } }
    var aDriver = "Sara" { didSet { if aDriver != oldValue { activityChanged() } } }
    var aMinutes = 12.0 { didSet { if aMinutes != oldValue { activityChanged() } } }
    var aProgress = 45.0 { didSet { if aProgress != oldValue { activityChanged() } } }
    var present = false
    var held = false                                     // iOS hands on one update a second at the most: the activity is "chatty"
    var library = true
    var activityInfo = "Väntar på appen…"
    var activitySize = CGSize.zero            // the view as the system's renderer made it, in points
    var activityLayer = CGSize.zero           // and the most it may take, which is what the surface holds
    var activityLine = Line(text: "Inget ändrat än.")
    var activityTimeline: [Entry] = []
    @ObservationIgnored private var filledFor: String?
    @ObservationIgnored private var filling = false
    @ObservationIgnored private var lastTold: Double?
    @ObservationIgnored private var shownActivity = ""
    @ObservationIgnored private var told: Int?
    @ObservationIgnored private var drawn: Int?

    // The widget.
    var family = "systemSmall"
    var wTitle = "Paket från Lådan" { didSet { if wTitle != oldValue { widgetChanged() } } }
    var wStatus = "På väg" { didSet { if wStatus != oldValue { widgetChanged() } } }
    var wMinutes = 12.0 { didSet { if wMinutes != oldValue { widgetChanged() } } }
    var wProgress = 40.0 { didSet { if wProgress != oldValue { widgetChanged() } } }
    var widgetSize = CGSize(width: 161, height: 161)
    var widgetCorner = 22.0
    var widgetMissing: String?
    var widgetLine = Line(text: "Inget ändrat än.")
    var widgetTimeline: [Entry] = []
    @ObservationIgnored private var widgetFilled = false
    @ObservationIgnored private var familyShown = false

    @ObservationIgnored private var activityPace: Pace!
    @ObservationIgnored private var widgetPace: Pace!
    @ObservationIgnored private var following: Task<Void, Never>?
    @ObservationIgnored private var looking: Timer?
    @ObservationIgnored private var asking: Set<String> = []
    @ObservationIgnored var tried: (([Int]) -> Void)?

    init(server: Server, tab: Part) {
        self.server = server
        activityPace = Pace(surface: lock) { [unowned self] wanted in await self.wish(wanted) }
        activityPace.drawn = { [unowned self] milliseconds in
            self.tries.append(milliseconds)
            self.drawn = milliseconds
            self.sayActivity()
        }
        widgetPace = Pace(surface: shelf) { [unowned self] data in await self.sendWidget(data) }
        widgetPace.drawn = { [unowned self] milliseconds in
            self.tries.append(milliseconds)
            self.widgetLine = Line(text: "Widgeten ritades om \(milliseconds) ms efter att ändringen gick.", kind: .good)
            self.widgetTimeline.insert(Entry(text: hms(Date().timeIntervalSince1970) + " · ny bild", milliseconds: milliseconds), at: 0)
            self.widgetTimeline = Array(self.widgetTimeline.prefix(6))
        }
        written = Self.pretty(payload())
        json = written
        following = server.events({ [weak self] on in self?.connected = on }, { [weak self] event in self?.happened(event) })
        looking = Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] _ in
            Task { @MainActor in self?.look() }
        }
        Task {
            let features = await server.ask("/features")
            device = features["device"] as? String ?? ""
            bundle = features["bundle"] as? String ?? ""
            activities = features["activities"] as? Bool ?? false
            _ = await server.ask("/settings")
            self.tab = activities ? tab : .notis
            look()
        }
    }

    // The pictures the window shows are asked for every second: that is what keeps the device drawing them, and how
    // the window learns of surfaces that took others' place (another activity, another size). Each is asked for as
    // many pixels wide as the window shows it: the screen as its view measures it, the activity and the widget a
    // point for a point, so that a pixel the device draws is a pixel of the display.
    private func look() {
        let scale = SurfaceView.pixelsToAPoint
        lock.wanted = Int((activityLayer.width * scale).rounded())
        island.wanted = present ? Int((Studio.islandWidth * scale).rounded()) : 0
        shelf.wanted = Int((widgetSize.width * scale).rounded())
        for surface in [screen] + (tab == .activity ? [lock, island] : tab == .widget ? [shelf] : []) where !asking.contains(surface.what) && surface.wanted > 0 {
            asking.insert(surface.what)
            Task {
                // The screen is the thing looked at where a notification is edited; beside an activity or a
                // widget it gets half the pictures, so that the compositor has its time for the thing that changes.
                let rate = surface === screen && tab != .notis ? 30 : 60
                let answer = await server.ask("/surface/\(surface.what)?pixels=\(surface.wanted)&rate=\(rate)")
                if let numbers = answer["surfaces"] as? [NSNumber], let control = answer["control"] as? NSNumber {
                    surface.open(numbers.map(\.uint32Value), control: control.uint32Value)    // the ones that were are kept until others come
                }
                if surface.missing != answer["error"] as? String { surface.missing = answer["error"] as? String }
                asking.remove(surface.what)
            }
        }
    }

    /// How wide the island's strip is shown, in the window's points: the device's screen half as large again, which
    /// is what the column has room for.
    static let islandWidth: CGFloat = 600

    private func chose() {
        guard tab != .notis else { return }
        Task { _ = await server.ask("/leverans/front", [:]) }
        if tab == .widget && !familyShown { choose(family: family) }
        look()
    }

    // MARK: The notification

    func payload() -> [String: Any] {
        let trimmed = { (text: String) in text.trimmingCharacters(in: .whitespacesAndNewlines) }
        var alert: [String: Any] = ["title": trimmed(title), "body": trimmed(body)]
        if !trimmed(subtitle).isEmpty { alert["subtitle"] = trimmed(subtitle) }
        var aps: [String: Any] = ["alert": alert]
        if !sound.isEmpty { aps["sound"] = sound }
        if let number = Int(trimmed(badge)) { aps["badge"] = number }
        if !trimmed(thread).isEmpty { aps["thread-id"] = trimmed(thread) }
        if !level.isEmpty { aps["interruption-level"] = level }
        return ["aps": aps]
    }

    static func pretty(_ value: Any) -> String {
        let data = try? JSONSerialization.data(withJSONObject: value, options: [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes])
        return data.flatMap { String(data: $0, encoding: .utf8) } ?? "{}"
    }

    private var name: String {
        let trimmed = identifier.trimmingCharacters(in: .whitespaces)
        return trimmed.isEmpty ? "studio-1" : trimmed
    }

    private func notisChanged(wait: TimeInterval = 0.25) {
        if !handmade {
            written = Self.pretty(payload())
            if json != written { json = written }
        }
        soon(wait)
    }

    private func jsonChanged() {
        guard json != written else { return }             // written by the fields, not by hand
        handmade = true
        soon(0.6)
    }

    func takeFields() {
        handmade = false
        notisChanged(wait: 0.01)
    }

    private func soon(_ wait: TimeInterval) {
        waitingToSend?.cancel()
        waitingToSend = Task {
            try? await Task.sleep(nanoseconds: UInt64(wait * 1_000_000_000))
            if !Task.isCancelled { send() }
        }
    }

    func send() {
        waitingToSend?.cancel()
        if sending { again = true; return }
        guard let sent = (try? JSONSerialization.jsonObject(with: Data(json.utf8))) as? [String: Any] else {
            notisLine = Line(text: "Det som skickas är inte giltig JSON.", kind: .bad)
            return
        }
        sending = true
        let id = name
        notisLine = Line(text: "Skickar \(id)…", kind: .busy)
        Task {
            let answer = await server.ask("/post", ["identifier": id, "payload": sent])
            if let error = answer["error"] as? String {
                notisLine = Line(text: (answer["unreachable"] != nil ? "Studion svarar inte: " : "Enheten svarade: ") + error, kind: .bad)
            } else {
                sentAt[id] = Date().timeIntervalSince1970
                notisLine = Line(text: "Levererad som \(id) \(hms(sentAt[id]!)). Väntar på bannern…", kind: .busy)
            }
            sending = false
            if again { again = false; send() }
        }
    }

    func fresh() {
        if let found = identifier.range(of: #"\d+$"#, options: .regularExpression), let number = Int(identifier[found]) {
            identifier = String(identifier[..<found.lowerBound]) + String(number + 1)
        } else {
            identifier += "-2"
        }
        soon(0.01)
    }

    func withdraw() {
        waitingToSend?.cancel()
        let id = name
        Task {
            let answer = await server.ask("/withdraw", ["identifier": id])
            notisLine = (answer["error"] as? String).map { Line(text: "Enheten svarade: " + $0, kind: .bad) } ?? Line(text: "\(id) är borttagen.", kind: .good)
        }
    }

    func choose(style: String) {
        styleChosen = true
        self.style = style
        Task {
            let answer = await server.ask("/settings", ["style": style])
            if let error = answer["error"] as? String { notisLine = Line(text: "Enheten svarade: " + error, kind: .bad) }
        }
    }

    // MARK: The Live Activity

    func contentState() -> [String: Any] {
        let status = aStatus.trimmingCharacters(in: .whitespaces), driver = aDriver.trimmingCharacters(in: .whitespaces)
        return ["status": status.isEmpty ? "–" : status, "minutes": Int(aMinutes.rounded()), "progress": (aProgress.rounded() / 100),
                "driver": driver.isEmpty ? "–" : driver]
    }

    private func activityChanged() {
        guard present, !filling else { return }           // a new one is started with the button
        activityPace.change(["state": contentState()])
    }

    func start() {
        activityPace.change(["state": contentState()])
    }

    func end() {
        activityPace.change(["end": true])
    }

    func preset(status: String, minutes: Double, progress: Double) {
        filling = true
        aStatus = status
        aMinutes = minutes
        aProgress = progress
        filling = false
        activityChanged()
    }

    private func wish(_ wanted: [String: Any]) async -> Bool {
        told = nil
        drawn = nil
        let answer = await server.ask("/activity", ["activity": wanted])
        if let error = answer["error"] as? String {
            activityLine = Line(text: "Studion svarade: " + error, kind: .bad)
            return false
        }
        if told == nil && drawn == nil {
            activityLine = Line(text: wanted["end"] != nil ? "Appen ombedd att avsluta aktiviteten…" : "Hos appen. Väntar på systemet…", kind: .busy)
        }
        return true
    }

    // What is known of the last change: when the system had it (liveactivitiesd told the home screen) and when the
    // view had new pixels; either can come first.
    private func sayActivity() {
        var parts: [String] = []
        if let told { parts.append("Systemet hade ändringen efter \(told) ms") }
        if let drawn { parts.append((parts.isEmpty ? "Vyn" : "vyn") + " ritades om efter \(drawn) ms") }
        if !parts.isEmpty { activityLine = Line(text: parts.joined(separator: ", ") + ".", kind: .good) }
        if let drawn, !activityTimeline.isEmpty, activityTimeline[0].milliseconds == nil { activityTimeline[0].milliseconds = drawn }
    }

    // MARK: The widget

    func widgetData() -> [String: Any] {
        let title = wTitle.trimmingCharacters(in: .whitespaces), status = wStatus.trimmingCharacters(in: .whitespaces)
        return ["title": title.isEmpty ? "–" : title, "status": status.isEmpty ? "–" : status, "minutes": Int(wMinutes.rounded()),
                "progress": wProgress.rounded() / 100]
    }

    private func widgetChanged() {
        guard !filling else { return }
        widgetFilled = true
        widgetPace.change(widgetData())
    }

    func widgetPreset(status: String, minutes: Double, progress: Double) {
        filling = true
        wStatus = status
        wMinutes = minutes
        wProgress = progress
        filling = false
        widgetChanged()
    }

    private func sendWidget(_ data: [String: Any]) async -> Bool {
        let answer = await server.ask("/widget", ["widget": data])
        if let error = answer["error"] as? String {
            widgetLine = Line(text: "Studion svarade: " + error, kind: .bad)
            return false
        }
        return true
    }

    func choose(family: String) {
        self.family = family
        familyShown = true
        widgetMissing = nil
        shelf.close()
        Task {
            let answer = await server.ask("/widget/family", ["family": family])
            if let error = answer["error"] as? String {
                widgetMissing = error
                widgetLine = Line(text: "Enheten svarade: " + error, kind: .bad)
            }
            look()
        }
    }

    // MARK: What the device says

    private func happened(_ event: [String: Any]) {
        switch event["type"] as? String {
        case "banner":
            guard let index = event["index"] as? Int, !stills.contains(where: { $0.id == index }) else { return }
            let still = Still(id: index, taken: event["taken"] as? Double ?? 0, identifier: event["identifier"] as? String ?? "", after: event["after"] as? Double)
            stills.insert(still, at: 0)
            stills = Array(stills.prefix(8))
            shown = index
            if sentAt[still.identifier] != nil, let after = still.after {
                notisLine = Line(text: "\(still.identifier) visades som banner \(String(format: "%.1f", after).replacingOccurrences(of: ".", with: ",")) s efter att den skickades.", kind: .good)
            }
            Task {
                let picture = await server.picture("/banner/\(index).png")
                if let at = stills.firstIndex(where: { $0.id == index }) { stills[at].picture = picture }
            }
        case "settings":
            if !styleChosen, let style = event["style"] as? String { self.style = style }
            if let authorization = event["authorization"] as? String, authorization != "authorized" {
                notisLine = Line(text: "Appen får inte visa notiser än (\(authorization)).", kind: .bad)
            }
        case "activity":
            showActivity(event)
        case "widget":
            if let error = event["error"] as? String {
                widgetMissing = error
            } else if let width = event["width"] as? Double, let height = event["height"] as? Double {
                widgetSize = CGSize(width: width, height: height)
                widgetCorner = event["corner"] as? Double ?? 22
            }
        default:
            break
        }
    }

    private func showActivity(_ event: [String: Any]) {
        present = event["present"] as? Bool ?? false
        held = event["held"] as? Bool ?? false
        library = event["library"] as? Bool ?? false
        activitySize = CGSize(width: event["width"] as? Double ?? 0, height: event["height"] as? Double ?? 0)
        activityLayer = CGSize(width: event["layerWidth"] as? Double ?? 0, height: event["layerHeight"] as? Double ?? 0)
        let app = event["app"] as? [String: Any] ?? [:], said = app["said"] as? [String] ?? []
        let state = app["activity"] as? [String: Any], identifier = event["identifier"] as? String ?? ""
        // The editors start from what the device shows: an activity's content as the app has it, once for each
        // activity, and the widget's data once.
        if identifier != shownActivity {                  // another activity has another surface: asked for at once
            shownActivity = identifier
            look()
        }
        if present, let state, state["id"] as? String == identifier, filledFor != identifier {
            filledFor = identifier
            filling = true
            aStatus = state["status"] as? String ?? aStatus
            aMinutes = (state["minutes"] as? Double) ?? aMinutes
            if let progress = state["progress"] as? Double { aProgress = (progress * 100).rounded() }
            aDriver = state["driver"] as? String ?? aDriver
            filling = false
        }
        if let data = app["widget"] as? [String: Any], !widgetFilled {
            widgetFilled = true
            filling = true
            wTitle = data["title"] as? String ?? wTitle
            wStatus = data["status"] as? String ?? wStatus
            wMinutes = (data["minutes"] as? Double) ?? wMinutes
            if let progress = data["progress"] as? Double { wProgress = (progress * 100).rounded() }
            filling = false
        }
        if present {
            let ofApp = state.map { " · appen: \($0["status"] as? String ?? "–"), \(($0["minutes"] as? Int) ?? 0) min" } ?? ""
            activityInfo = "Aktiv · " + String(identifier.prefix(8)) + ofApp
        } else {
            activityInfo = app["enabled"] as? Bool == false ? "Live Activities är avslagna för appen." : "Ingen aktivitet. Starta en med knappen."
        }
        if let toldAt = event["told"] as? Double, toldAt != lastTold {
            lastTold = toldAt
            let dismissed = event["dismissed"] as? Bool ?? false
            // What the app last said of its activity rather than of its widget, without the time it begins with.
            let lines = said.map { line in String(line.drop(while: { $0 != " " }).dropFirst()) }
            let words = lines.last(where: { !$0.hasPrefix("widget") }) ?? "ändrad"
            let short = words.replacingOccurrences(of: #"\b([0-9A-F]{8})(-[0-9A-F]{4}){3}-[0-9A-F]{12}\b"#, with: "$1", options: .regularExpression)
            activityTimeline.insert(Entry(text: hms(toldAt) + " · " + (dismissed ? "avslutad, borta från låsskärmen" : short)), at: 0)
            activityTimeline = Array(activityTimeline.prefix(6))
            if let milliseconds = event["milliseconds"] as? Int {
                told = milliseconds
                sayActivity()
            }
        }
    }

    // MARK: Trying it without a person

    @ObservationIgnored private var tries: [Int] = []

    /// Eight changes of that thing, each made when the picture is at rest after the one before, and the milliseconds
    /// from each one's going to its first new pixels.
    /// The activity's minutes moved as a hand on the slider moves them, a step at every sixtieth of a second for three
    /// seconds: how many changes went, how often the picture had other pixels and the longest it went without while
    /// the hand moved, and how long after the last step it was at rest.
    func drag(_ said: @escaping (String) -> Void) {
        tab = .activity
        Task {
            try? await Task.sleep(nanoseconds: 4_000_000_000)
            let before = activityPace.sent, began = Date()
            lock.changes = []
            for step in 0..<180 {
                aMinutes = Double(abs((step % 120) - 60))
                try? await Task.sleep(nanoseconds: 16_000_000)
            }
            let ended = Date()
            while Date().timeIntervalSince(lock.changed) < 0.4 || Date().timeIntervalSince(ended) < 2.5 {
                try? await Task.sleep(nanoseconds: 10_000_000)
            }
            let moments = (lock.changes ?? []).filter { $0 <= ended }
            let waits = zip(moments, moments.dropFirst()).map { Int($1.timeIntervalSince($0) * 1000) }.sorted(by: >)
            said("dragged: 180 steps in \(String(format: "%.2f", ended.timeIntervalSince(began))) s, \(activityPace.sent - before) changes went; "
                 + "other pixels \(moments.count) times meanwhile, the longest waits for them \(Array(waits.prefix(3))) ms; "
                 + "at rest \(Int(lock.changed.timeIntervalSince(ended) * 1000)) ms after the last step, which was at \(String(format: "%.3f", ended.timeIntervalSince1970))")
            lock.changes = nil
        }
    }

    func tryOut(_ what: Part) {
        tab = what
        Task {
            try? await Task.sleep(nanoseconds: 4_000_000_000)
            tries = []
            for step in 1...8 {
                if what == .activity {
                    aMinutes = Double(60 - step * 4)
                } else {
                    wMinutes = Double(60 - step * 4)
                }
                try? await Task.sleep(nanoseconds: 1_600_000_000)
            }
            tried?(tries)
        }
    }
}

// MARK: The window's views

struct StatusLine: View {
    let line: Line
    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 7) {
            Circle().fill(colour).frame(width: 7, height: 7).offset(y: -1)
            Text(line.text).font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
        }
    }

    private var colour: Color {
        switch line.kind {
        case .plain: return .secondary.opacity(0.5)
        case .busy: return .orange
        case .good: return .green
        case .bad: return .red
        }
    }
}

struct Measure: View {
    let title: String
    @Binding var value: Double
    let range: ClosedRange<Double>
    let unit: String
    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack {
                Text(title)
                Spacer()
                Text("\(Int(value.rounded())) \(unit)").monospacedDigit().foregroundStyle(.secondary)
            }
            Slider(value: $value, in: range, step: 1)
        }
    }
}

struct Presets: View {
    let choose: @MainActor (String, Double, Double) -> Void
    let progress: [Double]
    var body: some View {
        HStack(spacing: 6) {
            Button("Packas") { choose("Packas", 25, progress[0]) }
            Button("På väg") { choose("På väg", 12, progress[1]) }
            Button("Strax framme") { choose("Strax framme", 2, progress[2]) }
            Button("Levererad") { choose("Levererad", 0, progress[3]) }
        }
        .controlSize(.small)
        .lineLimit(1)
    }
}

struct NotisEditor: View {
    @Bindable var studio: Studio
    var body: some View {
        Form {
            Section("Innehåll") {
                TextField("Titel", text: $studio.title)
                TextField("Undertitel", text: $studio.subtitle, prompt: Text("ingen"))
                TextField("Text", text: $studio.body, axis: .vertical).lineLimit(2...5)
            }
            Section {
                HStack {
                    TextField("Notisens id", text: $studio.identifier)
                    Button("Ny notis") { studio.fresh() }
                }
                TextField("Märke", text: $studio.badge, prompt: Text("inget"))
                Picker("Ljud", selection: $studio.sound) {
                    Text("Standard").tag("default")
                    Text("Inget").tag("")
                }
                TextField("Tråd", text: $studio.thread, prompt: Text("thread-id"))
                Picker("Avbrottsnivå", selection: $studio.level) {
                    Text("Standard (active)").tag("")
                    ForEach(["passive", "active", "time-sensitive", "critical"], id: \.self) { Text($0).tag($0) }
                }
            } header: {
                Text("Leverans")
            } footer: {
                Text("Samma id byter ut notisen, som apns-collapse-id gör. Ett nytt id ger en notis till.")
            }
            Section {
                Picker("Bannerstil", selection: Binding(get: { studio.style ?? "" }, set: { studio.choose(style: $0) })) {
                    Text("Tillfällig").tag("temporary")
                    Text("Beständig").tag("persistent")
                }
                .pickerStyle(.segmented)
                .labelsHidden()
            } header: {
                Text("Bannerstil")
            } footer: {
                Text(studio.style == "persistent"
                     ? "Beständig: bannern står kvar. iOS byter inte orden i den, så studion tar bort notisen och skickar den igen vid varje ändring."
                     : studio.style == "temporary"
                     ? "Tillfällig: bannern går efter sex sekunder. En ändring blir en ny banner i den gamlas ställe, tidigast två sekunder efter att den förra kom fram."
                     : "Appens egen inställning, som i Inställningar.")
            }
            Section {
                DisclosureGroup("Det som skickas (aps-payload)") {
                    TextEditor(text: $studio.json)
                        .font(.system(.callout, design: .monospaced))
                        .frame(minHeight: 150)
                    if studio.handmade {
                        HStack {
                            Text("Ändrad för hand: fälten ovan används inte.").font(.callout).foregroundStyle(.secondary)
                            Button("Ta fälten igen") { studio.takeFields() }.buttonStyle(.link)
                        }
                    }
                }
            }
            Section {
                HStack {
                    Button("Skicka nu") { studio.send() }
                        .buttonStyle(.borderedProminent)
                        .keyboardShortcut(.return, modifiers: .command)
                    Button("Ta bort") { studio.withdraw() }
                    Spacer()
                }
                StatusLine(line: studio.notisLine)
            } footer: {
                Text("Ändringar skickas när du slutat skriva en kvarts sekund · ⌘↵ skickar genast")
            }
        }
        .formStyle(.grouped)
    }
}

struct ActivityEditor: View {
    @Bindable var studio: Studio
    var body: some View {
        Form {
            Section("Innehåll") {
                TextField("Status", text: $studio.aStatus)
                TextField("Bud", text: $studio.aDriver)
                Measure(title: "Minuter kvar", value: $studio.aMinutes, range: 0...60, unit: "min")
                Measure(title: "Förlopp", value: $studio.aProgress, range: 0...100, unit: "%")
                Presets(choose: studio.preset, progress: [10, 45, 90, 100])
            }
            Section {
                Text(studio.activityInfo).foregroundStyle(.secondary)
                HStack {
                    Button(studio.present ? "Skicka igen" : "Starta") { studio.start() }.buttonStyle(.borderedProminent)
                    Button("Avsluta") { studio.end() }.disabled(!studio.present)
                    Spacer()
                }
                StatusLine(line: studio.activityLine)
                if studio.held {
                    StatusLine(line: Line(text: "iOS släpper nu igenom högst en ändring i sekunden för den här aktiviteten: efter omkring 240 ändringar kallar systemet en aktivitet ”chatty”. En ny aktivitet börjar om: Avsluta, sedan Starta.", kind: .busy))
                }
            } header: {
                Text("Aktiviteten")
            } footer: {
                Text("Varje ändring går till appen genast, högst 12 i sekunden. iOS animerar varje ändring i knappt en sekund.")
            }
            Section {
                DisclosureGroup("Det appen får (content-state)") {
                    Text(Studio.pretty(["content-state": studio.contentState()]))
                        .font(.system(.callout, design: .monospaced))
                        .textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
        }
        .formStyle(.grouped)
    }
}

struct WidgetEditor: View {
    @Bindable var studio: Studio
    var body: some View {
        Form {
            Section("Storlek") {
                Picker("Storlek", selection: Binding(get: { studio.family }, set: { studio.choose(family: $0) })) {
                    Text("Liten").tag("systemSmall")
                    Text("Mellan").tag("systemMedium")
                    Text("Stor").tag("systemLarge")
                }
                .pickerStyle(.segmented)
                .labelsHidden()
            }
            Section {
                TextField("Rubrik", text: $studio.wTitle)
                TextField("Status", text: $studio.wStatus)
                Measure(title: "Minuter kvar", value: $studio.wMinutes, range: 0...60, unit: "min")
                Measure(title: "Förlopp", value: $studio.wProgress, range: 0...100, unit: "%")
                Presets(choose: studio.widgetPreset, progress: [10, 40, 90, 100])
                StatusLine(line: studio.widgetLine)
            } header: {
                Text("Innehåll")
            } footer: {
                Text("Varje ändring går till appen genast, högst 12 i sekunden. iOS animerar varje ändring i knappt en sekund.")
            }
            Section {
                DisclosureGroup("Det widgeten får (appens data)") {
                    Text(Studio.pretty(studio.widgetData()))
                        .font(.system(.callout, design: .monospaced))
                        .textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
        }
        .formStyle(.grouped)
    }
}

struct Panel<Content: View>: View {
    let title: String
    let note: String
    @ViewBuilder var content: Content
    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title).font(.headline)
            Text(note).font(.callout).foregroundStyle(.secondary).monospacedDigit().fixedSize(horizontal: false, vertical: true)
            content.padding(.top, 8)
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(.background.secondary, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
    }
}

struct Bench<Content: View>: View {
    var height: CGFloat = 170
    @ViewBuilder var content: Content
    var body: some View {
        ZStack { content }
            .frame(maxWidth: .infinity, minHeight: height)
            .padding(.vertical, 22)
            .background(.quaternary.opacity(0.5), in: RoundedRectangle(cornerRadius: 12, style: .continuous))
    }
}

struct Timeline: View {
    let entries: [Entry]
    var body: some View {
        VStack(spacing: 4) {
            ForEach(entries) { entry in
                HStack {
                    Text(entry.text).lineLimit(1)
                    Spacer()
                    if let milliseconds = entry.milliseconds { Text("\(milliseconds) ms") }
                }
                .font(.callout)
                .monospacedDigit()
                .foregroundStyle(.secondary)
            }
        }
    }
}

struct Facts: View {
    let title: String
    let lines: [String]
    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title).font(.headline)
            ForEach(lines, id: \.self) { line in
                Text(line).font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(.background.secondary, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
    }
}

struct Stills: View {
    let studio: Studio
    var body: some View {
        let still = studio.stills.first(where: { $0.id == studio.shown }) ?? studio.stills.first
        VStack(spacing: 14) {
            Panel(title: "Som iOS visade den",
                  note: still.map { shown in
                      "Visad \(hms(shown.taken))" + (shown.after.map { seconds in String(format: ", %.1f s efter att den skickades", seconds) } ?? "") + " · \(shown.identifier)"
                  } ?? "Bannern stannar här när enheten har tagit bort den.") {
                Bench(height: 96) {
                    if let picture = still?.picture {
                        Image(nsImage: picture).resizable().interpolation(.high).aspectRatio(contentMode: .fit).frame(maxWidth: 420).padding(.horizontal, 12)
                    } else {
                        Text("Ingen banner än. Skriv något till vänster.").foregroundStyle(.secondary)
                    }
                }
                if studio.stills.count > 1 {
                    ScrollView(.horizontal, showsIndicators: false) {
                        HStack(spacing: 8) {
                            ForEach(studio.stills) { each in
                                Button { studio.shown = each.id } label: {
                                    VStack(alignment: .leading, spacing: 2) {
                                        if let picture = each.picture {
                                            Image(nsImage: picture).resizable().aspectRatio(contentMode: .fit).frame(width: 110)
                                        }
                                        Text(hms(each.taken)).font(.caption).monospacedDigit()
                                        Text(each.identifier).font(.caption).foregroundStyle(.secondary)
                                    }
                                    .padding(4)
                                    .overlay(RoundedRectangle(cornerRadius: 8).stroke(each.id == still?.id ? Color.accentColor : .clear, lineWidth: 2))
                                }
                                .buttonStyle(.plain)
                            }
                        }
                    }
                }
            }
            Facts(title: "Så gör iOS när en notis ändras", lines: [
                "Notisservern byter ut notisen med samma id. Orden i en banner som syns byts aldrig.",
                "Tillfällig: ändringen kommer som en ny banner i den gamlas ställe, tidigast två sekunder efter att den förra kom fram, med ljud igen.",
                "Beständig: bannern står kvar tills någon gör något, och iOS väntar med ändringen så länge. Därför tar studion bort notisen och skickar den igen vid varje ändring.",
                "Skärmen till höger är enhetens egen yta, och bannern ovan en bild av den. Fönstret ritar inget av iOS."])
            Spacer(minLength: 0)
        }
    }
}

struct LockScreen: View {
    let studio: Studio
    let surface: Surface
    let island: Surface
    var body: some View {
        let size = studio.activitySize, layer = studio.activityLayer
        let there = studio.present && size.height > 0 && layer.height > 0
        VStack(spacing: 14) {
            Panel(title: "Låsskärmen",
                  note: !studio.library ? "Hemskärmsprocessen har inte studions bibliotek: inget visas här."
                        : there && surface.live ? "Ritad av systemets renderare, \(Int(size.width.rounded())) × \(Int(size.height.rounded())) punkter. Det här är enhetens egen yta."
                        : "Systemets renderare ritar appens egen vy.") {
                Bench {
                    if there {
                        // The view is there before the first picture: it is the view that takes the pictures.
                        ZStack {
                            SurfaceShow(surface: surface, share: min(1, size.height / layer.height), corner: 24)
                            if !surface.live { Text("Vyn kommer…").foregroundStyle(.secondary) }
                        }
                        .aspectRatio(layer.width / size.height, contentMode: .fit)
                        .frame(maxWidth: layer.width)
                        .padding(.horizontal, 16)
                    } else {
                        Text("Ingen Live Activity. Starta en till vänster.").foregroundStyle(.secondary)
                    }
                }
                Timeline(entries: studio.activityTimeline)
            }
            Panel(title: "Dynamic Island",
                  note: island.live && island.missing == nil && studio.present
                        ? "Överst på enhetens skärm, förstorat. Den kompakta formen: appens vy till vänster och till höger om kameran."
                        : "Den nyaste aktiviteten visas här i sin kompakta form.") {
                Bench(height: 60) {
                    // The view is there before the first picture: it is the view that takes the pictures.
                    ZStack {
                        SurfaceShow(surface: island, corner: 10)
                            .opacity(island.live && island.missing == nil && studio.present ? 1 : 0)
                        if !studio.present {
                            Text("Ingen Live Activity.").foregroundStyle(.secondary)
                        } else if let missing = island.missing {
                            Text(missing == "there is no island" ? "Ön kommer…" : "Enheten visar ingen ö: \(missing)").foregroundStyle(.secondary)
                        } else if !island.live {
                            Text("Ön kommer…").foregroundStyle(.secondary)
                        }
                    }
                    .aspectRatio(island.pixels.height > 0 ? island.pixels.width / island.pixels.height : 402.0 / 64.67, contentMode: .fit)
                    .frame(maxWidth: Studio.islandWidth)
                    .padding(.horizontal, 16)
                }
            }
            Facts(title: "Så visar iOS en Live Activity", lines: [
                "Appen startar och ändrar aktiviteten med ActivityKit. liveactivitiesd håller den och berättar för den som visar den, på en telefon SpringBoard.",
                "Vyn ritas av systemets renderare (WidgetRenderer_Activities) av det appens widget-extension gjort av innehållet. Renderaren animerar ändringar, som siffror med contentTransition(.numericText).",
                "Här tar hemskärmsprocessen emot vyn som SpringBoard gör, och fönstret visar ytan den ritas i. Plattan bakom har appens activityBackgroundTint; den plattan ritar attrapp.",
                "I Dynamic Island ritar samma renderare appens kompakta vyer, och iOS egen vy för ön bestämmer hur bred den blir och var vyerna hamnar. Statusraden flyttar sig själv. Den svarta formen ritar attrapp; på en telefon ritar SpringBoard den runt kameran."])
            Spacer(minLength: 0)
        }
    }
}

struct Shelf: View {
    let studio: Studio
    let surface: Surface
    var body: some View {
        let size = studio.widgetSize
        VStack(spacing: 14) {
            Panel(title: "Hemskärmen",
                  note: surface.live ? "Ritad av systemets renderare, \(Int(size.width)) × \(Int(size.height)) punkter, ungefär som på en iPhone 18 Pro. Det här är enhetens egen yta."
                        : "Systemets renderare ritar appens widget.") {
                Bench(height: 180) {
                    if let missing = studio.widgetMissing {
                        Text("Ingen widget: " + missing).foregroundStyle(.secondary)
                    } else {
                        ZStack {
                            SurfaceShow(surface: surface, corner: studio.widgetCorner)
                            if !surface.live { Text("Widgeten kommer…").foregroundStyle(.secondary) }
                        }
                        .aspectRatio(size.width / size.height, contentMode: .fit)
                        .frame(maxWidth: size.width, maxHeight: size.height)
                    }
                }
                Timeline(entries: studio.widgetTimeline)
            }
            Facts(title: "Så ändras en widget i iOS", lines: [
                "Appen skriver det widgeten ska visa där widgeten kan läsa det (här i appgruppens mapp) och ber WidgetKit ladda om tidslinjen: WidgetCenter.shared.reloadTimelines(ofKind:).",
                "chronod frågar appens widget-extension efter en ny tidslinje, och systemets renderare ritar den i hemskärmens värd för widgeten. En app i bakgrunden har en budget för omladdningar; en app som syns har ingen.",
                "Här har hemskärmsprocessen en värd av samma slag som SpringBoards hemskärm. Allt i rutan ritar systemet; storleken räknar SpringBoard annars fram ur sitt ikonrutnät, och här är den uppskattad."])
            Spacer(minLength: 0)
        }
    }
}

struct Phone: View {
    let studio: Studio
    let surface: Surface
    var body: some View {
        let pixels = surface.pixels
        let shape = pixels.height > 0 ? pixels.width / pixels.height : 1206.0 / 2622.0
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text("Skärmen just nu").font(.headline)
                Spacer()
                Circle().fill(studio.connected && surface.live ? Color.green : .orange).frame(width: 7, height: 7)
                Text(studio.connected ? (surface.live ? "Live" : "Väntar på enheten…") : "Ansluter…").font(.callout).foregroundStyle(.secondary)
            }
            // The view is there before the first picture: it says how many pixels wide the device is to draw.
            GeometryReader { space in
                let width = min(space.size.width, space.size.height * shape)
                ZStack {
                    SurfaceShow(surface: surface, corner: 12, measures: true)
                    if !surface.live {
                        RoundedRectangle(cornerRadius: 12, style: .continuous).fill(.quaternary)
                        Text(!studio.connected ? "Väntar på studions server…" : surface.missing == nil ? "Skärmen kommer…" : "Enheten ritar ingen skärm som fönstret kan öppna.")
                            .foregroundStyle(.secondary).multilineTextAlignment(.center).padding()
                    }
                }
                .frame(width: width, height: width / shape)
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
            }
            Text(pixels.width > 0 ? "\(Int(pixels.width)) × \(Int(pixels.height)) bildpunkter, enhetens egen yta" : " ")
                .font(.caption).foregroundStyle(.tertiary).monospacedDigit()
        }
    }
}

struct StudioView: View {
    @Bindable var studio: Studio
    var body: some View {
        HStack(spacing: 0) {
            VStack(spacing: 0) {
                if studio.activities {
                    Picker("Vad som ändras", selection: $studio.tab) {
                        ForEach(Part.allCases) { Text($0.title).tag($0) }
                    }
                    .pickerStyle(.segmented)
                    .labelsHidden()
                    .padding(.horizontal, 20)
                    .padding(.top, 14)
                    .padding(.bottom, 2)
                }
                switch studio.tab {
                case .notis: NotisEditor(studio: studio)
                case .activity: ActivityEditor(studio: studio)
                case .widget: WidgetEditor(studio: studio)
                }
            }
            .frame(width: 380)
            Divider()
            HStack(alignment: .top, spacing: 20) {
                Group {
                    switch studio.tab {
                    case .notis: Stills(studio: studio)
                    case .activity: LockScreen(studio: studio, surface: studio.lock, island: studio.island)
                    case .widget: Shelf(studio: studio, surface: studio.shelf)
                    }
                }
                .frame(minWidth: 380, maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
                Phone(studio: studio, surface: studio.screen)
                    .frame(minWidth: 240, idealWidth: 330, maxWidth: 360, maxHeight: .infinity)
            }
            .padding(20)
        }
        .frame(minWidth: 1080, minHeight: 700)
    }
}

// MARK: The program

/// The window as the window server has it, for --picture. The call is not in the SDK any more; a process may still
/// have a picture of its own windows, and needs no permission for those.
func pictureOf(_ window: NSWindow) -> CGImage? {
    typealias Take = @convention(c) (CGRect, UInt32, UInt32, UInt32) -> Unmanaged<CGImage>?
    guard let symbol = dlsym(UnsafeMutableRawPointer(bitPattern: -2), "CGWindowListCreateImage") else { return nil }
    let take = unsafeBitCast(symbol, to: Take.self)
    return take(.null, 1 << 3, UInt32(window.windowNumber), 1 << 0)?.takeRetainedValue()     // this window only, without its shadow
}

@MainActor final class Program: NSObject, NSApplicationDelegate {
    private var window: NSWindow!
    private var studio: Studio!
    private let given: [String: String]

    override init() {
        var given: [String: String] = [:]
        for argument in CommandLine.arguments.dropFirst() where argument.hasPrefix("--") {
            let parts = argument.dropFirst(2).split(separator: "=", maxSplits: 1).map(String.init)
            given[parts[0]] = parts.count > 1 ? parts[1] : ""
        }
        self.given = given
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        let address = URL(string: given["server"] ?? "http://127.0.0.1:8767/") ?? URL(string: "http://127.0.0.1:8767/")!
        studio = Studio(server: Server(address: address), tab: Part(rawValue: given["tab"] ?? "") ?? .notis)
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1240, height: 820), styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = "Studio"
        window.contentViewController = NSHostingController(rootView: StudioView(studio: studio))
        window.setContentSize(NSSize(width: 1240, height: 820))
        window.center()
        window.setFrameAutosaveName("attrapp-studio")
        NSApp.mainMenu = menu()
        if given["behind"] != nil {
            window.orderBack(nil)
        } else {
            window.makeKeyAndOrderFront(nil)
            NSApp.activate()
        }
        if given["try"] == "drag" {
            studio.drag { words in
                print(words)
                fflush(stdout)
            }
        } else if let tried = Part(rawValue: given["try"] ?? "") {
            studio.tried = { milliseconds in
                print("tried \(tried.rawValue): \(milliseconds)")
                fflush(stdout)
            }
            studio.tryOut(tried)
        }
        if let path = given["picture"] {
            DispatchQueue.main.asyncAfter(deadline: .now() + (Double(given["after"] ?? "") ?? 6)) { [self] in
                let image = pictureOf(window)
                let written = image.flatMap { NSBitmapImageRep(cgImage: $0).representation(using: .png, properties: [:]) }
                    .map { (try? $0.write(to: URL(fileURLWithPath: path))) != nil } ?? false
                print(written ? "picture \(path): \(image!.width) × \(image!.height)" : "no picture: the window server gave none")
                print("frames: screen \(studio.screen.frames), activity \(studio.lock.frames), widget \(studio.shelf.frames)")
                fflush(stdout)
                NSApp.terminate(nil)
            }
        }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        true
    }

    // Without an Edit menu the fields take no ⌘C and ⌘V.
    private func menu() -> NSMenu {
        let main = NSMenu()
        let add = { (title: String, items: [(String, Selector, String)]) in
            let item = NSMenuItem(), menu = NSMenu(title: title)
            for (name, action, key) in items {
                menu.addItem(name.isEmpty ? .separator() : NSMenuItem(title: name, action: action, keyEquivalent: key))
            }
            item.submenu = menu
            main.addItem(item)
        }
        add("Studio", [("Göm Studio", #selector(NSApplication.hide(_:)), "h"), ("", #selector(NSApplication.hide(_:)), ""), ("Avsluta Studio", #selector(NSApplication.terminate(_:)), "q")])
        add("Redigera", [("Ångra", Selector(("undo:")), "z"), ("Gör om", Selector(("redo:")), "Z"), ("", #selector(NSText.cut(_:)), ""),
                         ("Klipp ut", #selector(NSText.cut(_:)), "x"), ("Kopiera", #selector(NSText.copy(_:)), "c"), ("Klistra in", #selector(NSText.paste(_:)), "v"),
                         ("Markera allt", #selector(NSText.selectAll(_:)), "a")])
        add("Fönster", [("Minimera", #selector(NSWindow.performMiniaturize(_:)), "m"), ("Stäng", #selector(NSWindow.performClose(_:)), "w")])
        return main
    }
}

MainActor.assumeIsolated {
    let application = NSApplication.shared
    let program = Program()
    application.delegate = program
    application.setActivationPolicy(CommandLine.arguments.contains("--behind") ? .accessory : .regular)
    application.run()
}
