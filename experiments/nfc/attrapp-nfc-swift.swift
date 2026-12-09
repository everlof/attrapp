// The Swift half of attrapp's NFC library (TODO T52). attrapp-nfc.dylib loads it, from beside itself, into an app that
// has CoreNFC, and only there.
//
// The Simulator's CoreNFC carries the phone's Swift overlay, read in the runtime's code (iOS 27.2, CoreNFC 371.8) on
// 9 December 2026, with two stubs of its own: NFCTagReaderSession's `init?(pollingOption:delegate:queue:)` logs
// "Platform not supported" and returns nil without calling Objective-C, and `init(configuration:delegate:queue:)`
// (iOS 26.4) stops the app with fatalError. The object that hands a Swift delegate its tags as `[NFCTag]` is not in
// the build. The rest is the phone's: `connect(to:)`, `connectedTag`, `upcastTag`, the tags' Swift methods, and the
// Objective-C session behind them, which attrapp-nfc.m answers. So the two initializers are made here as the phone's
// are made, on CoreNFC's own initializer for a Swift delegate, with an object that stands for the Swift delegate;
// attrapp-nfc-swift.m points the app's calls of CoreNFC's two at these.
import CoreNFC
import Foundation

// What CoreNFC's Objective-C session calls, for a Swift delegate: the tags become the Swift enum.
final class AttrappSwiftTagDelegate: NSObject, __NFCTagReaderSessionDelegate {
    let delegate: any NFCTagReaderSessionDelegate

    init(_ delegate: any NFCTagReaderSessionDelegate) {
        self.delegate = delegate
    }

    func tagReaderSessionDidBecomeActive(_ session: NFCTagReaderSession) {
        delegate.tagReaderSessionDidBecomeActive(session)
    }

    func tagReaderSession(_ session: NFCTagReaderSession, didInvalidateWithError error: any Error) {
        delegate.tagReaderSession(session, didInvalidateWithError: error)
    }

    func tagReaderSession(_ session: NFCTagReaderSession, didDetect tags: [any __NFCTag]) {
        delegate.tagReaderSession(session, didDetect: tags.compactMap(Self.swiftTag))
    }

    // As CoreNFC's own `connectedTag` makes the Swift enum of a tag: the tag's own answers, asked in this order
    // (read at 0x24d70 in the runtime's CoreNFC).
    static func swiftTag(_ tag: any __NFCTag) -> NFCTag? {
        if let feliCa = tag.asNFCFeliCaTag() { return .feliCa(feliCa) }
        if let iso15693 = tag.asNFCISO15693Tag() { return .iso15693(iso15693) }
        if let iso7816 = tag.asNFCISO7816Tag() { return .iso7816(iso7816) }
        if let miFare = tag.asNFCMiFareTag() { return .miFare(miFare) }
        return nil
    }
}

extension NFCTagReaderSession {
    // In place of CoreNFC's `init?(pollingOption:delegate:queue:)`, with the same parameters and so the same calling
    // convention. Session type 3 is a tag session's.
    public convenience init?(attrappPollingOption pollingOption: NFCTagReaderSession.PollingOption,
                             delegate: any NFCTagReaderSessionDelegate, queue: DispatchQueue?) {
        guard let pollConfig = AttrappPollConfig(pollingOption, nil, nil) else { return nil }
        self.init(pollConfig: pollConfig, swiftDelegate: AttrappSwiftTagDelegate(delegate), sessionType: 3, queue: queue)
    }

    // In place of CoreNFC's `init(configuration:delegate:queue:)`, which cannot fail; CoreNFC's own stops the app.
    @available(iOS 26.4, *)
    public convenience init(attrappConfiguration configuration: NFCTagReaderSession.Configuration,
                            delegate: any NFCTagReaderSessionDelegate, queue: DispatchQueue?) {
        guard let pollConfig = AttrappPollConfig(configuration.pollingOption, configuration.iso7816SelectIdentifiers,
                                                 configuration.feliCaSystemCodes) else {
            fatalError("attrapp-nfc: no poll configuration could be made; CoreNFC is not as it was read")
        }
        self.init(pollConfig: pollConfig, swiftDelegate: AttrappSwiftTagDelegate(delegate), sessionType: 3, queue: queue)
    }
}
