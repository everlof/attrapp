// A small app without a screen for nfc_device.py's `probe`: run against the Simulator runtime as an ordinary process,
// with attrapp-nfc.dylib in it or without, it uses CoreNFC as an app does and prints what its delegates are told, one
// JSON object a line. Each line on stdin is one thing to do:
//   available            readingAvailable of each kind of session
//   messages | keep      an NDEF session whose delegate takes messages, ended after the first read or not
//   read                 an NDEF session whose delegate takes tags: connect, query the status, read
//   write                the same, then write a URL and a text and read them back
//   lock                 the same, then lock the tag and try to write again
//   card                 a tag session for ISO 14443: connect to an ISO 7816 card, send a SELECT and a READ BINARY
//   ntag                 the same for an NTAG: its commands, its password, a link written with writeNDEF and read in its
//                        pages, a text written into its pages and read with readNDEF
//   felica               a tag session for FeliCa: connect, then each command of NFCFeliCaTag that needs no key
//   type3                the same for a FeliCa card that holds NDEF as an NFC Forum type 3 tag: its NDEF queried and
//                        read, its first blocks read, a link written with writeNDEF and the blocks read again, a text
//                        written into the blocks and read with readNDEF, then the tag made read only and written again
//   vicinity             a tag session for ISO 15693: connect, then system information, blocks read, written and
//                        locked, the AFI written and locked, a block the tag has not, the maker's command A1, Stay Quiet
//   old-vicinity         iOS 11's NFCISO15693ReaderSession, whose tags come connected: a block read
//   cancel               the session that runs, if any, invalidated by the app
// Its Info.plist (probe-Info.plist, put into the tool's own section) lists the AIDs a card session selects and the
// system codes a FeliCa session polls with.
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

// One step after another on a queue of the probe's own, each waiting for its answer (or ten seconds).
static void Wait(void (^step)(dispatch_block_t done)) {
    dispatch_semaphore_t semaphore = dispatch_semaphore_create(0);
    step(^{ dispatch_semaphore_signal(semaphore); });
    if (dispatch_semaphore_wait(semaphore, dispatch_time(DISPATCH_TIME_NOW, 10 * NSEC_PER_SEC))) Print(@{@"event": @"no answer in 10 s"});
}

static NSData *Data(const char *hex) {
    NSMutableData *data = [NSMutableData data];
    for (const char *at = hex; at[0] && at[1]; at += 2) {
        unsigned value;
        sscanf(at, "%2x", &value);
        uint8_t byte = value;
        [data appendBytes:&byte length:1];
    }
    return data;
}

static NSDictionary *Told(NSString *what, NSError *error, NSDictionary *more) {
    NSMutableDictionary *line = [NSMutableDictionary dictionaryWithDictionary:more ?: @{}];
    line[@"event"] = what;
    if (error) {
        line[@"code"] = @(error.code);
        line[@"description"] = error.localizedDescription ?: @"";
        id status = error.userInfo[NFCISO15693TagResponseErrorKey];
        if (status) line[@"tagError"] = status;
    }
    return line;
}

static NSArray *HexList(NSArray<NSData *> *list) {
    NSMutableArray *hex = [NSMutableArray array];
    for (NSData *each in list) [hex addObject:Hex(each)];
    return hex;
}

@interface FeliCa : NSObject <NFCTagReaderSessionDelegate>
@end

@implementation FeliCa
- (void)tagReaderSessionDidBecomeActive:(NFCTagReaderSession *)session {
    Print(@{@"event": @"active"});
}

- (void)tagReaderSession:(NFCTagReaderSession *)session didDetectTags:(NSArray<__kindof id<NFCTag>> *)tags {
    id<NFCTag> tag = tags.firstObject;
    Print(@{@"event": @"tags", @"count": @(tags.count), @"type": @(tag.type)});
    if (tag.type != NFCTagTypeFeliCa) return [session invalidateSessionWithErrorMessage:@"Not FeliCa."];
    id<NFCFeliCaTag> card = [tag asNFCFeliCaTag];
    [session connectToTag:tag completionHandler:^(NSError *error) {
        if (error) return Print(Failure(@"connect failed", error));
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
            Print(@{@"event": @"felica", @"idm": Hex(card.currentIDm), @"systemCode": Hex(card.currentSystemCode)});
            Wait(^(dispatch_block_t done) {
                [card requestSystemCodeWithCompletionHandler:^(NSArray<NSData *> *codes, NSError *error) {
                    Print(Told(@"system codes", error, @{@"codes": HexList(codes)}));
                    done();
                }];
            });
            Wait(^(dispatch_block_t done) {
                [card requestServiceWithNodeCodeList:@[Data("0F09"), Data("0910"), Data("3412")] completionHandler:^(NSArray<NSData *> *versions, NSError *error) {
                    Print(Told(@"services", error, @{@"keyVersions": HexList(versions)}));
                    done();
                }];
            });
            Wait(^(dispatch_block_t done) {
                [card readWithoutEncryptionWithServiceCodeList:@[Data("0F09")] blockList:@[Data("8000"), Data("8001")]
                                             completionHandler:^(NSInteger flag1, NSInteger flag2, NSArray<NSData *> *blocks, NSError *error) {
                    Print(Told(@"read", error, @{@"status": @[@(flag1), @(flag2)], @"blocks": HexList(blocks)}));
                    done();
                }];
            });
            Wait(^(dispatch_block_t done) {
                [card writeWithoutEncryptionWithServiceCodeList:@[Data("0910")] blockList:@[Data("8000")] blockData:@[Data("5772697474656E2062792070726F6265")]
                                              completionHandler:^(NSInteger flag1, NSInteger flag2, NSError *error) {
                    Print(Told(@"written", error, @{@"status": @[@(flag1), @(flag2)]}));
                    done();
                }];
            });
            Wait(^(dispatch_block_t done) {
                [card readWithoutEncryptionWithServiceCodeList:@[Data("0910"), Data("0F09")] blockList:@[Data("8000"), Data("010100")]
                                             completionHandler:^(NSInteger flag1, NSInteger flag2, NSArray<NSData *> *blocks, NSError *error) {
                    Print(Told(@"read back", error, @{@"status": @[@(flag1), @(flag2)], @"blocks": HexList(blocks)}));
                    done();
                }];
            });
            Wait(^(dispatch_block_t done) {
                [card readWithoutEncryptionWithServiceCodeList:@[Data("0810")] blockList:@[Data("8000")]
                                             completionHandler:^(NSInteger flag1, NSInteger flag2, NSArray<NSData *> *blocks, NSError *error) {
                    Print(Told(@"read with a key", error, @{@"status": @[@(flag1), @(flag2)], @"blocks": HexList(blocks)}));
                    done();
                }];
            });
            Wait(^(dispatch_block_t done) {
                [card pollingWithSystemCode:Data("FE00") requestCode:NFCFeliCaPollingRequestCodeSystemCode timeSlot:NFCFeliCaPollingTimeSlotMax1
                          completionHandler:^(NSData *pmm, NSData *requestData, NSError *error) {
                    Print(Told(@"polled", error, @{@"pmm": Hex(pmm) ?: @"", @"requestData": Hex(requestData) ?: @"", @"idm": Hex(card.currentIDm),
                                                   @"systemCode": Hex(card.currentSystemCode)}));
                    done();
                }];
            });
            Wait(^(dispatch_block_t done) {
                [card requestResponseWithCompletionHandler:^(NSInteger mode, NSError *error) {
                    Print(Told(@"mode", error, @{@"mode": @(mode)}));
                    done();
                }];
            });
            Wait(^(dispatch_block_t done) {
                NSMutableData *packet = [Data("0C") mutableCopy];
                [packet appendData:card.currentIDm];
                [card sendFeliCaCommandPacket:packet completionHandler:^(NSData *response, NSError *error) {
                    Print(Told(@"packet", error, @{@"sent": Hex(packet), @"response": Hex(response) ?: @""}));
                    done();
                }];
            });
            Wait(^(dispatch_block_t done) {
                [card resetModeWithCompletionHandler:^(NSInteger flag1, NSInteger flag2, NSError *error) {
                    Print(Told(@"reset", error, @{@"status": @[@(flag1), @(flag2)]}));
                    done();
                }];
            });
            Wait(^(dispatch_block_t done) {
                [card requestSpecificationVersionWithCompletionHandler:^(NSInteger flag1, NSInteger flag2, NSData *basic, NSData *option, NSError *error) {
                    Print(Told(@"version", error, @{@"status": @[@(flag1), @(flag2)]}));
                    done();
                }];
            });
            session.alertMessage = @"Done.";
            [session invalidateSession];
        });
    }];
}

- (void)tagReaderSession:(NFCTagReaderSession *)session didInvalidateWithError:(NSError *)error {
    Print(Failure(@"invalidated", error));
}
@end

// A FeliCa card that holds NDEF as an NFC Forum type 3 tag, found by the system 12FC: its NDEF as NDEF and as blocks
// (the service 000B reads them, 0009 writes them), written each way and read the other, then made read only.
@interface Type3 : NSObject <NFCTagReaderSessionDelegate>
@end

@implementation Type3
- (void)tagReaderSessionDidBecomeActive:(NFCTagReaderSession *)session {
    Print(@{@"event": @"active"});
}

- (void)tagReaderSession:(NFCTagReaderSession *)session didDetectTags:(NSArray<__kindof id<NFCTag>> *)tags {
    id<NFCTag> tag = tags.firstObject;
    Print(@{@"event": @"tags", @"count": @(tags.count), @"type": @(tag.type)});
    if (tag.type != NFCTagTypeFeliCa) return [session invalidateSessionWithErrorMessage:@"Not FeliCa."];
    id<NFCFeliCaTag> card = [tag asNFCFeliCaTag];
    [session connectToTag:tag completionHandler:^(NSError *error) {
        if (error) return Print(Failure(@"connect failed", error));
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
            Print(@{@"event": @"felica", @"idm": Hex(card.currentIDm), @"systemCode": Hex(card.currentSystemCode)});
            void (^status)(NSString *) = ^(NSString *what) {
                Wait(^(dispatch_block_t done) {
                    [card queryNDEFStatusWithCompletionHandler:^(NFCNDEFStatus status, NSUInteger capacity, NSError *error) {
                        Print(Told(what, error, @{@"status": @(status), @"capacity": @(capacity)}));
                        done();
                    }];
                });
            };
            void (^read)(NSString *) = ^(NSString *what) {
                Wait(^(dispatch_block_t done) {
                    [card readNDEFWithCompletionHandler:^(NFCNDEFMessage *message, NSError *error) {
                        Print(Told(what, error, @{@"records": Records(message)}));
                        done();
                    }];
                });
            };
            void (^blocks)(NSString *) = ^(NSString *what) {
                Wait(^(dispatch_block_t done) {
                    [card readWithoutEncryptionWithServiceCodeList:@[Data("0B00")] blockList:@[Data("8000"), Data("8001"), Data("8002"), Data("8003")]
                                                 completionHandler:^(NSInteger flag1, NSInteger flag2, NSArray<NSData *> *blocks, NSError *error) {
                        Print(Told(what, error, @{@"status": @[@(flag1), @(flag2)], @"blocks": HexList(blocks)}));
                        done();
                    }];
                });
            };
            void (^block)(NSString *, const char *, const char *) = ^(NSString *what, const char *element, const char *data) {
                Wait(^(dispatch_block_t done) {
                    [card writeWithoutEncryptionWithServiceCodeList:@[Data("0900")] blockList:@[Data(element)] blockData:@[Data(data)]
                                                  completionHandler:^(NSInteger flag1, NSInteger flag2, NSError *error) {
                        Print(Told(what, error, @{@"status": @[@(flag1), @(flag2)]}));
                        done();
                    }];
                });
            };
            void (^write)(NSString *, NSString *) = ^(NSString *what, NSString *url) {
                Wait(^(dispatch_block_t done) {
                    NFCNDEFPayload *link = [NFCNDEFPayload wellKnownTypeURIPayloadWithString:url];
                    [card writeNDEF:[[NFCNDEFMessage alloc] initWithNDEFRecords:@[link]] completionHandler:^(NSError *error) {
                        Print(Told(what, error, nil));
                        done();
                    }];
                });
            };
            status(@"status");
            read(@"ndef read");
            blocks(@"blocks 0-3");
            write(@"ndef written", @"https://example.com/written-by-the-probe");
            blocks(@"blocks 0-3 after");
            // A text record, "Raw" in English, written through 0009 one block at a time, as the attribute information
            // block allows: its 10 bytes in block 1 (D1 01 06 54 02 65 6E 52 61 77), then block 0 with that length and
            // its sum.
            block(@"raw block 1", "8001", "D101065402656E526177000000000000");
            block(@"raw block 0", "8000", "100401000D00000000000100000A002D");
            read(@"ndef read raw");
            Wait(^(dispatch_block_t done) {
                [card writeLockWithCompletionHandler:^(NSError *error) {
                    Print(Told(@"locked", error, nil));
                    done();
                }];
            });
            status(@"status locked");
            write(@"ndef written locked", @"https://example.com/not-written");
            blocks(@"blocks 0-3 locked");
            Wait(^(dispatch_block_t done) {
                [card writeWithoutEncryptionWithServiceCodeList:@[Data("0B00")] blockList:@[Data("8001")] blockData:@[Data("00000000000000000000000000000000")]
                                              completionHandler:^(NSInteger flag1, NSInteger flag2, NSError *error) {
                    Print(Told(@"written through 000B", error, @{@"status": @[@(flag1), @(flag2)]}));
                    done();
                }];
            });
            session.alertMessage = @"Done.";
            [session invalidateSession];
        });
    }];
}

- (void)tagReaderSession:(NFCTagReaderSession *)session didInvalidateWithError:(NSError *)error {
    Print(Failure(@"invalidated", error));
}
@end

@interface Vicinity : NSObject <NFCTagReaderSessionDelegate>
@end

@implementation Vicinity
- (void)tagReaderSessionDidBecomeActive:(NFCTagReaderSession *)session {
    Print(@{@"event": @"active"});
}

- (void)tagReaderSession:(NFCTagReaderSession *)session didDetectTags:(NSArray<__kindof id<NFCTag>> *)tags {
    id<NFCTag> tag = tags.firstObject;
    Print(@{@"event": @"tags", @"count": @(tags.count), @"type": @(tag.type)});
    if (tag.type != NFCTagTypeISO15693) return [session invalidateSessionWithErrorMessage:@"Not ISO 15693."];
    id<NFCISO15693Tag> label = [tag asNFCISO15693Tag];
    NFCISO15693RequestFlag flags = NFCISO15693RequestFlagHighDataRate | NFCISO15693RequestFlagAddress;
    [session connectToTag:tag completionHandler:^(NSError *error) {
        if (error) return Print(Failure(@"connect failed", error));
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
            Print(@{@"event": @"vicinity", @"identifier": Hex(label.identifier), @"maker": @(label.icManufacturerCode),
                    @"serial": Hex(label.icSerialNumber)});
            void (^info)(NSString *) = ^(NSString *what) {
                Wait(^(dispatch_block_t done) {
                    [label getSystemInfoAndUIDWithRequestFlag:flags completionHandler:^(NSData *uid, NSInteger dsfid, NSInteger afi, NSInteger blockSize,
                                                                                         NSInteger blockCount, NSInteger icReference, NSError *error) {
                        Print(Told(what, error, @{@"uid": Hex(uid) ?: @"", @"dsfid": @(dsfid), @"afi": @(afi), @"blockSize": @(blockSize),
                                                  @"blockCount": @(blockCount), @"icReference": @(icReference)}));
                        done();
                    }];
                });
            };
            info(@"system info");
            Wait(^(dispatch_block_t done) {
                [label readSingleBlockWithRequestFlags:flags blockNumber:0 completionHandler:^(NSData *block, NSError *error) {
                    Print(Told(@"block 0", error, @{@"data": Hex(block) ?: @""}));
                    done();
                }];
            });
            Wait(^(dispatch_block_t done) {
                [label readMultipleBlocksWithRequestFlags:flags blockRange:NSMakeRange(0, 4) completionHandler:^(NSArray<NSData *> *blocks, NSError *error) {
                    Print(Told(@"blocks 0-3", error, @{@"data": HexList(blocks)}));
                    done();
                }];
            });
            Wait(^(dispatch_block_t done) {
                [label writeSingleBlockWithRequestFlags:flags blockNumber:20 dataBlock:Data("CAFEF00D") completionHandler:^(NSError *error) {
                    Print(Told(@"written 20", error, nil));
                    done();
                }];
            });
            Wait(^(dispatch_block_t done) {
                [label extendedReadSingleBlockWithRequestFlags:flags blockNumber:20 completionHandler:^(NSData *block, NSError *error) {
                    Print(Told(@"block 20, extended", error, @{@"data": Hex(block) ?: @""}));
                    done();
                }];
            });
            Wait(^(dispatch_block_t done) {
                [label lockBlockWithRequestFlags:flags blockNumber:20 completionHandler:^(NSError *error) {
                    Print(Told(@"locked 20", error, nil));
                    done();
                }];
            });
            Wait(^(dispatch_block_t done) {
                [label writeSingleBlockWithRequestFlags:flags blockNumber:20 dataBlock:Data("00000000") completionHandler:^(NSError *error) {
                    Print(Told(@"written 20 again", error, nil));
                    done();
                }];
            });
            Wait(^(dispatch_block_t done) {
                [label getMultipleBlockSecurityStatusWithRequestFlag:flags blockRange:NSMakeRange(19, 3) completionHandler:^(NSArray<NSNumber *> *status, NSError *error) {
                    Print(Told(@"security 19-21", error, @{@"status": status ?: @[]}));
                    done();
                }];
            });
            Wait(^(dispatch_block_t done) {
                [label writeAFIWithRequestFlag:flags afi:7 completionHandler:^(NSError *error) {
                    Print(Told(@"afi written", error, nil));
                    done();
                }];
            });
            Wait(^(dispatch_block_t done) {
                [label lockAFIWithRequestFlag:flags completionHandler:^(NSError *error) {
                    Print(Told(@"afi locked", error, nil));
                    done();
                }];
            });
            Wait(^(dispatch_block_t done) {
                [label writeAFIWithRequestFlag:flags afi:9 completionHandler:^(NSError *error) {
                    Print(Told(@"afi written again", error, nil));
                    done();
                }];
            });
            info(@"system info again");
            Wait(^(dispatch_block_t done) {
                [label readSingleBlockWithRequestFlags:flags blockNumber:200 completionHandler:^(NSData *block, NSError *error) {
                    Print(Told(@"block 200", error, @{@"data": Hex(block) ?: @""}));
                    done();
                }];
            });
            Wait(^(dispatch_block_t done) {
                [label customCommandWithRequestFlag:flags customCommandCode:0xA1 customRequestParameters:Data("00") completionHandler:^(NSData *response, NSError *error) {
                    Print(Told(@"custom A1", error, @{@"response": Hex(response) ?: @""}));
                    done();
                }];
            });
            Wait(^(dispatch_block_t done) {
                [label stayQuietWithCompletionHandler:^(NSError *error) {
                    Print(Told(@"quiet", error, nil));
                    done();
                }];
            });
            session.alertMessage = @"Done.";
            [session invalidateSession];
        });
    }];
}

- (void)tagReaderSession:(NFCTagReaderSession *)session didInvalidateWithError:(NSError *)error {
    Print(Failure(@"invalidated", error));
}
@end

// An NTAG: GET_VERSION, READ, FAST_READ, READ_SIG and READ_CNT; pages the password guards written before PWD_AUTH and
// after; the UID's page and a page past the end; a command it does not know. Then its NDEF and its pages as one memory.
@interface Sticker : NSObject <NFCTagReaderSessionDelegate>
@end

@implementation Sticker
- (void)tagReaderSessionDidBecomeActive:(NFCTagReaderSession *)session {
    Print(@{@"event": @"active"});
}

- (void)tagReaderSession:(NFCTagReaderSession *)session didDetectTags:(NSArray<__kindof id<NFCTag>> *)tags {
    id<NFCTag> tag = tags.firstObject;
    Print(@{@"event": @"tags", @"count": @(tags.count), @"type": @(tag.type)});
    if (tag.type != NFCTagTypeMiFare) return [session invalidateSessionWithErrorMessage:@"Not a MIFARE tag."];
    id<NFCMiFareTag> sticker = [tag asNFCMiFareTag];
    [session connectToTag:tag completionHandler:^(NSError *error) {
        if (error) return Print(Failure(@"connect failed", error));
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
            Print(@{@"event": @"ntag", @"identifier": Hex(sticker.identifier), @"family": @(sticker.mifareFamily)});
            void (^send)(NSString *, const char *) = ^(NSString *what, const char *command) {
                Wait(^(dispatch_block_t done) {
                    [sticker sendMiFareCommand:Data(command) completionHandler:^(NSData *response, NSError *error) {
                        Print(Told(what, error, @{@"response": Hex(response) ?: @""}));
                        done();
                    }];
                });
            };
            send(@"version", "60");
            send(@"page 0", "3000");
            send(@"pages 4-15", "3A040F");
            send(@"signature", "3C00");
            send(@"count", "3902");
            send(@"write 20 without the password", "A214DEADBEEF");
            send(@"a wrong password", "1B00000000");
            send(@"the password", "1BC0DE5EC2");
            send(@"write 20", "A214DEADBEEF");
            send(@"page 20", "3014");
            send(@"write the UID's page", "A20001020304");
            send(@"a page past the end", "3087");
            send(@"an unknown command", "4B00");
            NFCNDEFPayload *link = [NFCNDEFPayload wellKnownTypeURIPayloadWithString:@"https://example.com/written-by-probe"];
            Wait(^(dispatch_block_t done) {
                [sticker writeNDEF:[[NFCNDEFMessage alloc] initWithNDEFRecords:@[link]] completionHandler:^(NSError *error) {
                    Print(Told(@"ndef written", error, nil));
                    done();
                }];
            });
            send(@"pages 4-15 after", "3A040F");
            // A text record, "Raw" in English, as its TLV in pages 4 to 7: 03 0A D1 01 06 54 02 65 6E 52 61 77 FE.
            send(@"raw page 4", "A204030AD101");
            send(@"raw page 5", "A20506540265");
            send(@"raw page 6", "A2066E526177");
            send(@"raw page 7", "A207FE000000");
            Wait(^(dispatch_block_t done) {
                [sticker readNDEFWithCompletionHandler:^(NFCNDEFMessage *message, NSError *error) {
                    Print(Told(@"ndef read", error, @{@"records": @(message.records.count), @"payload": Hex(message.records.firstObject.payload) ?: @""}));
                    done();
                }];
            });
            session.alertMessage = @"Done.";
            [session invalidateSession];
        });
    }];
}

- (void)tagReaderSession:(NFCTagReaderSession *)session didInvalidateWithError:(NSError *)error {
    Print(Failure(@"invalidated", error));
}
@end

// The ISO 15693 session of iOS 11, NFCISO15693ReaderSession, whose tags come connected: a block read and the end.
@interface Old : NSObject <NFCReaderSessionDelegate>
@end

@implementation Old
- (void)readerSessionDidBecomeActive:(NFCReaderSession *)session {
    Print(@{@"event": @"active"});
}

- (void)readerSession:(NFCReaderSession *)session didDetectTags:(NSArray<__kindof id<NFCTag>> *)tags {
    id<NFCISO15693Tag> label = tags.firstObject;
    Print(@{@"event": @"tags", @"count": @(tags.count), @"class": NSStringFromClass([(id)label class]), @"identifier": Hex(label.identifier)});
    [label readSingleBlockWithRequestFlags:NFCISO15693RequestFlagHighDataRate | NFCISO15693RequestFlagAddress blockNumber:1
                         completionHandler:^(NSData *block, NSError *error) {
        Print(Told(@"block 1", error, @{@"data": Hex(block) ?: @""}));
        [session invalidateSession];
    }];
}

- (void)readerSession:(NFCReaderSession *)session didInvalidateWithError:(NSError *)error {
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
                    } else if ([word isEqual:@"felica"]) {
                        delegate = [FeliCa new];
                        running = [[NFCTagReaderSession alloc] initWithPollingOption:NFCPollingISO18092 delegate:delegate queue:nil];
                    } else if ([word isEqual:@"type3"]) {
                        delegate = [Type3 new];
                        running = [[NFCTagReaderSession alloc] initWithPollingOption:NFCPollingISO18092 delegate:delegate queue:nil];
                    } else if ([word isEqual:@"old-vicinity"]) {
                        delegate = [Old new];
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
                        running = [[NFCISO15693ReaderSession alloc] initWithDelegate:delegate queue:nil];
#pragma clang diagnostic pop
                    } else if ([word isEqual:@"ntag"]) {
                        delegate = [Sticker new];
                        running = [[NFCTagReaderSession alloc] initWithPollingOption:NFCPollingISO14443 delegate:delegate queue:nil];
                    } else if ([word isEqual:@"vicinity"]) {
                        delegate = [Vicinity new];
                        running = [[NFCTagReaderSession alloc] initWithPollingOption:NFCPollingISO15693 delegate:delegate queue:nil];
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
