import CoreNFC
import notify
import SwiftUI

// NFC written as an app writes it: an NDEF session whose delegate takes messages and ends at the first read, one
// whose delegate takes tags and reads with async/await, one that writes with completion handlers and reads back, and
// a tag session that talks to an ISO 7816 card. Each step can be begun with its button or, without a tap, by a journey
// that posts dev.scratch.simulacrum.tags.STEP in the device. What each step was told goes to the screen and to
// Documents/tags.json. The scanning sheet is iOS's; nothing here draws one.
@main
struct TagsApp: App {
    @StateObject private var reader = Reader()

    var body: some Scene {
        WindowGroup {
            ContentView(reader: reader)
        }
    }
}

struct Step: Codable {
    var said: [String] = []
    var ended: Int?
    var count = 0
}

final class Reader: NSObject, ObservableObject {
    static let steps = ["messages", "tags", "write", "card"]

    @Published var steps: [String: Step] = [:]
    let available = ["ndef": NFCNDEFReaderSession.readingAvailable, "tag": NFCTagReaderSession.readingAvailable]
    private var session: NFCReaderSession?
    private var delegate: AnyObject?
    private var tokens: [Int32] = []

    override init() {
        super.init()
        for name in Self.steps + ["stop"] {
            var token: Int32 = 0
            notify_register_dispatch("dev.scratch.simulacrum.tags.\(name)", &token, DispatchQueue.main) { [weak self] _ in
                self?.begin(name)
            }
            tokens.append(token)
        }
        save()
    }

    func begin(_ name: String) {
        if name == "stop" {
            session?.invalidate()
            return
        }
        var step = steps[name] ?? Step()
        step.said = []
        step.ended = nil
        step.count += 1
        steps[name] = step
        let made: NFCReaderSession?
        switch name {
        case "messages":
            let messages = Messages(reader: self, step: name)
            delegate = messages
            made = NFCNDEFReaderSession(delegate: messages, queue: nil, invalidateAfterFirstRead: true)
        case "tags", "write":
            let tags = Tags(reader: self, step: name)
            delegate = tags
            made = NFCNDEFReaderSession(delegate: tags, queue: nil, invalidateAfterFirstRead: false)
        default:
            let card = Card(reader: self, step: name)
            delegate = card
            made = NFCTagReaderSession(pollingOption: .iso14443, delegate: card, queue: nil)
        }
        // On a Simulator as built, CoreNFC's initializers return nil, which Swift is handed as a session all the same;
        // as an optional it is none.
        steps[name]?.said.append(made == nil ? "no session" : "begun")
        session = made
        made?.alertMessage = name == "card" ? "Hold your card near the top of the phone." : "Hold a tag near the top of the phone."
        made?.begin()
        save()
    }

    func say(_ step: String, _ line: String) {
        DispatchQueue.main.async {
            self.steps[step, default: Step()].said.append(line)
            self.save()
        }
    }

    func ended(_ step: String, _ error: Error) {
        DispatchQueue.main.async {
            self.steps[step, default: Step()].ended = (error as NSError).code
            self.save()
        }
    }

    private func save() {
        struct Saved: Codable {
            var available: [String: Bool]
            var steps: [String: Step]
        }
        guard let data = try? JSONEncoder().encode(Saved(available: available, steps: steps)),
              let folder = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first else { return }
        try? data.write(to: folder.appendingPathComponent("tags.json"), options: .atomic)
    }
}

func describe(_ record: NFCNDEFPayload) -> String {
    if let url = record.wellKnownTypeURIPayload() {
        return "url \(url.absoluteString)"
    }
    let (text, locale) = record.wellKnownTypeTextPayload()
    if let text {
        return "text \(text) (\(locale?.identifier ?? "?"))"
    }
    if record.typeNameFormat == .media {
        let type = String(data: record.type, encoding: .utf8) ?? "?"
        return "mime \(type) \(String(data: record.payload, encoding: .utf8) ?? "\(record.payload.count) bytes")"
    }
    return "record \(record.typeNameFormat.rawValue)"
}

func words(_ status: NFCNDEFStatus) -> String {
    switch status {
    case .readWrite: return "read-write"
    case .readOnly: return "read-only"
    default: return "not supported"
    }
}

func hex(_ data: Data) -> String {
    data.map { String(format: "%02X", $0) }.joined()
}

// Messages, read once: the session ends itself after the first tag (NFCError 204).
class Messages: NSObject, NFCNDEFReaderSessionDelegate {
    let reader: Reader, step: String

    init(reader: Reader, step: String) {
        self.reader = reader
        self.step = step
    }

    func readerSessionDidBecomeActive(_ session: NFCNDEFReaderSession) {
        reader.say(step, "active")
    }

    func readerSession(_ session: NFCNDEFReaderSession, didDetectNDEFs messages: [NFCNDEFMessage]) {
        for message in messages {
            for record in message.records {
                reader.say(step, describe(record))
            }
        }
    }

    func readerSession(_ session: NFCNDEFReaderSession, didInvalidateWithError error: Error) {
        reader.ended(step, error)
    }
}

// Tags, connected to: read with async/await, or written with completion handlers and read back.
final class Tags: Messages {
    func readerSession(_ session: NFCNDEFReaderSession, didDetect tags: [NFCNDEFTag]) {
        guard let tag = tags.first else { return }
        reader.say(step, "\(tags.count) tag\(tags.count == 1 ? "" : "s")")
        if step == "write" {
            write(tag, in: session)
            return
        }
        Task {
            do {
                try await session.connect(to: tag)
                let (status, capacity) = try await tag.queryNDEFStatus()
                reader.say(step, "status \(words(status)) \(capacity)")
                let message = try await tag.readNDEF()
                for record in message.records {
                    reader.say(step, describe(record))
                }
                session.alertMessage = "Read."
                session.invalidate()
            } catch {
                reader.say(step, "failed \((error as NSError).code)")
                session.invalidate(errorMessage: "Could not read the tag.")
            }
        }
    }

    private func write(_ tag: NFCNDEFTag, in session: NFCNDEFReaderSession) {
        session.connect(to: tag) { error in
            if let error {
                self.reader.say(self.step, "connect failed \((error as NSError).code)")
                session.invalidate(errorMessage: "Could not connect.")
                return
            }
            tag.queryNDEFStatus { status, capacity, _ in
                self.reader.say(self.step, "status \(words(status)) \(capacity)")
                let message = NFCNDEFMessage(records: [
                    NFCNDEFPayload.wellKnownTypeURIPayload(string: "https://example.com/written-by-tags")!,
                    NFCNDEFPayload.wellKnownTypeTextPayload(string: "written by Tags", locale: Locale(identifier: "en"))!,
                ])
                tag.writeNDEF(message) { error in
                    if let error {
                        self.reader.say(self.step, "write failed \((error as NSError).code)")
                        session.invalidate(errorMessage: "Not written.")
                        return
                    }
                    self.reader.say(self.step, "written")
                    tag.readNDEF { message, error in
                        for record in message?.records ?? [] {
                            self.reader.say(self.step, "read back \(describe(record))")
                        }
                        if let error {
                            self.reader.say(self.step, "read back failed \((error as NSError).code)")
                        }
                        session.alertMessage = "Written."
                        session.invalidate()
                    }
                }
            }
        }
    }
}

// A card: connected to, its selected application, and two commands.
final class Card: NSObject, NFCTagReaderSessionDelegate {
    let reader: Reader, step: String

    init(reader: Reader, step: String) {
        self.reader = reader
        self.step = step
    }

    func tagReaderSessionDidBecomeActive(_ session: NFCTagReaderSession) {
        reader.say(step, "active")
    }

    func tagReaderSession(_ session: NFCTagReaderSession, didDetect tags: [NFCTag]) {
        guard let first = tags.first, case let .iso7816(card) = first else {
            reader.say(step, "not a card")
            session.invalidate(errorMessage: "That is not a card.")
            return
        }
        Task {
            do {
                try await session.connect(to: first)
                reader.say(step, "card \(hex(card.identifier)) aid \(card.initialSelectedAID)")
                for command in [Data([0x00, 0xB0, 0x00, 0x00, 0x10]), Data([0x80, 0xCA, 0x9F, 0x7F, 0x00])] {
                    guard let apdu = NFCISO7816APDU(data: command) else { continue }
                    let (data, sw1, sw2) = try await card.sendCommand(apdu: apdu)
                    reader.say(step, "sent \(hex(command)) got \(hex(data)) \(String(format: "%02X%02X", sw1, sw2))")
                }
                session.alertMessage = "Done."
                session.invalidate()
            } catch {
                reader.say(step, "failed \((error as NSError).code)")
                session.invalidate(errorMessage: "Could not talk to the card.")
            }
        }
    }

    func tagReaderSession(_ session: NFCTagReaderSession, didInvalidateWithError error: Error) {
        reader.ended(step, error)
    }
}

struct ContentView: View {
    @ObservedObject var reader: Reader

    private let titles = ["messages": "Read messages", "tags": "Read a tag", "write": "Write a tag", "card": "Talk to a card"]

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                Text("Tags").font(.largeTitle.bold())
                Text("available: ndef \(reader.available["ndef"] == true ? "yes" : "no"), tag \(reader.available["tag"] == true ? "yes" : "no")")
                    .accessibilityIdentifier("available")
                ForEach(Reader.steps, id: \.self) { name in
                    Button(titles[name] ?? name) { reader.begin(name) }
                        .buttonStyle(.bordered)
                        .accessibilityIdentifier(name)
                    let step = reader.steps[name]
                    Text(step?.said.joined(separator: "; ") ?? "")
                        .font(.footnote.monospaced())
                        .accessibilityIdentifier("\(name)-said")
                    Text(step?.ended.map { "ended \($0)" } ?? "")
                        .font(.footnote.monospaced())
                        .accessibilityIdentifier("\(name)-ended")
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(24)
        }
    }
}
