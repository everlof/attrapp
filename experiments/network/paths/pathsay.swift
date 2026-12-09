// pathsay: what a process in a Simulator is told of the network's kind, by every way an app asks, each time it
// changes (TODO T47, T48). A tool, not an app: `simctl spawn DEVICE pathsay …` runs it in a booted device, and it
// runs against the runtime with nothing booted (experiments/audit/ask_uikit.py has the environment). Info.plist
// beside it is linked into it, so that it has a bundle identifier, dev.scratch.attrapp.pathsay, as an app has.
//
//     pathsay [--seconds=N] [--fetch=URL]… [--wait=URL] [--radio] [--once]
//
// One line of JSON for each answer: NWPathMonitor (Swift), nw_path_monitor (C), a monitor that requires a cellular
// interface, SCNetworkReachability for 0.0.0.0, and for each --fetch URL what URLSession does with it: as it is, with
// allowsCellularAccess, allowsExpensiveNetworkAccess and allowsConstrainedNetworkAccess false, and with
// waitsForConnectivity for four seconds. With --once it ends after the first round of that. In a device, posting
// dev.scratch.attrapp.pathsay.fetch makes it fetch again, …pathsay.wait fetch the --wait URL with
// waitsForConnectivity for a minute, saying when URLSession says that it waits, …pathsay.say say the reachability
// flags (and the radio, with --radio), and …pathsay.quit end it.
import CoreTelephony
import Foundation
import Network
import SystemConfiguration
import notify

let began = Date()
let output = DispatchQueue(label: "pathsay.output")

func say(_ what: [String: Any]) {
    var line = what
    line["at"] = (Date().timeIntervalSince(began) * 100).rounded() / 100
    output.sync {
        let data = try! JSONSerialization.data(withJSONObject: line, options: [.sortedKeys])
        FileHandle.standardOutput.write(data + Data("\n".utf8))
    }
}

func name(_ type: NWInterface.InterfaceType) -> String {
    switch type {
    case .wifi: return "wifi"
    case .cellular: return "cellular"
    case .wiredEthernet: return "wired"
    case .loopback: return "loopback"
    case .other: return "other"
    @unknown default: return "unknown"
    }
}

func name(_ status: NWPath.Status) -> String {
    switch status {
    case .satisfied: return "satisfied"
    case .unsatisfied: return "unsatisfied"
    case .requiresConnection: return "requiresConnection"
    @unknown default: return "unknown"
    }
}

func name(_ reason: NWPath.UnsatisfiedReason) -> String {
    switch reason {
    case .notAvailable: return "notAvailable"
    case .cellularDenied: return "cellularDenied"
    case .wifiDenied: return "wifiDenied"
    case .localNetworkDenied: return "localNetworkDenied"
    case .vpnInactive: return "vpnInactive"
    @unknown default: return "unknown"
    }
}

// The Swift API.
func swift(_ api: String, _ path: NWPath) {
    let types: [NWInterface.InterfaceType] = [.wifi, .cellular, .wiredEthernet, .loopback, .other]
    say(["api": api, "status": name(path.status), "uses": types.filter { path.usesInterfaceType($0) }.map(name),
         "expensive": path.isExpensive, "constrained": path.isConstrained, "reason": name(path.unsatisfiedReason),
         "interfaces": path.availableInterfaces.map { "\($0.name):\(name($0.type))" },
         "ipv4": path.supportsIPv4, "ipv6": path.supportsIPv6, "dns": path.supportsDNS])
}

let queue = DispatchQueue(label: "pathsay.paths")
let monitor = NWPathMonitor()
monitor.pathUpdateHandler = { swift("swift", $0) }
monitor.start(queue: queue)
let cellularOnly = NWPathMonitor(requiredInterfaceType: .cellular)
cellularOnly.pathUpdateHandler = { swift("swift-cellular-only", $0) }
cellularOnly.start(queue: queue)

// The C API, asked the same.
let plain = nw_path_monitor_create()
nw_path_monitor_set_queue(plain, queue)
nw_path_monitor_set_update_handler(plain) { path in
    let statuses = [nw_path_status_satisfied: "satisfied", nw_path_status_unsatisfied: "unsatisfied",
                    nw_path_status_satisfiable: "requiresConnection", nw_path_status_invalid: "invalid"]
    let types = [(nw_interface_type_wifi, "wifi"), (nw_interface_type_cellular, "cellular"), (nw_interface_type_wired, "wired"),
                 (nw_interface_type_loopback, "loopback"), (nw_interface_type_other, "other")]
    var interfaces: [String] = []
    nw_path_enumerate_interfaces(path) { interface in
        let type = types.first { $0.0 == nw_interface_get_type(interface) }?.1 ?? "unknown"
        interfaces.append("\(String(cString: nw_interface_get_name(interface))):\(type)")
        return true
    }
    say(["api": "c", "status": statuses[nw_path_get_status(path)] ?? "unknown",
         "uses": types.filter { nw_path_uses_interface_type(path, $0.0) }.map { $0.1 },
         "expensive": nw_path_is_expensive(path), "constrained": nw_path_is_constrained(path), "interfaces": interfaces,
         "ipv4": nw_path_has_ipv4(path), "ipv6": nw_path_has_ipv6(path), "dns": nw_path_has_dns(path)])
}
nw_path_monitor_start(plain)

// SCNetworkReachability for the address 0.0.0.0, "is there a network at all", as older code asks.
func flags(_ flags: SCNetworkReachabilityFlags) -> [String] {
    let names: [(SCNetworkReachabilityFlags, String)] = [
        (.reachable, "reachable"), (.isWWAN, "isWWAN"), (.connectionRequired, "connectionRequired"), (.transientConnection, "transientConnection"),
        (.connectionOnTraffic, "connectionOnTraffic"), (.connectionOnDemand, "connectionOnDemand"), (.interventionRequired, "interventionRequired"),
        (.isLocalAddress, "isLocalAddress"), (.isDirect, "isDirect")]
    return names.filter { flags.contains($0.0) }.map { $0.1 }
}

var zero = sockaddr_in()
zero.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
zero.sin_family = sa_family_t(AF_INET)
let reachability = withUnsafePointer(to: &zero) {
    $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { SCNetworkReachabilityCreateWithAddress(nil, $0) }
}!
var context = SCNetworkReachabilityContext()
SCNetworkReachabilitySetCallback(reachability, { _, now, _ in say(["api": "reachability", "how": "callback", "flags": flags(now)]) }, &context)
SCNetworkReachabilitySetDispatchQueue(reachability, queue)

func sayReachability() {
    var now = SCNetworkReachabilityFlags()
    let got = SCNetworkReachabilityGetFlags(reachability, &now)
    say(["api": "reachability", "how": "asked", "got": got, "flags": flags(now)])
}

// CoreTelephony, only when asked for: a process outside a device has nobody to ask.
let withRadio = CommandLine.arguments.contains("--radio")
func sayRadio() {
    guard withRadio else { return }
    DispatchQueue.global().async {                  // off the monitors' queue, in case nobody answers
        let info = CTTelephonyNetworkInfo()
        say(["api": "telephony", "radio": info.serviceCurrentRadioAccessTechnology ?? [:], "dataService": info.dataServiceIdentifier ?? "none"])
    }
}

// URLSession, with each of the wishes an app can have about the network's kind.
final class Waiting: NSObject, URLSessionTaskDelegate {
    var waited = false
    var said: (() -> Void)?
    func urlSession(_ session: URLSession, taskIsWaitingForConnectivity task: URLSessionTask) {
        waited = true
        said?()
    }
}

typealias Way = (String, (URLSessionConfiguration) -> Void)
let everyWay: [Way] = [
    ("as it is", { _ in }),
    ("allowsCellularAccess false", { $0.allowsCellularAccess = false }),
    ("allowsExpensiveNetworkAccess false", { $0.allowsExpensiveNetworkAccess = false }),
    ("allowsConstrainedNetworkAccess false", { $0.allowsConstrainedNetworkAccess = false }),
    ("waitsForConnectivity", { $0.waitsForConnectivity = true; $0.timeoutIntervalForResource = 4 })]
let patiently: [Way] = [("waitsForConnectivity for a minute", { $0.waitsForConnectivity = true; $0.timeoutIntervalForResource = 60 })]

func fetch(_ url: URL, _ ways: [Way]) {
    for (way, change) in ways {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.timeoutIntervalForRequest = 6
        change(configuration)
        let delegate = Waiting()
        delegate.said = { say(["api": "urlsession", "url": url.absoluteString, "way": way, "waiting": true]) }
        let session = URLSession(configuration: configuration, delegate: delegate, delegateQueue: nil)
        let done = DispatchSemaphore(value: 0)
        var line: [String: Any] = ["api": "urlsession", "url": url.absoluteString, "way": way]
        let started = Date()
        session.dataTask(with: url) { data, response, error in
            if let error = error as NSError? {
                line["error"] = error.code
                line["domain"] = error.domain
                if let reason = error.userInfo[NSURLErrorNetworkUnavailableReasonKey] as? Int,
                   let named = URLError.NetworkUnavailableReason(rawValue: reason) {
                    line["unavailable"] = "\(named)"
                }
            } else if let response = response as? HTTPURLResponse {
                line["http"] = response.statusCode
                line["bytes"] = data?.count ?? 0
            }
            done.signal()
        }.resume()
        done.wait()
        line["waited"] = delegate.waited
        line["took"] = (Date().timeIntervalSince(started) * 100).rounded() / 100
        say(line)
        session.invalidateAndCancel()
    }
}

let urls = CommandLine.arguments.compactMap { $0.hasPrefix("--fetch=") ? URL(string: String($0.dropFirst(8))) : nil }
let fetching = DispatchQueue(label: "pathsay.fetch")
func fetchAll() {
    fetching.async {
        urls.forEach { fetch($0, everyWay) }
        say(["api": "urlsession", "done": true])
        if CommandLine.arguments.contains("--once") { exit(0) }
    }
}

func heard(_ name: String, _ then: @escaping () -> Void) {
    var token: Int32 = 0
    notify_register_dispatch("dev.scratch.attrapp.pathsay.\(name)", &token, queue) { _ in then() }
}
heard("fetch", fetchAll)
let patient = CommandLine.arguments.compactMap { $0.hasPrefix("--wait=") ? URL(string: String($0.dropFirst(7))) : nil }.first
heard("wait") { DispatchQueue.global().async { patient.map { fetch($0, patiently) } } }
heard("say") { sayReachability(); sayRadio() }
heard("quit") { exit(0) }

say(["api": "pathsay", "pid": ProcessInfo.processInfo.processIdentifier, "bundle": Bundle.main.bundleIdentifier ?? "none", "kind": ProcessInfo.processInfo.environment["ATTRAPP_NETWORK_KIND"] ?? "not in the environment",
     "library": ProcessInfo.processInfo.environment["DYLD_INSERT_LIBRARIES"] ?? "none"])
queue.asyncAfter(deadline: .now() + 1) {
    sayReachability()
    sayRadio()
    fetchAll()
}
let seconds = CommandLine.arguments.compactMap { $0.hasPrefix("--seconds=") ? Double($0.dropFirst(10)) : nil }.first ?? 5
DispatchQueue.main.asyncAfter(deadline: .now() + seconds) { exit(0) }
dispatchMain()
