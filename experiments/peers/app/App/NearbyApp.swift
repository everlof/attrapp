import GameKit
import NearbyInteraction
import SwiftUI

// Nearby, the lab's fixture for installations of one app that find each other (TODO T53). Launched as
//
//   Nearby -name A [-mechanisms bonjour,multipeer,…] [-listen PORT] [-connect PORT,PORT]
//
// it advertises under that name with every way in Peers.swift (all of them unless -mechanisms says otherwise),
// connects to each peer it finds and says hello, and writes what happened to Documents/nearby.json. It also asks, once,
// whether GameKit signs a player in, and what Nearby Interaction says it can do; given the other installation's
// discovery token in Documents/ni-peer-token.txt, it runs a Nearby Interaction session with it (`Ranging`).
@main
struct NearbyApp: App {
    @StateObject private var lab = Lab()

    var body: some Scene {
        WindowGroup {
            ContentView(lab: lab)
        }
    }
}

final class Lab: ObservableObject {
    let peers: Peers
    @Published var lines: [String: String] = [:]
    private var ranging: Ranging?

    init() {
        let defaults = UserDefaults.standard
        let name = defaults.string(forKey: "name") ?? "Nearby-\(getpid())"
        let folder = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        peers = Peers(me: name, file: folder.appendingPathComponent("nearby.json"))
        let mechanisms = defaults.string(forKey: "mechanisms").map { $0.split(separator: ",").map(String.init) } ?? Peers.all
        let connect = (defaults.string(forKey: "connect") ?? "").split(separator: ",").compactMap { UInt16($0) }
        let listen = UInt16(exactly: defaults.integer(forKey: "listen"))
        peers.changed = { [weak self] in self?.refresh() }
        peers.start(mechanisms, listen: listen, connect: connect)
        if defaults.object(forKey: "extras") == nil || defaults.bool(forKey: "extras") {
            ranging = Ranging(peers: peers, inbox: folder.appendingPathComponent("ni-peer-token.txt"))
            ranging?.start()
            askGameKit()
        }
        refresh()
    }

    private func refresh() {
        lines = Dictionary(uniqueKeysWithValues: peers.asked.map { ($0, peers.summary($0)) })
    }

    /// Whether Game Center signs the player in, which GameKit's nearby matches need first, and what browsing for nearby
    /// players does then. The sign-in screen, if GameKit hands one, is not shown.
    private func askGameKit() {
        let player = GKLocalPlayer.local
        player.authenticateHandler = { [weak self] controller, error in
            guard let self else { return }
            self.peers.extra("gameKit", ["authenticated": player.isAuthenticated, "handedASignInScreen": controller != nil,
                                         "error": error.map { "\($0)" } ?? ""])
            if player.isAuthenticated {
                GKMatchmaker.shared().startBrowsingForNearbyPlayers { [weak self] found, reachable in
                    self?.peers.extra("gameKitNearby", ["player": found.displayName, "reachable": reachable])
                }
            }
        }
    }
}

/// A quick try of Nearby Interaction, not a way of finding anything: NI needs the other phone's discovery token handed
/// over some other way first. The app writes its own token into its file; peers_device.py puts the other
/// installation's into Documents/ni-peer-token.txt, and the session runs with it. What NI then reports is written
/// under "nearby-interaction".
final class Ranging: NSObject, NISessionDelegate {
    let peers: Peers
    let inbox: URL
    private let session = NISession()
    private var timer: Timer?
    private var running = false
    private let key = "nearby-interaction"

    init(peers: Peers, inbox: URL) {
        self.peers = peers
        self.inbox = inbox
        super.init()
        session.delegate = self
    }

    func start() {
        let capabilities = NISession.deviceCapabilities
        var said: [String: Any] = [
            "supportsPreciseDistanceMeasurement": capabilities.supportsPreciseDistanceMeasurement,
            "supportsDirectionMeasurement": capabilities.supportsDirectionMeasurement,
            "supportsCameraAssistance": capabilities.supportsCameraAssistance,
            "supportsExtendedDistanceMeasurement": capabilities.supportsExtendedDistanceMeasurement,
            "discoveryToken": session.discoveryToken != nil,
        ]
        if let token = session.discoveryToken, let data = try? NSKeyedArchiver.archivedData(withRootObject: token, requiringSecureCoding: true) {
            said["token"] = data.base64EncodedString()
        }
        peers.extra("nearbyInteraction", said)
        timer = Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] _ in self?.lookForThePeer() }
    }

    private func lookForThePeer() {
        guard !running, let text = try? String(contentsOf: inbox, encoding: .utf8),
              let data = Data(base64Encoded: text.trimmingCharacters(in: .whitespacesAndNewlines)),
              let token = try? NSKeyedUnarchiver.unarchivedObject(ofClass: NIDiscoveryToken.self, from: data) else { return }
        running = true
        timer?.invalidate()
        peers.event(key, "running with the other installation's token")
        session.run(NINearbyPeerConfiguration(peerToken: token))
    }

    func session(_ session: NISession, didUpdate nearbyObjects: [NINearbyObject]) {
        for object in nearbyObjects {
            let distance: Any = object.distance.map { Double($0) } ?? NSNull()
            let direction: Any = object.direction.map { [Double($0.x), Double($0.y), Double($0.z)] } ?? NSNull()
            peers.update(key) { record, now in
                record["updates"] = (record["updates"] as? Int ?? 0) + 1
                record["first"] = record["first"] ?? ["t": now, "distance": distance, "direction": direction]
                record["last"] = ["t": now, "distance": distance, "direction": direction]
            }
        }
    }

    func session(_ session: NISession, didRemove nearbyObjects: [NINearbyObject], reason: NINearbyObject.RemovalReason) {
        peers.event(key, "removed \(nearbyObjects.count), reason \(reason.rawValue)")
    }

    func sessionWasSuspended(_ session: NISession) {
        peers.event(key, "suspended")
    }

    func sessionSuspensionEnded(_ session: NISession) {
        peers.event(key, "suspension ended")
    }

    func session(_ session: NISession, didInvalidateWith error: Error) {
        peers.event(key, "invalidated: \(error)")
    }
}

struct ContentView: View {
    @ObservedObject var lab: Lab

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                Text("Nearby: \(lab.peers.me)").font(.largeTitle.bold()).accessibilityIdentifier("title")
                ForEach(lab.lines.keys.sorted(), id: \.self) { key in
                    Text(lab.lines[key] ?? "").accessibilityIdentifier(key)
                }
            }
            .font(.footnote.monospaced())
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(20)
        }
    }
}
