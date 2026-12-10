// probe.m's card, FeliCa card and ISO 15693 tag in Swift, for nfc_device.py's `probe`: Swift's own NFCTagReaderSession
// initializers, which are stubs of their own in the Simulator's CoreNFC, used as a Swift app uses them. Run against the
// Simulator runtime as an ordinary process, with attrapp-nfc.dylib in it or without, it prints what its delegate is
// told, one JSON object a line, as probe.m does. Each line on stdin is one thing to do:
//   card                 init?(pollingOption:delegate:queue:) for ISO 14443: the card connected to with
//                        connect(to:completionHandler:), its connectedTag, a READ BINARY and another command
//   configured AID …     the same through init(configuration:delegate:queue:), with these AIDs to select
//   felica               init?(pollingOption:delegate:queue:) for FeliCa: the card's IDm and system code, its systems,
//                        two blocks read without a key, the common area polled
//   configured-felica CODE …  the same through init(configuration:delegate:queue:), with these system codes
//   vicinity             init?(pollingOption:delegate:queue:) for ISO 15693: the tag's UID, its system information,
//                        four blocks, one written and read back, one it has not
//   ntag                 init?(pollingOption:delegate:queue:) for ISO 14443 and an NTAG: its family, GET_VERSION, page 4,
//                        its NDEF read, and its UID's page refused
//   cancel               the session that runs, if any, invalidated by the app
// Its Info.plist is probe.m's (probe-Info.plist), which lists the AIDs and system codes a session made from a polling
// option selects and polls with.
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
        switch tags.first {
        case let .feliCa(card)?: return feliCa(card, session)
        case let .iso15693(label)?: return vicinity(label, session)
        case let .miFare(sticker)?: return ntag(sticker, session)
        default: break
        }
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

    // A FeliCa card: its IDm and system code, its systems, two blocks of its history, the common area's PMm.
    func feliCa(_ card: NFCFeliCaTag, _ session: NFCTagReaderSession) {
        session.connect(to: .feliCa(card)) { error in
            if let error {
                say(failure("connect failed", error))
                return
            }
            say(["event": "felica", "idm": hex(card.currentIDm), "systemCode": hex(card.currentSystemCode), "connectedTag": kind(session.connectedTag)])
            Task {
                do {
                    let codes = try await card.requestSystemCode()
                    say(["event": "system codes", "codes": codes.map(hex)])
                    let (flag1, flag2, blocks) = try await card.readWithoutEncryption(serviceCodeList: [Data([0x0F, 0x09])],
                                                                                      blockList: [Data([0x80, 0x00]), Data([0x80, 0x01])])
                    say(["event": "read", "status": [flag1, flag2], "blocks": blocks.map(hex)])
                    let (pmm, requestData) = try await card.polling(systemCode: Data([0xFE, 0x00]), requestCode: .systemCode, timeSlot: .max1)
                    say(["event": "polled", "pmm": hex(pmm), "requestData": hex(requestData)])
                } catch {
                    say(failure("felica failed", error))
                }
                session.alertMessage = "Done."
                session.invalidate()
            }
        }
    }

    // An NTAG: its family and identifier, GET_VERSION, page 4, its NDEF read, and a write to its UID's page refused.
    func ntag(_ sticker: NFCMiFareTag, _ session: NFCTagReaderSession) {
        session.connect(to: .miFare(sticker)) { error in
            if let error {
                say(failure("connect failed", error))
                return
            }
            let family = switch sticker.mifareFamily {
            case .ultralight: "ultralight"
            case .plus: "plus"
            case .desfire: "desfire"
            default: "unknown"
            }
            say(["event": "ntag", "identifier": hex(sticker.identifier), "family": family])
            Task {
                do {
                    for (what, command) in [("version", Data([0x60])), ("page 4", Data([0x30, 0x04])),
                                            ("write the UID's page", Data([0xA2, 0x00, 0x01, 0x02, 0x03, 0x04]))] {
                        say(["event": what, "response": hex(try await sticker.sendMiFareCommand(commandPacket: command))])
                    }
                    let message = try await sticker.readNDEF()
                    say(["event": "ndef read", "records": message.records.count, "payload": hex(message.records.first?.payload)])
                } catch {
                    say(failure("ntag failed", error))
                }
                session.alertMessage = "Done."
                session.invalidate()
            }
        }
    }

    // An ISO 15693 tag: its UID, maker and serial, its system information, four blocks, a block written and read back,
    // and a block it does not have.
    func vicinity(_ label: NFCISO15693Tag, _ session: NFCTagReaderSession) {
        session.connect(to: .iso15693(label)) { error in
            if let error {
                say(failure("connect failed", error))
                return
            }
            say(["event": "vicinity", "identifier": hex(label.identifier), "maker": label.icManufacturerCode, "serial": hex(label.icSerialNumber),
                 "connectedTag": kind(session.connectedTag)])
            Task {
                let flags: NFCISO15693RequestFlag = [.highDataRate, .address]
                do {
                    let info = try await label.systemInfo(requestFlags: flags)
                    say(["event": "system info", "uid": hex(info.uniqueIdentifier), "blockSize": info.blockSize, "blocks": info.totalBlocks,
                         "icReference": info.icReference])
                    let blocks = try await label.readMultipleBlocks(requestFlags: flags, blockRange: NSRange(location: 0, length: 4))
                    say(["event": "blocks 0-3", "data": blocks.map(hex)])
                    try await label.writeSingleBlock(requestFlags: flags, blockNumber: 21, dataBlock: Data([0x53, 0x77, 0x69, 0x66]))
                    let block = try await label.readSingleBlock(requestFlags: flags, blockNumber: 21)
                    say(["event": "block 21", "data": hex(block)])
                    _ = try await label.readSingleBlock(requestFlags: flags, blockNumber: 200)
                } catch {
                    var line = failure("vicinity failed", error)
                    line["tagError"] = (error as NSError).userInfo[NFCISO15693TagResponseErrorKey]
                    say(line)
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
            case "felica":
                delegate = Card()
                running = NFCTagReaderSession(pollingOption: .iso18092, delegate: delegate!, queue: nil)
            case "configured-felica":
                delegate = Card()
                if #available(iOS 26.4, *) {
                    let configuration = NFCTagReaderSession.Configuration(pollingOption: .iso18092, feliCaSystemCodes: Array(words.dropFirst()))
                    running = NFCTagReaderSession(configuration: configuration, delegate: delegate!, queue: nil)
                }
            case "ntag":
                delegate = Card()
                running = NFCTagReaderSession(pollingOption: .iso14443, delegate: delegate!, queue: nil)
            case "vicinity":
                delegate = Card()
                running = NFCTagReaderSession(pollingOption: .iso15693, delegate: delegate!, queue: nil)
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
