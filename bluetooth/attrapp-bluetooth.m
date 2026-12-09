// attrapp's Bluetooth for an app in a Simulator, which has none: CoreBluetooth says "unsupported" there.
// CoreBluetooth's central role is answered from peripherals that a host plays over TCP, in the protocol of
// PROTOCOL.md beside this file (peripherals.py is one such host). The library is
// loaded into the app with DYLD_INSERT_LIBRARIES, and ATTRAPP_BLUETOOTH says where the host is (host:port;
// 127.0.0.1:5810 when it is not set). The app is not changed: a CBCentralManager it makes is one of this file's,
// and the peripherals, services and characteristics it is handed are subclasses of CoreBluetooth's own classes, so
// code that reads their properties and gets their delegate calls works as it does with a radio. Only the central
// role: an app that advertises gets nothing. It is a stand-in for a system service (docs/knowledge/real-or-drawn.md;
// TODO.md has the task).
#import <CoreBluetooth/CoreBluetooth.h>
#import <Foundation/Foundation.h>
#import <objc/message.h>
#import <objc/runtime.h>
#include <ctype.h>
#include <errno.h>
#include <netdb.h>
#include <stdatomic.h>
#include <sys/socket.h>
#include <unistd.h>

// CoreBluetooth's own initializers are not called, on purpose: they would ask the Simulator's bluetoothd.
#pragma clang diagnostic ignored "-Wobjc-designated-initializers"

static const NSInteger Version = 1;                  // of the protocol

static void Say(NSString *step, id detail) {
    NSLog(@"attrapp bluetooth: %@ %@", step, detail ?: @"");
}

static NSString *Hex(NSData *data) {
    NSMutableString *hex = [NSMutableString stringWithCapacity:data.length * 2];
    const uint8_t *bytes = data.bytes;
    for (NSUInteger i = 0; i < data.length; i++) [hex appendFormat:@"%02x", bytes[i]];
    return hex;
}

static NSData *Bytes(id hex) {
    NSMutableData *data = [NSMutableData data];
    if (![hex isKindOfClass:NSString.class]) return data;
    for (NSUInteger i = 0; i + 1 < [hex length]; i += 2) {
        uint8_t byte = (uint8_t)strtoul([[hex substringWithRange:NSMakeRange(i, 2)] UTF8String], NULL, 16);
        [data appendBytes:&byte length:1];
    }
    return data;
}

// Whether CBUUID takes the string: 16, 32 or 128 bits in hex, the last with its dashes. It raises on anything else.
static BOOL UUIDForm(NSString *string) {
    NSUInteger length = string.length;
    if (length != 4 && length != 8 && length != 36) return NO;
    for (NSUInteger i = 0; i < length; i++) {
        unichar c = [string characterAtIndex:i];
        BOOL dash = length == 36 && (i == 8 || i == 13 || i == 18 || i == 23);
        if (dash ? c != '-' : !(c < 128 && isxdigit(c))) return NO;
    }
    return YES;
}

// A UUID as the app is given it: one on the Bluetooth base in its short form, as CoreBluetooth gives it. nil for
// what is not a UUID: a host's mistake is written to the log and left out, not raised in the app.
static CBUUID *UUIDNamed(id string) {
    if (![string isKindOfClass:NSString.class]) return nil;
    NSString *upper = [string uppercaseString];
    if (upper.length == 36 && [upper hasSuffix:@"-0000-1000-8000-00805F9B34FB"]) {
        NSString *head = [upper substringToIndex:8];
        upper = [head hasPrefix:@"0000"] ? [head substringFromIndex:4] : head;
    }
    return UUIDForm(upper) ? [CBUUID UUIDWithString:upper] : nil;
}

static NSArray<CBUUID *> *UUIDs(id strings) {
    NSMutableArray *uuids = [NSMutableArray array];
    for (id each in [strings isKindOfClass:NSArray.class] ? strings : @[]) {
        CBUUID *uuid = UUIDNamed(each);
        if (uuid) [uuids addObject:uuid];
    }
    return uuids;
}

// A field of the host's that should be a number or a truth; NSNull or a string in its place answers `otherwise`.
static NSInteger Integer(id value, NSInteger otherwise) {
    return [value isKindOfClass:NSNumber.class] ? [value integerValue] : otherwise;
}

static BOOL Truth(id value, BOOL otherwise) {
    return [value isKindOfClass:NSNumber.class] ? [value boolValue] : otherwise;
}

// The host's "error": an ATT error code in answers about a characteristic, a CBError code in connection events.
static NSError *ATTFailure(NSDictionary *event) {
    NSNumber *code = event[@"error"];
    return [code isKindOfClass:NSNumber.class] ? [NSError errorWithDomain:CBATTErrorDomain code:code.integerValue userInfo:nil] : nil;
}

static NSError *ConnectionFailure(NSDictionary *event, CBError otherwise) {
    NSNumber *code = event[@"error"];
    return [NSError errorWithDomain:CBErrorDomain code:[code isKindOfClass:NSNumber.class] ? code.integerValue : otherwise userInfo:nil];
}

static int Connect(NSString *where) {
    NSRange colon = [where rangeOfString:@":" options:NSBackwardsSearch];
    if (colon.location == NSNotFound) return -1;
    NSString *host = [where substringToIndex:colon.location], *port = [where substringFromIndex:NSMaxRange(colon)];
    struct addrinfo hints = {0}, *found = NULL;
    hints.ai_family = AF_UNSPEC;
    hints.ai_socktype = SOCK_STREAM;
    if (getaddrinfo(host.UTF8String, port.UTF8String, &hints, &found) != 0) return -1;
    int fd = -1;
    for (struct addrinfo *each = found; each; each = each->ai_next) {
        fd = socket(each->ai_family, each->ai_socktype, each->ai_protocol);
        if (fd < 0) continue;
        if (connect(fd, each->ai_addr, each->ai_addrlen) == 0) break;
        close(fd);
        fd = -1;
    }
    freeaddrinfo(found);
    if (fd >= 0) {
        int on = 1;
        setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &on, sizeof on);
    }
    return fd;
}

@class ATBCentralManager, ATBPeripheral, ATBService, ATBCharacteristic;

@interface ATBCentralManager : CBCentralManager
- (void)atbHandle:(NSDictionary *)event;
@end

// The process's one connection to the host. A manager is kept for the life of the process, as an app keeps its
// own: what CoreBluetooth would tear down at its end was never set up.
@interface ATBLink : NSObject
@property (readonly) BOOL up;                        // the connection is open
@property (readonly) BOOL ready;                     // and the host has said hello in this version
+ (instancetype)shared;
- (void)send:(NSDictionary *)message;
- (void)keep:(ATBCentralManager *)manager;
@end

@implementation ATBLink {
    int _socket;
    atomic_bool _isUp, _isReady;                     // written by the reader, read by any thread of the app's
    BOOL _stopped;                                   // the writes' own: no line goes out after it, on the writes' queue
    dispatch_queue_t _writes;
    NSMutableArray<ATBCentralManager *> *_managers;
}

+ (instancetype)shared {
    static ATBLink *link;
    static dispatch_once_t once;
    dispatch_once(&once, ^{ link = [ATBLink new]; });
    return link;
}

- (instancetype)init {
    if (!(self = [super init])) return nil;
    _writes = dispatch_queue_create("dev.scratch.attrapp.bluetooth.writes", DISPATCH_QUEUE_SERIAL);
    _managers = [NSMutableArray array];
    NSString *where = NSProcessInfo.processInfo.environment[@"ATTRAPP_BLUETOOTH"] ?: @"127.0.0.1:5810";
    _socket = Connect(where);
    atomic_init(&_isUp, _socket >= 0);
    atomic_init(&_isReady, NO);
    Say(@"host", @{@"at": where, @"up": @(self.up)});
    if (self.up) {
        [self send:@{@"op": @"hello", @"version": @(Version), @"app": NSBundle.mainBundle.bundleIdentifier ?: @"",
                     @"process": @(NSProcessInfo.processInfo.processIdentifier)}];
        [NSThread detachNewThreadSelector:@selector(read) toTarget:self withObject:nil];
    }
    return self;
}

- (BOOL)up { return atomic_load(&_isUp); }
- (BOOL)ready { return atomic_load(&_isReady); }

// A line longer than this is not one the protocol has: the host is taken to be gone rather than kept in memory.
static const NSUInteger Longest = 8 << 20;

- (void)read {
    NSMutableData *pending = [NSMutableData data];
    NSData *newline = [NSData dataWithBytes:"\n" length:1];
    char buffer[65536];
    for (;;) {
        ssize_t got = recv(_socket, buffer, sizeof buffer, 0);
        if (got < 0 && errno == EINTR) continue;     // a signal, not the host's end
        if (got <= 0) break;
        // The thread runs for the life of the process: what each chunk's lines made is let go of after it.
        @autoreleasepool {
            [pending appendBytes:buffer length:(NSUInteger)got];
            for (;;) {
                NSRange end = [pending rangeOfData:newline options:0 range:NSMakeRange(0, pending.length)];
                if (end.location == NSNotFound) break;
                NSData *line = [pending subdataWithRange:NSMakeRange(0, end.location)];
                [pending replaceBytesInRange:NSMakeRange(0, NSMaxRange(end)) withBytes:NULL length:0];
                NSDictionary *event = [NSJSONSerialization JSONObjectWithData:line options:0 error:NULL];
                if (![event isKindOfClass:NSDictionary.class]) continue;
                if ([event[@"event"] isEqual:@"hello"]) {
                    atomic_store(&_isReady, [event[@"version"] isEqual:@(Version)]);
                    Say(@"host said hello", event);
                } else if ([event[@"event"] isEqual:@"problem"]) {
                    Say(@"host had a problem", event);
                    continue;
                }
                [self deliver:event];
            }
        }
        if (pending.length > Longest) {
            Say(@"host sent a line longer than", @(Longest));
            break;
        }
    }
    atomic_store(&_isUp, NO);
    atomic_store(&_isReady, NO);
    Say(@"host", @"gone");
    [self deliver:@{@"event": @"down"}];
    // Closed after the lines already queued, and none written after it: the number may be the app's next file's.
    int fd = _socket;
    dispatch_async(_writes, ^{
        self->_stopped = YES;
        close(fd);
    });
}

- (void)deliver:(NSDictionary *)event {
    NSArray *managers;
    @synchronized (self) { managers = _managers.copy; }
    for (ATBCentralManager *manager in managers) [manager atbHandle:event];
}

- (void)send:(NSDictionary *)message {
    if (!self.up) return;
    NSMutableData *line = [[NSJSONSerialization dataWithJSONObject:message options:0 error:NULL] mutableCopy];
    if (!line) return;
    [line appendBytes:"\n" length:1];
    int fd = _socket;
    dispatch_async(_writes, ^{
        if (self->_stopped) return;
        const char *bytes = line.bytes;
        size_t left = line.length;
        while (left) {
            ssize_t sent = send(fd, bytes, left, 0);
            if (sent < 0 && errno == EINTR) continue;
            if (sent <= 0) {
                // Half a line would run into the next one. The connection is ended instead, and the reader says so.
                self->_stopped = YES;
                shutdown(fd, SHUT_RDWR);
                return;
            }
            bytes += sent;
            left -= (size_t)sent;
        }
    });
}

- (void)keep:(ATBCentralManager *)manager {
    @synchronized (self) { [_managers addObject:manager]; }
}
@end

// A characteristic as the host has it; its value and whether it notifies are this file's to keep.
@interface ATBCharacteristic : CBMutableCharacteristic
@property (nonatomic) NSInteger atbHandle;
@property (nonatomic, weak) ATBService *atbService;
@property (copy) NSData *atbValue;                   // set on the manager's queue, read by the app's threads
@property BOOL atbNotifying;
@end

@implementation ATBCharacteristic
- (CBService *)service { return (CBService *)self.atbService; }
- (NSData *)value { return self.atbValue; }
- (void)setValue:(NSData *)value { self.atbValue = value; }
- (BOOL)isNotifying { return self.atbNotifying; }
- (NSArray<CBDescriptor *> *)descriptors { return @[]; }
@end

@interface ATBService : CBMutableService
@property (nonatomic) NSInteger atbHandle;
@property (nonatomic, weak) ATBPeripheral *atbPeripheral;
@property (nonatomic, copy) NSArray<ATBCharacteristic *> *atbAll;      // every characteristic the host has for it
@property (copy) NSArray<ATBCharacteristic *> *atbFound;               // the ones discovered so far, read by the app's threads
@end

@implementation ATBService
- (CBPeripheral *)peripheral { return (CBPeripheral *)self.atbPeripheral; }
- (NSArray<CBCharacteristic *> *)characteristics { return self.atbFound; }
- (void)setCharacteristics:(NSArray<CBCharacteristic *> *)characteristics { self.atbFound = (NSArray<ATBCharacteristic *> *)characteristics; }
- (NSArray<CBService *> *)includedServices { return @[]; }
@end

static CBCharacteristicProperties Properties(NSArray *names) {
    NSDictionary *known = @{@"broadcast": @(CBCharacteristicPropertyBroadcast), @"read": @(CBCharacteristicPropertyRead),
                            @"writeWithoutResponse": @(CBCharacteristicPropertyWriteWithoutResponse),
                            @"write": @(CBCharacteristicPropertyWrite), @"notify": @(CBCharacteristicPropertyNotify),
                            @"indicate": @(CBCharacteristicPropertyIndicate),
                            @"authenticatedSignedWrites": @(CBCharacteristicPropertyAuthenticatedSignedWrites),
                            @"extendedProperties": @(CBCharacteristicPropertyExtendedProperties)};
    CBCharacteristicProperties properties = 0;
    for (id name in [names isKindOfClass:NSArray.class] ? names : @[]) properties |= [known[name] unsignedIntegerValue];
    return properties;
}

// A peripheral the host plays. CBPeripheral has no initializer an app can call, so this one starts as an
// NSObject and answers everything CBPeripheral's own methods would.
@interface ATBPeripheral : CBPeripheral
- (instancetype)initWithManager:(ATBCentralManager *)manager identifier:(NSString *)identifier name:(NSString *)name queue:(dispatch_queue_t)queue;
@property (nonatomic, readonly) NSString *atbIdentifier;
@property CBPeripheralState atbState;                 // set by the app's calls and by the host's events, on other threads
@property (copy) NSArray<CBUUID *> *atbOffered;         // the services it has advertised or listed
@property (copy) NSArray<ATBService *> *atbFound;       // the services discovered so far, read by the app's threads
- (void)atbApply:(NSDictionary *)event;
- (void)atbForget;
@end

@implementation ATBPeripheral {
    __weak ATBCentralManager *_atbManager;
    dispatch_queue_t _atbQueue;
    NSUUID *_atbUUID;
    NSString *_atbName;
    __weak id<CBPeripheralDelegate> _atbDelegate;
    NSArray<ATBService *> *_atbAll;                  // the host's whole table, once it has sent it
    NSMutableArray<NSArray<CBUUID *> *> *_atbAsked;  // discoverServices: calls waiting for the table
    NSMutableDictionary<NSNumber *, ATBCharacteristic *> *_atbHandles;
}

- (instancetype)initWithManager:(ATBCentralManager *)manager identifier:(NSString *)identifier name:(NSString *)name queue:(dispatch_queue_t)queue {
    struct objc_super root = {self, NSObject.class};
    self = ((id (*)(struct objc_super *, SEL))objc_msgSendSuper)(&root, @selector(init));
    if (!self) return nil;
    _atbManager = manager;
    _atbQueue = queue;
    _atbIdentifier = identifier.copy;
    _atbUUID = [[NSUUID alloc] initWithUUIDString:identifier] ?: [NSUUID UUID];
    _atbName = [name isKindOfClass:NSString.class] ? name.copy : nil;
    _atbAsked = [NSMutableArray array];
    _atbHandles = [NSMutableDictionary dictionary];
    return self;
}

- (NSUUID *)identifier { return _atbUUID; }
- (NSString *)name { return _atbName; }
- (CBPeripheralState)state { return self.atbState; }
- (id<CBPeripheralDelegate>)delegate { return _atbDelegate; }
- (void)setDelegate:(id<CBPeripheralDelegate>)delegate { _atbDelegate = delegate; }
- (NSArray<CBService *> *)services { return self.atbFound; }
- (BOOL)canSendWriteWithoutResponse { return YES; }
- (BOOL)isANCSAuthorized { return NO; }
- (NSUInteger)maximumWriteValueLengthForType:(CBCharacteristicWriteType)type { return 512; }
- (NSString *)description { return [NSString stringWithFormat:@"<ATBPeripheral %@ %@>", _atbName, _atbIdentifier]; }

- (void)later:(void (^)(id<CBPeripheralDelegate> delegate))call {
    dispatch_async(_atbQueue, ^{ id<CBPeripheralDelegate> delegate = self->_atbDelegate; if (delegate) call(delegate); });
}

- (void)ask:(NSString *)op about:(CBCharacteristic *)characteristic with:(NSDictionary *)more {
    if (![characteristic isKindOfClass:ATBCharacteristic.class]) return;
    NSMutableDictionary *message = [NSMutableDictionary dictionaryWithDictionary:more ?: @{}];
    message[@"op"] = op;
    message[@"peripheral"] = _atbIdentifier;
    message[@"handle"] = @(((ATBCharacteristic *)characteristic).atbHandle);
    [ATBLink.shared send:message];
}

- (void)readRSSI {
    [ATBLink.shared send:@{@"op": @"rssi", @"peripheral": _atbIdentifier}];
}

// What was asked for and found is kept on the manager's queue, where the host's events change it too.
- (void)discoverServices:(NSArray<CBUUID *> *)serviceUUIDs {
    NSArray *uuids = serviceUUIDs.copy ?: @[];
    dispatch_async(_atbQueue, ^{
        [self->_atbAsked addObject:uuids];
        if (self->_atbAll) [self answerDiscoveries];
        else [ATBLink.shared send:@{@"op": @"discover", @"peripheral": self->_atbIdentifier}];
    });
}

- (void)answerDiscoveries {
    NSArray *asked = _atbAsked.copy;
    [_atbAsked removeAllObjects];
    for (NSArray<CBUUID *> *uuids in asked) {
        NSMutableArray *found = [NSMutableArray arrayWithArray:self.atbFound ?: @[]];
        for (ATBService *service in _atbAll) {
            if ((!uuids.count || [uuids containsObject:service.UUID]) && ![found containsObject:service]) [found addObject:service];
        }
        self.atbFound = found;
        [self later:^(id<CBPeripheralDelegate> delegate) {
            if ([delegate respondsToSelector:@selector(peripheral:didDiscoverServices:)]) [delegate peripheral:self didDiscoverServices:nil];
        }];
    }
}

- (void)discoverIncludedServices:(NSArray<CBUUID *> *)includedServiceUUIDs forService:(CBService *)service {
    [self later:^(id<CBPeripheralDelegate> delegate) {
        if ([delegate respondsToSelector:@selector(peripheral:didDiscoverIncludedServicesForService:error:)])
            [delegate peripheral:self didDiscoverIncludedServicesForService:service error:nil];
    }];
}

- (void)discoverCharacteristics:(NSArray<CBUUID *> *)characteristicUUIDs forService:(CBService *)service {
    ATBService *ours = (ATBService *)service;
    NSArray *uuids = characteristicUUIDs.copy;
    dispatch_async(_atbQueue, ^{
        if ([ours isKindOfClass:ATBService.class]) {
            NSMutableArray *found = [NSMutableArray arrayWithArray:ours.atbFound ?: @[]];
            for (ATBCharacteristic *characteristic in ours.atbAll) {
                if ((!uuids.count || [uuids containsObject:characteristic.UUID]) && ![found containsObject:characteristic])
                    [found addObject:characteristic];
            }
            ours.atbFound = found;
        }
        id<CBPeripheralDelegate> delegate = self->_atbDelegate;
        if ([delegate respondsToSelector:@selector(peripheral:didDiscoverCharacteristicsForService:error:)])
            [delegate peripheral:self didDiscoverCharacteristicsForService:service error:nil];
    });
}

- (void)discoverDescriptorsForCharacteristic:(CBCharacteristic *)characteristic {
    [self later:^(id<CBPeripheralDelegate> delegate) {
        if ([delegate respondsToSelector:@selector(peripheral:didDiscoverDescriptorsForCharacteristic:error:)])
            [delegate peripheral:self didDiscoverDescriptorsForCharacteristic:characteristic error:nil];
    }];
}

- (void)readValueForCharacteristic:(CBCharacteristic *)characteristic {
    [self ask:@"read" about:characteristic with:nil];
}

- (void)writeValue:(NSData *)data forCharacteristic:(CBCharacteristic *)characteristic type:(CBCharacteristicWriteType)type {
    [self ask:@"write" about:characteristic with:@{@"value": Hex(data ?: [NSData data]), @"response": @(type == CBCharacteristicWriteWithResponse)}];
}

- (void)setNotifyValue:(BOOL)enabled forCharacteristic:(CBCharacteristic *)characteristic {
    [self ask:@"notify" about:characteristic with:@{@"on": @(enabled)}];
}

- (void)readValueForDescriptor:(CBDescriptor *)descriptor {}
- (void)writeValue:(NSData *)data forDescriptor:(CBDescriptor *)descriptor {}
- (void)openL2CAPChannel:(CBL2CAPPSM)PSM {}

// On the manager's queue, when the connection ends: CoreBluetooth invalidates a peripheral's services, characteristics
// and subscriptions then, and the host gives handles only for as long as the central is connected (PROTOCOL.md).
- (void)atbForget {
    for (ATBCharacteristic *characteristic in _atbHandles.allValues) characteristic.atbNotifying = NO;
    [_atbHandles removeAllObjects];
    [_atbAsked removeAllObjects];
    _atbAll = nil;
    self.atbFound = nil;
}

static NSArray *Listed(id value) {
    return [value isKindOfClass:NSArray.class] ? value : @[];
}

// On the manager's queue, as CoreBluetooth calls a peripheral's delegate on its central's queue.
- (void)atbApply:(NSDictionary *)event {
    NSString *kind = event[@"event"];
    id<CBPeripheralDelegate> delegate = _atbDelegate;
    if ([kind isEqual:@"services"] && _atbAll) {           // asked twice before the first answer: the table is the same
        [self answerDiscoveries];
        return;
    }
    if ([kind isEqual:@"services"]) {
        NSMutableArray *all = [NSMutableArray array];
        NSMutableArray *offered = [NSMutableArray arrayWithArray:self.atbOffered ?: @[]];
        for (NSDictionary *each in Listed(event[@"services"])) {
            CBUUID *type = [each isKindOfClass:NSDictionary.class] ? UUIDNamed(each[@"uuid"]) : nil;
            if (!type) {
                Say(@"host listed a service without a UUID", each);
                continue;
            }
            ATBService *service = [[ATBService alloc] initWithType:type primary:Truth(each[@"primary"], YES)];
            service.atbHandle = Integer(each[@"handle"], 0);
            service.atbPeripheral = self;
            NSMutableArray *characteristics = [NSMutableArray array];
            for (NSDictionary *spec in Listed(each[@"characteristics"])) {
                CBUUID *uuid = [spec isKindOfClass:NSDictionary.class] ? UUIDNamed(spec[@"uuid"]) : nil;
                if (!uuid || ![spec[@"handle"] isKindOfClass:NSNumber.class]) {
                    Say(@"host listed a characteristic without a UUID or a handle", spec);
                    continue;
                }
                ATBCharacteristic *characteristic = [[ATBCharacteristic alloc] initWithType:uuid
                    properties:Properties(spec[@"properties"]) value:nil permissions:CBAttributePermissionsReadable | CBAttributePermissionsWriteable];
                characteristic.atbHandle = [spec[@"handle"] integerValue];
                characteristic.atbService = service;
                _atbHandles[@(characteristic.atbHandle)] = characteristic;
                [characteristics addObject:characteristic];
            }
            service.atbAll = characteristics;
            [all addObject:service];
            if (![offered containsObject:type]) [offered addObject:type];
        }
        _atbAll = all;
        self.atbOffered = offered;
        [self answerDiscoveries];
        return;
    }
    if ([kind isEqual:@"rssi"]) {
        NSNumber *rssi = [event[@"rssi"] isKindOfClass:NSNumber.class] ? event[@"rssi"] : @(-60);
        if ([delegate respondsToSelector:@selector(peripheral:didReadRSSI:error:)]) [delegate peripheral:self didReadRSSI:rssi error:nil];
        return;
    }
    ATBCharacteristic *characteristic = [event[@"handle"] isKindOfClass:NSNumber.class] ? _atbHandles[event[@"handle"]] : nil;
    if (!characteristic) return;
    NSError *error = ATTFailure(event);
    if ([kind isEqual:@"value"]) {
        if (!error) characteristic.atbValue = Bytes(event[@"value"]);
        if ([delegate respondsToSelector:@selector(peripheral:didUpdateValueForCharacteristic:error:)])
            [delegate peripheral:self didUpdateValueForCharacteristic:characteristic error:error];
    } else if ([kind isEqual:@"written"]) {
        if ([delegate respondsToSelector:@selector(peripheral:didWriteValueForCharacteristic:error:)])
            [delegate peripheral:self didWriteValueForCharacteristic:characteristic error:error];
    } else if ([kind isEqual:@"notifying"]) {
        if (!error) characteristic.atbNotifying = Truth(event[@"on"], NO);
        if ([delegate respondsToSelector:@selector(peripheral:didUpdateNotificationStateForCharacteristic:error:)])
            [delegate peripheral:self didUpdateNotificationStateForCharacteristic:characteristic error:error];
    }
}
@end

// The app calls a manager from any thread and the host's events reach it on its queue: what both change is kept under
// @synchronized (self), and the delegate is called outside it.
@implementation ATBCentralManager {
    __weak id<CBCentralManagerDelegate> _atbDelegate;
    dispatch_queue_t _atbQueue;
    _Atomic(CBManagerState) _atbState;
    CBManagerState _atbTold;                         // the state the delegate last heard of, on the queue
    BOOL _atbScanning, _atbDuplicates;
    NSArray<CBUUID *> *_atbScanFor;
    NSMutableSet<NSString *> *_atbSeen;
    NSMutableDictionary<NSString *, ATBPeripheral *> *_atbPeripherals;
}

- (instancetype)init {
    return [self initWithDelegate:nil queue:nil options:nil];
}

- (instancetype)initWithDelegate:(id<CBCentralManagerDelegate>)delegate queue:(dispatch_queue_t)queue {
    return [self initWithDelegate:delegate queue:queue options:nil];
}

// CoreBluetooth's own initializer is not called: it would ask the Simulator's bluetoothd, which has no radio. As with
// CoreBluetooth, the manager's state is unknown at first and the delegate hears once it is known: powered on when the
// host has said hello, off when there is no host.
- (instancetype)initWithDelegate:(id<CBCentralManagerDelegate>)delegate queue:(dispatch_queue_t)queue options:(NSDictionary<NSString *, id> *)options {
    struct objc_super root = {self, NSObject.class};
    self = ((id (*)(struct objc_super *, SEL))objc_msgSendSuper)(&root, @selector(init));
    if (!self) return nil;
    _atbDelegate = delegate;
    _atbQueue = queue ?: dispatch_get_main_queue();
    _atbSeen = [NSMutableSet set];
    _atbPeripherals = [NSMutableDictionary dictionary];
    ATBLink *link = ATBLink.shared;
    atomic_init(&_atbState, [ATBCentralManager atbStateOf:link]);   // what `state` says until the queue has run
    _atbTold = CBManagerStateUnknown;
    // Kept first and asked after, so that a hello that comes in between reaches this manager too; the delegate hears
    // of the state once, on its queue, whichever comes first.
    [link keep:self];
    dispatch_async(_atbQueue, ^{
        CBManagerState now = [ATBCentralManager atbStateOf:link];
        if (self->_atbTold == CBManagerStateUnknown && now != CBManagerStateUnknown) [self atbBecome:now];
    });
    return self;
}

+ (CBManagerState)atbStateOf:(ATBLink *)link {
    return link.ready ? CBManagerStatePoweredOn : link.up ? CBManagerStateUnknown : CBManagerStatePoweredOff;
}

// On the queue: the new state, and the delegate told of it when it is one it has not heard of.
- (void)atbBecome:(CBManagerState)now {
    atomic_store(&_atbState, now);
    if (now == _atbTold) return;
    _atbTold = now;
    [_atbDelegate centralManagerDidUpdateState:self];
}

- (id<CBCentralManagerDelegate>)delegate { return _atbDelegate; }
- (void)setDelegate:(id<CBCentralManagerDelegate>)delegate { _atbDelegate = delegate; }
- (CBManagerState)state { return atomic_load(&_atbState); }
- (CBManagerAuthorization)authorization { return CBManagerAuthorizationAllowedAlways; }
- (BOOL)isScanning { @synchronized (self) { return _atbScanning; } }

- (void)scanForPeripheralsWithServices:(NSArray<CBUUID *> *)serviceUUIDs options:(NSDictionary<NSString *, id> *)options {
    BOOL duplicates = [options[CBCentralManagerScanOptionAllowDuplicatesKey] boolValue];
    @synchronized (self) {
        _atbScanning = YES;
        _atbScanFor = serviceUUIDs.copy;
        _atbDuplicates = duplicates;
        [_atbSeen removeAllObjects];
    }
    NSMutableArray *strings = [NSMutableArray array];
    for (CBUUID *uuid in serviceUUIDs) [strings addObject:uuid.UUIDString];
    [ATBLink.shared send:@{@"op": @"scan", @"services": strings, @"duplicates": @(duplicates)}];
}

- (void)stopScan {
    @synchronized (self) { _atbScanning = NO; }
    [ATBLink.shared send:@{@"op": @"stop"}];
}

- (void)connectPeripheral:(CBPeripheral *)peripheral options:(NSDictionary<NSString *, id> *)options {
    ATBPeripheral *ours = (ATBPeripheral *)peripheral;
    if (![ours isKindOfClass:ATBPeripheral.class]) return;
    ours.atbState = CBPeripheralStateConnecting;
    [ATBLink.shared send:@{@"op": @"connect", @"peripheral": ours.atbIdentifier}];
}

- (void)cancelPeripheralConnection:(CBPeripheral *)peripheral {
    ATBPeripheral *ours = (ATBPeripheral *)peripheral;
    if (![ours isKindOfClass:ATBPeripheral.class]) return;
    ours.atbState = CBPeripheralStateDisconnecting;
    [ATBLink.shared send:@{@"op": @"disconnect", @"peripheral": ours.atbIdentifier}];
}

- (NSArray<ATBPeripheral *> *)atbKnown {
    @synchronized (self) { return _atbPeripherals.allValues; }
}

- (NSArray<CBPeripheral *> *)retrievePeripheralsWithIdentifiers:(NSArray<NSUUID *> *)identifiers {
    NSMutableArray *found = [NSMutableArray array];
    for (ATBPeripheral *peripheral in self.atbKnown)
        if ([identifiers containsObject:peripheral.identifier]) [found addObject:peripheral];
    return found;
}

// The connected peripherals with one of the services, as far as they have advertised or listed them.
- (NSArray<CBPeripheral *> *)retrieveConnectedPeripheralsWithServices:(NSArray<CBUUID *> *)serviceUUIDs {
    NSMutableArray *found = [NSMutableArray array];
    for (ATBPeripheral *peripheral in self.atbKnown) {
        if (peripheral.atbState != CBPeripheralStateConnected) continue;
        if (!serviceUUIDs.count || [peripheral.atbOffered firstObjectCommonWithArray:serviceUUIDs]) [found addObject:peripheral];
    }
    return found;
}

- (void)registerForConnectionEventsWithOptions:(NSDictionary<CBConnectionEventMatchingOption, id> *)options {}

- (void)atbHandle:(NSDictionary *)event {
    dispatch_async(_atbQueue, ^{ [self atbApply:event]; });
}

- (void)atbApply:(NSDictionary *)event {
    NSString *kind = event[@"event"];
    id<CBCentralManagerDelegate> delegate = _atbDelegate;
    if ([kind isEqual:@"hello"]) {
        [self atbBecome:ATBLink.shared.ready ? CBManagerStatePoweredOn : CBManagerStateUnsupported];
        return;
    }
    if ([kind isEqual:@"down"]) {
        @synchronized (self) { _atbScanning = NO; }
        for (ATBPeripheral *peripheral in self.atbKnown) {
            CBPeripheralState was = peripheral.atbState;
            peripheral.atbState = CBPeripheralStateDisconnected;
            [peripheral atbForget];
            if (was == CBPeripheralStateConnected && [delegate respondsToSelector:@selector(centralManager:didDisconnectPeripheral:error:)])
                [delegate centralManager:self didDisconnectPeripheral:peripheral error:[NSError errorWithDomain:CBErrorDomain code:CBErrorPeripheralDisconnected userInfo:nil]];
        }
        [self atbBecome:CBManagerStatePoweredOff];
        return;
    }
    NSString *identifier = event[@"peripheral"];
    if (![identifier isKindOfClass:NSString.class]) return;
    ATBPeripheral *peripheral;
    @synchronized (self) { peripheral = _atbPeripherals[identifier]; }
    if ([kind isEqual:@"advertisement"]) {
        NSArray<CBUUID *> *services = UUIDs(event[@"services"]);
        @synchronized (self) {
            if (!_atbScanning) return;
            if (_atbScanFor.count && ![services firstObjectCommonWithArray:_atbScanFor]) return;
            if (!peripheral) {
                peripheral = [[ATBPeripheral alloc] initWithManager:self identifier:identifier name:event[@"name"] queue:_atbQueue];
                _atbPeripherals[identifier] = peripheral;
            }
            if (!_atbDuplicates && [_atbSeen containsObject:identifier]) return;
            [_atbSeen addObject:identifier];
        }
        NSMutableArray *offered = [NSMutableArray arrayWithArray:peripheral.atbOffered ?: @[]];
        for (CBUUID *uuid in services) if (![offered containsObject:uuid]) [offered addObject:uuid];
        peripheral.atbOffered = offered;
        NSMutableDictionary *advertisement = [NSMutableDictionary dictionary];
        if ([event[@"name"] isKindOfClass:NSString.class]) advertisement[CBAdvertisementDataLocalNameKey] = event[@"name"];
        advertisement[CBAdvertisementDataServiceUUIDsKey] = services;
        advertisement[CBAdvertisementDataIsConnectable] = @(Truth(event[@"connectable"], YES));
        if ([event[@"manufacturerData"] isKindOfClass:NSString.class]) advertisement[CBAdvertisementDataManufacturerDataKey] = Bytes(event[@"manufacturerData"]);
        if ([event[@"txPower"] isKindOfClass:NSNumber.class]) advertisement[CBAdvertisementDataTxPowerLevelKey] = event[@"txPower"];
        if ([event[@"serviceData"] isKindOfClass:NSDictionary.class]) {
            NSMutableDictionary *data = [NSMutableDictionary dictionary];
            [event[@"serviceData"] enumerateKeysAndObjectsUsingBlock:^(id uuid, id hex, BOOL *stop) {
                CBUUID *key = UUIDNamed(uuid);
                if (key) data[key] = Bytes(hex);
            }];
            advertisement[CBAdvertisementDataServiceDataKey] = data;
        }
        NSNumber *rssi = [event[@"rssi"] isKindOfClass:NSNumber.class] ? event[@"rssi"] : @(-60);
        if ([delegate respondsToSelector:@selector(centralManager:didDiscoverPeripheral:advertisementData:RSSI:)])
            [delegate centralManager:self didDiscoverPeripheral:peripheral advertisementData:advertisement RSSI:rssi];
        return;
    }
    if (!peripheral) return;
    if ([kind isEqual:@"connected"]) {
        peripheral.atbState = CBPeripheralStateConnected;
        if ([delegate respondsToSelector:@selector(centralManager:didConnectPeripheral:)]) [delegate centralManager:self didConnectPeripheral:peripheral];
    } else if ([kind isEqual:@"failed"]) {
        peripheral.atbState = CBPeripheralStateDisconnected;
        [peripheral atbForget];
        if ([delegate respondsToSelector:@selector(centralManager:didFailToConnectPeripheral:error:)])
            [delegate centralManager:self didFailToConnectPeripheral:peripheral error:ConnectionFailure(event, CBErrorConnectionFailed)];
    } else if ([kind isEqual:@"disconnected"]) {
        peripheral.atbState = CBPeripheralStateDisconnected;
        [peripheral atbForget];
        if ([delegate respondsToSelector:@selector(centralManager:didDisconnectPeripheral:error:)])
            [delegate centralManager:self didDisconnectPeripheral:peripheral error:event[@"error"] ? ConnectionFailure(event, CBErrorPeripheralDisconnected) : nil];
    } else {
        [peripheral atbApply:event];
    }
}
@end

// +[NSObject allocWithZone:], which makes an instance of whatever class it is given.
static IMP rootAllocWithZone;

// An app's [CBCentralManager alloc] makes one of this file's. A subclass of the app's own is left alone.
static id AllocCentralManager(Class cls, SEL _cmd, struct _NSZone *zone) {
    if (cls == CBCentralManager.class) cls = ATBCentralManager.class;
    return ((id (*)(Class, SEL, struct _NSZone *))rootAllocWithZone)(cls, _cmd, zone);
}

static CBManagerAuthorization AllowedAlways(id self, SEL _cmd) {
    return CBManagerAuthorizationAllowedAlways;
}

__attribute__((constructor)) static void Install(void) {
    rootAllocWithZone = method_getImplementation(class_getClassMethod(NSObject.class, @selector(allocWithZone:)));
    BOOL replaced = class_addMethod(object_getClass(CBCentralManager.class), @selector(allocWithZone:), (IMP)AllocCentralManager, "@@:^{_NSZone=}");
    // CBManager's own +authorization, which would ask TCC, and the Simulator has no one to show its question.
    Method authorization = class_getClassMethod(CBManager.class, @selector(authorization));
    if (authorization) method_setImplementation(authorization, (IMP)AllowedAlways);
    Say(@"installed", @{@"centralManager": @(replaced), @"authorization": @(authorization != NULL), @"protocol": @(Version)});
}
