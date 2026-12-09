import Foundation

// The Mac-side peer for Nearby (TODO T53): the app's own Peers.swift, built for macOS into a command-line tool, so that
// an installation in a Simulator device can be asked to find and talk to something that is not in a device.
//
//   nearby-mac -name Mac -out FILE [-mechanisms bonjour,…] [-listen PORT] [-connect PORT,…] [-seconds 300]
//
// It writes the same JSON as the app, to FILE, and ends after the seconds given. experiments/peers_device.py builds it
// (`build`) and runs it (`mac`). Its Info.plist is linked into the binary, with the app's Bonjour types.
let defaults = UserDefaults.standard
let name = defaults.string(forKey: "name") ?? "Mac"
guard let out = defaults.string(forKey: "out") else {
    FileHandle.standardError.write(Data("nearby-mac: -out FILE is needed\n".utf8))
    exit(2)
}
let mechanisms = defaults.string(forKey: "mechanisms").map { $0.split(separator: ",").map(String.init) } ?? Peers.all
let connect = (defaults.string(forKey: "connect") ?? "").split(separator: ",").compactMap { UInt16($0) }
let seconds = defaults.object(forKey: "seconds") == nil ? 300 : defaults.double(forKey: "seconds")
let peers = Peers(me: name, file: URL(fileURLWithPath: out))
peers.start(mechanisms, listen: UInt16(exactly: defaults.integer(forKey: "listen")), connect: connect)
let end = Date().addingTimeInterval(seconds)
while Date() < end {
    RunLoop.main.run(until: Date().addingTimeInterval(0.5))
}
peers.save()
