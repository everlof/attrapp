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
//   TAG = {"name": "poster", "presented": N, "type": "mifare-ultralight" | "iso7816" | "mifare-desfire" | …,
//          "identifier": HEX, "ndef": {"message": HEX, "capacity": BYTES, "locked": false},
//          "aids": [HEX, …], "historicalBytes": HEX, "exchanges": [{"command": HEX, "response": HEX}, …], "otherwise": HEX}
// A tag whose "presented" a session has not yet been told of is a tag that has just come near: a session that polls is
// told of it. "cancel" grown is a tap on the sheet's Cancel. A tag without "ndef" is not NDEF formatted. What an app
// writes to a tag, and a lock, are kept in memory.json beside it by the tag's identifier, so that the tag holds them
// when it comes again; `clear` forgets them. What the sessions did is written to events.ndjson beside them, one JSON
// object a line: begun (with the alert message and what the app's entitlements and Info.plist hold), alert, active,
// detected, connected, read, written, locked, sent, sheet, invalidated (the code the delegate was given), ended.
//
// Not here: the scanning sheet (nothing is drawn; its words are in the events), ISO 15693 and FeliCa tags, VAS and
// payment sessions, one session at a time across apps, and the phone's refusal of an app that lacks the entitlement:
// a missing entitlement is only written down.
#import <Foundation/Foundation.h>
#import <objc/message.h>
#import <objc/runtime.h>
#include <dlfcn.h>
#include <fcntl.h>
#include <mach-o/dyld.h>
#include <mach-o/getsect.h>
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
enum { Timeout = 5, TagLost = 28, NoAnswer = 29, NotFormatted = 37, TooSmall = 43, ReadOnly = 46, Cancelled = 48 };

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

// What the app itself holds: the entitlement's formats from its executable's own section (a Simulator build keeps its
// entitlements there), and whether its Info.plist says why it reads tags.
static id Entitlement(void) {
    for (uint32_t index = 0; index < _dyld_image_count(); index++) {
        const struct mach_header_64 *header = (const struct mach_header_64 *)_dyld_get_image_header(index);
        if (header->filetype != MH_EXECUTE) continue;
        unsigned long size = 0;
        uint8_t *section = getsectiondata(header, "__TEXT", "__entitlements", &size);
        if (!section || !size) return NSNull.null;
        id list = [NSPropertyListSerialization propertyListWithData:[NSData dataWithBytes:section length:size] options:0 format:NULL error:NULL];
        id formats = [list isKindOfClass:NSDictionary.class] ? list[@"com.apple.developer.nfc.readersession.formats"] : nil;
        return formats ?: NSNull.null;
    }
    return NSNull.null;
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

static void Remember(NSString *identifier, NSDictionary *held) {
    NSMutableDictionary *memory = Memory();
    memory[identifier.uppercaseString] = held;
    NSData *data = [NSJSONSerialization dataWithJSONObject:memory options:NSJSONWritingPrettyPrinted | NSJSONWritingSortedKeys error:NULL];
    NSString *path = [Folder() stringByAppendingPathComponent:@"memory.json"];
    [data writeToFile:path atomically:YES];
}

// A tag's NDEF as it is now: what was written to it, else what the field says. Nil when it is not NDEF formatted.
static NSDictionary *Ndef(NSDictionary *tag) {
    NSDictionary *given = [tag[@"ndef"] isKindOfClass:NSDictionary.class] ? tag[@"ndef"] : nil;
    if (!given) return nil;
    NSDictionary *written = Memory()[[tag[@"identifier"] uppercaseString]];
    NSMutableDictionary *now = [given mutableCopy];
    if ([written isKindOfClass:NSDictionary.class]) [now addEntriesFromDictionary:written];
    if (![now[@"message"] isKindOfClass:NSString.class]) now[@"message"] = @"";
    if (![now[@"capacity"] isKindOfClass:NSNumber.class]) now[@"capacity"] = @(MAX(Bytes(now[@"message"]).length, 137));
    return now;
}

static id Message(NSData *bytes) {
    if (!bytes.length) return nil;
    id message = [objc_getClass("NFNdefMessageInternal") alloc];
    return ((id (*)(id, SEL, NSData *))objc_msgSend)(message, @selector(initWithData:), bytes);
}

// The chip, as libnfshared numbers its types (NFTagInternal's description) and the technology it answers in (1 is A).
static unsigned TypeOf(NSString *name) {
    NSDictionary *types = @{@"iso7816": @3, @"mifare": @9, @"mifare-ultralight": @14, @"mifare-plus": @15, @"mifare-desfire": @16};
    return [types[name ?: @"mifare-ultralight"] unsignedIntValue];
}

static id MakeTag(NSDictionary *tag, NSString *aid) {
    id made = [objc_getClass("NFTagInternal") new];
    [made _setType:TypeOf(tag[@"type"])];
    [made _setTechnology:1];
    [made _setIdentifier:Bytes(tag[@"identifier"])];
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
@property (copy) NSArray<NSString *> *aids;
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
        if ([reader.kind isEqual:@"tag"]) {
            if (!(reader.pollingOption & 0x8)) continue;   // ISO 14443 in nfcd's bits (4 is ISO 15693, 16 FeliCa)
            if (TypeOf(tag[@"type"]) == 3 && !(aid = Selected(reader, tag))) {
                [reader.reported addObject:presented];
                [passedOver addObject:@{@"tag": tag[@"name"] ?: tag[@"identifier"],
                                        @"why": @"it answers none of the AIDs the session selects: its configuration's, else the app's "
                                                @"com.apple.developer.nfc.readersession.iso7816.select-identifiers"}];
                continue;
            }
        } else if (TypeOf(tag[@"type"]) == 3) continue;
        [reader.reported addObject:presented];
        [fresh addObject:tag];
        [made addObject:MakeTag(tag, aid)];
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
            if ([[each[@"identifier"] uppercaseString] isEqual:identifier] && [self.reported containsObject:@([each[@"presented"] integerValue])]) found = each;
        self.connected = found;
        self.connectedTag = found ? tag : nil;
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
    WriteDown(self.number, @"sent", @{@"tag": tag[@"name"] ?: tag[@"identifier"], @"command": Hex(command),
                                      @"response": response ? Hex(response) : @"no answer"});
    // The tag goes back with the answer: CoreNFC holds what nfcd gives as its current tag, and nil is none connected.
    if (response) completion(self.connectedTag, response, nil);
    else completion(self.connectedTag, nil, Nfcd(NoAnswer, @"the tag did not answer"));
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
    if (!error) Remember(tag[@"identifier"], @{@"message": Hex(bytes), @"locked": @NO, @"capacity": ndef[@"capacity"]});
    WriteDown(self.number, @"written", @{@"tag": tag[@"name"] ?: @"none near", @"message": Hex(bytes), @"error": error ? @(error.code) : [NSNull null]});
    completion(error);
}

- (void)writeProtectNDEFTagWithCompletion:(void (^)(NSError *))completion {
    NSDictionary *tag = self.near;
    NSDictionary *ndef = tag ? Ndef(tag) : nil;
    NSError *error = !tag ? Nfcd(TagLost, @"the tag is not near") : !ndef ? Nfcd(NotFormatted, @"the tag is not NDEF formatted") : nil;
    if (!error) Remember(tag[@"identifier"], @{@"message": ndef[@"message"], @"locked": @YES, @"capacity": ndef[@"capacity"]});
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
        [Readers addObject:reader];
    });
    objc_setAssociatedObject(self, &NumberKey, @(number), OBJC_ASSOCIATION_RETAIN_NONATOMIC);
    NSDictionary *styles = @{@1: @"VAS", @2: @"tags", @3: @"tags, from Swift", @4: @"messages", @5: @"tags", @6: @"ISO 15693"};
    BOOL *first = Raw(self, "_invalidateAfterFirstRead");
    NSMutableDictionary *begun = [@{@"kind": reader.kind, @"delegate": styles[@(reader.delegateType)] ?: @(reader.delegateType),
                                    @"alert": [config respondsToSelector:@selector(initialScanText)] ? [config initialScanText] ?: @"" : @"",
                                    @"entitlement": Entitlement(),
                                    @"usageDescription": [NSBundle.mainBundle objectForInfoDictionaryKey:@"NFCReaderUsageDescription"] ?: [NSNull null]} mutableCopy];
    if (first) begun[@"invalidateAfterFirstRead"] = @(*first);
    if ([reader.kind isEqual:@"tag"]) {
        begun[@"pollingOption"] = @(reader.pollingOption);
        begun[@"selectIdentifiers"] = reader.aids;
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
    dispatch_async(Calls, ^{
        [session didStartSession:nil];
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
