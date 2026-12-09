// Sends a tap to the screen of the device it runs in (empty_device.py tap builds it and starts it there).
//
//   hidtap X Y [SENDER]     X and Y from 0 to 1, from the top left of the screen
//
// A finger on a Simulator's screen reaches the compositor as a digitizer event from one of its HID services;
// the built-in touch screen's is ACEFADE00000007 (backboardd logs "digitizer attached (sender …)" at boot), or, in a
// device whose HID is CoreDevice's, the touch screen on the main display (TouchScreen).
// This makes the same kind of event and dispatches it into the compositor's HID event system as a client,
// which takes the entitlement com.apple.private.hid.client.event-dispatch. From there on it is the
// compositor's own path: it finds what is under the point and sends the touch to the process that owns it.
// Nothing on the Mac is involved, so it works in a device that runs no CoreSimulator or CoreDevice helper.
//
// One line of JSON per step goes to stdout.
#import <Foundation/Foundation.h>
#import <dlfcn.h>
#import <mach/mach_time.h>

typedef void *Event;
typedef void *Client;

static void Say(NSString *step, id detail) {
    NSData *data = [NSJSONSerialization dataWithJSONObject:@{@"step": step, @"detail": detail ?: @""} options:0 error:nil];
    fwrite(data.bytes, 1, data.length, stdout);
    fputc('\n', stdout);
    fflush(stdout);
}

// IOKit's HID event calls are not in the SDK's headers; they are looked up by name.
static void *Call(const char *name) {
    void *found = dlsym(RTLD_DEFAULT, name);
    if (!found) { Say(@"missing", @(name)); exit(3); }
    return found;
}

enum { kHand = 3, kRange = 1 << 0, kTouch = 1 << 1, kDisplayIntegrated = (11 << 16) | 25, kBuiltIn = 5 };

// A hand with one finger at (x, y), down or lifted: the shape a touch screen reports.
static Event Finger(double x, double y, BOOL down, uint64_t sender) {
    Event (*digitizer)(CFAllocatorRef, uint64_t, uint32_t, uint32_t, uint32_t, uint32_t, uint32_t, double, double, double, double, double, Boolean, Boolean, uint32_t) = Call("IOHIDEventCreateDigitizerEvent");
    Event (*finger)(CFAllocatorRef, uint64_t, uint32_t, uint32_t, uint32_t, double, double, double, double, double, Boolean, Boolean, uint32_t) = Call("IOHIDEventCreateDigitizerFingerEvent");
    void (*append)(Event, Event, uint32_t) = Call("IOHIDEventAppendEvent");
    void (*setInteger)(Event, uint32_t, CFIndex) = Call("IOHIDEventSetIntegerValue");
    void (*setSender)(Event, uint64_t) = Call("IOHIDEventSetSenderID");
    uint64_t now = mach_absolute_time();
    Event hand = digitizer(kCFAllocatorDefault, now, kHand, 0, 0, kRange | kTouch, 0, x, y, 0, 0, 0, down, down, 0);
    setInteger(hand, kDisplayIntegrated, 1);
    setInteger(hand, kBuiltIn, 1);
    setSender(hand, sender);
    Event tip = finger(kCFAllocatorDefault, now, 1, 2, kRange | kTouch, x, y, 0, down ? 1 : 0, 0, down, down, 0);
    setInteger(tip, kDisplayIntegrated, 1);
    append(hand, tip, 0);
    CFRelease(tip);
    return hand;
}

// The main display's touch screen, which the compositor takes a finger's touches from: ACEFADE00000007 where the
// device's HID is the Simulator's own. A device booted while Xcode 27.2's DeviceHub is open has CoreDevice's in its
// place, a "CoreDevice touchscreen" on each display with a number of each boot, and a tap from ACEFADE00000007 reaches
// nothing there; one from the touch screen whose displayUUID is QuartzCore's main display's uniqueId does
// (hidtap-check-2; flight/flightplay.m, TouchScreen, has what was found). TODO T73 has the rest of DeviceHub.
static uint64_t TouchScreen(Client client) {
    const uint64_t simulators = 0xACEFADE00000007ULL;
    CFArrayRef (*copyServices)(Client) = Call("IOHIDEventSystemClientCopyServices");
    CFTypeRef (*idOf)(void *) = Call("IOHIDServiceClientGetRegistryID");
    CFTypeRef (*property)(void *, CFStringRef) = Call("IOHIDServiceClientCopyProperty");
    dlopen("/System/Library/Frameworks/QuartzCore.framework/QuartzCore", RTLD_NOW);
    NSString *main = [[[NSClassFromString(@"CADisplay") valueForKey:@"mainDisplay"] valueForKey:@"uniqueId"] description];
    uint64_t found = 0;
    BOOL builtIn = NO;
    for (id service in CFBridgingRelease(copyServices(client)) ?: @[]) {
        void *each = (__bridge void *)service;
        id registry = (__bridge id)idOf(each);
        if (![registry isKindOfClass:NSNumber.class]) continue;
        if ([registry unsignedLongLongValue] == simulators) return simulators;
        id page = CFBridgingRelease(property(each, CFSTR("PrimaryUsagePage"))), usage = CFBridgingRelease(property(each, CFSTR("PrimaryUsage")));
        id display = CFBridgingRelease(property(each, CFSTR("displayUUID"))), inside = CFBridgingRelease(property(each, CFSTR("Built-In")));
        if (![page isKindOfClass:NSNumber.class] || [page intValue] != 13 || ![usage isKindOfClass:NSNumber.class] || [usage intValue] != 4
            || !main || ![[display description] isEqual:main])
            continue;
        if (!found || (!builtIn && [inside boolValue])) {
            found = [registry unsignedLongLongValue];
            builtIn = [inside boolValue];
        }
    }
    return found ?: simulators;
}

int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc < 3) { fprintf(stderr, "usage: hidtap X Y [SENDER]   X and Y from 0 to 1\n"); return 2; }
        double x = atof(argv[1]), y = atof(argv[2]);
        dlopen("/System/Library/Frameworks/IOKit.framework/IOKit", RTLD_NOW);
        Client (*create)(CFAllocatorRef) = Call("IOHIDEventSystemClientCreate");
        void (*dispatch)(Client, Event) = Call("IOHIDEventSystemClientDispatchEvent");
        Client client = create(kCFAllocatorDefault);
        Say(@"client", client ? @"connected to the compositor's HID event system" : @"none");
        if (!client) return 1;
        uint64_t sender = argc > 3 ? strtoull(argv[3], NULL, 16) : TouchScreen(client);
        Event down = Finger(x, y, YES, sender);
        dispatch(client, down);
        Say(@"down", @{@"x": @(x), @"y": @(y), @"sender": [NSString stringWithFormat:@"%llX", sender]});
        [NSThread sleepForTimeInterval:0.08];
        Event up = Finger(x, y, NO, sender);
        dispatch(client, up);
        Say(@"up", @"");
        CFRelease(down);
        CFRelease(up);
        // The events leave on the client's connection; give them the time to.
        [[NSRunLoop currentRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.5]];
    }
    return 0;
}
