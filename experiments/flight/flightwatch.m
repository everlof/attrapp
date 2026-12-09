// Writes down every touch and key that the device's HID event system is given, whoever gives it: the Simulator's own
// window (a click in Simulator.app, an agent's tap through SimulatorKit), a hardware keyboard, another client's
// dispatched events (flightplay.m), a UI test's. A client of the event system of the monitor kind (TODO T55), which is
// shown each event as it goes through, before the compositor finds whom it is for. So it sees what the app's own
// library (attrapp-flight.m) cannot: a touch on a question of the system's, which is another process's, a hardware
// keyboard's keys, and the text a UI test types.
//
//   flightwatch FOLDER                while FOLDER/flight.json is a flight being recorded, its events are appended
//                                     to FOLDER/hands.ndjson, each with the flight's id; it ends when the flight does
//   flightwatch OUT SECONDS [KIND]    every event for SECONDS, appended to OUT, by a client of KIND: 1 a monitor (the
//                                     default), 2 passive, 0 admin, 4 simple
//
// A monitor is given events only when its process holds com.apple.private.hid.client.event-monitor: without it the
// client is made and silently shown nothing (flightwatch-probe-1). In a Simulator that is read from the entitlements in
// the executable's __TEXT,__entitlements section, which flight_device.py's build puts there.
//
// One line of JSON per event: a hand of fingers {"uptime", "kind": "hand", "sender", "mask", "x", "y", "touch",
// "range", "integrated", "fingers": [{"finger", "identity", "x", "y", "mask", "touch", "range"}]}, a key {"uptime",
// "kind": "key", "sender", "page", "usage", "down"}, text {"uptime", "kind": "text", "sender", "encoding", "quality",
// "payload": BASE64, "text"}, anything else {"uptime", "kind": "other", "type"}. Text is what XCTest types: a Unicode
// event for each piece of it, from a service of its own, which UIKit inserts where the keyboard's focus is, and no key
// at all (flight-uitest-3). "uptime" is the
// event's own time in seconds of the Mac's monotonic clock (CLOCK_UPTIME_RAW), which UIKit's touch timestamps count.
// The first line says what it watches, with the event system's services, so that a key can be sent again from the
// service that sent it.
#import <Foundation/Foundation.h>
#import <dlfcn.h>
#import <mach/mach_time.h>

typedef void *Event;
typedef void *Client;
typedef void *Service;
typedef void (*Callback)(void *target, void *refcon, Service sender, Event event);

static FILE *Out;
static NSString *Flight, *State;
static mach_timebase_info_data_t Base;
static NSUInteger Hands, Keys, Texts, Others;

static void Write(NSDictionary *given) {
    NSMutableDictionary *line = [given mutableCopy];
    if (Flight) line[@"flight"] = Flight;
    NSData *data = [NSJSONSerialization dataWithJSONObject:line options:0 error:nil];
    fwrite(data.bytes, 1, data.length, Out);
    fputc('\n', Out);
    fflush(Out);
}

// IOKit's HID event calls are not in the SDK's headers; they are looked up by name.
static void *Call(const char *name) {
    void *found = dlsym(RTLD_DEFAULT, name);
    if (!found) {
        Write(@{@"missing": @(name)});
        exit(3);
    }
    return found;
}

enum { kKeyboard = 3, kDigitizer = 11, kUnicode = 30 };
#define FIELD(type, number) (((type) << 16) | (number))

static uint64_t (*TimeOf)(Event);
static uint32_t (*TypeOf)(Event);
static uint64_t (*SenderOf)(Event);
static CFIndex (*IntegerOf)(Event, uint32_t);
static double (*FloatOf)(Event, uint32_t);
static CFArrayRef (*ChildrenOf)(Event);
static uint8_t *(*DataOf)(Event, uint32_t);

// IOHIDUnicodeEncodingType's encodings, in its order.
static NSStringEncoding Encoding(CFIndex encoding) {
    switch (encoding) {
        case 1: return NSUTF16LittleEndianStringEncoding;
        case 2: return NSUTF16BigEndianStringEncoding;
        case 3: return NSUTF32LittleEndianStringEncoding;
        case 4: return NSUTF32BigEndianStringEncoding;
        default: return NSUTF8StringEncoding;
    }
}

static double Uptime(uint64_t ticks) {
    return (double)ticks * Base.numer / Base.denom / 1e9;
}

static double Round(double value) {
    return round(value * 1e5) / 1e5;
}

static NSDictionary *Finger(Event finger) {
    return @{@"finger": @(IntegerOf(finger, FIELD(kDigitizer, 5))), @"identity": @(IntegerOf(finger, FIELD(kDigitizer, 6))),
             @"x": @(Round(FloatOf(finger, FIELD(kDigitizer, 0)))), @"y": @(Round(FloatOf(finger, FIELD(kDigitizer, 1)))),
             @"mask": @(IntegerOf(finger, FIELD(kDigitizer, 7))), @"range": @(IntegerOf(finger, FIELD(kDigitizer, 8))),
             @"touch": @(IntegerOf(finger, FIELD(kDigitizer, 9)))};
}

static void Seen(void *target, void *refcon, Service service, Event event) {
    uint32_t type = TypeOf(event);
    NSMutableDictionary *line = [@{@"uptime": @(Uptime(TimeOf(event))), @"sender": [NSString stringWithFormat:@"%llX", SenderOf(event)]} mutableCopy];
    if (type == kDigitizer) {
        Hands++;
        line[@"kind"] = @"hand";
        line[@"transducer"] = @(IntegerOf(event, FIELD(kDigitizer, 4)));
        line[@"mask"] = @(IntegerOf(event, FIELD(kDigitizer, 7)));
        line[@"x"] = @(Round(FloatOf(event, FIELD(kDigitizer, 0))));
        line[@"y"] = @(Round(FloatOf(event, FIELD(kDigitizer, 1))));
        line[@"range"] = @(IntegerOf(event, FIELD(kDigitizer, 8)));
        line[@"touch"] = @(IntegerOf(event, FIELD(kDigitizer, 9)));
        line[@"integrated"] = @(IntegerOf(event, FIELD(kDigitizer, 25)));
        NSMutableArray *fingers = [NSMutableArray array];
        for (id child in (__bridge NSArray *)ChildrenOf(event) ?: @[])
            if (TypeOf((__bridge Event)child) == kDigitizer) [fingers addObject:Finger((__bridge Event)child)];
        line[@"fingers"] = fingers;
    } else if (type == kKeyboard) {
        Keys++;
        line[@"kind"] = @"key";
        line[@"page"] = @(IntegerOf(event, FIELD(kKeyboard, 0)));
        line[@"usage"] = @(IntegerOf(event, FIELD(kKeyboard, 1)));
        line[@"down"] = @(IntegerOf(event, FIELD(kKeyboard, 2)));
    } else if (type == kUnicode) {
        Texts++;
        CFIndex encoding = IntegerOf(event, FIELD(kUnicode, 0)), length = IntegerOf(event, FIELD(kUnicode, 2));
        uint8_t *payload = DataOf(event, FIELD(kUnicode, 3));
        NSData *bytes = payload && length > 0 ? [NSData dataWithBytes:payload length:(NSUInteger)length] : [NSData data];
        line[@"kind"] = @"text";
        line[@"encoding"] = @(encoding);
        line[@"quality"] = @(FloatOf(event, FIELD(kUnicode, 1)));
        line[@"payload"] = [bytes base64EncodedStringWithOptions:0];
        NSString *text = [[NSString alloc] initWithData:bytes encoding:Encoding(encoding)];
        if (text) line[@"text"] = text;
    } else {
        Others++;
        line[@"kind"] = @"other";
        line[@"type"] = @(type);
    }
    Write(line);
}

// The event system's services: each one's id, as an event's sender names it, and what it says it is.
static NSArray *Services(Client client) {
    CFArrayRef (*copyServices)(Client) = Call("IOHIDEventSystemClientCopyServices");
    CFTypeRef (*idOf)(Service) = Call("IOHIDServiceClientGetRegistryID");
    CFTypeRef (*propertyOf)(Service, CFStringRef) = Call("IOHIDServiceClientCopyProperty");
    NSMutableArray *found = [NSMutableArray array];
    NSArray *services = CFBridgingRelease(copyServices(client));
    for (id service in services ?: @[]) {
        NSMutableDictionary *said = [NSMutableDictionary dictionary];
        id registry = (__bridge id)idOf((__bridge Service)service);
        if ([registry isKindOfClass:NSNumber.class]) said[@"id"] = [NSString stringWithFormat:@"%llX", [registry unsignedLongLongValue]];
        for (NSString *key in @[@"Product", @"PrimaryUsagePage", @"PrimaryUsage", @"Transport", @"DisplayIntegrated", @"Built-In"]) {
            id value = CFBridgingRelease(propertyOf((__bridge Service)service, (__bridge CFStringRef)key));
            if ([value isKindOfClass:NSString.class] || [value isKindOfClass:NSNumber.class]) said[key] = value;
        }
        [found addObject:said];
    }
    return found;
}

// The flight that FOLDER/flight.json names while it is being recorded, or nil.
static NSString *Recording(void) {
    NSData *data = [NSData dataWithContentsOfFile:State];
    NSDictionary *flight = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:NULL] : nil;
    if (![flight isKindOfClass:NSDictionary.class] || ![flight[@"kind"] isEqual:@"recording"] || ![flight[@"id"] isKindOfClass:NSString.class]) return nil;
    return flight[@"id"];
}

int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc < 2 || argc > 4) {
            fprintf(stderr, "usage: flightwatch FOLDER, or flightwatch OUT SECONDS [KIND]\n");
            return 2;
        }
        BOOL flight = argc == 2;
        double seconds = flight ? 0 : atof(argv[2]);
        int kind = argc > 3 ? atoi(argv[3]) : 1;
        NSString *out = flight ? [@(argv[1]) stringByAppendingPathComponent:@"hands.ndjson"] : @(argv[1]);
        if (flight) {
            State = [@(argv[1]) stringByAppendingPathComponent:@"flight.json"];
            Flight = Recording();
            if (!Flight) {
                fprintf(stderr, "flightwatch: %s names no flight being recorded\n", State.fileSystemRepresentation);
                return 2;
            }
        }
        Out = fopen(out.fileSystemRepresentation, "a");
        if (!Out) {
            fprintf(stderr, "flightwatch: %s cannot be written\n", out.fileSystemRepresentation);
            return 2;
        }
        mach_timebase_info(&Base);
        dlopen("/System/Library/Frameworks/IOKit.framework/IOKit", RTLD_NOW);
        Client (*create)(CFAllocatorRef, int, CFDictionaryRef) = Call("IOHIDEventSystemClientCreateWithType");
        void (*listen)(Client, Callback, void *, void *) = Call("IOHIDEventSystemClientRegisterEventCallback");
        void (*schedule)(Client, CFRunLoopRef, CFStringRef) = Call("IOHIDEventSystemClientScheduleWithRunLoop");
        TimeOf = Call("IOHIDEventGetTimeStamp");
        TypeOf = Call("IOHIDEventGetType");
        SenderOf = Call("IOHIDEventGetSenderID");
        IntegerOf = Call("IOHIDEventGetIntegerValue");
        FloatOf = Call("IOHIDEventGetFloatValue");
        ChildrenOf = Call("IOHIDEventGetChildren");
        DataOf = Call("IOHIDEventGetDataValue");
        Client client = create(kCFAllocatorDefault, kind, NULL);
        if (!client) {
            Write(@{@"error": @"the HID event system gave no client of that kind", @"kind": @(kind), @"pid": @(getpid())});
            return 1;
        }
        listen(client, Seen, NULL, NULL);
        schedule(client, CFRunLoopGetCurrent(), kCFRunLoopDefaultMode);
        Write(@{@"event": @"watching", @"kind": @(kind), @"pid": @(getpid()), @"since": @(Uptime(mach_absolute_time())), @"services": Services(client)});
        if (flight) {
            // The flight's state is read again four times a second; the watch ends with the recording.
            CFRunLoopTimerRef timer = CFRunLoopTimerCreateWithHandler(kCFAllocatorDefault, CFAbsoluteTimeGetCurrent() + 0.25, 0.25, 0, 0,
                                                                      ^(CFRunLoopTimerRef each) {
                if (![Recording() isEqual:Flight]) CFRunLoopStop(CFRunLoopGetCurrent());
            });
            CFRunLoopAddTimer(CFRunLoopGetCurrent(), timer, kCFRunLoopDefaultMode);
            CFRunLoopRun();
            CFRelease(timer);
        } else {
            CFRunLoopRunInMode(kCFRunLoopDefaultMode, seconds, false);
        }
        Write(@{@"event": @"done", @"hands": @(Hands), @"keys": @(Keys), @"texts": @(Texts), @"others": @(Others), @"pid": @(getpid()),
                @"at": @(Uptime(mach_absolute_time()))});
        fclose(Out);
    }
    return 0;
}
