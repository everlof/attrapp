import CoreLocation
import CoreMotion
import OSLog
import SwiftUI
import UIKit

// What an app is told of the phone's motion, written as apps ask: every CMMotionManager update with a handler on a
// queue of its own, the pedometer since the app opened, the relative altitude, the activity, shakes through the
// window's motionEnded, the way SwiftUI apps catch them, and the head's motion from AirPods with a delegate that is told
// when they connect, and the compass from CoreLocation, with the place when the app may know it. Nothing is checked
// for availability first, as many apps do not; what each class says of it is shown. Each change is in the log, and twice a second in Documents/moves.json for
// experiments/motion_device.py.
@main
struct MovesApp: App {
    @StateObject private var moves = Moves()

    var body: some Scene {
        WindowGroup {
            ContentView(moves: moves)
        }
    }
}

extension Notification.Name {
    static let shaken = Notification.Name("dev.scratch.simulacrum.moves.shaken")
}

// UIKit hands a shake to the first responder and up the chain to the window; SwiftUI has no handler of its own.
extension UIWindow {
    open override func motionEnded(_ motion: UIEvent.EventSubtype, with event: UIEvent?) {
        if motion == .motionShake {
            NotificationCenter.default.post(name: .shaken, object: nil)
        }
        super.motionEnded(motion, with: event)
    }
}

private func degrees(_ radians: Double) -> Double { radians * 180 / .pi }

private func rounded(_ value: Double, _ places: Double = 3) -> Double {
    let scale = pow(10, places)
    return (value * scale).rounded() / scale
}

private func triple(_ x: Double, _ y: Double, _ z: Double) -> [Double] { [rounded(x), rounded(y), rounded(z)] }

// CMHeadphoneMotionManager's delegate, told on the queue the head's motion comes on.
final class HeadListener: NSObject, CMHeadphoneMotionManagerDelegate {
    var changed: (Bool) -> Void = { _ in }

    func headphoneMotionManagerDidConnect(_ manager: CMHeadphoneMotionManager) { changed(true) }

    func headphoneMotionManagerDidDisconnect(_ manager: CMHeadphoneMotionManager) { changed(false) }
}

// CLLocationManager's delegate, told on the main thread, where the manager was made: the heading, and the place, which
// the heading's true north needs. Updates of the place start once the app may have them; it asks for nothing, and the
// journeys give it the location before it opens, as a test's setup gives a permission.
final class CompassListener: NSObject, CLLocationManagerDelegate {
    var turned: (CLHeading) -> Void = { _ in }
    var placed: (CLLocation) -> Void = { _ in }

    func locationManager(_ manager: CLLocationManager, didUpdateHeading newHeading: CLHeading) { turned(newHeading) }

    func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]) {
        if let last = locations.last { placed(last) }
    }

    func locationManager(_ manager: CLLocationManager, didFailWithError error: Error) {}

    func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        if [.authorizedWhenInUse, .authorizedAlways].contains(manager.authorizationStatus) { manager.startUpdatingLocation() }
    }
}

final class Moves: ObservableObject {
    private let log = Logger(subsystem: "dev.scratch.simulacrum.moves", category: "motion")
    private let manager = CMMotionManager()
    private let pedometer = CMPedometer()
    private let altimeter = CMAltimeter()
    private let activities = CMMotionActivityManager()
    private let headphones = CMHeadphoneMotionManager()
    private let listener = HeadListener()
    private let compass = CLLocationManager()
    private let compassListener = CompassListener()
    private let queue = OperationQueue()
    private let opened = Date()
    private let lock = NSLock()

    // What came, kept by the handlers on their queue and read by the timer on the main queue.
    private var counts = ["accelerometer": 0, "gyro": 0, "magnetometer": 0, "deviceMotion": 0, "pedometer": 0, "altitude": 0, "activity": 0,
                          "headphones": 0, "heading": 0]
    private var head: CMDeviceMotion?
    private var headConnected = false
    private var headEvents: [String] = []
    private var acceleration: CMAcceleration?
    private var peak = 0.0
    private var rotation: CMRotationRate?
    private var field: CMMagneticField?
    private var motion: CMDeviceMotion?
    private var walked: CMPedometerData?
    private var walkedError: Int?
    private var altitude: CMAltitudeData?
    private var activity: CMMotionActivity?
    private var lastTimestamp = 0.0
    private var shakes = 0
    private var heading: CLHeading?
    private var place: CLLocation?
    private var timer: Timer?

    @Published var available = "available: …"
    @Published var accelerometer = "accelerometer: …"
    @Published var gyro = "gyro: …"
    @Published var attitude = "attitude: …"
    @Published var gravity = "gravity: …"
    @Published var steps = "steps: …"
    @Published var height = "altitude: …"
    @Published var moving = "activity: …"
    @Published var shaken = "shakes: 0"
    @Published var permission = "motion permission: …"
    @Published var headWords = "head: …"
    @Published var compassWords = "compass: …"

    init() {
        queue.name = "moves"
        queue.maxConcurrentOperationCount = 1
        manager.accelerometerUpdateInterval = 0.05
        manager.gyroUpdateInterval = 0.05
        manager.magnetometerUpdateInterval = 0.1
        manager.deviceMotionUpdateInterval = 1.0 / 30
        manager.startAccelerometerUpdates(to: queue) { [weak self] data, _ in
            guard let self, let data else { return }
            self.took("accelerometer", data.timestamp) {
                self.acceleration = data.acceleration
                let a = data.acceleration
                self.peak = max(self.peak, (a.x * a.x + a.y * a.y + a.z * a.z).squareRoot())
            }
        }
        manager.startGyroUpdates(to: queue) { [weak self] data, _ in
            guard let self, let data else { return }
            self.took("gyro", data.timestamp) { self.rotation = data.rotationRate }
        }
        manager.startMagnetometerUpdates(to: queue) { [weak self] data, _ in
            guard let self, let data else { return }
            self.took("magnetometer", data.timestamp) { self.field = data.magneticField }
        }
        manager.startDeviceMotionUpdates(using: .xArbitraryZVertical, to: queue) { [weak self] data, _ in
            guard let self, let data else { return }
            self.took("deviceMotion", data.timestamp) { self.motion = data }
        }
        pedometer.startUpdates(from: opened) { [weak self] data, error in
            guard let self else { return }
            self.took("pedometer", nil) {
                if let data { self.walked = data }
                self.walkedError = (error as NSError?)?.code
            }
        }
        altimeter.startRelativeAltitudeUpdates(to: queue) { [weak self] data, _ in
            guard let self, let data else { return }
            self.took("altitude", data.timestamp) { self.altitude = data }
        }
        activities.startActivityUpdates(to: queue) { [weak self] data in
            guard let self, let data else { return }
            self.took("activity", nil) { self.activity = data }
        }
        listener.changed = { [weak self] connected in
            guard let self else { return }
            self.took("headphoneEvent", nil) {
                self.headConnected = connected
                self.headEvents.append(connected ? "connected" : "disconnected")
            }
            self.log.notice("headphones \(connected ? "connected" : "disconnected", privacy: .public)")
        }
        headphones.delegate = listener
        headphones.startDeviceMotionUpdates(to: queue) { [weak self] data, _ in
            guard let self, let data else { return }
            self.took("headphones", nil) { self.head = data }
        }
        compassListener.turned = { [weak self] heading in self?.took("heading", nil) { self?.heading = heading } }
        compassListener.placed = { [weak self] place in self?.took("place", nil) { self?.place = place } }
        compass.delegate = compassListener
        compass.startUpdatingHeading()
        NotificationCenter.default.addObserver(forName: .shaken, object: nil, queue: .main) { [weak self] _ in
            guard let self else { return }
            self.lock.lock()
            self.shakes += 1
            self.lock.unlock()
            self.log.notice("shaken")
            self.read(because: "shake")
        }
        timer = Timer.scheduledTimer(withTimeInterval: 0.5, repeats: true) { [weak self] _ in self?.read(because: "timer") }
        read(because: "launch")
    }

    private func took(_ kind: String, _ timestamp: TimeInterval?, _ keep: () -> Void) {
        lock.lock()
        counts[kind, default: 0] += 1
        if let timestamp { lastTimestamp = timestamp }
        keep()
        lock.unlock()
    }

    private func read(because reason: String) {
        lock.lock()
        let counts = counts, acceleration = acceleration, rotation = rotation, field = field, motion = motion, walked = walked,
            walkedError = walkedError, altitude = altitude, activity = activity, shakes = shakes, peak = peak, lastTimestamp = lastTimestamp,
            head = head, headConnected = headConnected, headEvents = headEvents, heading = heading, place = place
        self.peak = 0
        lock.unlock()

        let availability = ["accelerometer": manager.isAccelerometerAvailable, "gyro": manager.isGyroAvailable,
                            "magnetometer": manager.isMagnetometerAvailable, "deviceMotion": manager.isDeviceMotionAvailable,
                            "steps": CMPedometer.isStepCountingAvailable(), "floors": CMPedometer.isFloorCountingAvailable(),
                            "altitude": CMAltimeter.isRelativeAltitudeAvailable(), "activity": CMMotionActivityManager.isActivityAvailable()]
        available = "available: " + ["accelerometer", "gyro", "magnetometer", "deviceMotion", "steps", "floors", "altitude", "activity"]
            .map { "\($0) \(availability[$0]! ? "yes" : "no")" }.joined(separator: ", ")
        var now: [String: Any] = ["after": reason, "available": availability, "counts": counts, "shakes": shakes,
                                  "uptime": rounded(ProcessInfo.processInfo.systemUptime), "lastTimestamp": rounded(lastTimestamp)]
        if let a = acceleration {
            accelerometer = String(format: "accelerometer: %.2f %.2f %.2f", a.x, a.y, a.z)
            now["acceleration"] = triple(a.x, a.y, a.z)
            now["peak"] = rounded(peak)
        } else {
            accelerometer = "accelerometer: none (\(counts["accelerometer"]!))"
        }
        if let r = rotation {
            gyro = String(format: "gyro: %.2f %.2f %.2f", r.x, r.y, r.z)
            now["rotation"] = triple(r.x, r.y, r.z)
        } else {
            gyro = "gyro: none"
        }
        if let f = field { now["field"] = triple(f.x, f.y, f.z) }
        if let m = motion {
            let pitch = degrees(m.attitude.pitch), roll = degrees(m.attitude.roll), yaw = degrees(m.attitude.yaw)
            attitude = String(format: "attitude: pitch %.0f roll %.0f yaw %.0f", pitch, roll, yaw)
            gravity = String(format: "gravity: %.2f %.2f %.2f", m.gravity.x, m.gravity.y, m.gravity.z)
            now["attitude"] = [rounded(pitch, 1), rounded(roll, 1), rounded(yaw, 1)]
            now["gravity"] = triple(m.gravity.x, m.gravity.y, m.gravity.z)
            now["user"] = triple(m.userAcceleration.x, m.userAcceleration.y, m.userAcceleration.z)
            now["deviceRotation"] = triple(m.rotationRate.x, m.rotationRate.y, m.rotationRate.z)
        } else {
            attitude = "attitude: none"
            gravity = "gravity: none"
        }
        if let w = walked {
            let up = w.floorsAscended?.intValue ?? 0, down = w.floorsDescended?.intValue ?? 0
            steps = String(format: "steps: %d, %.0f m, floors %d up %d down", w.numberOfSteps.intValue, w.distance?.doubleValue ?? 0, up, down)
            now["steps"] = w.numberOfSteps.intValue
            now["distance"] = rounded(w.distance?.doubleValue ?? 0, 1)
            now["floorsUp"] = up
            now["floorsDown"] = down
            now["cadence"] = rounded(w.currentCadence?.doubleValue ?? 0, 2)
        } else {
            steps = "steps: none" + (walkedError.map { " (error \($0))" } ?? "")
        }
        if let walkedError { now["pedometerError"] = walkedError }
        if let h = altitude {
            height = String(format: "altitude: %+.1f m, %.2f kPa", h.relativeAltitude.doubleValue, h.pressure.doubleValue)
            now["altitude"] = rounded(h.relativeAltitude.doubleValue, 2)
            now["pressure"] = rounded(h.pressure.doubleValue, 3)
        } else {
            height = "altitude: none"
        }
        if let a = activity {
            let names = [(a.stationary, "stationary"), (a.walking, "walking"), (a.running, "running"), (a.automotive, "automotive"),
                         (a.cycling, "cycling"), (a.unknown, "unknown")].filter { $0.0 }.map { $0.1 }
            let words = names.isEmpty ? "nothing" : names.joined(separator: "+")
            moving = "activity: \(words)"
            now["activity"] = words
            now["activitySince"] = rounded(a.startDate.timeIntervalSince1970, 1)
        } else {
            moving = "activity: none"
        }
        shaken = "shakes: \(shakes)"
        let headStatus = ["not determined", "restricted", "denied", "authorized"][min(CMHeadphoneMotionManager.authorizationStatus().rawValue, 3)]
        var heard: [String: Any] = ["available": headphones.isDeviceMotionAvailable, "active": headphones.isDeviceMotionActive,
                                    "connected": headConnected, "events": headEvents, "count": counts["headphones"] ?? 0, "permission": headStatus]
        if let h = head, headConnected {
            let pitch = degrees(h.attitude.pitch), roll = degrees(h.attitude.roll), yaw = degrees(h.attitude.yaw)
            let bud = h.sensorLocation == .headphoneLeft ? "left" : h.sensorLocation == .headphoneRight ? "right" : "default"
            headWords = String(format: "head: pitch %.0f roll %.0f yaw %.0f, %@ bud", pitch, roll, yaw, bud)
            heard["attitude"] = [rounded(pitch, 1), rounded(roll, 1), rounded(yaw, 1)]
            heard["gravity"] = triple(h.gravity.x, h.gravity.y, h.gravity.z)
            heard["sensorLocation"] = h.sensorLocation.rawValue
        } else {
            headWords = headphones.isDeviceMotionAvailable ? "head: no AirPods connected" : "head: not available"
        }
        now["headphones"] = heard
        let headingAvailable = CLLocationManager.headingAvailable()
        var pointed: [String: Any] = ["available": headingAvailable, "count": counts["heading"] ?? 0]
        if let h = heading {
            pointed["magnetic"] = rounded(h.magneticHeading, 2)
            pointed["true"] = rounded(h.trueHeading, 2)
            pointed["accuracy"] = h.headingAccuracy
            pointed["field"] = triple(h.x, h.y, h.z)
            let north = h.trueHeading >= 0 ? String(format: "%.0f° true", h.trueHeading) : "no true heading"
            compassWords = String(format: "compass: %.0f° magnetic, %@", h.magneticHeading, north)
        } else {
            compassWords = headingAvailable ? "compass: no heading yet" : "compass: not available"
        }
        if let p = place { pointed["place"] = [rounded(p.coordinate.latitude, 4), rounded(p.coordinate.longitude, 4), rounded(p.altitude, 1)] }
        now["compass"] = pointed
        let status = ["not determined", "restricted", "denied", "authorized"][min(CMPedometer.authorizationStatus().rawValue, 3)]
        permission = "motion permission: \(status)"
        now["permission"] = status
        if reason != "timer" {
            log.notice("moves after \(reason, privacy: .public): \(self.attitude, privacy: .public); \(self.steps, privacy: .public); \(self.moving, privacy: .public); \(self.shaken, privacy: .public)")
        }
        if let data = try? JSONSerialization.data(withJSONObject: now, options: [.sortedKeys]),
           let folder = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first {
            try? data.write(to: folder.appendingPathComponent("moves.json"), options: .atomic)
        }
    }
}

struct ContentView: View {
    @ObservedObject var moves: Moves

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Moves").font(.largeTitle.bold())
            Text(moves.available).font(.footnote).accessibilityIdentifier("available")
            Text(moves.attitude).accessibilityIdentifier("attitude")
            Text(moves.gravity).accessibilityIdentifier("gravity")
            Text(moves.accelerometer).accessibilityIdentifier("accelerometer")
            Text(moves.gyro).accessibilityIdentifier("gyro")
            Text(moves.steps).accessibilityIdentifier("steps")
            Text(moves.height).accessibilityIdentifier("altitude")
            Text(moves.moving).accessibilityIdentifier("activity")
            Text(moves.shaken).accessibilityIdentifier("shakes")
            Text(moves.headWords).accessibilityIdentifier("head")
            Text(moves.compassWords).accessibilityIdentifier("compass")
            Text(moves.permission).font(.footnote).accessibilityIdentifier("permission")
            Spacer()
        }
        .font(.body.monospacedDigit())
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(24)
    }
}
