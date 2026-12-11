// attrapp's NFC for an app in a Simulator (TODO T52). Put into an app with DYLD_INSERT_LIBRARIES, it answers the
// app's NFC reader sessions from tags that are put in the field in a file of the device, as nfcd answers them on a
// phone, and lets CoreNFC do everything else as it always does.
//
// What the Simulator's CoreNFC does, read in the runtime's code (iOS 27.2, CoreNFC 371.8) on 8 December 2026 and
// measured with experiments/nfc/probe.m (nfc_device.py probe):
//   - `+[NFCReaderSession featureAvailable:]` is NO for every feature, so `readingAvailable` is NO for every kind of
//     session (NDEF 0x6, tag 0x10, ISO 15693 0x8, VAS 0x20, payment 0x80).
//   - every initializer ends in `-[NFCReaderSession initWithDelegate:sessionDelegateType:sessionType:pollConfig:queue:]`,
//     which logs "Platform not supported" and returns nil: an app gets no session, and `begin()` on nothing does
//     nothing. No delegate is ever told.
//   - `-[NFCReaderSession beginSessionWithConfig:]` ends a session that does exist at once with NFCError 1
//     (unsupported feature), with no XPC and no look at the app's entitlements.
//   - the runtime has no nfcd (no launch job for it), and nothing in a device can be set to change any of this.
// Everything else is the phone's code: the session's state machine, its queues, the tag classes (NFCNDEFTag,
// NFCISO7816Tag, NFCMiFareTag), the NDEF payloads and their Swift overlay, the error codes. On a phone those talk to
// nfcd through a proxy, the session's `_proxy` (NFReaderSessionInterface), and nfcd calls back the session's
// NFReaderSessionCallbacks. So this library replaces only the three stubs above and is the session's nfcd: an object
// that answers NFReaderSessionInterface, put in `_proxy`, and the callbacks nfcd would make, on a queue of its own.
// What the app is told comes from CoreNFC's own code: `didTerminate:` with nfcd's 5 becomes NFCError 201 (session
// timeout), `didUIControllerInvalidate:` with nfcd's 48 becomes 200 (user canceled), nfcd's errors for a lost tag (28),
// no answer (29), not NDEF formatted (37), too small (43) and read only (46) become 100, 102, 102, 402 and 400
// (+[NFCError errorWithNFCDError:defaultNFCErrorCode:]); the first read's 204 is CoreNFC's own. Swift's own two
// initializers of NFCTagReaderSession are stubs of their own; the Swift half, attrapp-nfc-swift.dylib beside this
// library, answers them, and this library loads it into an app that has CoreNFC (attrapp-nfc-swift.swift).
//
// The field is a file in the device, Library/attrapp/nfc/field.json under its data folder (or in the folder that
// ATTRAPP_NFC names), which `attrapp nfc DEVICE present|remove|cancel|clear` writes in one move
// (experiments/nfc_device.py). It is read again whenever it has changed, five times a second while a session runs:
//   {"serial": N, "tags": [TAG, …], "cancel": N, "sessionSeconds": 60}
//   TAG = {"name": "poster", "presented": N, "type": "mifare-ultralight" | "iso7816" | "felica" | "iso15693" | …,
//          "identifier": HEX, "ndef": {"message": HEX, "capacity": BYTES, "locked": false},
//          "aids": [HEX, …], "historicalBytes": HEX, "exchanges": [{"command": HEX, "response": HEX}, …], "otherwise": HEX,
//          an NTAG's or a MIFARE Ultralight's "pages": [HEX, …], and an NTAG's "configPage" and "lockGroup": N,
//          "version" and "signature": HEX, "counter": N,
//          a FeliCa card's "pmm": HEX and "systems": [{"code": HEX, "idm": HEX, "services": {CODE: [BLOCK, …]}}, …]
//          (or CODE: OTHER, a code that reads and writes another's blocks, as a type 3 tag's 000B does 0009's),
//          an ISO 15693 tag's "blocks": [HEX, …], "blockSize": 4, "lockedBlocks": [N, …], "dsfid", "afi" and
//          "icReference": HEX, "custom": {CODE: HEX}}
// A tag whose "presented" a session has not yet been told of is a tag that has just come near: a session that polls is
// told of it. "cancel" grown is a tap on the sheet's Cancel. A tag with pages or blocks holds its NDEF in them, as the
// NFC Forum's type 2 and type 5 tags do (NdefInMemory() below), and a FeliCa card with the system 12FC in that
// system's blocks, as a type 3 tag does (NdefInFeliCa()); any other without "ndef" is not NDEF formatted. A
// command an app sends a tag is answered by the first of its exchanges that fits, else as its kind answers: an ISO 7816
// card with `otherwise`, an NTAG or a MIFARE Ultralight, a FeliCa card and an ISO 15693 tag from what they hold
// (UltralightAnswer(), FeliCa() and VicinityAnswer() below). What an app writes to a tag, its NDEF, pages or blocks, and
// what it locks, are kept in memory.json beside it by the tag's identifier, so that the tag holds them when it comes
// again; `clear` forgets them. What the sessions did is written to events.ndjson beside them, one JSON
// object a line: begun (with the alert message and what the app's entitlements and Info.plist hold), alert, active,
// detected, connected, read, written, locked, sent, sheet, invalidated (the code the delegate was given), ended.
//
// Not here: the scanning sheet (nothing is drawn; its words are in the events), VAS and payment sessions, iOS 11's
// NFCISO15693ReaderSession (its tag comes, but CoreNFC ends each of its commands with NFCError 1 before nfcd is asked),
// FeliCa's commands that need a key, an NTAG's mirror of its UID or counter into its NDEF, its AUTHLIM and CFGLCK,
// MIFARE Ultralight C's authentication, and one session at a time across apps. An app whose entitlement does not name
// the kind of session is refused it, as nfcd refuses it on a phone (Entitled() below); one built with no entitlements
// at all is let in, and that is written down.
#import <Foundation/Foundation.h>
#import <objc/message.h>
#import <objc/runtime.h>
#include <dlfcn.h>
#include <fcntl.h>
#include <mach-o/dyld.h>
#include <mach-o/getsect.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

// What CoreNFC and libnfshared have that the library calls; their headers are not public.
@interface NSObject (AttrappCoreNFC)
- (void)_resumeDelegateQueue;
- (void)didStartSession:(NSError *)error;
- (void)didTerminate:(NSError *)error;
- (void)didUIControllerInvalidate:(NSError *)error;
- (void)didDetectTags:(NSArray *)tags connectedTagIndex:(NSUInteger)index;
- (void)didDetectNDEFMessages:(NSArray *)messages fromTags:(NSArray *)tags connectedTagIndex:(NSUInteger)index
             updateUICallback:(void (^)(NSInteger))callback;
+ (id)sharedHardwareManager;
- (NSNumber *)_queueSession:(id)session;
- (NSUInteger)pollingOption;
- (NSArray *)iso7816SelectIdentifiers;
- (NSArray *)felicaSystemCodes;
- (NSString *)initialScanText;
- (NSData *)tagID;
- (NSData *)asData;
- (void)_setType:(unsigned)type;
- (void)_setTechnology:(unsigned)technology;
- (void)_setIdentifier:(NSData *)identifier;
- (void)_setNDEFAvailability:(unsigned)availability;
- (void)_setNDEFMessageSize:(unsigned long long)size;
- (void)_setNDEFContainerSize:(unsigned long long)size;
- (void)_setHistoricalBytes:(NSData *)bytes;
- (void)_setAppData:(NSData *)bytes;
- (void)_setSelectedAID:(NSData *)aid;
- (void)_setIDm:(NSData *)idm;
- (void)_setPMm:(NSData *)pmm;
- (void)_setSystemCode:(NSData *)code;
- (void)_setSystemCodes:(NSArray<NSData *> *)codes;
- (void)_setUID:(NSData *)uid;
@end

static void Say(NSString *format, ...) NS_FORMAT_FUNCTION(1, 2);
static void Say(NSString *format, ...) {
    va_list arguments;
    va_start(arguments, format);
    NSString *text = [[NSString alloc] initWithFormat:format arguments:arguments];
    va_end(arguments);
    NSLog(@"attrapp-nfc: %@", text);
}

// nfcd's error codes that CoreNFC turns into the app's (+[NFCError errorWithNFCDError:defaultNFCErrorCode:]).
enum { Timeout = 5, TagLost = 28, NoAnswer = 29, NotEntitled = 32, NotFormatted = 37, TooSmall = 43, ReadOnly = 46, Cancelled = 48 };

static NSError *Nfcd(NSInteger code, NSString *what) {
    return [NSError errorWithDomain:@"nfcd" code:code userInfo:@{NSLocalizedDescriptionKey: what}];
}

static NSString *Folder(void) {
    static NSString *folder;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        const char *named = getenv("ATTRAPP_NFC"), *device = getenv("SIMULATOR_SHARED_RESOURCES_DIRECTORY");
        if (named && *named) folder = @(named);
        else if (device && *device) folder = [@(device) stringByAppendingPathComponent:@"Library/attrapp/nfc"];
    });
    return folder;
}

static NSString *Hex(NSData *data) {
    NSMutableString *text = [NSMutableString stringWithCapacity:data.length * 2];
    const uint8_t *bytes = data.bytes;
    for (NSUInteger index = 0; index < data.length; index++) [text appendFormat:@"%02X", bytes[index]];
    return text;
}

static NSData *Bytes(id text) {
    if (![text isKindOfClass:NSString.class]) return nil;
    NSString *plain = [[text stringByReplacingOccurrencesOfString:@" " withString:@""] uppercaseString];
    if (plain.length % 2) return nil;
    NSMutableData *data = [NSMutableData dataWithCapacity:plain.length / 2];
    for (NSUInteger index = 0; index < plain.length; index += 2) {
        unsigned value;
        NSScanner *scanner = [NSScanner scannerWithString:[plain substringWithRange:NSMakeRange(index, 2)]];
        if (![scanner scanHexInt:&value] || !scanner.atEnd) return nil;
        uint8_t byte = value;
        [data appendBytes:&byte length:1];
    }
    return data;
}

static id Ivar_(id object, const char *name) {
    Ivar ivar = class_getInstanceVariable(object_getClass(object), name);
    return ivar ? object_getIvar(object, ivar) : nil;
}

static void SetIvar(id object, const char *name, id value) {
    Ivar ivar = class_getInstanceVariable(object_getClass(object), name);
    if (ivar) object_setIvar(object, ivar, value);
    else Say(@"%@ has no %s", object_getClass(object), name);
}

static void *Raw(id object, const char *name) {
    Ivar ivar = class_getInstanceVariable(object_getClass(object), name);
    return ivar ? (uint8_t *)(__bridge void *)object + ivar_getOffset(ivar) : NULL;
}

static NSInteger Integer(id object, const char *name) {
    NSInteger *value = Raw(object, name);
    return value ? *value : 0;
}

static void SetInteger(id object, const char *name, NSInteger to) {
    NSInteger *value = Raw(object, name);
    if (value) *value = to;
}

// What the app itself holds: the entitlement's formats from its executable's own section (a Simulator build that was
// signed keeps its entitlements there), NSNull where the section does not name them, nil where the build has no section.
static id Entitlement(void) {
    for (uint32_t index = 0; index < _dyld_image_count(); index++) {
        const struct mach_header_64 *header = (const struct mach_header_64 *)_dyld_get_image_header(index);
        if (header->filetype != MH_EXECUTE) continue;
        unsigned long size = 0;
        uint8_t *section = getsectiondata(header, "__TEXT", "__entitlements", &size);
        if (!section || !size) return nil;
        id list = [NSPropertyListSerialization propertyListWithData:[NSData dataWithBytes:section length:size] options:0 format:NULL error:NULL];
        id formats = [list isKindOfClass:NSDictionary.class] ? list[@"com.apple.developer.nfc.readersession.formats"] : nil;
        return formats ?: NSNull.null;
    }
    return nil;
}

// Whether a phone's nfcd would let the app have a session of this kind: an NDEF session needs NDEF among the
// entitlement's formats, a tag session TAG. Refused, nfcd says so with its error 32, which CoreNFC makes NFCError 2,
// "Missing required entitlement" (its 8 as well, read in a process of the runtime's; which of the two nfcd gives was not
// seen). A build with no entitlements at all, as one built with signing off, is let in: a phone would not run it, and
// its entitlements are not known. iOS 11's ISO 15693 session, from before the formats had TAG, is let in too.
static NSError *Entitled(NSString *kind, NSInteger delegateType) {
    id formats = Entitlement();
    NSString *needed = [kind isEqual:@"ndef"] ? @"NDEF" : @"TAG";
    if (!formats || delegateType == 1 || ([formats isKindOfClass:NSArray.class] && [formats containsObject:needed])) return nil;
    return Nfcd(NotEntitled, [NSString stringWithFormat:@"the app's entitlement com.apple.developer.nfc.readersession.formats does not name %@", needed]);
}

// What the sessions did, one line each, written in one call so that two processes never mix their lines.
static void WriteDown(NSInteger session, NSString *event, NSDictionary *more) {
    NSString *folder = Folder();
    if (!folder) return;
    static NSISO8601DateFormatter *format;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        format = [NSISO8601DateFormatter new];
        format.formatOptions = NSISO8601DateFormatWithInternetDateTime | NSISO8601DateFormatWithFractionalSeconds;
        [NSFileManager.defaultManager createDirectoryAtPath:folder withIntermediateDirectories:YES attributes:nil error:NULL];
    });
    NSMutableDictionary *line = [NSMutableDictionary dictionaryWithDictionary:more ?: @{}];
    line[@"time"] = [format stringFromDate:NSDate.date];
    line[@"pid"] = @(getpid());
    line[@"app"] = NSBundle.mainBundle.bundleIdentifier ?: NSProcessInfo.processInfo.processName;
    line[@"session"] = @(session);
    line[@"event"] = event;
    NSMutableData *data = [[NSJSONSerialization dataWithJSONObject:line options:NSJSONWritingSortedKeys error:NULL] mutableCopy];
    if (!data) return;
    [data appendBytes:"\n" length:1];
    int file = open([folder stringByAppendingPathComponent:@"events.ndjson"].fileSystemRepresentation, O_WRONLY | O_APPEND | O_CREAT, 0644);
    if (file < 0) return;
    if (write(file, data.bytes, data.length) < 0) Say(@"could not write an event down");
    close(file);
}

// The field, read again when the file has changed. With no file nothing is near.
static NSDictionary *FieldNow(void) {
    static NSDictionary *field;
    static struct stat read;
    NSString *path = [Folder() stringByAppendingPathComponent:@"field.json"];
    struct stat now;
    memset(&now, 0, sizeof now);
    if (!path || stat(path.fileSystemRepresentation, &now)) {
        field = @{};
        memset(&read, 0, sizeof read);
        return field;
    }
    if (now.st_ino != read.st_ino || now.st_size != read.st_size || now.st_mtimespec.tv_sec != read.st_mtimespec.tv_sec ||
        now.st_mtimespec.tv_nsec != read.st_mtimespec.tv_nsec || !field) {
        NSData *data = [NSData dataWithContentsOfFile:path];
        id parsed = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:NULL] : nil;
        field = [parsed isKindOfClass:NSDictionary.class] ? parsed : @{};
        read = now;
    }
    return field;
}

static NSArray<NSDictionary *> *TagsNear(void) {
    NSArray *tags = FieldNow()[@"tags"];
    NSMutableArray *kept = [NSMutableArray array];
    for (id tag in [tags isKindOfClass:NSArray.class] ? tags : @[])
        if ([tag isKindOfClass:NSDictionary.class] && [tag[@"identifier"] isKindOfClass:NSString.class]) [kept addObject:tag];
    return kept;
}

// What written tags hold now, by identifier.
static NSMutableDictionary *Memory(void) {
    NSData *data = [NSData dataWithContentsOfFile:[Folder() stringByAppendingPathComponent:@"memory.json"]];
    id parsed = data ? [NSJSONSerialization JSONObjectWithData:data options:NSJSONReadingMutableContainers error:NULL] : nil;
    return [parsed isKindOfClass:NSDictionary.class] ? parsed : [NSMutableDictionary dictionary];
}

// What a tag holds now changed: its NDEF, its blocks, the blocks locked, as `changes` names them. Read, changed and
// written back with field.lock held, the lock nfc_device.py takes to change the field or clear what tags hold: two
// apps that wrote at once, or a write while `attrapp nfc clear` ran, lost one of the two otherwise.
static void Remember(NSString *identifier, NSDictionary *changes) {
    NSString *folder = Folder();
    if (!folder) return;
    [NSFileManager.defaultManager createDirectoryAtPath:folder withIntermediateDirectories:YES attributes:nil error:NULL];
    int lock = open([folder stringByAppendingPathComponent:@"field.lock"].fileSystemRepresentation, O_WRONLY | O_APPEND | O_CREAT, 0644);
    if (lock < 0 || flock(lock, LOCK_EX)) Say(@"could not lock field.lock; what the tag holds is kept without it");
    NSMutableDictionary *memory = Memory();
    NSMutableDictionary *held = [memory[identifier.uppercaseString] isKindOfClass:NSDictionary.class] ? [memory[identifier.uppercaseString] mutableCopy]
                                                                                                     : [NSMutableDictionary dictionary];
    [held addEntriesFromDictionary:changes];
    memory[identifier.uppercaseString] = held;
    NSData *data = [NSJSONSerialization dataWithJSONObject:memory options:NSJSONWritingPrettyPrinted | NSJSONWritingSortedKeys |
                                                                          NSJSONWritingWithoutEscapingSlashes error:NULL];
    [data writeToFile:[folder stringByAppendingPathComponent:@"memory.json"] atomically:YES];
    if (lock >= 0) close(lock);
}

static NSDictionary *NdefInMemory(NSDictionary *tag);
static NSString *Type3(NSDictionary *tag, NSDictionary **found);
static NSDictionary *NdefInFeliCa(NSDictionary *tag);

// A tag's NDEF as it is now: what its pages or blocks hold (a FeliCa card's, its system 12FC's), else what was written
// to it, else what the field says. Nil when it is not NDEF formatted.
static NSDictionary *Ndef(NSDictionary *tag) {
    if (Type3(tag, NULL)) return NdefInFeliCa(tag);
    if ([tag[@"pages"] isKindOfClass:NSArray.class] || [tag[@"blocks"] isKindOfClass:NSArray.class]) return NdefInMemory(tag);
    NSDictionary *given = [tag[@"ndef"] isKindOfClass:NSDictionary.class] ? tag[@"ndef"] : nil;
    if (!given) return nil;
    NSDictionary *written = Memory()[[tag[@"identifier"] uppercaseString]];
    NSMutableDictionary *now = [given mutableCopy];
    if ([written isKindOfClass:NSDictionary.class])
        for (NSString *key in @[@"message", @"locked", @"capacity"])
            if (written[key]) now[key] = written[key];
    if (![now[@"message"] isKindOfClass:NSString.class]) now[@"message"] = @"";
    if (![now[@"capacity"] isKindOfClass:NSNumber.class]) now[@"capacity"] = @(MAX(Bytes(now[@"message"]).length, 137));
    return now;
}

static id Message(NSData *bytes) {
    if (!bytes.length) return nil;
    id message = [objc_getClass("NFNdefMessageInternal") alloc];
    return ((id (*)(id, SEL, NSData *))objc_msgSend)(message, @selector(initWithData:), bytes);
}

// The chip, as libnfshared numbers its types (NFTagInternal's description).
static unsigned TypeOf(NSString *name) {
    NSDictionary *types = @{@"iso7816": @3, @"felica": @7, @"iso15693": @8, @"mifare": @9, @"mifare-ultralight": @14, @"mifare-plus": @15,
                            @"mifare-desfire": @16};
    return [types[name ?: @"mifare-ultralight"] unsignedIntValue];
}

// The technology a chip answers in, as NFTagInternal numbers them (1 is A, 4 F, 16 ISO 15693), and the bit of nfcd's
// polling option that finds it (8 ISO 14443, 4 ISO 15693, 16 FeliCa).
static unsigned TechnologyOf(unsigned type) {
    return type == 7 ? 4 : type == 8 ? 16 : 1;
}

static NSUInteger PolledBy(unsigned type) {
    return type == 7 ? 16 : type == 8 ? 4 : 8;
}

// A FeliCa card's systems, in the card's order: {"code": HEX, "services": {SERVICE: [BLOCK, …]}, "idm": HEX}.
static NSArray<NSDictionary *> *Systems(NSDictionary *tag) {
    NSMutableArray *systems = [NSMutableArray array];
    for (id system in [tag[@"systems"] isKindOfClass:NSArray.class] ? tag[@"systems"] : @[])
        if ([system isKindOfClass:NSDictionary.class] && Bytes(system[@"code"]).length == 2) [systems addObject:system];
    return systems;
}

// The IDm a system answers with: its own if the tag gives one, else the card's identifier.
static NSData *IDm(NSDictionary *tag, NSDictionary *system) {
    return Bytes(system[@"idm"]).length == 8 ? Bytes(system[@"idm"]) : Bytes(tag[@"identifier"]);
}

// An ISO 15693 tag's UID as nfcd gives it and as it goes on the air, least significant byte first. The tag's file
// writes it as people do and as the app's `identifier` shows it, E0 first; CoreNFC turns it round.
static NSData *AirUID(NSDictionary *tag) {
    NSData *identifier = Bytes(tag[@"identifier"]);
    NSMutableData *air = [NSMutableData dataWithCapacity:identifier.length];
    for (NSUInteger index = identifier.length; index > 0; index--) [air appendBytes:(const uint8_t *)identifier.bytes + index - 1 length:1];
    return air;
}

// Whether a tag answers to the identifier CoreNFC knows it by: the card's, an ISO 15693 tag's UID on the air, or
// one of a FeliCa card's systems' IDm.
static BOOL Known(NSDictionary *tag, NSString *identifier) {
    if ([[tag[@"identifier"] uppercaseString] isEqual:identifier]) return YES;
    if (TypeOf(tag[@"type"]) == 8 && [Hex(AirUID(tag)) isEqual:identifier]) return YES;
    for (NSDictionary *system in Systems(tag))
        if ([Hex(IDm(tag, system)) isEqual:identifier]) return YES;
    return NO;
}

static id MakeTag(NSDictionary *tag, NSString *aid, NSDictionary *system) {
    id made = [objc_getClass("NFTagInternal") new];
    unsigned type = TypeOf(tag[@"type"]);
    [made _setType:type];
    [made _setTechnology:TechnologyOf(type)];
    [made _setIdentifier:Bytes(tag[@"identifier"])];
    if (type == 7) {
        // As nfcd gives a card it found by one of the app's system codes: that system's IDm and code, and all its codes.
        NSDictionary *current = system ?: Systems(tag).firstObject;
        NSMutableArray *codes = [NSMutableArray array];
        for (NSDictionary *each in Systems(tag)) [codes addObject:Bytes(each[@"code"])];
        [made _setIdentifier:IDm(tag, current)];
        [made _setIDm:IDm(tag, current)];
        [made _setPMm:Bytes(tag[@"pmm"]) ?: [NSMutableData dataWithLength:8]];
        if (current) [made _setSystemCode:Bytes(current[@"code"])];
        [made _setSystemCodes:codes];
    }
    if (type == 8) {
        [made _setIdentifier:AirUID(tag)];
        [made _setUID:AirUID(tag)];
    }
    NSDictionary *ndef = Ndef(tag);
    NSDictionary *availability = @{@YES: @3, @NO: @2};
    [made _setNDEFAvailability:ndef ? [availability[@([ndef[@"locked"] boolValue])] unsignedIntValue] : 1];
    [made _setNDEFMessageSize:Bytes(ndef[@"message"]).length];
    [made _setNDEFContainerSize:[ndef[@"capacity"] unsignedLongLongValue]];
    if (Bytes(tag[@"historicalBytes"])) [made _setHistoricalBytes:Bytes(tag[@"historicalBytes"])];
    if (Bytes(tag[@"applicationData"])) [made _setAppData:Bytes(tag[@"applicationData"])];
    if (aid) [made _setSelectedAID:Bytes(aid)];      // data: CoreNFC makes the hex string itself
    return made;
}

// What apps wrote to a tag's blocks, kept with the tag's identifier in memory.json: a FeliCa card's by
// "SYSTEM/SERVICE/BLOCK", an ISO 15693 tag's by the block's number.
static NSMutableDictionary *WrittenBlocks(NSDictionary *tag) {
    NSDictionary *held = Memory()[[tag[@"identifier"] uppercaseString]];
    id blocks = [held isKindOfClass:NSDictionary.class] ? held[@"blocks"] : nil;
    return [blocks isKindOfClass:NSDictionary.class] ? [blocks mutableCopy] : [NSMutableDictionary dictionary];
}

static NSData *Sized(NSData *block, NSUInteger size) {
    NSMutableData *sized = [NSMutableData dataWithLength:size];
    [sized replaceBytesInRange:NSMakeRange(0, MIN(size, block.length)) withBytes:block.bytes];
    return sized;
}

static void Append(NSMutableData *data, NSUInteger byte) {
    uint8_t value = (uint8_t)byte;
    [data appendBytes:&value length:1];
}

// The service of a FeliCa system whose blocks a service code reads and writes: the code's own, or the one its entry
// names, as a type 3 tag's 000B (read only) names 0009 (read and written), the same service number. Nil for a code the
// system has not.
static NSString *ServiceOf(NSDictionary *services, NSUInteger code) {
    NSString *wanted = [NSString stringWithFormat:@"%04lX", (unsigned long)code];
    for (NSString *name in services) {
        if (![name.uppercaseString isEqual:wanted]) continue;
        id held = services[name];
        if ([held isKindOfClass:NSArray.class]) return name;
        if ([held isKindOfClass:NSString.class])
            for (NSString *other in services)
                if ([other.uppercaseString isEqual:[held uppercaseString]] && [services[other] isKindOfClass:NSArray.class]) return other;
    }
    return nil;
}

// What a FeliCa card's block written by an app is kept by in memory.json: "SYSTEM/SERVICE/BLOCK".
static NSString *BlockKey(NSDictionary *system, NSString *service, NSUInteger number) {
    return [NSString stringWithFormat:@"%@/%@/%lu", [system[@"code"] uppercaseString], service.uppercaseString, (unsigned long)number];
}

// FeliCa (JIS X 6319-4) as a card of the tag's systems answers the commands that need no key: Polling (a system code
// with FF for any byte; request code 1 the system code, 2 the speeds), Request Service, Request Response, Read and
// Write Without Encryption, Request System Code and Reset Mode. A service is read without a key when its code's
// lowest bit is 1, and written when its attribute (the code's lowest six bits) is 09, 0D or 11. An error is told in
// the status flags: the block list element's number (FF for none), then a code of FeliCa's list, A1 to A8 (which one a
// card gives in each case was not compared). A command for an IDm the card does not have, or one it does not know, is
// not answered, as by a card.
static NSData *FeliCa(NSDictionary *tag, NSData *command) {
    const uint8_t *bytes = command.bytes;
    NSUInteger length = command.length;
    NSArray<NSDictionary *> *systems = Systems(tag);
    if (length < 1) return nil;
    NSMutableData *answer = [NSMutableData data];
    Append(answer, bytes[0] + 1);
    if (bytes[0] == 0x00) {
        if (length < 5) return nil;
        for (NSDictionary *system in systems) {
            NSData *code = Bytes(system[@"code"]);
            const uint8_t *two = code.bytes;
            if ((bytes[1] != 0xFF && bytes[1] != two[0]) || (bytes[2] != 0xFF && bytes[2] != two[1])) continue;
            [answer appendData:IDm(tag, system)];
            [answer appendData:Sized(Bytes(tag[@"pmm"]), 8)];
            if (bytes[3] == 1) [answer appendData:code];
            if (bytes[3] == 2) [answer appendBytes:"\x00\x83" length:2];      // 212 and 424 kbit/s, found by itself
            return answer;
        }
        return nil;
    }
    if (length < 9) return nil;
    NSData *idm = [command subdataWithRange:NSMakeRange(1, 8)];
    NSDictionary *system = nil;
    for (NSDictionary *each in systems)
        if ([IDm(tag, each) isEqual:idm]) system = each;
    if (!system) return nil;
    [answer appendData:idm];
    NSDictionary *services = [system[@"services"] isKindOfClass:NSDictionary.class] ? system[@"services"] : @{};
    switch (bytes[0]) {
    case 0x02: {                                     // Request Service: each node's key version, FFFF where there is none
        if (length < 10 || length < 10 + 2 * (NSUInteger)bytes[9]) return nil;
        Append(answer, bytes[9]);
        for (NSUInteger index = 0; index < bytes[9]; index++) {
            BOOL there = ServiceOf(services, bytes[10 + 2 * index] | bytes[11 + 2 * index] << 8) != nil;
            [answer appendBytes:there ? "\x00\x00" : "\xFF\xFF" length:2];
        }
        return answer;
    }
    case 0x04:                                       // Request Response: mode 0
        Append(answer, 0);
        return answer;
    case 0x0C:                                       // Request System Code
        Append(answer, systems.count);
        for (NSDictionary *each in systems) [answer appendData:Bytes(each[@"code"])];
        return answer;
    case 0x3E:                                       // Reset Mode
        [answer appendBytes:"\x00\x00" length:2];
        return answer;
    case 0x06:
    case 0x08: break;
    default: return nil;
    }
    // Read or Write Without Encryption: services, then block list elements (two bytes, or three with a 16-bit number).
    BOOL write = bytes[0] == 0x08;
    NSData *(^Refused)(NSUInteger, NSUInteger) = ^NSData *(NSUInteger element, NSUInteger code) {
        Append(answer, element);
        Append(answer, code);
        return answer;
    };
    NSUInteger count = length > 9 ? bytes[9] : 0, at = 10 + 2 * count;
    if (count < 1 || count > 16 || length <= at) return Refused(0xFF, 0xA1);
    NSMutableArray<NSString *> *listed = [NSMutableArray array];
    NSMutableArray<NSNumber *> *codes = [NSMutableArray array];
    for (NSUInteger index = 0; index < count; index++) {
        NSUInteger code = bytes[10 + 2 * index] | bytes[11 + 2 * index] << 8;
        NSString *name = ServiceOf(services, code);
        if (!name) return Refused(0xFF, 0xA6);
        [listed addObject:name];
        [codes addObject:@(code)];
    }
    NSUInteger blocks = bytes[at++];
    if (blocks < 1) return Refused(0xFF, 0xA2);
    NSMutableArray<NSString *> *keys = [NSMutableArray array];
    NSMutableArray<NSData *> *given = [NSMutableArray array];
    for (NSUInteger element = 1; element <= blocks; element++) {
        if (length < at + 2) return Refused(0xFF, 0xA2);
        uint8_t first = bytes[at];
        NSUInteger order = first & 0x0F, number;
        BOOL two = first & 0x80;
        if (!two && length < at + 3) return Refused(0xFF, 0xA2);
        number = two ? bytes[at + 1] : (NSUInteger)(bytes[at + 1] | bytes[at + 2] << 8);
        at += two ? 2 : 3;
        if (order >= count) return Refused(element, 0xA3);
        if ((first >> 4) & 0x07) return Refused(element, 0xA7);
        NSUInteger attribute = codes[order].unsignedIntegerValue & 0x3F;
        if (write ? !(attribute == 0x09 || attribute == 0x0D || attribute == 0x11) : !(attribute & 1)) return Refused(element, 0xA5);
        if (number >= [services[listed[order]] count]) return Refused(element, 0xA8);
        [keys addObject:BlockKey(system, listed[order], number)];
        [given addObject:Bytes(services[listed[order]][number]) ?: [NSData data]];
    }
    NSMutableDictionary *written = WrittenBlocks(tag);
    if (write) {
        if (length < at + 16 * blocks) return Refused(0xFF, 0xA2);
        for (NSUInteger index = 0; index < blocks; index++)
            written[keys[index]] = Hex([command subdataWithRange:NSMakeRange(at + 16 * index, 16)]);
        Remember(tag[@"identifier"], @{@"blocks": written});
        [answer appendBytes:"\x00\x00" length:2];
        return answer;
    }
    [answer appendBytes:"\x00\x00" length:2];
    Append(answer, blocks);
    for (NSUInteger index = 0; index < blocks; index++) [answer appendData:Sized(Bytes(written[keys[index]]) ?: given[index], 16)];
    return answer;
}

// A FeliCa frame as nfcd hands it on: with the length byte in front, as on the air, if CoreNFC sends it so.
static NSData *FeliCaAnswer(NSDictionary *tag, NSData *frame) {
    const uint8_t *bytes = frame.bytes;
    BOOL counted = frame.length > 1 && bytes[0] == frame.length;
    NSData *answer = FeliCa(tag, counted ? [frame subdataWithRange:NSMakeRange(1, frame.length - 1)] : frame);
    if (!answer || !counted) return answer;
    NSMutableData *framed = [NSMutableData data];
    Append(framed, answer.length + 1);
    [framed appendData:answer];
    return framed;
}

// FeliCa's NDEF, as the NFC Forum's type 3 tag keeps it: in the system 12FC, whose service 0009 is read and written
// without a key and 000B only read, the same blocks (ServiceOf()). Block 0 is the attribute information block: the
// version (1.0, 10), how many blocks are read and written at once, how many blocks the message may have (two bytes),
// four bytes of nothing, whether a write is under way (0F) or not (00), whether the tag may be written (01) or not
// (00), the message's length (three bytes), and the sum of the bytes before it (two bytes). The message follows from
// block 1, 16 bytes a block. What an app reads or writes as NDEF and as blocks is the same memory.

// The service of the card's system 12FC that holds its NDEF, the system given in FOUND; nil where it has none.
static NSString *Type3(NSDictionary *tag, NSDictionary **found) {
    if (TypeOf(tag[@"type"]) != 7) return nil;
    for (NSDictionary *system in Systems(tag)) {
        NSDictionary *services = [system[@"services"] isKindOfClass:NSDictionary.class] ? system[@"services"] : @{};
        NSString *service = [[system[@"code"] uppercaseString] isEqual:@"12FC"] ? ServiceOf(services, 0x000B) ?: ServiceOf(services, 0x0009) : nil;
        if (!service || ![services[service] count]) continue;
        if (found) *found = system;
        return service;
    }
    return nil;
}

// A block of it as it is now: what an app wrote over it, else the field's; 16 bytes.
static NSData *Type3Block(NSDictionary *system, NSString *service, NSUInteger number, NSDictionary *written) {
    NSArray *given = system[@"services"][service];
    return Sized(Bytes(written[BlockKey(system, service, number)]) ?: (number < given.count ? Bytes(given[number]) : nil) ?: [NSData data], 16);
}

static NSUInteger Type3Sum(const uint8_t *bytes) {
    NSUInteger sum = 0;
    for (NSUInteger index = 0; index < 14; index++) sum += bytes[index];
    return sum & 0xFFFF;
}

// Its NDEF: nil where the attribute information block is not one of version 1 with the right sum. The message is as
// long as that block says, as far as its blocks go.
static NSDictionary *NdefInFeliCa(NSDictionary *tag) {
    NSDictionary *system = nil;
    NSString *service = Type3(tag, &system);
    if (!service) return nil;
    NSDictionary *written = WrittenBlocks(tag);
    NSData *head = Type3Block(system, service, 0, written);
    const uint8_t *bytes = head.bytes;
    if (bytes[0] >> 4 != 1 || Type3Sum(bytes) != (NSUInteger)(bytes[14] << 8 | bytes[15])) return nil;
    NSUInteger room = MIN((NSUInteger)(bytes[3] << 8 | bytes[4]), [system[@"services"][service] count] - 1) * 16;
    NSUInteger length = MIN((NSUInteger)(bytes[11] << 16 | bytes[12] << 8 | bytes[13]), room);
    NSMutableData *message = [NSMutableData data];
    for (NSUInteger number = 1; message.length < length; number++) [message appendData:Type3Block(system, service, number, written)];
    return @{@"message": Hex([message subdataWithRange:NSMakeRange(0, length)]), @"locked": @(bytes[10] == 0x00), @"capacity": @(room)};
}

// The attribute information block changed by CHANGE and summed again, kept with the blocks in WRITTEN.
static void Type3Head(NSDictionary *system, NSString *service, NSMutableDictionary *written, void (^change)(uint8_t *)) {
    NSMutableData *head = [Type3Block(system, service, 0, written) mutableCopy];
    uint8_t *bytes = head.mutableBytes;
    change(bytes);
    NSUInteger sum = Type3Sum(bytes);
    bytes[14] = sum >> 8;
    bytes[15] = sum & 0xFF;
    written[BlockKey(system, service, 0)] = Hex(head);
}

// A message written as a phone writes a type 3 tag's: its blocks, the last filled with zeros, and the attribute
// information block with its length and no write under way (a phone marks one under way while it writes the blocks,
// which here are written at once). Nfcd's error when it cannot be: not formatted, read only, too small.
static NSError *WriteNdefInFeliCa(NSDictionary *tag, NSData *message) {
    NSDictionary *system = nil;
    NSString *service = Type3(tag, &system);
    NSDictionary *ndef = NdefInFeliCa(tag);
    if (!ndef) return Nfcd(NotFormatted, @"the tag is not NDEF formatted");
    if ([ndef[@"locked"] boolValue]) return Nfcd(ReadOnly, @"the tag is read only");
    if (message.length > [ndef[@"capacity"] unsignedIntegerValue]) return Nfcd(TooSmall, @"the message is larger than the tag");
    NSMutableDictionary *written = WrittenBlocks(tag);
    for (NSUInteger at = 0; at < message.length; at += 16)
        written[BlockKey(system, service, 1 + at / 16)] = Hex(Sized([message subdataWithRange:NSMakeRange(at, MIN(16, message.length - at))], 16));
    NSUInteger length = message.length;
    Type3Head(system, service, written, ^(uint8_t *bytes) {
        bytes[9] = 0x00;
        bytes[11] = length >> 16 & 0xFF;
        bytes[12] = length >> 8 & 0xFF;
        bytes[13] = length & 0xFF;
    });
    Remember(tag[@"identifier"], @{@"blocks": written});
    return nil;
}

// Such a tag made read only: its attribute information block says 00 for writing.
static NSError *LockNdefInFeliCa(NSDictionary *tag) {
    NSDictionary *system = nil;
    NSString *service = Type3(tag, &system);
    if (!NdefInFeliCa(tag)) return Nfcd(NotFormatted, @"the tag is not NDEF formatted");
    NSMutableDictionary *written = WrittenBlocks(tag);
    Type3Head(system, service, written, ^(uint8_t *bytes) { bytes[10] = 0x00; });
    Remember(tag[@"identifier"], @{@"blocks": written});
    return nil;
}

// ISO 15693 as a tag of `blocks` (`blockSize` bytes each, 4 if not given) answers ISO 15693-3's commands for its
// memory: read, write and lock one block or several, with 8-bit numbers or 16-bit ones (the extended commands, 30 to
// 34 and 3C), the blocks' security status, system information, AFI and DSFID written and locked, select, reset to
// ready. A command addressed to another UID is not answered, nor Stay Quiet; one it does not know is answered
// `otherwise`, error 01 (not supported) if not given. Errors as the standard has them: 10 no such block, 11 locked
// already, 12 locked.
// An ISO 15693 tag's locked blocks: its file's and those apps locked.
static NSMutableSet<NSNumber *> *LockedBlocks(NSDictionary *tag) {
    NSMutableSet<NSNumber *> *locked = [NSMutableSet setWithArray:[tag[@"lockedBlocks"] isKindOfClass:NSArray.class] ? tag[@"lockedBlocks"] : @[]];
    NSDictionary *held = Memory()[[tag[@"identifier"] uppercaseString]];
    if ([held isKindOfClass:NSDictionary.class] && [held[@"lockedBlocks"] isKindOfClass:NSArray.class]) [locked addObjectsFromArray:held[@"lockedBlocks"]];
    return locked;
}

static NSData *VicinityAnswer(NSDictionary *tag, NSData *command) {
    const uint8_t *bytes = command.bytes;
    NSUInteger length = command.length;
    if (length < 2 || bytes[0] & 0x04) return nil;   // an inventory is nfcd's, never an app's
    uint8_t flags = bytes[0], code = bytes[1];
    NSUInteger at = 2;
    NSData *air = AirUID(tag);
    // A custom command (A0 to DF) names the chip's maker, and CoreNFC sends it without the UID, address flag or not.
    // The tag's `custom` answers one by its code, whatever its flags and parameters.
    if (code >= 0xA0 && code <= 0xDF) {
        NSDictionary *custom = [tag[@"custom"] isKindOfClass:NSDictionary.class] ? tag[@"custom"] : @{};
        for (NSString *name in custom) {
            NSData *named = Bytes(name), *given = Bytes(custom[name]);
            if (named.length != 1 || ((const uint8_t *)named.bytes)[0] != code || !given) continue;
            NSMutableData *answer = [NSMutableData dataWithLength:1];
            [answer appendData:given];
            return answer;
        }
        return Bytes(tag[@"otherwise"]) ?: [NSData dataWithBytes:"\x01\x01" length:2];
    }
    if (flags & 0x20) {
        if (length < at + 8 || ![[command subdataWithRange:NSMakeRange(at, 8)] isEqual:air]) return nil;
        at += 8;
    }
    NSMutableData *answer = [NSMutableData data];
    NSData *(^Error)(uint8_t) = ^NSData *(uint8_t error) {
        Append(answer, 0x01);
        Append(answer, error);
        return answer;
    };
    NSUInteger size = [tag[@"blockSize"] unsignedIntegerValue] ?: 4;
    NSArray *given = [tag[@"blocks"] isKindOfClass:NSArray.class] ? tag[@"blocks"] : @[];
    NSMutableDictionary *written = WrittenBlocks(tag);
    NSDictionary *held = Memory()[[tag[@"identifier"] uppercaseString]];
    NSMutableSet<NSNumber *> *locked = LockedBlocks(tag);
    NSData *(^Block)(NSUInteger) = ^NSData *(NSUInteger number) {
        NSString *key = [NSString stringWithFormat:@"%lu", (unsigned long)number];
        return Sized(Bytes(written[key] ?: given[number]), size);
    };
    id (^Kept)(NSString *) = ^id(NSString *name) {
        id value = [held isKindOfClass:NSDictionary.class] ? held[name] : nil;
        return value ?: tag[name];
    };
    BOOL wide = code >= 0x30 && code <= 0x3C;
    NSUInteger number = 0, last = 0;
    switch (code) {
    case 0x20: case 0x21: case 0x22: case 0x30: case 0x31: case 0x32:
    case 0x23: case 0x24: case 0x2C: case 0x33: case 0x34: case 0x3C: {
        NSUInteger width = wide ? 2 : 1;
        BOOL several = code == 0x23 || code == 0x24 || code == 0x2C || code == 0x33 || code == 0x34 || code == 0x3C;
        if (length < at + width * (several ? 2 : 1)) return Error(0x02);
        number = wide ? (NSUInteger)(bytes[at] | bytes[at + 1] << 8) : bytes[at];
        at += width;
        last = number;
        if (several) {
            last = number + (wide ? (NSUInteger)(bytes[at] | bytes[at + 1] << 8) : bytes[at]);
            at += width;
        }
        if (last >= given.count) return Error(0x10);
        break;
    }
    default: break;
    }
    BOOL option = flags & 0x40;
    switch (code) {
    case 0x02: return nil;                           // Stay Quiet is never answered
    case 0x20: case 0x30: case 0x23: case 0x33:      // read
        Append(answer, 0x00);
        for (NSUInteger each = number; each <= last; each++) {
            if (option) Append(answer, [locked containsObject:@(each)] ? 1 : 0);
            [answer appendData:Block(each)];
        }
        return answer;
    case 0x2C: case 0x3C:                            // the blocks' security status
        Append(answer, 0x00);
        for (NSUInteger each = number; each <= last; each++) Append(answer, [locked containsObject:@(each)] ? 1 : 0);
        return answer;
    case 0x21: case 0x31: case 0x24: case 0x34: {    // write
        if (length < at + size * (last - number + 1)) return Error(0x02);
        for (NSUInteger each = number; each <= last; each++)
            if ([locked containsObject:@(each)]) return Error(0x12);
        for (NSUInteger each = number; each <= last; each++)
            written[[NSString stringWithFormat:@"%lu", (unsigned long)each]] = Hex([command subdataWithRange:NSMakeRange(at + size * (each - number), size)]);
        Remember(tag[@"identifier"], @{@"blocks": written});
        Append(answer, 0x00);
        return answer;
    }
    case 0x22: case 0x32:                            // lock
        if ([locked containsObject:@(number)]) return Error(0x11);
        [locked addObject:@(number)];
        Remember(tag[@"identifier"], @{@"lockedBlocks": [locked.allObjects sortedArrayUsingSelector:@selector(compare:)]});
        Append(answer, 0x00);
        return answer;
    case 0x25: case 0x26:                            // select, reset to ready
        Append(answer, 0x00);
        return answer;
    case 0x27: case 0x29: {                          // write AFI, DSFID
        NSString *name = code == 0x27 ? @"afi" : @"dsfid";
        if (length < at + 1) return Error(0x02);
        if ([Kept([name stringByAppendingString:@"Locked"]) boolValue]) return Error(0x12);
        Remember(tag[@"identifier"], @{name: Hex([command subdataWithRange:NSMakeRange(at, 1)])});
        Append(answer, 0x00);
        return answer;
    }
    case 0x28: case 0x2A: {                          // lock AFI, DSFID
        NSString *name = code == 0x28 ? @"afiLocked" : @"dsfidLocked";
        if ([Kept(name) boolValue]) return Error(0x11);
        Remember(tag[@"identifier"], @{name: @YES});
        Append(answer, 0x00);
        return answer;
    }
    case 0x2B:                                       // system information: DSFID, AFI, memory size and IC reference
        Append(answer, 0x00);
        Append(answer, 0x0F);
        [answer appendData:air];
        [answer appendData:Sized(Bytes(Kept(@"dsfid")), 1)];
        [answer appendData:Sized(Bytes(Kept(@"afi")), 1)];
        Append(answer, given.count ? given.count - 1 : 0);
        Append(answer, (size - 1) & 0x1F);
        [answer appendData:Sized(Bytes(tag[@"icReference"]), 1)];
        return answer;
    default:
        return Bytes(tag[@"otherwise"]) ?: Error(0x01);
    }
}

// Tags whose NDEF is in their memory, as the NFC Forum's type 2 and type 5 tags keep it: an NTAG's or a MIFARE
// Ultralight's pages, 4 bytes each, and an ISO 15693 tag's blocks, `blockSize` each. What an app reads or writes as NDEF
// and what it reads or writes as pages or blocks is the same memory.

// A tag's memory as one run of bytes, each page or block the field's with what apps wrote over it (memory.json's "pages"
// or "blocks", by number). Nil for a tag that has neither.
static NSData *Contents(NSDictionary *tag, NSString **key, NSUInteger *unit) {
    NSString *name = [tag[@"pages"] isKindOfClass:NSArray.class] ? @"pages" : @"blocks";
    NSArray *given = [tag[name] isKindOfClass:NSArray.class] ? tag[name] : nil;
    if (!given.count) return nil;
    NSUInteger size = [name isEqual:@"pages"] ? 4 : ([tag[@"blockSize"] unsignedIntegerValue] ?: 4);
    NSDictionary *held = Memory()[[tag[@"identifier"] uppercaseString]];
    NSDictionary *written = [held isKindOfClass:NSDictionary.class] && [held[name] isKindOfClass:NSDictionary.class] ? held[name] : @{};
    NSMutableData *contents = [NSMutableData dataWithCapacity:given.count * size];
    for (NSUInteger number = 0; number < given.count; number++)
        [contents appendData:Sized(Bytes(written[[NSString stringWithFormat:@"%lu", (unsigned long)number]] ?: given[number]), size)];
    if (key) *key = name;
    if (unit) *unit = size;
    return contents;
}

// Writes `bytes` into a tag's memory at `offset` and keeps the pages or blocks it changed.
static void WriteContents(NSDictionary *tag, NSUInteger offset, NSData *bytes) {
    NSString *key = nil;
    NSUInteger unit = 0;
    NSMutableData *contents = [Contents(tag, &key, &unit) mutableCopy];
    if (!contents || !bytes.length || offset + bytes.length > contents.length) return;
    [contents replaceBytesInRange:NSMakeRange(offset, bytes.length) withBytes:bytes.bytes];
    NSDictionary *held = Memory()[[tag[@"identifier"] uppercaseString]];
    NSMutableDictionary *written = [held isKindOfClass:NSDictionary.class] && [held[key] isKindOfClass:NSDictionary.class] ? [held[key] mutableCopy]
                                                                                                                          : [NSMutableDictionary dictionary];
    for (NSUInteger number = offset / unit; number * unit < offset + bytes.length; number++)
        written[[NSString stringWithFormat:@"%lu", (unsigned long)number]] = Hex([contents subdataWithRange:NSMakeRange(number * unit, unit)]);
    Remember(tag[@"identifier"], @{key: written});
}

// Where the NDEF is in such a memory. A capability container that begins with E1 (a type 5 tag's also E2) says the tag
// is NDEF formatted and how large its data area is, in 8-byte units: a type 2 tag's is page 3, its data area from page
// 4 on, read only when its last byte is 0F; a type 5 tag's is its first 4 bytes (8 when the size in them is 0), its data
// area right after, read only when the lowest two bits of its second byte are 11. The data area holds TLVs: 00 nothing,
// 01, 02 and FD skipped, 03 the NDEF message, FE the end; a length is one byte, or FF and two. Without a message's TLV,
// an empty message where one would go, after the others.
typedef struct { BOOL formatted, locked; NSUInteger tlv, message, length, end; } Layout;

static Layout LayoutOf(NSData *contents, unsigned type) {
    Layout layout = {NO, NO, 0, 0, 0, 0};
    const uint8_t *bytes = contents.bytes;
    NSUInteger cc = type == 8 ? 0 : 12, area = cc + 4;
    if (contents.length < area || !(bytes[cc] == 0xE1 || (type == 8 && bytes[cc] == 0xE2))) return layout;
    NSUInteger size = bytes[cc + 2] * 8;
    if (type == 8 && !bytes[cc + 2] && contents.length >= cc + 8) {
        area = cc + 8;
        size = (NSUInteger)(bytes[cc + 6] << 8 | bytes[cc + 7]) * 8;
    }
    layout.formatted = YES;
    layout.locked = type == 8 ? (bytes[cc + 1] & 0x03) == 0x03 : bytes[cc + 3] == 0x0F;
    layout.end = MIN(contents.length, area + size);
    NSUInteger at = area, place = area;
    while (at < layout.end) {
        uint8_t kind = bytes[at];
        if (kind == 0x00) {
            at++;
            continue;
        }
        if (kind == 0xFE || at + 1 >= layout.end) break;
        NSUInteger length = bytes[at + 1], head = 2;
        if (length == 0xFF) {
            if (at + 3 >= layout.end) break;
            length = (NSUInteger)(bytes[at + 2] << 8 | bytes[at + 3]);
            head = 4;
        }
        if (kind == 0x03) {
            layout.tlv = at;
            layout.message = MIN(at + head, layout.end);
            layout.length = MIN(length, layout.end - layout.message);
            return layout;
        }
        at += head + length;
        place = at;
    }
    layout.tlv = layout.message = MIN(place, layout.end);
    return layout;
}

// The largest message that fits from where its TLV is to the data area's end: with a one-byte length up to 254 bytes,
// else with three.
static NSUInteger Capacity(Layout layout) {
    NSUInteger room = layout.end - layout.tlv;
    return room < 2 ? 0 : room - 2 < 255 ? room - 2 : MAX(254, room - 4);
}

static NSDictionary *NdefInMemory(NSDictionary *tag) {
    NSData *contents = Contents(tag, NULL, NULL);
    Layout layout = LayoutOf(contents, TypeOf(tag[@"type"]));
    if (!layout.formatted) return nil;
    return @{@"message": Hex([contents subdataWithRange:NSMakeRange(layout.message, layout.length)]), @"locked": @(layout.locked),
             @"capacity": @(Capacity(layout))};
}

// Whether a type 2 tag's page is locked: the UID's pages always; pages 3 to 15 by the static lock bytes in page 2 (the
// first's bits 3 to 7 for pages 3 to 7, the second's for pages 8 to 15); on an NTAG, the pages from 16 on by the dynamic
// lock bytes in the page before its configuration, a bit for each `lockGroup` pages.
static BOOL PageLocked(NSDictionary *tag, NSData *contents, NSUInteger page) {
    const uint8_t *bytes = contents.bytes;
    if (page < 2) return YES;
    if (page == 2 || contents.length < 16) return NO;
    if (page <= 7) return bytes[10] >> page & 1;
    if (page <= 15) return bytes[11] >> (page - 8) & 1;
    NSUInteger config = [tag[@"configPage"] unsignedIntegerValue], group = [tag[@"lockGroup"] unsignedIntegerValue];
    if (!config || !group || page + 1 >= config) return NO;
    NSUInteger bit = (page - 16) / group, at = (config - 1) * 4 + bit / 8;
    return at < contents.length && bytes[at] >> (bit % 8) & 1;
}

// An NDEF message written into such a memory as a phone writes it: its TLV where the message is, or would go, then FE
// when there is room left. Nfcd's error when it cannot be: not formatted, read only, too small, or a page or block it
// needs locked, or on an NTAG guarded by its password when this connection has not given it (which error a phone gives
// for that was not compared).
static NSError *WriteNdefInMemory(NSDictionary *tag, NSData *message, BOOL authenticated) {
    NSData *contents = Contents(tag, NULL, NULL);
    unsigned type = TypeOf(tag[@"type"]);
    Layout layout = LayoutOf(contents, type);
    if (!layout.formatted) return Nfcd(NotFormatted, @"the tag is not NDEF formatted");
    if (layout.locked) return Nfcd(ReadOnly, @"the tag is read only");
    if (message.length > Capacity(layout)) return Nfcd(TooSmall, @"the message is larger than the tag");
    NSMutableData *held = [NSMutableData data];
    Append(held, 0x03);
    if (message.length < 255) {
        Append(held, message.length);
    } else {
        Append(held, 0xFF);
        Append(held, message.length >> 8);
        Append(held, message.length & 0xFF);
    }
    [held appendData:message];
    if (layout.tlv + held.length < layout.end) Append(held, 0xFE);
    NSUInteger unit = type == 8 ? ([tag[@"blockSize"] unsignedIntegerValue] ?: 4) : 4;
    NSSet *locked = type == 8 ? LockedBlocks(tag) : nil;
    NSUInteger config = [tag[@"configPage"] unsignedIntegerValue];
    NSUInteger auth0 = type == 14 && !authenticated && config >= 4 && (config + 1) * 4 <= contents.length ? ((const uint8_t *)contents.bytes)[config * 4 + 3]
                                                                                                         : NSUIntegerMax;
    for (NSUInteger number = layout.tlv / unit; number * unit < layout.tlv + held.length; number++) {
        if (type == 8 ? [locked containsObject:@(number)] : PageLocked(tag, contents, number))
            return Nfcd(ReadOnly, @"a page or block the message needs is locked");
        if (number >= auth0) return Nfcd(ReadOnly, @"a page the message needs is guarded by the tag's password");
    }
    WriteContents(tag, layout.tlv, held);
    return nil;
}

// Such a tag made read only as a phone makes it: a type 2 tag's capability container says 0F and its lock bits are all
// set; a type 5 tag's says 11 for writing and its blocks are locked.
static NSError *LockNdefInMemory(NSDictionary *tag) {
    NSData *contents = Contents(tag, NULL, NULL);
    unsigned type = TypeOf(tag[@"type"]);
    if (!LayoutOf(contents, type).formatted) return Nfcd(NotFormatted, @"the tag is not NDEF formatted");
    if (type == 8) {
        uint8_t access = ((const uint8_t *)contents.bytes)[1] | 0x03;
        WriteContents(tag, 1, [NSData dataWithBytes:&access length:1]);
        NSMutableArray *all = [NSMutableArray array];
        for (NSUInteger number = 0; number < contents.length / ([tag[@"blockSize"] unsignedIntegerValue] ?: 4); number++) [all addObject:@(number)];
        Remember(tag[@"identifier"], @{@"lockedBlocks": all});
        return nil;
    }
    WriteContents(tag, 10, [NSData dataWithBytes:"\xFF\xFF" length:2]);
    WriteContents(tag, 15, [NSData dataWithBytes:"\x0F" length:1]);
    NSUInteger config = [tag[@"configPage"] unsignedIntegerValue];
    if (config) WriteContents(tag, (config - 1) * 4, [NSData dataWithBytes:"\xFF\xFF\xFF" length:3]);
    return nil;
}

// An NTAG's NFC counter: what it has counted to here, else its file's.
static NSUInteger Counter(NSDictionary *tag) {
    NSDictionary *held = Memory()[[tag[@"identifier"] uppercaseString]];
    id kept = [held isKindOfClass:NSDictionary.class] ? held[@"counter"] : nil;
    return [(kept ?: tag[@"counter"]) unsignedIntegerValue];
}

// A page written as an NTAG or a MIFARE Ultralight writes it: refused for the UID's pages and a locked page; the static
// lock bytes in page 2, the capability container in page 3 and an NTAG's dynamic lock bytes only gain bits.
static BOOL WritePage(NSDictionary *tag, NSData *contents, NSUInteger page, NSData *data) {
    if (page < 2 || PageLocked(tag, contents, page)) return NO;
    NSUInteger config = [tag[@"configPage"] unsignedIntegerValue];
    NSMutableData *now = [[contents subdataWithRange:NSMakeRange(page * 4, 4)] mutableCopy];
    uint8_t *to = now.mutableBytes;
    const uint8_t *from = data.bytes;
    if (page == 2) {
        to[2] |= from[2];
        to[3] |= from[3];
    } else if (page == 3 || (config && page + 1 == config)) {
        for (NSUInteger index = 0; index < 4; index++) to[index] |= from[index];
    } else {
        [now setData:data];
    }
    WriteContents(tag, page * 4, now);
    return YES;
}

// An NTAG21x or a MIFARE Ultralight as NXP's data sheets have it, from its pages: READ (30: four pages from the one
// named, round past the last to page 0), WRITE (A2) and COMPATIBILITY_WRITE (A0, then 16 bytes of which the first 4 are
// written), and on an NTAG, one with a `version`, FAST_READ (3A), GET_VERSION (60), READ_SIG (3C), PWD_AUTH (1B) and
// READ_CNT (39). An NTAG's pages from AUTH0 on (the last byte of its configuration's first page) need PWD_AUTH first to
// be written, and to be read too when ACCESS's PROT bit (80, in the next page) is set; the password's and PACK's pages
// read as zeros; its NFC counter counts the first read of each connection when ACCESS's NFC_CNT_EN bit (10) is set.
// An ACK is the byte 0A and a NAK its code, 00 for each refusal here: which code a tag gives in each case, and how nfcd
// hands an app a 4-bit answer, were not compared with a phone. A command of another length, or one the tag does not
// know, is not answered.
static NSData *UltralightAnswer(NSDictionary *tag, NSData *command, NSMutableDictionary *state) {
    NSData *contents = Contents(tag, NULL, NULL);
    const uint8_t *bytes = command.bytes;
    NSUInteger length = command.length, pages = contents.length / 4;
    if (!length || pages < 4) return nil;
    const uint8_t *memory = contents.bytes;
    NSUInteger config = [tag[@"configPage"] unsignedIntegerValue];
    BOOL ntag = Bytes(tag[@"version"]).length == 8, configured = config >= 4 && config + 3 < pages;
    NSUInteger auth0 = configured ? memory[config * 4 + 3] : 0x100;
    uint8_t access = configured ? memory[(config + 1) * 4] : 0;
    BOOL authenticated = [state[@"authenticated"] boolValue];
    NSData *ack = [NSData dataWithBytes:"\x0A" length:1], *nak = [NSData dataWithBytes:"\x00" length:1];
    NSData *(^Read)(NSUInteger, NSUInteger, BOOL) = ^NSData *(NSUInteger first, NSUInteger count, BOOL round) {
        NSMutableData *answer = [NSMutableData data];
        for (NSUInteger each = 0; each < count; each++) {
            NSUInteger page = round ? (first + each) % pages : first + each;
            if (!authenticated && access & 0x80 && page >= auth0) return nak;
            if (configured && (page == config + 2 || page == config + 3)) [answer increaseLengthBy:4];
            else [answer appendData:[contents subdataWithRange:NSMakeRange(page * 4, 4)]];
        }
        if (configured && access & 0x10 && ![state[@"counted"] boolValue]) {
            state[@"counted"] = @YES;
            Remember(tag[@"identifier"], @{@"counter": @(Counter(tag) + 1)});
        }
        return answer;
    };
    NSData *(^Write)(NSUInteger, NSData *) = ^NSData *(NSUInteger page, NSData *data) {
        if (page >= pages || (!authenticated && page >= auth0)) return nak;
        return WritePage(tag, contents, page, data) ? ack : nak;
    };
    NSNumber *begun = state[@"compatibilityWrite"];
    if (begun) {                                     // the 16 bytes of a COMPATIBILITY_WRITE
        [state removeObjectForKey:@"compatibilityWrite"];
        return length == 16 ? Write(begun.unsignedIntegerValue, [command subdataWithRange:NSMakeRange(0, 4)]) : nak;
    }
    switch (bytes[0]) {
    case 0x30:                                       // READ
        if (length != 2) return nil;
        return bytes[1] < pages ? Read(bytes[1], 4, YES) : nak;
    case 0xA2:                                       // WRITE
        return length == 6 ? Write(bytes[1], [command subdataWithRange:NSMakeRange(2, 4)]) : nil;
    case 0xA0:                                       // COMPATIBILITY_WRITE
        if (length != 2) return nil;
        if (bytes[1] >= pages) return nak;
        state[@"compatibilityWrite"] = @(bytes[1]);
        return ack;
    default: break;
    }
    if (!ntag) return Bytes(tag[@"otherwise"]);
    switch (bytes[0]) {
    case 0x3A:                                       // FAST_READ
        if (length != 3) return nil;
        return bytes[1] <= bytes[2] && bytes[2] < pages ? Read(bytes[1], bytes[2] - bytes[1] + 1, NO) : nak;
    case 0x60:                                       // GET_VERSION
        return length == 1 ? Bytes(tag[@"version"]) : nil;
    case 0x3C:                                       // READ_SIG
        return length == 2 ? Sized(Bytes(tag[@"signature"]), 32) : nil;
    case 0x1B: {                                     // PWD_AUTH
        if (length != 5 || !configured) return nil;
        BOOL right = [[command subdataWithRange:NSMakeRange(1, 4)] isEqual:[contents subdataWithRange:NSMakeRange((config + 2) * 4, 4)]];
        state[@"authenticated"] = @(right);
        return right ? [contents subdataWithRange:NSMakeRange((config + 3) * 4, 2)] : nak;
    }
    case 0x39: {                                     // READ_CNT
        if (length != 2 || !configured) return nil;
        if (bytes[1] != 0x02 || !(access & 0x10) || (access & 0x08 && !authenticated)) return nak;
        NSUInteger counter = Counter(tag);
        uint8_t value[3] = {(uint8_t)(counter & 0xFF), (uint8_t)(counter >> 8 & 0xFF), (uint8_t)(counter >> 16 & 0xFF)};
        return [NSData dataWithBytes:value length:3];
    }
    default:
        return Bytes(tag[@"otherwise"]);
    }
}

// The session's nfcd: one for each session that has begun, answering on the session's queue as nfcd's synchronous
// proxy does, and calling back on a queue of its own as nfcd's connection does.
@interface AttrappReader : NSObject <NSXPCProxyCreating>
@property (weak) id session;
@property NSInteger number;
@property (copy) NSString *kind;
@property NSInteger delegateType;
@property BOOL polling, ended, timing;
@property NSInteger cancelSeen;
@property NSMutableSet<NSNumber *> *reported;
@property (copy) NSDictionary *connected;
@property id connectedTag;                  // the NFTag the session holds, given back with each answer
@property NSMutableDictionary *tagState;    // an NTAG's in this connection: authenticated, counted, a write begun
@property (copy) NSArray<NSString *> *aids;
@property (copy) NSArray<NSString *> *systemCodes;
@property NSUInteger pollingOption;
@end

static dispatch_queue_t Work, Calls;
static NSMutableArray<AttrappReader *> *Readers;
static dispatch_source_t Ticker;
static NSInteger Sessions;
static char NumberKey, ToldKey;

static void Look(AttrappReader *reader);

static void Start(void) {
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        Work = dispatch_queue_create("attrapp.nfc", DISPATCH_QUEUE_SERIAL);
        Calls = dispatch_queue_create("attrapp.nfc.nfcd", DISPATCH_QUEUE_SERIAL);
        Readers = [NSMutableArray array];
        Ticker = dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER, 0, 0, Work);
        dispatch_source_set_timer(Ticker, DISPATCH_TIME_NOW, NSEC_PER_SEC / 5, NSEC_PER_SEC / 20);
        dispatch_source_set_event_handler(Ticker, ^{
            for (AttrappReader *reader in Readers.copy) Look(reader);
        });
        dispatch_resume(Ticker);
    });
}

static NSDictionary *Near(AttrappReader *reader, NSDictionary *tag) {
    for (NSDictionary *each in TagsNear())
        if ([[each[@"identifier"] uppercaseString] isEqual:[tag[@"identifier"] uppercaseString]] && [each[@"presented"] isEqual:tag[@"presented"]])
            return each;
    return nil;
}

static void End(AttrappReader *reader, NSString *why) {
    if (reader.ended) return;
    reader.ended = YES;
    reader.polling = NO;
    [Readers removeObject:reader];
    WriteDown(reader.number, @"ended", @{@"why": why});
}

// The AID that the card answers of those the app lists, in the app's order, as nfcd selects them while it polls.
static NSString *Selected(AttrappReader *reader, NSDictionary *tag) {
    NSArray *answers = [tag[@"aids"] isKindOfClass:NSArray.class] ? tag[@"aids"] : @[];
    for (NSString *wanted in reader.aids)
        for (id aid in answers)
            if ([aid isKindOfClass:NSString.class] && [[aid uppercaseString] isEqual:wanted.uppercaseString]) return wanted;
    return nil;
}

// The system of a FeliCa card that nfcd finds it by: the first of the app's system codes that the card has.
static NSDictionary *Polled(AttrappReader *reader, NSDictionary *tag) {
    for (NSString *wanted in reader.systemCodes)
        for (NSDictionary *system in Systems(tag))
            if ([[system[@"code"] uppercaseString] isEqual:wanted]) return system;
    return nil;
}

static void Look(AttrappReader *reader) {
    id session = reader.session;
    if (reader.ended) return;
    if (!session) return End(reader, @"the app let the session go");
    NSInteger cancel = [FieldNow()[@"cancel"] integerValue];
    if (cancel > reader.cancelSeen) {
        End(reader, @"cancelled from the field, as with the sheet's Cancel");
        dispatch_async(Calls, ^{
            [session didUIControllerInvalidate:Nfcd(Cancelled, @"the sheet was cancelled")];
        });
        return;
    }
    if (!reader.polling) return;
    NSMutableArray *fresh = [NSMutableArray array], *made = [NSMutableArray array], *messages = [NSMutableArray array], *names = [NSMutableArray array];
    NSMutableArray *passedOver = [NSMutableArray array];
    for (NSDictionary *tag in TagsNear()) {
        NSNumber *presented = @([tag[@"presented"] integerValue]);
        if ([reader.reported containsObject:presented]) continue;
        NSString *aid = nil;
        NSDictionary *system = nil;
        unsigned type = TypeOf(tag[@"type"]);
        if ([reader.kind isEqual:@"tag"]) {
            if (!(reader.pollingOption & PolledBy(type))) continue;
            if (type == 3 && !(aid = Selected(reader, tag))) {
                [reader.reported addObject:presented];
                [passedOver addObject:@{@"tag": tag[@"name"] ?: tag[@"identifier"],
                                        @"why": @"it answers none of the AIDs the session selects: its configuration's, else the app's "
                                                @"com.apple.developer.nfc.readersession.iso7816.select-identifiers"}];
                continue;
            }
            if (type == 7 && !(system = Polled(reader, tag))) {
                [reader.reported addObject:presented];
                [passedOver addObject:@{@"tag": tag[@"name"] ?: tag[@"identifier"],
                                        @"why": @"it has none of the system codes the session polls with: its configuration's, else the app's "
                                                @"com.apple.developer.nfc.readersession.felica.systemcodes"}];
                continue;
            }
        } else if (type == 3) continue;
        [reader.reported addObject:presented];
        [fresh addObject:tag];
        [made addObject:MakeTag(tag, aid, system)];
        [names addObject:tag[@"name"] ?: tag[@"identifier"]];
        id message = Message(Bytes(Ndef(tag)[@"message"]));
        if (message) [messages addObject:message];
    }
    if (passedOver.count) WriteDown(reader.number, @"passed over", @{@"tags": passedOver});
    if (!fresh.count) return;
    NSInteger number = reader.number;
    if ([reader.kind isEqual:@"ndef"]) {
        if (reader.delegateType != 4) reader.polling = NO;  // nfcd waits for restartPolling once it has given tags
        WriteDown(number, @"detected", @{@"tags": names, @"messages": @(messages.count),
                                         @"as": reader.delegateType == 4 ? @"messages" : @"tags, not connected"});
        dispatch_async(Calls, ^{
            [session didDetectNDEFMessages:messages fromTags:made connectedTagIndex:NSNotFound updateUICallback:^(NSInteger state) {
                WriteDown(number, @"sheet", @{@"state": @(state)});
            }];
        });
    } else {
        reader.polling = NO;
        WriteDown(number, @"detected", @{@"tags": names, @"as": @"tags, not connected"});
        dispatch_async(Calls, ^{
            [session didDetectTags:made connectedTagIndex:NSNotFound];
        });
    }
}

@implementation AttrappReader

- (id)remoteObjectProxy {
    return self;
}

- (id)remoteObjectProxyWithErrorHandler:(void (^)(NSError *))handler {
    return self;
}

- (id)synchronousRemoteObjectProxyWithErrorHandler:(void (^)(NSError *))handler {
    return self;
}

- (void)startPollingWithConfig:(id)config completion:(void (^)(NSError *))completion {
    __block BOOL first = NO;
    dispatch_sync(Work, ^{
        self.polling = !self.ended;
        [self.reported removeAllObjects];
        first = !self.timing;
        self.timing = YES;
    });
    completion(nil);
    WriteDown(self.number, @"active", nil);
    if (first) {
        double seconds = 60;
        id given = FieldNow()[@"sessionSeconds"];
        if ([given isKindOfClass:NSNumber.class] && [given doubleValue] > 0) seconds = [given doubleValue];
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(seconds * NSEC_PER_SEC)), Work, ^{
            id session = self.session;
            if (self.ended || !session) return;
            End(self, [NSString stringWithFormat:@"the session's %g seconds are up", seconds]);
            dispatch_async(Calls, ^{
                [session didTerminate:Nfcd(Timeout, @"session timeout")];
                [session didUIControllerInvalidate:Nfcd(0, @"the sheet went with the session")];
            });
        });
    }
    dispatch_async(Work, ^{ Look(self); });
}

- (void)stopPollingWithCompletion:(void (^)(NSError *))completion {
    dispatch_sync(Work, ^{ self.polling = NO; });
    completion(nil);
}

- (void)restartPollingWithConfiguration:(id)config completion:(void (^)(NSError *))completion {
    dispatch_sync(Work, ^{
        self.polling = !self.ended;
        self.connected = nil;
        [self.reported removeAllObjects];
    });
    WriteDown(self.number, @"polling again", nil);
    completion(nil);
    dispatch_async(Work, ^{ Look(self); });
}

- (void)connect:(id)tag completion:(void (^)(id, NSError *))completion {
    __block NSDictionary *found;
    NSString *identifier = Hex([tag tagID]);
    dispatch_sync(Work, ^{
        for (NSDictionary *each in TagsNear())
            if (Known(each, identifier) && [self.reported containsObject:@([each[@"presented"] integerValue])]) found = each;
        self.connected = found;
        self.connectedTag = found ? tag : nil;
        self.tagState = [NSMutableDictionary dictionary];
    });
    WriteDown(self.number, @"connected", @{@"tag": found[@"name"] ?: identifier, @"near": @(found != nil)});
    if (found) completion(tag, nil);
    else completion(nil, Nfcd(TagLost, @"the tag is not near"));
}

- (void)disconnectWithCardRemoval:(BOOL)removal completion:(void (^)(NSError *))completion {
    dispatch_sync(Work, ^{
        self.connected = nil;
        self.connectedTag = nil;
    });
    completion(nil);
}

- (NSDictionary *)near {
    __block NSDictionary *tag;
    dispatch_sync(Work, ^{ tag = self.connected ? Near(self, self.connected) : nil; });
    return tag;
}

- (void)checkPresenceWithCompletion:(void (^)(NSError *, BOOL))completion {
    completion(nil, self.near != nil);
}

- (void)transceive:(NSData *)command completion:(void (^)(id, NSData *, NSError *))completion {
    NSDictionary *tag = self.near;
    if (!tag) {
        WriteDown(self.number, @"sent", @{@"command": Hex(command), @"error": @"the tag is not near"});
        return completion(nil, nil, Nfcd(TagLost, @"the tag is not near"));
    }
    NSData *response = nil;
    for (NSDictionary *exchange in [tag[@"exchanges"] isKindOfClass:NSArray.class] ? tag[@"exchanges"] : @[]) {
        if (![exchange isKindOfClass:NSDictionary.class] || ![exchange[@"command"] isKindOfClass:NSString.class]) continue;
        NSString *wanted = [[exchange[@"command"] stringByReplacingOccurrencesOfString:@" " withString:@""] uppercaseString];
        BOOL fits = [wanted hasSuffix:@"*"] ? [Hex(command) hasPrefix:[wanted substringToIndex:wanted.length - 1]] : [Hex(command) isEqual:wanted];
        if (fits) {
            response = Bytes(exchange[@"response"]);
            break;
        }
    }
    if (!response && TypeOf(tag[@"type"]) == 3) response = Bytes(tag[@"otherwise"]) ?: Bytes(@"6D00");
    if (!response && TypeOf(tag[@"type"]) == 14) response = UltralightAnswer(tag, command, self.tagState);
    if (!response && TypeOf(tag[@"type"]) == 7) response = FeliCaAnswer(tag, command);
    if (!response && TypeOf(tag[@"type"]) == 8) response = VicinityAnswer(tag, command);
    // ISO 15693's Stay Quiet is never answered, and CoreNFC tells the app it went quiet only when nfcd's error for it is
    // one it turns into 100 (connection lost), as 28 is; the 102 of any other tag that does not answer would be an error.
    BOOL quiet = !response && TypeOf(tag[@"type"]) == 8 && command.length > 1 && ((const uint8_t *)command.bytes)[1] == 0x02;
    WriteDown(self.number, @"sent", @{@"tag": tag[@"name"] ?: tag[@"identifier"], @"command": Hex(command),
                                      @"response": response ? Hex(response) : @"no answer"});
    // The tag goes back with the answer: CoreNFC holds what nfcd gives as its current tag, and nil is none connected.
    if (response) completion(self.connectedTag, response, nil);
    else completion(self.connectedTag, nil, quiet ? Nfcd(TagLost, @"the tag is quiet") : Nfcd(NoAnswer, @"the tag did not answer"));
}

- (void)updateSharingUIScanText:(NSString *)text completion:(void (^)(NSError *))completion {
    WriteDown(self.number, @"alert", @{@"text": text ?: @""});
    completion(nil);
}

- (void)updateSharingUIStateOnInvalidation:(NSInteger)state completion:(void (^)(NSError *))completion {
    completion(nil);
}

- (void)checkNdefSupportWithCompletion:(void (^)(NSInteger, NSUInteger, NSError *))completion {
    NSDictionary *tag = self.near;
    if (!tag) return completion(0, 0, Nfcd(TagLost, @"the tag is not near"));
    NSDictionary *ndef = Ndef(tag);
    if (!ndef) return completion(1, 0, nil);
    completion([ndef[@"locked"] boolValue] ? 3 : 2, [ndef[@"capacity"] unsignedIntegerValue], nil);
}

- (void)ndefReadWithCompletion:(void (^)(NSError *, id))completion {
    NSDictionary *tag = self.near;
    NSDictionary *ndef = tag ? Ndef(tag) : nil;
    WriteDown(self.number, @"read", @{@"tag": tag[@"name"] ?: @"none near", @"message": ndef[@"message"] ?: [NSNull null]});
    if (!tag) return completion(Nfcd(TagLost, @"the tag is not near"), nil);
    if (!ndef) return completion(Nfcd(NotFormatted, @"the tag is not NDEF formatted"), nil);
    completion(nil, Message(Bytes(ndef[@"message"])));
}

- (void)ndefWrite:(id)message completion:(void (^)(NSError *))completion {
    NSDictionary *tag = self.near;
    NSDictionary *ndef = tag ? Ndef(tag) : nil;
    NSData *bytes = [message asData] ?: [NSData data];
    NSError *error = !tag ? Nfcd(TagLost, @"the tag is not near") : !ndef ? Nfcd(NotFormatted, @"the tag is not NDEF formatted")
                   : [ndef[@"locked"] boolValue] ? Nfcd(ReadOnly, @"the tag is read only")
                   : bytes.length > [ndef[@"capacity"] unsignedIntegerValue] ? Nfcd(TooSmall, @"the message is larger than the tag") : nil;
    if (!error && Contents(tag, NULL, NULL)) error = WriteNdefInMemory(tag, bytes, [self.tagState[@"authenticated"] boolValue]);
    else if (!error && Type3(tag, NULL)) error = WriteNdefInFeliCa(tag, bytes);
    else if (!error) Remember(tag[@"identifier"], @{@"message": Hex(bytes), @"locked": @NO, @"capacity": ndef[@"capacity"]});
    WriteDown(self.number, @"written", @{@"tag": tag[@"name"] ?: @"none near", @"message": Hex(bytes), @"error": error ? @(error.code) : [NSNull null]});
    completion(error);
}

- (void)writeProtectNDEFTagWithCompletion:(void (^)(NSError *))completion {
    NSDictionary *tag = self.near;
    NSDictionary *ndef = tag ? Ndef(tag) : nil;
    NSError *error = !tag ? Nfcd(TagLost, @"the tag is not near") : !ndef ? Nfcd(NotFormatted, @"the tag is not NDEF formatted") : nil;
    if (!error && Contents(tag, NULL, NULL)) error = LockNdefInMemory(tag);
    else if (!error && Type3(tag, NULL)) error = LockNdefInFeliCa(tag);
    else if (!error) Remember(tag[@"identifier"], @{@"message": ndef[@"message"], @"locked": @YES, @"capacity": ndef[@"capacity"]});
    WriteDown(self.number, @"locked", @{@"tag": tag[@"name"] ?: @"none near", @"error": error ? @(error.code) : [NSNull null]});
    completion(error);
}

// The session has ended itself: after the first read, or the app invalidated it. On a phone nfcd then takes the sheet
// away and says so, and CoreNFC tells the delegate the code it ended with, if it has not yet (`didUIControllerInvalidate:`
// with the session in state 5).
- (void)endSessionWithReason:(unsigned)reason completion:(void (^)(void))completion {
    dispatch_async(Work, ^{ End(self, @"the app's session ended it"); });
    if (completion) completion();
    dispatch_async(Calls, ^{
        id session = self.session;
        if (!session) return;
        // CoreNFC asks for this while it holds the session's lock, and for the app's own invalidate it tells the delegate
        // itself before it lets go. Whether the delegate was told is known only then: without the lock, an invalidate
        // from another thread, as a Swift task's, could be told twice (2 of 15 fresh processes, nfc-7).
        @synchronized (session) {
            if (!objc_getAssociatedObject(session, &ToldKey)) [session didUIControllerInvalidate:Nfcd(0, @"the sheet went with the session")];
        }
    });
}

- (void)endSession:(void (^)(void))completion {
    [self endSessionWithReason:0 completion:completion];
}

// What nfcd is asked for that is not here (VAS, payment, handoff) is written down and answered with nothing.
- (NSMethodSignature *)methodSignatureForSelector:(SEL)selector {
    NSMethodSignature *own = [super methodSignatureForSelector:selector];
    if (own) return own;
    for (Protocol *protocol in @[objc_getProtocol("NFReaderSessionInterface") ?: @protocol(NSObject), objc_getProtocol("NFSessionInterface") ?: @protocol(NSObject)]) {
        struct objc_method_description description = protocol_getMethodDescription(protocol, selector, YES, YES);
        if (description.types) return [NSMethodSignature signatureWithObjCTypes:description.types];
    }
    return [NSMethodSignature signatureWithObjCTypes:"v@:"];
}

- (void)forwardInvocation:(NSInvocation *)invocation {
    WriteDown(self.number, @"not answered", @{@"asked": NSStringFromSelector(invocation.selector)});
}

@end

// What replaces the Simulator's stubs in NFCReaderSession. `self` is the app's session.
@interface AttrappSession : NSObject
@end

// The group that holds the delegate's blocks back until the session has begun, let go if it never began, since
// libdispatch ends a process that frees a group still entered.
@interface AttrappGroupKeeper : NSObject
@property (nonatomic) dispatch_group_t group;
@end

@implementation AttrappGroupKeeper
- (void)dealloc {
    if (dispatch_group_wait(_group, DISPATCH_TIME_NOW)) dispatch_group_leave(_group);
}
@end

static IMP OriginalBegin, OriginalInvalidated;
static char KeeperKey;

@implementation AttrappSession

+ (BOOL)featureAvailable:(NSUInteger)feature {
    return (feature & ~(NSUInteger)0x1f) == 0;    // NDEF, tags and ISO 15693; not VAS (0x20) or payment (0x80)
}

// What the phone's initializer sets, as far as CoreNFC's other methods read it.
- (instancetype)initWithDelegate:(id)delegate sessionDelegateType:(NSInteger)delegateType sessionType:(NSUInteger)sessionType
                      pollConfig:(id)pollConfig queue:(dispatch_queue_t)queue {
    SetIvar(self, "_delegate", delegate);
    SetIvar(self, "_delegateQueue", queue ?: dispatch_queue_create("attrapp.nfc.delegate", DISPATCH_QUEUE_SERIAL));
    SetIvar(self, "_sessionQueue", dispatch_queue_create("attrapp.nfc.session", DISPATCH_QUEUE_SERIAL));
    dispatch_group_t group = dispatch_group_create();
    dispatch_group_enter(group);
    SetIvar(self, "_sessionStartInProgress", group);
    AttrappGroupKeeper *keeper = [AttrappGroupKeeper new];
    keeper.group = group;
    objc_setAssociatedObject(self, &KeeperKey, keeper, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
    SetIvar(self, "_pollConfig", pollConfig);
    SetInteger(self, "_delegateType", delegateType);
    SetInteger(self, "_sessionType", (NSInteger)sessionType);
    return self;
}

- (void)beginSessionWithConfig:(id)config {
    NSInteger state = Integer(self, "_sessionState");
    if (state == 5 || state == 6) {               // ended already: CoreNFC's own answer, the code it ended with
        ((void (*)(id, SEL, id))OriginalBegin)(self, _cmd, config);
        return;
    }
    if (state != 0) return;
    Start();
    AttrappReader *reader = [AttrappReader new];
    __block NSInteger number = 0;
    id pollConfig = Ivar_(self, "_pollConfig");
    dispatch_sync(Work, ^{
        number = ++Sessions;
        reader.session = self;
        reader.number = number;
        reader.kind = [self isKindOfClass:objc_getClass("NFCNDEFReaderSession")] ? @"ndef" : @"tag";
        reader.delegateType = Integer(self, "_delegateType");
        reader.reported = [NSMutableSet set];
        reader.cancelSeen = [FieldNow()[@"cancel"] integerValue];
        reader.pollingOption = [pollConfig respondsToSelector:@selector(pollingOption)] ? [pollConfig pollingOption] : 0;
        NSMutableArray *aids = [NSMutableArray array];
        id listed = [pollConfig respondsToSelector:@selector(iso7816SelectIdentifiers)] ? [pollConfig iso7816SelectIdentifiers] : nil;
        // A configuration's own list, else the app's Info.plist, which nfcd reads on a phone (inferred: CoreNFC's
        // poll configuration from a polling option carries none).
        if (![listed isKindOfClass:NSArray.class] || ![listed count])
            listed = [NSBundle.mainBundle objectForInfoDictionaryKey:@"com.apple.developer.nfc.readersession.iso7816.select-identifiers"];
        for (id each in [listed isKindOfClass:NSArray.class] ? listed : @[])
            [aids addObject:[each isKindOfClass:NSData.class] ? Hex(each) : [each description].uppercaseString];
        reader.aids = aids;
        NSMutableArray *codes = [NSMutableArray array];
        listed = [pollConfig respondsToSelector:@selector(felicaSystemCodes)] ? [pollConfig felicaSystemCodes] : nil;
        if (![listed isKindOfClass:NSArray.class] || ![listed count])
            listed = [NSBundle.mainBundle objectForInfoDictionaryKey:@"com.apple.developer.nfc.readersession.felica.systemcodes"];
        for (id each in [listed isKindOfClass:NSArray.class] ? listed : @[])
            [codes addObject:[each isKindOfClass:NSData.class] ? Hex(each) : [each description].uppercaseString];
        reader.systemCodes = codes;
        [Readers addObject:reader];
    });
    objc_setAssociatedObject(self, &NumberKey, @(number), OBJC_ASSOCIATION_RETAIN_NONATOMIC);
    NSDictionary *styles = @{@1: @"ISO 15693, iOS 11's", @2: @"tags", @3: @"tags, from Swift", @4: @"messages", @5: @"tags", @6: @"VAS"};
    BOOL *first = Raw(self, "_invalidateAfterFirstRead");
    NSMutableDictionary *begun = [@{@"kind": reader.kind, @"delegate": styles[@(reader.delegateType)] ?: @(reader.delegateType),
                                    @"alert": [config respondsToSelector:@selector(initialScanText)] ? [config initialScanText] ?: @"" : @"",
                                    @"entitlement": Entitlement() ?: @"none in the build",
                                    @"usageDescription": [NSBundle.mainBundle objectForInfoDictionaryKey:@"NFCReaderUsageDescription"] ?: [NSNull null]} mutableCopy];
    if (first) begun[@"invalidateAfterFirstRead"] = @(*first);
    if ([reader.kind isEqual:@"tag"]) {
        begun[@"pollingOption"] = @(reader.pollingOption);
        begun[@"selectIdentifiers"] = reader.aids;
        begun[@"systemCodes"] = reader.systemCodes;
    }
    WriteDown(number, @"begun", begun);
    SetInteger(self, "_sessionState", 1);
    // On a phone the hardware manager registers the session once nfcd has queued it; its key is the session's id, by
    // which a tag finds its session again (-[NFCTag _getInternalReaderSession]).
    id manager = [objc_getClass("NFCHardwareManager") sharedHardwareManager];
    SetIvar(self, "_hardwareManager", manager);
    SetIvar(self, "_sessionId", [manager _queueSession:self]);
    SetIvar(self, "_proxy", reader);
    [self _resumeDelegateQueue];
    id session = self;
    NSError *refused = Entitled(reader.kind, reader.delegateType);
    if (refused) WriteDown(number, @"refused", @{@"nfcdError": @(refused.code), @"why": refused.localizedDescription});
    dispatch_async(Calls, ^{
        [session didStartSession:refused];
    });
}

// What the delegate is told at the end, written down with the session's number.
- (void)_callbackDidInvalidateWithError:(NSError *)error {
    NSNumber *number = objc_getAssociatedObject(self, &NumberKey);
    objc_setAssociatedObject(self, &ToldKey, @YES, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
    WriteDown(number.integerValue, @"invalidated", @{@"code": @(error.code), @"domain": error.domain ?: @"",
                                                    @"description": error.localizedDescription ?: @""});
    ((void (*)(id, SEL, NSError *))OriginalInvalidated)(self, _cmd, error);
}

@end

static BOOL Taken;

// The Swift half, attrapp-nfc-swift.dylib beside this library's build (a link in a device's folder of libraries leads
// there): Swift's NFCTagReaderSession initializers, which are stubs of their own in the Simulator's CoreNFC. It is
// loaded only into an app that has CoreNFC, so that no other app gets Swift or CoreNFC from it.
static void LoadSwiftHalf(void) {
    Dl_info info;
    char real[PATH_MAX];
    if (!dladdr((const void *)LoadSwiftHalf, &info) || !info.dli_fname || !realpath(info.dli_fname, real)) {
        Say(@"Swift's tag sessions stay unanswered: this library does not know where it is");
        return;
    }
    NSString *half = [[@(real) stringByDeletingLastPathComponent] stringByAppendingPathComponent:@"attrapp-nfc-swift.dylib"];
    if (!dlopen(half.fileSystemRepresentation, RTLD_NOW | RTLD_LOCAL)) Say(@"Swift's tag sessions stay unanswered: %s", dlerror());
}

static void TakeCoreNFC(void) {
    Class session = objc_getClass("NFCReaderSession");
    if (Taken || !session || !objc_getClass("NFTagInternal")) return;
    Taken = YES;
    Method feature = class_getClassMethod(session, @selector(featureAvailable:));
    Method init = class_getInstanceMethod(session, @selector(initWithDelegate:sessionDelegateType:sessionType:pollConfig:queue:));
    Method begin = class_getInstanceMethod(session, @selector(beginSessionWithConfig:));
    Method invalidated = class_getInstanceMethod(session, @selector(_callbackDidInvalidateWithError:));
    if (!feature || !init || !begin || !invalidated) {
        Say(@"CoreNFC is not as it was read: featureAvailable: %d, init %d, begin %d, invalidated %d", !!feature, !!init, !!begin, !!invalidated);
        return;
    }
    method_setImplementation(feature, method_getImplementation(class_getClassMethod(AttrappSession.class, @selector(featureAvailable:))));
    method_setImplementation(init, class_getMethodImplementation(AttrappSession.class, @selector(initWithDelegate:sessionDelegateType:sessionType:pollConfig:queue:)));
    OriginalBegin = method_setImplementation(begin, class_getMethodImplementation(AttrappSession.class, @selector(beginSessionWithConfig:)));
    OriginalInvalidated = method_setImplementation(invalidated, class_getMethodImplementation(AttrappSession.class, @selector(_callbackDidInvalidateWithError:)));
    Protocol *interface = objc_getProtocol("NFReaderSessionInterface");
    if (interface) class_addProtocol(AttrappReader.class, interface);
    Say(@"answering NFC reader sessions from %@", Folder() ?: @"nowhere: no device folder and no ATTRAPP_NFC");
}

static void Loaded(const struct mach_header *header, intptr_t slide) {
    if (Taken) return;
    TakeCoreNFC();
    // Not from within dyld's callback: the Swift half is loaded once dyld is done with the image that brought CoreNFC.
    if (Taken) dispatch_async(dispatch_get_main_queue(), ^{ LoadSwiftHalf(); });
}

__attribute__((constructor)) static void Begin(void) {
    // The library goes into every app the device's home screen opens; it does nothing in one without CoreNFC.
    TakeCoreNFC();
    if (Taken) LoadSwiftHalf();
    else _dyld_register_func_for_add_image(Loaded);
}
