// Sends a flight's touches to the screen of the device it runs in (experiments/flight_device.py play starts it there),
// as a finger on the screen sends them.
//
//   flightplay STEPS START [SENDER]
//
// STEPS is a JSON file of the touches in the order they came: [{"at": SECONDS, "phase": "began" | "moved" | "ended" |
// "cancelled", "finger": N, "x": 0…1, "y": 0…1}, …], x and y from the top left of the screen as the hardware has it.
// A step can instead be a hand as flightwatch.m wrote it down, {"at", "hand": [{"finger", "identity", "x", "y", "mask",
// "touch", "range"}, …], "mask", "x", "y", "touch", "range", "sender": "HEX"}, which is sent as it was, every finger with
// its own mask, from the service it came from, or from the touch screen's when that service is gone: XCTest makes a
// service for each gesture a UI test plays and takes it away after, and the compositor takes no touch from a service it
// does not have (flight-uitest-1);
// or a key, {"at", "key": USAGE, "page": PAGE (7, the keyboard's), "down": true | false, "sender": "HEX"}, sent from
// the service SENDER names (a hardware keyboard's; flightwatch.m lists the services);
// or text as XCTest types it, {"at", "payload": BASE64, "encoding", "quality", "text", "sender": "HEX"}, a Unicode
// event of those bytes, which UIKit inserts where the keyboard's focus is, from its service if that is there.
// Each is sent at START + at, START in seconds of the Mac's monotonic clock (CLOCK_UPTIME_RAW), which is what UIKit's
// touch timestamps and systemUptime count in a Simulator. When the first is due already, as it is when the tool took
// long to start, they are all sent that much later, so that they keep their spacing; a touch is never sent sooner
// after the app became active than it came in the flight.
//
// Each event is stamped with the moment it is due, as the hardware stamps the moment a finger was there, not with
// when the tool got to send it: a touch's timestamp is its event's, and UIKit takes a finger's speed from them. Stamped
// when sent, on a busy Mac, a replay told the app of a move 2 ms after the one before where the flight had 20, and a
// slider, which carries on with the finger's last speed, ended 0.046 further (flight-run-10).
//
// A touch reaches the compositor as audit/hidtap.m's tap does: a digitizer event of a hand from the main display's touch
// screen's HID service (TouchScreen), dispatched into the compositor's HID event system as a client, so that it finds
// what is under each finger and sends the touch to the process that owns it. The hand holds every finger that
// is on the screen, each by its own number, and says what changed: a finger down, a finger moved, a finger lifted. A
// cancelled touch is lifted, and the compositor and the app decide again whether to cancel it. A finger still down at
// the end is lifted.
//
// The thread that sends is a real-time one, as an audio thread is, and waits for each moment with mach_wait_until, so
// that it wakes when an event is due on a busy Mac and not up to 20 ms after. UIKit hands the app one touch a frame,
// and two moves that arrive in one frame reach it as one, so that a slider, which takes its speed from the last moves,
// ended 0.011 further in a replay whose moves came 0 and 14 ms late by turns (flight-uitest-6).
//
// One line of JSON per step sent goes to stdout: {"step": N, "phase", "finger", "late": MILLISECONDS}, with "hand" or
// "key" or "text" in place of "phase" for those; the first says how many services the event system has and whether the
// thread is a real-time one, which service is the touch screen and whether the device has it, and which of the
// services the steps name it has: {"services": N, "realTime": true | false, "touchScreen": "HEX", "touchScreenThere":
// true | false, "named": {"HEX": true | false}}.
#import <Foundation/Foundation.h>
#import <dlfcn.h>
#import <mach/mach.h>
#import <mach/mach_time.h>
#import <mach/thread_policy.h>
#include <time.h>

typedef void *Event;
typedef void *Client;

static void Say(NSDictionary *line) {
    NSData *data = [NSJSONSerialization dataWithJSONObject:line options:0 error:nil];
    fwrite(data.bytes, 1, data.length, stdout);
    fputc('\n', stdout);
    fflush(stdout);
}

// IOKit's HID event calls are not in the SDK's headers; they are looked up by name.
static void *Call(const char *name) {
    void *found = dlsym(RTLD_DEFAULT, name);
    if (!found) {
        Say(@{@"missing": @(name)});
        exit(3);
    }
    return found;
}

enum { kHand = 3, kRange = 1 << 0, kTouch = 1 << 1, kPosition = 1 << 2, kDisplayIntegrated = (11 << 16) | 25, kBuiltIn = 5 };

static mach_timebase_info_data_t Base;

static double Now(void) {
    return clock_gettime_nsec_np(CLOCK_UPTIME_RAW) / 1e9;
}

// A moment in seconds of CLOCK_UPTIME_RAW as mach_absolute_time's ticks, which an event's timestamp counts.
static uint64_t Ticks(double seconds) {
    return (uint64_t)(seconds * 1e9 * Base.denom / Base.numer);
}

// This thread made a real-time one: woken on time, for a millisecond of work at a time.
static BOOL RealTime(void) {
    thread_time_constraint_policy_data_t policy = {.period = 0, .computation = (uint32_t)Ticks(0.001), .constraint = (uint32_t)Ticks(0.002),
                                                   .preemptible = TRUE};
    return thread_policy_set(mach_thread_self(), THREAD_TIME_CONSTRAINT_POLICY, (thread_policy_t)&policy,
                             THREAD_TIME_CONSTRAINT_POLICY_COUNT) == KERN_SUCCESS;
}

// The hand after one step: every finger on the screen ({number: [x, y]}), and the one that changed with what changed.
static Event Hand(NSDictionary<NSNumber *, NSArray *> *on, NSNumber *changed, NSString *phase, double x, double y, uint64_t sender, uint64_t now) {
    Event (*digitizer)(CFAllocatorRef, uint64_t, uint32_t, uint32_t, uint32_t, uint32_t, uint32_t, double, double, double, double, double, Boolean, Boolean,
                       uint32_t) = Call("IOHIDEventCreateDigitizerEvent");
    Event (*finger)(CFAllocatorRef, uint64_t, uint32_t, uint32_t, uint32_t, double, double, double, double, double, Boolean, Boolean, uint32_t) =
        Call("IOHIDEventCreateDigitizerFingerEvent");
    void (*append)(Event, Event, uint32_t) = Call("IOHIDEventAppendEvent");
    void (*setInteger)(Event, uint32_t, CFIndex) = Call("IOHIDEventSetIntegerValue");
    void (*setSender)(Event, uint64_t) = Call("IOHIDEventSetSenderID");
    BOOL lifted = [phase isEqual:@"ended"] || [phase isEqual:@"cancelled"];
    uint32_t mask = [phase isEqual:@"moved"] ? kPosition : kRange | kTouch;
    BOOL touching = on.count > 0;                   // after the step
    Event hand = digitizer(kCFAllocatorDefault, now, kHand, 0, 0, mask, 0, x, y, 0, 0, 0, touching, touching, 0);
    setInteger(hand, kDisplayIntegrated, 1);
    setInteger(hand, kBuiltIn, 1);
    setSender(hand, sender);
    NSMutableDictionary<NSNumber *, NSArray *> *all = [on mutableCopy];
    if (lifted) all[changed] = @[@(x), @(y)];
    for (NSNumber *number in [all.allKeys sortedArrayUsingSelector:@selector(compare:)]) {
        BOOL this = [number isEqual:changed], down = !(this && lifted);
        uint32_t index = number.unsignedIntValue;
        Event tip = finger(kCFAllocatorDefault, now, index, index + 1, this ? mask : 0, [all[number][0] doubleValue], [all[number][1] doubleValue], 0,
                           down ? 1 : 0, 0, down, down, 0);
        setInteger(tip, kDisplayIntegrated, 1);
        append(hand, tip, 0);
        CFRelease(tip);
    }
    return hand;
}

// The event system's services now, by the id that an event's sender names; empty if they cannot be listed.
static NSSet<NSNumber *> *Present(Client client) {
    CFArrayRef (*copyServices)(Client) = Call("IOHIDEventSystemClientCopyServices");
    CFTypeRef (*idOf)(void *) = Call("IOHIDServiceClientGetRegistryID");
    NSMutableSet<NSNumber *> *found = [NSMutableSet set];
    for (id service in CFBridgingRelease(copyServices(client)) ?: @[]) {
        id registry = (__bridge id)idOf((__bridge void *)service);
        if ([registry isKindOfClass:NSNumber.class]) [found addObject:@([registry unsignedLongLongValue])];
    }
    return found;
}

// The main display's touch screen, which the compositor takes a finger's touches from. In a device whose HID is the
// Simulator's own it is ACEFADE00000007, built in and display-integrated (flightwatch-probe-2). A device that Xcode
// 27.2's DeviceHub attaches to, every booted one while it is open, has HID of CoreDevice's in its place: a "CoreDevice
// touchscreen" on each display, with a number of each boot, and no ACEFADE00000007, so that a hand from that number
// reached nothing, nor one from ACEFADE00000008, a digitizer on the resizable display. One from the touch screen whose
// displayUUID is QuartzCore's main display's uniqueId reached the app (hid-taps-1, hid-services-2). Once DeviceHub
// quits, such a device has neither until it boots again, which the first line says (touchScreenThere).
static uint64_t TouchScreen(Client client, NSSet<NSNumber *> *present) {
    const uint64_t simulators = 0xACEFADE00000007ULL;
    if ([present containsObject:@(simulators)]) return simulators;
    CFArrayRef (*copyServices)(Client) = Call("IOHIDEventSystemClientCopyServices");
    CFTypeRef (*idOf)(void *) = Call("IOHIDServiceClientGetRegistryID");
    CFTypeRef (*property)(void *, CFStringRef) = Call("IOHIDServiceClientCopyProperty");
    NSString *main = [[[NSClassFromString(@"CADisplay") valueForKey:@"mainDisplay"] valueForKey:@"uniqueId"] description];
    uint64_t found = simulators;
    BOOL builtIn = NO;
    for (id service in CFBridgingRelease(copyServices(client)) ?: @[]) {
        void *each = (__bridge void *)service;
        id page = CFBridgingRelease(property(each, CFSTR("PrimaryUsagePage"))), usage = CFBridgingRelease(property(each, CFSTR("PrimaryUsage")));
        id display = CFBridgingRelease(property(each, CFSTR("displayUUID"))), inside = CFBridgingRelease(property(each, CFSTR("Built-In")));
        id registry = (__bridge id)idOf(each);
        if (![page isKindOfClass:NSNumber.class] || [page intValue] != 13 || ![usage isKindOfClass:NSNumber.class] || [usage intValue] != 4
            || !main || ![[display description] isEqual:main] || ![registry isKindOfClass:NSNumber.class])
            continue;
        if (found == simulators || (!builtIn && [inside boolValue])) {
            found = [registry unsignedLongLongValue];
            builtIn = [inside boolValue];
        }
    }
    return found;
}

// A hand as flightwatch.m wrote it down, from its own service if that is there (PRESENT), else from SENDER.
static Event Recorded(NSDictionary *step, uint64_t sender, NSSet<NSNumber *> *present, uint64_t now) {
    Event (*digitizer)(CFAllocatorRef, uint64_t, uint32_t, uint32_t, uint32_t, uint32_t, uint32_t, double, double, double, double, double, Boolean, Boolean,
                       uint32_t) = Call("IOHIDEventCreateDigitizerEvent");
    Event (*finger)(CFAllocatorRef, uint64_t, uint32_t, uint32_t, uint32_t, double, double, double, double, double, Boolean, Boolean, uint32_t) =
        Call("IOHIDEventCreateDigitizerFingerEvent");
    void (*append)(Event, Event, uint32_t) = Call("IOHIDEventAppendEvent");
    void (*setInteger)(Event, uint32_t, CFIndex) = Call("IOHIDEventSetIntegerValue");
    void (*setSender)(Event, uint64_t) = Call("IOHIDEventSetSenderID");
    Event hand = digitizer(kCFAllocatorDefault, now, kHand, 0, 0, [step[@"mask"] unsignedIntValue], 0, [step[@"x"] doubleValue], [step[@"y"] doubleValue],
                           0, 0, 0, [step[@"range"] boolValue], [step[@"touch"] boolValue], 0);
    setInteger(hand, kDisplayIntegrated, 1);
    setInteger(hand, kBuiltIn, 1);
    uint64_t from = [step[@"sender"] isKindOfClass:NSString.class] ? strtoull([step[@"sender"] UTF8String], NULL, 16) : sender;
    setSender(hand, present.count && ![present containsObject:@(from)] ? sender : from);
    for (NSDictionary *each in step[@"hand"]) {
        if (![each isKindOfClass:NSDictionary.class]) continue;
        BOOL down = [each[@"touch"] boolValue];
        Event tip = finger(kCFAllocatorDefault, now, [each[@"finger"] unsignedIntValue], [each[@"identity"] unsignedIntValue], [each[@"mask"] unsignedIntValue],
                           [each[@"x"] doubleValue], [each[@"y"] doubleValue], 0, down ? 1 : 0, 0, [each[@"range"] boolValue], down, 0);
        setInteger(tip, kDisplayIntegrated, 1);
        append(hand, tip, 0);
        CFRelease(tip);
    }
    return hand;
}

// Text as XCTest types it: a Unicode event of the step's bytes in its encoding, from the step's service if that is there.
static Event Text(NSDictionary *step, NSSet<NSNumber *> *present, uint64_t now) {
    Event (*unicode)(CFAllocatorRef, uint64_t, const uint8_t *, uint32_t, uint32_t, double, uint32_t) = Call("IOHIDEventCreateUnicodeEventWithQuality");
    void (*setSender)(Event, uint64_t) = Call("IOHIDEventSetSenderID");
    NSData *bytes = [[NSData alloc] initWithBase64EncodedString:step[@"payload"] options:0] ?: [NSData data];
    Event text = unicode(kCFAllocatorDefault, now, bytes.bytes, (uint32_t)bytes.length, [step[@"encoding"] unsignedIntValue],
                         [step[@"quality"] doubleValue], 0);
    uint64_t from = [step[@"sender"] isKindOfClass:NSString.class] ? strtoull([step[@"sender"] UTF8String], NULL, 16) : 0;
    if (from && [present containsObject:@(from)]) setSender(text, from);
    return text;
}

// A key down or up, from the service that the step names.
static Event Key(NSDictionary *step, uint64_t now) {
    Event (*keyboard)(CFAllocatorRef, uint64_t, uint32_t, uint32_t, Boolean, uint32_t) = Call("IOHIDEventCreateKeyboardEvent");
    void (*setSender)(Event, uint64_t) = Call("IOHIDEventSetSenderID");
    Event key = keyboard(kCFAllocatorDefault, now, step[@"page"] ? [step[@"page"] unsignedIntValue] : 7, [step[@"key"] unsignedIntValue],
                         [step[@"down"] boolValue], 0);
    if ([step[@"sender"] isKindOfClass:NSString.class]) setSender(key, strtoull([step[@"sender"] UTF8String], NULL, 16));
    return key;
}

int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc < 3) {
            fprintf(stderr, "usage: flightplay STEPS START [SENDER]   START in seconds of CLOCK_UPTIME_RAW\n");
            return 2;
        }
        NSData *data = [NSData dataWithContentsOfFile:@(argv[1])];
        NSArray *steps = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:NULL] : nil;
        if (![steps isKindOfClass:NSArray.class]) {
            Say(@{@"error": @"the steps could not be read"});
            return 2;
        }
        double start = atof(argv[2]);
        mach_timebase_info(&Base);
        dlopen("/System/Library/Frameworks/IOKit.framework/IOKit", RTLD_NOW);
        Client (*create)(CFAllocatorRef) = Call("IOHIDEventSystemClientCreate");
        void (*dispatch)(Client, Event) = Call("IOHIDEventSystemClientDispatchEvent");
        Client client = create(kCFAllocatorDefault);
        if (!client) {
            Say(@{@"error": @"no connection to the compositor's HID event system"});
            return 1;
        }
        NSSet<NSNumber *> *present = Present(client);
        uint64_t sender = argc > 3 ? strtoull(argv[3], NULL, 16) : TouchScreen(client, present);
        NSMutableDictionary<NSString *, NSNumber *> *named = [NSMutableDictionary dictionary];
        for (NSDictionary *step in steps)
            if ([step isKindOfClass:NSDictionary.class] && [step[@"sender"] isKindOfClass:NSString.class])
                named[step[@"sender"]] = @([present containsObject:@(strtoull([step[@"sender"] UTF8String], NULL, 16))]);
        Say(@{@"services": @(present.count), @"realTime": @(RealTime()), @"touchScreen": [NSString stringWithFormat:@"%llX", sender],
              @"touchScreenThere": @([present containsObject:@(sender)]), @"named": named});
        NSMutableDictionary<NSNumber *, NSArray *> *on = [NSMutableDictionary dictionary];
        NSUInteger index = 0, sent = 0;
        NSDictionary *first = [steps.firstObject isKindOfClass:NSDictionary.class] ? steps.firstObject : nil;
        double late = first ? Now() - (start + [first[@"at"] doubleValue]) : 0;
        if (late > 0) {
            start += late;
            Say(@{@"shifted": @(round(late * 1000))});
        }
        for (NSDictionary *step in steps) {
            index++;
            if (![step isKindOfClass:NSDictionary.class]) continue;
            double due = start + [step[@"at"] doubleValue];
            if (due > Now()) mach_wait_until(Ticks(due));
            if ([step[@"hand"] isKindOfClass:NSArray.class]) {
                Event hand = Recorded(step, sender, present, Ticks(due));
                dispatch(client, hand);
                CFRelease(hand);
                [on removeAllObjects];
                for (NSDictionary *each in step[@"hand"])
                    if ([each isKindOfClass:NSDictionary.class] && [each[@"touch"] boolValue] && [each[@"finger"] isKindOfClass:NSNumber.class])
                        on[each[@"finger"]] = @[each[@"x"] ?: @0, each[@"y"] ?: @0];
                sent++;
                Say(@{@"step": @(index), @"hand": @([step[@"hand"] count]), @"late": @(round(MAX(0, Now() - due) * 1000))});
                continue;
            }
            if ([step[@"payload"] isKindOfClass:NSString.class]) {
                Event text = Text(step, present, Ticks(due));
                dispatch(client, text);
                CFRelease(text);
                sent++;
                Say(@{@"step": @(index), @"text": step[@"text"] ?: @"", @"late": @(round(MAX(0, Now() - due) * 1000))});
                continue;
            }
            if ([step[@"key"] isKindOfClass:NSNumber.class]) {
                Event key = Key(step, Ticks(due));
                dispatch(client, key);
                CFRelease(key);
                sent++;
                Say(@{@"step": @(index), @"key": step[@"key"], @"down": @([step[@"down"] boolValue]), @"late": @(round(MAX(0, Now() - due) * 1000))});
                continue;
            }
            NSString *phase = step[@"phase"];
            NSNumber *number = step[@"finger"];
            if (![phase isKindOfClass:NSString.class] || ![number isKindOfClass:NSNumber.class]) continue;
            double x = [step[@"x"] doubleValue], y = [step[@"y"] doubleValue];
            BOOL lifted = [phase isEqual:@"ended"] || [phase isEqual:@"cancelled"];
            if (lifted && !on[number]) continue;     // a finger that never came down here
            if (lifted) [on removeObjectForKey:number];
            else on[number] = @[@(x), @(y)];
            Event hand = Hand(on, number, phase, x, y, sender, Ticks(due));
            dispatch(client, hand);
            CFRelease(hand);
            sent++;
            Say(@{@"step": @(index), @"phase": phase, @"finger": number, @"late": @(round(MAX(0, Now() - due) * 1000))});
        }
        for (NSNumber *number in on.allKeys.copy) {
            NSArray *at = on[number];
            [on removeObjectForKey:number];
            Event hand = Hand(on, number, @"ended", [at[0] doubleValue], [at[1] doubleValue], sender, mach_absolute_time());
            dispatch(client, hand);
            CFRelease(hand);
            Say(@{@"lifted": number, @"why": @"still down at the end"});
        }
        // The events leave on the client's connection; give them the time to.
        [[NSRunLoop currentRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.5]];
        Say(@{@"sent": @(sent), @"of": @(steps.count)});
    }
    return 0;
}
