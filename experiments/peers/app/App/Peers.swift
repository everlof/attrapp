import Foundation
import MultipeerConnectivity
import Network
import Darwin

// The ways that installations of one app find each other nearby, each tried as an app would try it, all at once
// (TODO T53). Every way advertises under the name the app was given, looks for the others, connects to each one it
// finds, says "hello from NAME via WAY" and answers a hello with "ack from NAME via WAY". What happened is written to
// a JSON file that experiments/peers_device.py reads from the Mac. The same file is built into the Mac-side tool
// (experiments/peers/mac), which plays a peer named "Mac".
//
//   bonjour           Network.framework: NWListener advertising a Bonjour service, NWBrowser, NWConnection over TCP
//   bonjour-p2p       the same with includePeerToPeer, under a type of its own
//   bonjour-unlisted  the same under a type that the app's NSBonjourServices does not list
//   netservice        the older NetService and NetServiceBrowser, the connection from the service's own streams
//   multipeer         MultipeerConnectivity: advertiser, browser, an invitation and an MCSession
//   socket            plain BSD sockets on 127.0.0.1, at ports given at launch: the baseline
final class Peers {
    static let all = ["bonjour", "bonjour-p2p", "bonjour-unlisted", "netservice", "multipeer", "socket"]
    static let types = ["bonjour": "_nearbylab._tcp", "bonjour-p2p": "_nearbyp2p._tcp", "bonjour-unlisted": "_nearbyhidden._tcp",
                        "netservice": "_nearbyns._tcp.", "multipeer": "nearby-lab"]

    let me: String
    let file: URL
    let started = Date()
    var changed: (() -> Void)?
    private(set) var records: [String: [String: Any]] = [:]
    private var extras: [String: Any] = [:]
    private var mechanisms: [String] = []
    private var ways: [AnyObject] = []

    init(me: String, file: URL) {
        self.me = me
        self.file = file
    }

    static func line(_ kind: String, _ name: String, _ way: String) -> String {
        "\(kind) from \(name) via \(way)"
    }

    /// The name in a line of the lab's: "hello from B via bonjour" is from B.
    static func sender(of line: String) -> String? {
        let words = line.split(separator: " ")
        return words.count >= 3 && words[1] == "from" ? String(words[2]) : nil
    }

    static func describe(_ path: NWPath?) -> String {
        guard let path else { return "no path" }
        let local = path.localEndpoint.map { "\($0)" } ?? "?"
        let remote = path.remoteEndpoint.map { "\($0)" } ?? "?"
        return "\(local) to \(remote) over \(path.availableInterfaces.map(\.name).joined(separator: ","))"
    }

    func start(_ mechanisms: [String], listen: UInt16?, connect: [UInt16]) {
        self.mechanisms = mechanisms
        for key in mechanisms {
            switch key {
            case "bonjour", "bonjour-p2p", "bonjour-unlisted":
                let way = BonjourWay(peers: self, key: key, type: Peers.types[key]!, peerToPeer: key == "bonjour-p2p")
                ways.append(way)
                way.start()
            case "netservice":
                let way = NetServiceWay(peers: self)
                ways.append(way)
                way.start()
            case "multipeer":
                let way = MultipeerWay(peers: self)
                ways.append(way)
                way.start()
            case "socket":
                let way = SocketWay(peers: self)
                ways.append(way)
                if let listen, listen > 0 {
                    way.listen(listen)
                }
                connect.forEach(way.connect)
            default:
                event(key, "no such way")
            }
        }
        save()
    }

    // Everything below changes the record on the main queue, then writes the file.

    private func seconds() -> Double {
        (Date().timeIntervalSince(started) * 1000).rounded() / 1000
    }

    func update(_ key: String, _ change: @escaping (inout [String: Any], Double) -> Void) {
        let now = seconds()
        DispatchQueue.main.async {
            var record = self.records[key] ?? [:]
            change(&record, now)
            self.records[key] = record
            self.save()
            self.changed?()
        }
    }

    func event(_ key: String, _ what: String) {
        NSLog("nearby %@ %@: %@", me, key, what)
        update(key) { record, now in
            var events = record["events"] as? [[String: Any]] ?? []
            if events.count < 300 {
                events.append(["t": now, "what": what])
            }
            record["events"] = events
        }
    }

    /// The first time something happened with a peer, under `field`: found, connected, received or replies.
    func mark(_ key: String, _ field: String, _ peer: String, _ detail: [String: Any] = [:]) {
        update(key) { record, now in
            var marks = record[field] as? [String: Any] ?? [:]
            if marks[peer] == nil {
                marks[peer] = detail.merging(["t": now]) { mine, _ in mine }
            }
            record[field] = marks
        }
    }

    func found(_ key: String, _ peer: String, _ interface: String?) {
        update(key) { record, now in
            var marks = record["found"] as? [String: Any] ?? [:]
            var mark = marks[peer] as? [String: Any] ?? ["t": now, "interfaces": [String]()]
            var interfaces = mark["interfaces"] as? [String] ?? []
            if let interface, !interfaces.contains(interface) {
                interfaces.append(interface)
            }
            mark["interfaces"] = interfaces
            marks[peer] = mark
            record["found"] = marks
        }
    }

    func connected(_ key: String, _ peer: String, _ how: String) {
        event(key, "connected to \(peer): \(how)")
        mark(key, "connected", peer, ["how": how])
    }

    /// A line that came in: a peer's hello is `received`, its answer to ours is in `replies`.
    func heard(_ key: String, _ line: String, from: String = "") {
        let peer = Peers.sender(of: line) ?? "unknown"
        event(key, "heard \"\(line)\"" + (from.isEmpty ? "" : " (\(from))"))
        mark(key, line.hasPrefix("ack") ? "replies" : "received", peer, ["line": line])
    }

    func extra(_ name: String, _ value: Any) {
        DispatchQueue.main.async {
            self.extras[name] = value
            self.save()
            self.changed?()
        }
    }

    func snapshot() -> [String: Any] {
        let environment = ProcessInfo.processInfo.environment
        return ["name": me, "pid": Int(getpid()), "bundle": Bundle.main.bundleIdentifier ?? "", "seconds": seconds(),
                "device": environment["SIMULATOR_DEVICE_NAME"] ?? "", "udid": environment["SIMULATOR_UDID"] ?? "",
                "infoPlist": ["NSBonjourServices": Bundle.main.object(forInfoDictionaryKey: "NSBonjourServices") ?? NSNull(),
                              "NSLocalNetworkUsageDescription": Bundle.main.object(forInfoDictionaryKey: "NSLocalNetworkUsageDescription") ?? NSNull()],
                "asked": mechanisms, "mechanisms": records, "extras": extras]
    }

    func save() {
        guard let data = try? JSONSerialization.data(withJSONObject: snapshot(), options: [.sortedKeys, .prettyPrinted]) else { return }
        try? data.write(to: file, options: .atomic)
    }

    /// One line a way, for the screen: who was found, whose hello came, whose answer came.
    func summary(_ key: String) -> String {
        let record = records[key] ?? [:]
        let names = { (field: String) in ((record[field] as? [String: Any]) ?? [:]).keys.sorted().joined(separator: ",") }
        let last = ((record["events"] as? [[String: Any]])?.last?["what"] as? String) ?? "nothing yet"
        return "\(key): found \(names("found")); hello from \(names("received")); ack from \(names("replies")); \(last)"
    }

    var asked: [String] { mechanisms }

    /// Reads one line from a Network.framework connection.
    static func readLine(_ connection: NWConnection, _ buffer: Data = Data(), _ done: @escaping (String?) -> Void) {
        connection.receive(minimumIncompleteLength: 1, maximumLength: 4096) { data, _, complete, error in
            var buffer = buffer
            if let data {
                buffer.append(data)
            }
            if let end = buffer.firstIndex(of: 10) {
                done(String(decoding: buffer[buffer.startIndex..<end], as: UTF8.self))
            } else if complete || error != nil {
                done(buffer.isEmpty ? nil : String(decoding: buffer, as: UTF8.self))
            } else {
                readLine(connection, buffer, done)
            }
        }
    }
}

/// Bonjour through Network.framework, as Apple's samples do it.
final class BonjourWay {
    let peers: Peers
    let key: String
    let type: String
    let peerToPeer: Bool
    private let queue: DispatchQueue
    private var listener: NWListener?
    private var browser: NWBrowser?
    private var outgoing: [String: NWConnection] = [:]
    private var tries: [String: Int] = [:]
    private var incoming: [NWConnection] = []

    init(peers: Peers, key: String, type: String, peerToPeer: Bool) {
        self.peers = peers
        self.key = key
        self.type = type
        self.peerToPeer = peerToPeer
        queue = DispatchQueue(label: "nearby.\(key)")
    }

    private var parameters: NWParameters {
        let parameters = NWParameters.tcp
        parameters.includePeerToPeer = peerToPeer
        return parameters
    }

    func start() {
        let type = self.type, peerToPeer = self.peerToPeer
        peers.update(key) { record, _ in
            record["type"] = type
            record["includePeerToPeer"] = peerToPeer
        }
        do {
            let listener = try NWListener(using: parameters)
            listener.service = NWListener.Service(name: peers.me, type: type)
            listener.stateUpdateHandler = { [unowned self] state in
                var words = "listener \(state)"
                if case .ready = state {
                    words += " on port \(listener.port.map { "\($0)" } ?? "?")"
                }
                self.peers.event(self.key, words)
            }
            listener.serviceRegistrationUpdateHandler = { [unowned self] change in
                self.peers.event(self.key, "registration \(change)")
            }
            listener.newConnectionHandler = { [unowned self] connection in
                self.accept(connection)
            }
            listener.start(queue: queue)
            self.listener = listener
        } catch {
            peers.event(key, "listener not made: \(error)")
        }
        let browser = NWBrowser(for: .bonjour(type: type, domain: nil), using: parameters)
        browser.stateUpdateHandler = { [unowned self] state in
            self.peers.event(self.key, "browser \(state)")
        }
        browser.browseResultsChangedHandler = { [unowned self] results, _ in
            for result in results {
                if case let .service(name, _, _, interface) = result.endpoint, name != self.peers.me {
                    self.peers.found(self.key, name, interface?.name)
                    self.connect(name, result.endpoint)
                }
            }
        }
        browser.start(queue: queue)
        self.browser = browser
    }

    private func connect(_ name: String, _ endpoint: NWEndpoint) {
        guard outgoing[name] == nil, tries[name, default: 0] < 5 else { return }
        tries[name, default: 0] += 1
        let connection = NWConnection(to: endpoint, using: parameters)
        outgoing[name] = connection
        connection.stateUpdateHandler = { [unowned self] state in
            switch state {
            case .ready:
                self.peers.connected(self.key, name, Peers.describe(connection.currentPath))
                self.send(connection, Peers.line("hello", self.peers.me, self.key))
                Peers.readLine(connection) { [unowned self] line in
                    if let line {
                        self.peers.heard(self.key, line)
                    } else {
                        self.peers.event(self.key, "no answer from \(name)")
                    }
                    connection.cancel()
                }
            case .waiting(let error):
                self.peers.event(self.key, "to \(name): waiting, \(error)")
            case .failed(let error):
                self.peers.event(self.key, "to \(name): failed, \(error)")
                connection.cancel()
                self.outgoing[name] = nil
                self.queue.asyncAfter(deadline: .now() + 2) { self.connect(name, endpoint) }
            default:
                break
            }
        }
        connection.start(queue: queue)
    }

    private func accept(_ connection: NWConnection) {
        incoming.append(connection)
        connection.stateUpdateHandler = { [unowned self] state in
            if case .failed(let error) = state {
                self.peers.event(self.key, "incoming failed, \(error)")
            }
        }
        connection.start(queue: queue)
        Peers.readLine(connection) { [unowned self] line in
            guard let line else { return }
            self.peers.heard(self.key, line, from: Peers.describe(connection.currentPath))
            self.send(connection, Peers.line("ack", self.peers.me, self.key))
        }
    }

    private func send(_ connection: NWConnection, _ line: String) {
        peers.event(key, "sent \"\(line)\"")
        connection.send(content: Data((line + "\n").utf8), completion: .contentProcessed { [unowned self] error in
            if let error {
                self.peers.event(self.key, "send failed, \(error)")
            }
        })
    }
}

/// A pair of streams that lines go over, on the main run loop.
final class LineStreams: NSObject, StreamDelegate {
    let input: InputStream
    let output: OutputStream
    private var pending = Data()
    private var buffer = Data()
    private let opened: (() -> Void)?
    private let failed: (String) -> Void
    private let onLine: (LineStreams, String) -> Void

    init(input: InputStream, output: OutputStream, opened: (() -> Void)? = nil, failed: @escaping (String) -> Void,
         onLine: @escaping (LineStreams, String) -> Void) {
        self.input = input
        self.output = output
        self.opened = opened
        self.failed = failed
        self.onLine = onLine
    }

    func open() {
        for stream in [input, output] as [Stream] {
            stream.delegate = self
            stream.schedule(in: .main, forMode: .default)
            stream.open()
        }
    }

    func close() {
        for stream in [input, output] as [Stream] {
            stream.close()
            stream.remove(from: .main, forMode: .default)
        }
    }

    func send(_ line: String) {
        pending.append(Data((line + "\n").utf8))
        flush()
    }

    private func flush() {
        guard !pending.isEmpty, output.hasSpaceAvailable else { return }
        let count = pending.count
        let written = pending.withUnsafeBytes { output.write($0.bindMemory(to: UInt8.self).baseAddress!, maxLength: count) }
        if written > 0 {
            pending.removeFirst(written)
        }
    }

    func stream(_ stream: Stream, handle event: Stream.Event) {
        switch event {
        case .openCompleted:
            if stream === output {
                opened?()
            }
        case .hasSpaceAvailable:
            flush()
        case .hasBytesAvailable:
            var chunk = [UInt8](repeating: 0, count: 4096)
            let count = input.read(&chunk, maxLength: chunk.count)
            if count > 0 {
                buffer.append(contentsOf: chunk[0..<count])
                while let end = buffer.firstIndex(of: 10) {
                    let line = String(decoding: buffer[buffer.startIndex..<end], as: UTF8.self)
                    buffer.removeSubrange(buffer.startIndex...end)
                    onLine(self, line)
                }
            }
        case .errorOccurred:
            failed(stream.streamError.map { "\($0)" } ?? "an error without a description")
        default:
            break
        }
    }
}

/// The older Bonjour classes: NetService publishing with a listening socket of its own, NetServiceBrowser, and the
/// streams a found service gives.
final class NetServiceWay: NSObject, NetServiceDelegate, NetServiceBrowserDelegate {
    let peers: Peers
    let key = "netservice"
    let type = Peers.types["netservice"]!
    private var service: NetService?
    private let browser = NetServiceBrowser()
    private var services: [NetService] = []
    private var talks: [LineStreams] = []
    private var tried = Set<String>()

    init(peers: Peers) {
        self.peers = peers
    }

    func start() {
        let type = self.type
        peers.update(key) { record, _ in record["type"] = type }
        let service = NetService(domain: "local.", type: type, name: peers.me, port: 0)
        service.delegate = self
        service.publish(options: .listenForConnections)
        self.service = service
        browser.delegate = self
        browser.searchForServices(ofType: type, inDomain: "local.")
    }

    func netServiceDidPublish(_ sender: NetService) {
        peers.event(key, "published as \(sender.name) on port \(sender.port)")
    }

    func netService(_ sender: NetService, didNotPublish errorDict: [String: NSNumber]) {
        peers.event(key, "not published: \(errorDict)")
    }

    func netService(_ sender: NetService, didAcceptConnectionWith inputStream: InputStream, outputStream: OutputStream) {
        peers.event(key, "a connection came in")
        let talk = LineStreams(input: inputStream, output: outputStream, failed: { [unowned self] error in
            self.peers.event(self.key, "incoming streams failed: \(error)")
        }) { [unowned self] talk, line in
            self.peers.heard(self.key, line)
            let answer = Peers.line("ack", self.peers.me, self.key)
            talk.send(answer)
            self.peers.event(self.key, "sent \"\(answer)\"")
        }
        talks.append(talk)
        talk.open()
    }

    func netServiceBrowserWillSearch(_ browser: NetServiceBrowser) {
        peers.event(key, "browsing")
    }

    func netServiceBrowser(_ browser: NetServiceBrowser, didNotSearch errorDict: [String: NSNumber]) {
        peers.event(key, "did not browse: \(errorDict)")
    }

    func netServiceBrowser(_ browser: NetServiceBrowser, didFind service: NetService, moreComing: Bool) {
        let name = service.name
        guard name != peers.me else { return }
        peers.found(key, name, nil)
        guard !tried.contains(name) else { return }
        tried.insert(name)
        services.append(service)
        var input: InputStream?
        var output: OutputStream?
        guard service.getInputStream(&input, outputStream: &output), let input, let output else {
            peers.event(key, "no streams for \(name)")
            return
        }
        let talk = LineStreams(input: input, output: output, opened: { [unowned self] in
            self.peers.connected(self.key, name, "the service's streams opened")
        }, failed: { [unowned self] error in
            self.peers.event(self.key, "streams to \(name) failed: \(error)")
        }) { [unowned self] talk, line in
            self.peers.heard(self.key, line)
            talk.close()
        }
        talks.append(talk)
        talk.open()
        let hello = Peers.line("hello", peers.me, key)
        talk.send(hello)
        peers.event(key, "sent \"\(hello)\"")
    }

    func netServiceBrowser(_ browser: NetServiceBrowser, didRemove service: NetService, moreComing: Bool) {
        peers.event(key, "\(service.name) went away")
    }
}

/// MultipeerConnectivity as its documentation has it: each side advertises and browses, the one whose name sorts
/// first invites, the other accepts, and each says hello once the session is connected.
final class MultipeerWay: NSObject, MCSessionDelegate, MCNearbyServiceAdvertiserDelegate, MCNearbyServiceBrowserDelegate {
    let peers: Peers
    let key = "multipeer"
    let type = Peers.types["multipeer"]!
    private let peer: MCPeerID
    private let session: MCSession
    private let advertiser: MCNearbyServiceAdvertiser
    private let browser: MCNearbyServiceBrowser
    private var invitations: [String: Int] = [:]
    private var known: [String: MCPeerID] = [:]

    init(peers: Peers) {
        self.peers = peers
        peer = MCPeerID(displayName: peers.me)
        session = MCSession(peer: peer, securityIdentity: nil, encryptionPreference: .required)
        advertiser = MCNearbyServiceAdvertiser(peer: peer, discoveryInfo: ["app": "nearby"], serviceType: Peers.types["multipeer"]!)
        browser = MCNearbyServiceBrowser(peer: peer, serviceType: Peers.types["multipeer"]!)
        super.init()
        session.delegate = self
        advertiser.delegate = self
        browser.delegate = self
    }

    func start() {
        let type = self.type
        peers.update(key) { record, _ in record["type"] = type }
        advertiser.startAdvertisingPeer()
        browser.startBrowsingForPeers()
        peers.event(key, "advertising and browsing")
    }

    private func invite(_ peerID: MCPeerID) {
        let name = peerID.displayName
        guard peers.me < name, invitations[name, default: 0] < 3 else { return }
        invitations[name, default: 0] += 1
        peers.event(key, "inviting \(name)")
        browser.invitePeer(peerID, to: session, withContext: nil, timeout: 30)
    }

    func advertiser(_ advertiser: MCNearbyServiceAdvertiser, didReceiveInvitationFromPeer peerID: MCPeerID, withContext context: Data?,
                    invitationHandler: @escaping (Bool, MCSession?) -> Void) {
        peers.event(key, "invited by \(peerID.displayName); accepting")
        invitationHandler(true, session)
    }

    func advertiser(_ advertiser: MCNearbyServiceAdvertiser, didNotStartAdvertisingPeer error: Error) {
        peers.event(key, "did not advertise: \(error)")
    }

    func browser(_ browser: MCNearbyServiceBrowser, foundPeer peerID: MCPeerID, withDiscoveryInfo info: [String: String]?) {
        peers.found(key, peerID.displayName, nil)
        known[peerID.displayName] = peerID
        invite(peerID)
    }

    func browser(_ browser: MCNearbyServiceBrowser, lostPeer peerID: MCPeerID) {
        peers.event(key, "lost \(peerID.displayName)")
    }

    func browser(_ browser: MCNearbyServiceBrowser, didNotStartBrowsingForPeers error: Error) {
        peers.event(key, "did not browse: \(error)")
    }

    func session(_ session: MCSession, peer peerID: MCPeerID, didChange state: MCSessionState) {
        let name = peerID.displayName
        switch state {
        case .connected:
            peers.connected(key, name, "session connected")
            send(Peers.line("hello", peers.me, key), to: peerID)
        case .connecting:
            peers.event(key, "\(name) connecting")
        case .notConnected:
            peers.event(key, "\(name) not connected")
            DispatchQueue.main.asyncAfter(deadline: .now() + 3) {
                if !self.session.connectedPeers.contains(peerID), let known = self.known[name] {
                    self.invite(known)
                }
            }
        @unknown default:
            peers.event(key, "\(name) in state \(state.rawValue)")
        }
    }

    private func send(_ line: String, to peerID: MCPeerID) {
        do {
            try session.send(Data(line.utf8), toPeers: [peerID], with: .reliable)
            peers.event(key, "sent \"\(line)\"")
        } catch {
            peers.event(key, "send to \(peerID.displayName) failed: \(error)")
        }
    }

    func session(_ session: MCSession, didReceive data: Data, fromPeer peerID: MCPeerID) {
        let line = String(decoding: data, as: UTF8.self)
        peers.heard(key, line, from: peerID.displayName)
        if line.hasPrefix("hello") {
            send(Peers.line("ack", peers.me, key), to: peerID)
        }
    }

    func session(_ session: MCSession, didReceive stream: InputStream, withName streamName: String, fromPeer peerID: MCPeerID) {}

    func session(_ session: MCSession, didStartReceivingResourceWithName resourceName: String, fromPeer peerID: MCPeerID, with progress: Progress) {}

    func session(_ session: MCSession, didFinishReceivingResourceWithName resourceName: String, fromPeer peerID: MCPeerID, at localURL: URL?,
                 withError error: Error?) {}

    func session(_ session: MCSession, didReceiveCertificate certificate: [Any]?, fromPeer peerID: MCPeerID,
                 certificateHandler: @escaping (Bool) -> Void) {
        certificateHandler(true)
    }
}

/// Plain BSD sockets on 127.0.0.1: an app in a Simulator uses the Mac's own network stack, so two of them, and a tool
/// on the Mac, meet at a port on the loopback interface. Nothing finds anything: the ports are given at launch.
final class SocketWay {
    let peers: Peers
    let key = "socket"

    init(peers: Peers) {
        self.peers = peers
    }

    static func loopback(_ port: UInt16) -> sockaddr_in {
        var address = sockaddr_in()
        address.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        address.sin_family = sa_family_t(AF_INET)
        address.sin_port = port.bigEndian
        address.sin_addr.s_addr = inet_addr("127.0.0.1")
        return address
    }

    static func readLine(_ socket: Int32) -> String? {
        var limit = timeval(tv_sec: 30, tv_usec: 0)
        setsockopt(socket, SOL_SOCKET, SO_RCVTIMEO, &limit, socklen_t(MemoryLayout<timeval>.size))
        var bytes = [UInt8]()
        var byte: UInt8 = 0
        while bytes.count < 4096, recv(socket, &byte, 1, 0) == 1, byte != 10 {
            bytes.append(byte)
        }
        return bytes.isEmpty ? nil : String(decoding: bytes, as: UTF8.self)
    }

    static func writeLine(_ socket: Int32, _ line: String) {
        let bytes = Array((line + "\n").utf8)
        _ = bytes.withUnsafeBytes { Darwin.send(socket, $0.baseAddress, bytes.count, 0) }
    }

    func listen(_ port: UInt16) {
        let peers = self.peers, key = self.key
        Thread.detachNewThread {
            let listening = socket(AF_INET, SOCK_STREAM, 0)
            var yes: Int32 = 1
            setsockopt(listening, SOL_SOCKET, SO_REUSEADDR, &yes, socklen_t(MemoryLayout<Int32>.size))
            var address = SocketWay.loopback(port)
            let bound = withUnsafePointer(to: &address) {
                $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { bind(listening, $0, socklen_t(MemoryLayout<sockaddr_in>.size)) }
            }
            guard bound == 0, Darwin.listen(listening, 8) == 0 else {
                peers.event(key, "cannot listen on 127.0.0.1:\(port): \(String(cString: strerror(errno)))")
                close(listening)
                return
            }
            peers.event(key, "listening on 127.0.0.1:\(port)")
            while true {
                let client = accept(listening, nil, nil)
                guard client >= 0 else { continue }
                Thread.detachNewThread {
                    if let line = SocketWay.readLine(client) {
                        peers.heard(key, line, from: "127.0.0.1:\(port)")
                        let answer = Peers.line("ack", peers.me, key)
                        SocketWay.writeLine(client, answer)
                        peers.event(key, "sent \"\(answer)\"")
                    }
                    close(client)
                }
            }
        }
    }

    func connect(_ port: UInt16) {
        let peers = self.peers, key = self.key
        Thread.detachNewThread {
            let end = Date().addingTimeInterval(900)
            var refused = 0
            while Date() < end {
                let connecting = socket(AF_INET, SOCK_STREAM, 0)
                var address = SocketWay.loopback(port)
                let done = withUnsafePointer(to: &address) {
                    $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { Darwin.connect(connecting, $0, socklen_t(MemoryLayout<sockaddr_in>.size)) }
                }
                if done == 0 {
                    peers.connected(key, "127.0.0.1:\(port)", "tcp after \(refused) refusals")
                    let hello = Peers.line("hello", peers.me, key)
                    SocketWay.writeLine(connecting, hello)
                    peers.event(key, "sent \"\(hello)\"")
                    if let answer = SocketWay.readLine(connecting) {
                        peers.heard(key, answer, from: "127.0.0.1:\(port)")
                    } else {
                        peers.event(key, "no answer on 127.0.0.1:\(port)")
                    }
                    close(connecting)
                    return
                }
                refused += 1
                close(connecting)
                usleep(500_000)
            }
            peers.event(key, "gave up on 127.0.0.1:\(port)")
        }
    }
}
