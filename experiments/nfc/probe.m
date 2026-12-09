// A small app without a screen for nfc_device.py's `probe`: run against the Simulator runtime as an ordinary process,
// with attrapp-nfc.dylib in it or without, it uses CoreNFC as an app does and prints what its delegates are told, one
// JSON object a line. Each line on stdin is one thing to do:
//   available            readingAvailable of each kind of session
//   messages | keep      an NDEF session whose delegate takes messages, ended after the first read or not
//   read                 an NDEF session whose delegate takes tags: connect, query the status, read
//   write                the same, then write a URL and a text and read them back
//   lock                 the same, then lock the tag and try to write again
//   card                 a tag session for ISO 14443: connect to an ISO 7816 card, send a SELECT and a READ BINARY
//   cancel               the session that runs, if any, invalidated by the app
// Its Info.plist (probe-Info.plist, put into the tool's own section) lists the AIDs a card session selects.
#import <CoreNFC/CoreNFC.h>
#import <Foundation/Foundation.h>

static void Print(NSDictionary *line) {
    static NSLock *lock;
    static dispatch_once_t once;
    dispatch_once(&once, ^{ lock = [NSLock new]; });
    NSData *data = [NSJSONSerialization dataWithJSONObject:line options:NSJSONWritingSortedKeys error:NULL];
    [lock lock];
    fwrite(data.bytes, 1, data.length, stdout);
    fputc('\n', stdout);
    fflush(stdout);
    [lock unlock];
}

static NSString *Hex(NSData *data) {
    NSMutableString *text = [NSMutableString string];
    const uint8_t *bytes = data.bytes;
    for (NSUInteger index = 0; index < data.length; index++) [text appendFormat:@"%02X", bytes[index]];
    return text;
}

static NSArray *Records(NFCNDEFMessage *message) {
    NSMutableArray *records = [NSMutableArray array];
    for (NFCNDEFPayload *payload in message.records) {
        NSMutableDictionary *record = [@{@"tnf": @(payload.typeNameFormat), @"type": [[NSString alloc] initWithData:payload.type encoding:NSUTF8StringEncoding] ?: Hex(payload.type),
                                         @"payload": Hex(payload.payload)} mutableCopy];
        NSURL *url = payload.wellKnownTypeURIPayload;
        if (url) record[@"url"] = url.absoluteString;
        NSLocale *locale = nil;
        NSString *text = [payload wellKnownTypeTextPayloadWithLocale:&locale];
        if (text) record[@"text"] = text, record[@"language"] = locale.localeIdentifier ?: @"";
        [records addObject:record];
    }
    return records;
}

static NSDictionary *Failure(NSString *what, NSError *error) {
    return @{@"event": what, @"code": @(error.code), @"description": error.localizedDescription ?: @""};
}

@interface Messages : NSObject <NFCNDEFReaderSessionDelegate>
@end

@implementation Messages
- (void)readerSessionDidBecomeActive:(NFCNDEFReaderSession *)session {
    Print(@{@"event": @"active"});
}

- (void)readerSession:(NFCNDEFReaderSession *)session didDetectNDEFs:(NSArray<NFCNDEFMessage *> *)messages {
    NSMutableArray *all = [NSMutableArray array];
    for (NFCNDEFMessage *message in messages) [all addObject:Records(message)];
    Print(@{@"event": @"messages", @"messages": all});
}

- (void)readerSession:(NFCNDEFReaderSession *)session didInvalidateWithError:(NSError *)error {
    Print(Failure(@"invalidated", error));
}
@end

@interface Tags : Messages
@property (copy) NSString *then;
@end

@implementation Tags
- (void)readerSession:(NFCNDEFReaderSession *)session didDetectTags:(NSArray<id<NFCNDEFTag>> *)tags {
    id<NFCNDEFTag> tag = tags.firstObject;
    Print(@{@"event": @"tags", @"count": @(tags.count), @"available": @(tag.available)});
    [session connectToTag:tag completionHandler:^(NSError *error) {
        if (error) return Print(Failure(@"connect failed", error));
        [tag queryNDEFStatusWithCompletionHandler:^(NFCNDEFStatus status, NSUInteger capacity, NSError *error) {
            if (error) return Print(Failure(@"status failed", error));
            Print(@{@"event": @"status", @"status": @(status), @"capacity": @(capacity), @"available": @(tag.available)});
            if ([self.then isEqual:@"read"]) return [self read:tag session:session done:YES];
            if ([self.then isEqual:@"write"]) return [self write:tag session:session then:^{ [self read:tag session:session done:YES]; }];
            [tag writeLockWithCompletionHandler:^(NSError *error) {
                Print(error ? Failure(@"lock failed", error) : @{@"event": @"locked"});
                [self write:tag session:session then:^{ [session invalidateSession]; }];
            }];
        }];
    }];
}

- (void)read:(id<NFCNDEFTag>)tag session:(NFCNDEFReaderSession *)session done:(BOOL)done {
    [tag readNDEFWithCompletionHandler:^(NFCNDEFMessage *message, NSError *error) {
        Print(error ? Failure(@"read failed", error) : @{@"event": @"read", @"records": Records(message), @"length": @(message.length)});
        session.alertMessage = @"Read.";
        if (done) [session invalidateSession];
    }];
}

- (void)write:(id<NFCNDEFTag>)tag session:(NFCNDEFReaderSession *)session then:(void (^)(void))then {
    NFCNDEFPayload *url = [NFCNDEFPayload wellKnownTypeURIPayloadWithString:@"https://example.com/written"];
    NFCNDEFPayload *text = [NFCNDEFPayload wellKnownTypeTextPayloadWithString:@"written by the probe" locale:[NSLocale localeWithLocaleIdentifier:@"en"]];
    [tag writeNDEF:[[NFCNDEFMessage alloc] initWithNDEFRecords:@[url, text]] completionHandler:^(NSError *error) {
        Print(error ? Failure(@"write failed", error) : @{@"event": @"written"});
        then();
    }];
}
@end

@interface Card : NSObject <NFCTagReaderSessionDelegate>
@end

@implementation Card
- (void)tagReaderSessionDidBecomeActive:(NFCTagReaderSession *)session {
    Print(@{@"event": @"active"});
}

- (void)tagReaderSession:(NFCTagReaderSession *)session didDetectTags:(NSArray<__kindof id<NFCTag>> *)tags {
    id<NFCTag> tag = tags.firstObject;
    Print(@{@"event": @"tags", @"count": @(tags.count), @"type": @(tag.type)});
    if (tag.type != NFCTagTypeISO7816Compatible) return [session invalidateSessionWithErrorMessage:@"Not a card."];
    id<NFCISO7816Tag> card = [tag asNFCISO7816Tag];
    [session connectToTag:tag completionHandler:^(NSError *error) {
        if (error) return Print(Failure(@"connect failed", error));
        Print(@{@"event": @"card", @"identifier": Hex(card.identifier), @"aid": card.initialSelectedAID ?: @"",
                @"historicalBytes": Hex(card.historicalBytes) ?: @""});
        NFCISO7816APDU *read = [[NFCISO7816APDU alloc] initWithInstructionClass:0x00 instructionCode:0xB0 p1Parameter:0 p2Parameter:0 data:[NSData data]
                                                         expectedResponseLength:16];
        [card sendCommandAPDU:read completionHandler:^(NSData *response, uint8_t sw1, uint8_t sw2, NSError *error) {
            Print(error ? Failure(@"apdu failed", error) : @{@"event": @"apdu", @"command": @"00B0000010", @"response": Hex(response), @"sw": [NSString stringWithFormat:@"%02X%02X", sw1, sw2]});
            NFCISO7816APDU *other = [[NFCISO7816APDU alloc] initWithData:[NSData dataWithBytes:"\x80\xCA\x9F\x7F\x00" length:5]];
            [card sendCommandAPDU:other completionHandler:^(NSData *response, uint8_t sw1, uint8_t sw2, NSError *error) {
                Print(error ? Failure(@"apdu failed", error) : @{@"event": @"apdu", @"command": @"80CA9F7F00", @"response": Hex(response), @"sw": [NSString stringWithFormat:@"%02X%02X", sw1, sw2]});
                session.alertMessage = @"Done.";
                [session invalidateSession];
            }];
        }];
    }];
}

- (void)tagReaderSession:(NFCTagReaderSession *)session didInvalidateWithError:(NSError *)error {
    Print(Failure(@"invalidated", error));
}
@end

int main(int argc, char **argv) {
    @autoreleasepool {
        __block NFCReaderSession *running;
        __block id delegate;
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
            char buffer[256];
            while (fgets(buffer, sizeof buffer, stdin)) {
                NSString *word = [@(buffer) stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
                dispatch_sync(dispatch_get_main_queue(), ^{
                    if ([word isEqual:@"available"]) {
                        Print(@{@"event": @"available", @"ndef": @(NFCNDEFReaderSession.readingAvailable), @"tag": @(NFCTagReaderSession.readingAvailable),
                                @"base": @(NFCReaderSession.readingAvailable)});
                        return;
                    }
                    if ([word isEqual:@"cancel"]) {
                        [running invalidateSession];
                        Print(@{@"event": @"asked to end"});
                        return;
                    }
                    if ([word isEqual:@"card"]) {
                        delegate = [Card new];
                        running = [[NFCTagReaderSession alloc] initWithPollingOption:NFCPollingISO14443 delegate:delegate queue:nil];
                    } else if ([@[@"messages", @"keep"] containsObject:word]) {
                        delegate = [Messages new];
                        running = [[NFCNDEFReaderSession alloc] initWithDelegate:delegate queue:nil invalidateAfterFirstRead:[word isEqual:@"messages"]];
                    } else if ([@[@"read", @"write", @"lock"] containsObject:word]) {
                        Tags *tags = [Tags new];
                        tags.then = word;
                        delegate = tags;
                        running = [[NFCNDEFReaderSession alloc] initWithDelegate:delegate queue:nil invalidateAfterFirstRead:NO];
                    } else {
                        Print(@{@"event": @"unknown", @"word": word});
                        return;
                    }
                    running.alertMessage = @"Hold a tag near the top of the phone.";
                    [running beginSession];
                    Print(@{@"event": @"begun", @"what": word, @"session": running ? NSStringFromClass(running.class) : [NSNull null]});
                });
            }
            exit(0);
        });
        dispatch_main();
    }
}
