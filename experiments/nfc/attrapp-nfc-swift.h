// What the Swift half of attrapp's NFC library (attrapp-nfc-swift.swift) calls that CoreNFC's headers do not say.
#import <CoreNFC/CoreNFC.h>

NS_ASSUME_NONNULL_BEGIN

// CoreNFC's own initializer for a session whose delegate is Swift's (delegate type 3), which the phone's overlay calls;
// the session holds the delegate strongly (read in the runtime's CoreNFC, 9 December 2026).
@interface NFCTagReaderSession (AttrappSwift)
- (instancetype)initWithPollConfig:(id)pollConfig swiftDelegate:(id<NFCTagReaderSessionDelegate>)delegate sessionType:(NSUInteger)sessionType
                             queue:(nullable dispatch_queue_t)queue;
@end

// The poll configuration CoreNFC makes for a tag session: from a polling option alone, as
// -initWithPollingOption:delegate:queue: makes it, or from a configuration's lists, as
// -initWithConfiguration:delegate:queue: makes it (attrapp-nfc-swift.m).
id _Nullable AttrappPollConfig(NFCPollingOption option, NSArray<NSString *> *_Nullable identifiers, NSArray<NSString *> *_Nullable systemCodes);

NS_ASSUME_NONNULL_END
