// probe.m's card in Swift, for nfc_device.py's `probe`: Swift's own NFCTagReaderSession initializers, which are stubs
// of their own in the Simulator's CoreNFC, used as a Swift app uses them. Run against the Simulator runtime as an
// ordinary process, with attrapp-nfc.dylib in it or without, it prints what its delegate is told, one JSON object a
// line, as probe.m does. Each line on stdin is one thing to do:
//   card                 init?(pollingOption:delegate:queue:) for ISO 14443: the card connected to with
//                        connect(to:completionHandler:), its connectedTag, a READ BINARY and another command
//   configured AID …     the same through init(configuration:delegate:queue:), with these AIDs to select
//   cancel               the session that runs, if any, invalidated by the app
// Its Info.plist is probe.m's (probe-Info.plist), which lists the AIDs a session made from a polling option selects.
import CoreNFC
import Foundation

func say(_ line: [String: Any]) {
    guard let data = try? JSONSerialization.data(withJSONObject: line, options: .sortedKeys) else { return }
    FileHandle.standardOutput.write(data + Data([0x0A]))
}

func hex(_ data: Data?) -> String {
    (data ?? Data()).map { String(format: "%02X", $0) }.joined()
}

func failure(_ what: String, _ error: Error) -> [String: Any] {
    ["event": what, "code": (error as NSError).code, "description": error.localizedDescription]
}

func kind(_ tag: NFCTag?) -> String {
    switch tag {
    case .feliCa?: "feliCa"
    case .iso7816?: "iso7816"
    case .iso15693?: "iso15693"
    case .miFare?: "miFare"
    case nil: "none"
    @unknown default: "unknown"
    }
}

final class Card: NSObject, NFCTagReaderSessionDelegate {
    func tagReaderSessionDidBecomeActive(_ session: NFCTagReaderSession) {
        say(["event": "active"])
    }

    func tagReaderSession(_ session: NFCTagReaderSession, didDetect tags: [NFCTag]) {
        say(["event": "tags", "count": tags.count, "kinds": tags.map(kind)])
        guard let first = tags.first, case let .iso7816(card) = first else {
            session.invalidate(errorMessage: "Not a card.")
            return
        }
        session.connect(to: first) { error in
            if let error {
                say(failure("connect failed", error))
                return
            }
            say(["event": "card", "identifier": hex(card.identifier), "aid": card.initialSelectedAID,
                 "historicalBytes": hex(card.historicalBytes), "connectedTag": kind(session.connectedTag)])
            Task {
                for command in [Data([0x00, 0xB0, 0x00, 0x00, 0x10]), Data([0x80, 0xCA, 0x9F, 0x7F, 0x00])] {
                    do {
                        let (response, sw1, sw2) = try await card.sendCommand(apdu: NFCISO7816APDU(data: command)!)
                        say(["event": "apdu", "command": hex(command), "response": hex(response), "sw": String(format: "%02X%02X", sw1, sw2)])
                    } catch {
                        say(failure("apdu failed", error))
                    }
                }
                session.alertMessage = "Done."
                session.invalidate()
            }
        }
    }

    func tagReaderSession(_ session: NFCTagReaderSession, didInvalidateWithError error: Error) {
        say(failure("invalidated", error))
    }
}

var running: NFCTagReaderSession?
var delegate: Card?

DispatchQueue.global(qos: .userInitiated).async {
    while let line = readLine() {
        let words = line.split(separator: " ").map(String.init)
        DispatchQueue.main.sync {
            switch words.first {
            case "cancel":
                running?.invalidate()
                say(["event": "asked to end"])
                return
            case "card":
                delegate = Card()
                running = NFCTagReaderSession(pollingOption: .iso14443, delegate: delegate!, queue: nil)
            case "configured":
                delegate = Card()
                if #available(iOS 26.4, *) {
                    let configuration = NFCTagReaderSession.Configuration(pollingOption: .iso14443, iso7816SelectIdentifiers: Array(words.dropFirst()))
                    running = NFCTagReaderSession(configuration: configuration, delegate: delegate!, queue: nil)
                }
            default:
                say(["event": "unknown", "word": line])
                return
            }
            running?.alertMessage = "Hold your card near the top of the phone."
            running?.begin()
            say(["event": "begun", "what": words[0], "session": running.map { NSStringFromClass(type(of: $0)) } ?? NSNull()])
        }
    }
    exit(0)
}
dispatchMain()
