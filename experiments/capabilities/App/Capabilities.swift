import AVFoundation
import BackgroundTasks
import Contacts
import CoreHaptics
import CoreMotion
import CoreSpotlight
import DeviceCheck
import EventKit
import HealthKit
import LocalAuthentication
import MapKit
import MediaPlayer
import Photos
import Security
import StoreKit
import SwiftUI
import UIKit
import UniformTypeIdentifiers
import WebKit

struct Failure: Error, CustomStringConvertible {
    let description: String
    init(_ description: String) { self.description = description }
}

// What each framework answered when it was asked once, and when. Every change is also written to
// Documents/state.json, which experiments/capabilities_device.py reads from the app's container on the Mac.
final class Checks: ObservableObject {
    static let shared = Checks()
    static let refresh = "dev.scratch.simulacrum.capabilities.refresh"

    @Published var told: [String: String] = [:]
    private var record: [String: [String: Any]] = [:]
    private let began = Date()
    private var keptWebView: WKWebView?

    // Each check runs on a queue of its own, so that one that blocks holds up neither the others nor the screen; one
    // that has not answered in 20 seconds is written down as such.
    func check(_ name: String, _ body: @escaping () async throws -> String) {
        record[name] = ["asked": Date().timeIntervalSince(began)]
        told[name] = "asked"
        Task.detached {
            do {
                let answer = try await body()
                await MainActor.run { self.answered(name, ok: true, answer) }
            } catch {
                await MainActor.run { self.answered(name, ok: false, "\(error)") }
            }
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 20) { self.answered(name, ok: false, "no answer in 20 s") }
    }

    private func answered(_ name: String, ok: Bool, _ answer: String) {
        guard var entry = record[name], entry["answer"] == nil else { return }
        entry["ok"] = ok
        entry["answer"] = String(answer.prefix(400))
        entry["seconds"] = ((Date().timeIntervalSince(began) - (entry["asked"] as? Double ?? 0)) * 100).rounded() / 100
        record[name] = entry
        told[name] = (ok ? "" : "✗ ") + answer
        save()
    }

    func save() {
        let state: [String: Any] = ["checks": record, "at": Date().timeIntervalSince1970]
        guard let folder = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first,
              let data = try? JSONSerialization.data(withJSONObject: state, options: [.prettyPrinted, .sortedKeys]) else { return }
        try? data.write(to: folder.appendingPathComponent("state.json"), options: .atomic)
    }

    func runAll() {
        check("keychain") {
            let item: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: "capabilities",
                                       kSecAttrAccount as String: "probe", kSecValueData as String: Data("secret".utf8)]
            SecItemDelete(item as CFDictionary)
            let added = SecItemAdd(item as CFDictionary, nil)
            var found: AnyObject?
            let read = SecItemCopyMatching([kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: "capabilities",
                                            kSecReturnData as String: true] as CFDictionary, &found)
            guard added == errSecSuccess, read == errSecSuccess, let data = found as? Data else { throw Failure("add \(added), read \(read)") }
            return "wrote and read \(data.count) bytes"
        }
        check("network") {
            let (data, response) = try await URLSession.shared.data(from: URL(string: "https://example.com/")!)
            return "HTTP \((response as? HTTPURLResponse)?.statusCode ?? 0), \(data.count) bytes"
        }
        check("photos") {
            "authorization \(PHPhotoLibrary.authorizationStatus(for: .readWrite).rawValue), \(PHAsset.fetchAssets(with: nil).count) pictures"
        }
        check("maps") {
            let request = MKLocalSearch.Request()
            request.naturalLanguageQuery = "coffee"
            request.region = MKCoordinateRegion(center: CLLocationCoordinate2D(latitude: 59.3293, longitude: 18.0686),
                                                latitudinalMeters: 2000, longitudinalMeters: 2000)
            let response = try await MKLocalSearch(request: request).start()
            return "\(response.mapItems.count) places"
        }
        check("purchases") {
            let products = try await Product.products(for: ["dev.scratch.simulacrum.capabilities.nothing"])
            return "\(products.count) products"
        }
        check("health") {
            guard HKHealthStore.isHealthDataAvailable() else { return "not available" }
            let status = try await HKHealthStore().statusForAuthorizationRequest(toShare: [], read: [HKQuantityType(.stepCount)])
            return "available, request status \(status.rawValue)"
        }
        check("reminders") {
            let store = EKEventStore()
            let granted = try await store.requestFullAccessToReminders()
            return granted ? "\(store.calendars(for: .reminder).count) lists" : "denied"
        }
        check("contacts") {
            var count = 0
            try CNContactStore().enumerateContacts(with: CNContactFetchRequest(keysToFetch: [CNContactGivenNameKey as CNKeyDescriptor])) { _, _ in count += 1 }
            return "\(count) contacts"
        }
        check("calendars") {
            let store = EKEventStore()
            return "\(store.calendars(for: .event).count) calendars, authorization \(EKEventStore.authorizationStatus(for: .event).rawValue)"
        }
        check("media library") {
            "authorization \(MPMediaLibrary.authorizationStatus().rawValue), \(MPMediaQuery.songs().items?.count ?? -1) songs"
        }
        check("web view") {
            try await MainActor.run { () -> WKWebView in
                let view = WKWebView(frame: CGRect(x: 0, y: 0, width: 100, height: 100))
                self.keptWebView = view
                return view
            }.evaluateJavaScript("6 * 7").map { "evaluated to \($0)" } ?? "evaluated to nothing"
        }
        check("audio session") {
            let session = AVAudioSession.sharedInstance()
            try session.setCategory(.ambient)
            try session.setActive(true)
            defer { try? session.setActive(false) }
            return "active, \(session.currentRoute.outputs.first?.portType.rawValue ?? "no output")"
        }
        check("speech voices") { "\(AVSpeechSynthesisVoice.speechVoices().count) voices" }
        check("motion") {
            "activity \(CMMotionActivityManager.isActivityAvailable()), steps \(CMPedometer.isStepCountingAvailable()), accelerometer \(CMMotionManager().isAccelerometerAvailable)"
        }
        check("face id") {
            let context = LAContext()
            var error: NSError?
            let can = context.canEvaluatePolicy(.deviceOwnerAuthenticationWithBiometrics, error: &error)
            return "can \(can), biometry \(context.biometryType.rawValue)" + (error.map { ", error \($0.code)" } ?? "")
        }
        check("haptics") { "supports haptics \(CHHapticEngine.capabilitiesForHardware().supportsHaptics)" }
        check("background task") {
            try BGTaskScheduler.shared.submit(BGAppRefreshTaskRequest(identifier: Checks.refresh))
            return "submitted"
        }
        check("device check") {
            guard DCDevice.current.isSupported else { return "not supported" }
            return "token of \(try await DCDevice.current.generateToken().count) bytes"
        }
        check("pasteboard") {
            await MainActor.run {
                UIPasteboard.general.string = "capabilities"
                return UIPasteboard.general.string == "capabilities" ? "wrote and read" : "read \(UIPasteboard.general.string ?? "nothing")"
            }
        }
        check("spotlight") {
            let attributes = CSSearchableItemAttributeSet(contentType: .text)
            attributes.title = "Capabilities"
            try await CSSearchableIndex.default().indexSearchableItems([CSSearchableItem(uniqueIdentifier: "probe", domainIdentifier: "probe",
                                                                                         attributeSet: attributes)])
            return "indexed"
        }
    }
}

final class AppDelegate: NSObject, UIApplicationDelegate {
    func application(_ application: UIApplication, didFinishLaunchingWithOptions options: [UIApplication.LaunchOptionsKey: Any]? = nil) -> Bool {
        BGTaskScheduler.shared.register(forTaskWithIdentifier: Checks.refresh, using: nil) { task in task.setTaskCompleted(success: true) }
        Checks.shared.save()
        // -autoRun YES: ask every framework at launch, as a tool cannot tap.
        if UserDefaults.standard.bool(forKey: "autoRun") {
            Checks.shared.runAll()
        }
        return true
    }
}

@main
struct CapabilitiesApp: App {
    @UIApplicationDelegateAdaptor(AppDelegate.self) var delegate
    @ObservedObject private var checks = Checks.shared

    var body: some Scene {
        WindowGroup {
            NavigationStack {
                List(checks.told.keys.sorted(), id: \.self) { name in
                    LabeledContent(name, value: checks.told[name] ?? "")
                }
                .navigationTitle("Capabilities")
            }
        }
    }
}
