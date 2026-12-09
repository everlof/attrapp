// attrapp's flight recorder in an app in a Simulator (TODO T55): the touches the app is given, written down while a
// flight is recorded or played, so that the session can be sent into a new installation as it was. Put into every app
// that an attrapp device opens by `attrapp flight DEVICE record` (the device's folder of libraries), or into one with
// DYLD_INSERT_LIBRARIES.
//
// What is a flight and what is not is the device's file Library/attrapp/flight/flight.json, read again whenever it
// changes (one stat a touch): {"id": "…", "kind": "recording" | "playing", "app": BUNDLE}. While it names this app, each
// touch that UIApplication is sent becomes a line in Library/attrapp/flight/touches.ndjson beside it:
//   {"flight", "kind", "pid", "uptime", "phase", "finger", "x", "y", "points", "target"}
// x and y from 0 to 1 from the top left of the screen as the hardware has it (the screen's fixed coordinate space),
// which is where a finger lands on the device's digitizer; "points" the same in points; "target", with a touch's
// beginning only, the view it began on: its class, and the nearest accessibility identifier and the nearest label on
// the way up from it, since a touch often begins on a control's inner view (a button's label, a switch's knob).
// "uptime" is the touch's own time, the Mac's monotonic clock, which a clock moved by
// attrapp-clock.m leaves alone. A line {"event": "active"} is written whenever the app becomes active, and the first
// such line of a flight is the moment its touches are timed from. It holds the arguments the process was started with,
// which a replay opens the app with again where Xcode's launch for a UI test opened it (flight_device.py, by_xcode).
//
// How the app ended, when a fault ends it while a flight is held: {"event": "ended", "uptime", "signal": N} for a
// signal that ends it, a Swift runtime's trap (SIGTRAP) and an access to nowhere (SIGSEGV, SIGBUS) among them, and
// {"event": "ended", "uptime", "exception", "reason"} for an exception nobody caught, whose abort then writes nothing
// more. The signal's line is written with write(2) alone. The app's other threads then have a quarter of a second
// (Grace), in which CFNetwork writes its record of a load that was just over, the one whose answer set the fault off
// among them. Then the signal goes on to whoever had it before, as it came: a trap instruction happens again when the
// handler returns, and any other signal is raised again, which the kernel gives a fault's own details with. The app
// ends as it would have, and the Mac's crash report of it is the same, the exception, its place and the frames above it
// (a test of 9 December 2026, in flight.md). A thread that overflows its stack has none left for the handler, and ends
// unwritten.
//
// The screen's keyboard is here: its keys are views of the app's (UIKeyboardLayoutStar), so the app is given their
// touches (flight-run-9). Not here: a touch that the system takes before the app gets it (the home gesture), a touch on
// a question of the system's, which is another process's, the pencil's and the mouse's extras, and keys on a hardware
// keyboard. The watcher (flightwatch.m) writes down what the device is given, these among it.
#import <UIKit/UIKit.h>
#import <mach/mach_time.h>
#import <objc/runtime.h>
#include <fcntl.h>
#include <signal.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

static NSString *Folder(void) {
    static NSString *folder;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        const char *named = getenv("ATTRAPP_FLIGHT"), *device = getenv("SIMULATOR_SHARED_RESOURCES_DIRECTORY");
        if (named && *named) folder = @(named);
        else if (device && *device) folder = [@(device) stringByAppendingPathComponent:@"Library/attrapp/flight"];
    });
    return folder;
}

static dispatch_queue_t Queue(void) {
    static dispatch_queue_t queue;
    static dispatch_once_t once;
    dispatch_once(&once, ^{ queue = dispatch_queue_create("attrapp.flight", DISPATCH_QUEUE_SERIAL); });
    return queue;
}

// What the signal handler writes with, kept ready: the file, the flight's state file, the flight and its kind, and
// seconds a tick.
static char EndPath[PATH_MAX], EndState[PATH_MAX], EndFlight[160], EndKind[16];
static double EndTick;

// The flight that names this app now, or nil. The file is read again when its identity has changed.
static NSDictionary *Flight(void) {
    static NSDictionary *flight;
    static struct stat seen;
    static BOOL said;
    NSString *folder = Folder();
    if (!folder) return nil;
    struct stat now;
    if (stat([folder stringByAppendingPathComponent:@"flight.json"].fileSystemRepresentation, &now)) {
        flight = nil;
        memset(&seen, 0, sizeof seen);
        return nil;
    }
    if (now.st_ino == seen.st_ino && now.st_mtimespec.tv_sec == seen.st_mtimespec.tv_sec && now.st_mtimespec.tv_nsec == seen.st_mtimespec.tv_nsec &&
        now.st_size == seen.st_size)
        return flight;
    seen = now;
    NSData *data = [NSData dataWithContentsOfFile:[folder stringByAppendingPathComponent:@"flight.json"]];
    id read = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:NULL] : nil;
    NSString *app = [read isKindOfClass:NSDictionary.class] ? read[@"app"] : nil, *bundle = NSBundle.mainBundle.bundleIdentifier;
    BOOL ours = [read isKindOfClass:NSDictionary.class] && [read[@"id"] isKindOfClass:NSString.class] &&
                (![app isKindOfClass:NSString.class] || [app isEqual:bundle]);
    flight = ours ? read : nil;
    strlcpy(EndFlight, flight ? [flight[@"id"] UTF8String] : "", sizeof EndFlight);
    strlcpy(EndKind, flight && [flight[@"kind"] isKindOfClass:NSString.class] ? [flight[@"kind"] UTF8String] : "recording", sizeof EndKind);
    if (flight && !said) {
        said = YES;
        NSLog(@"attrapp-flight: %@ %@ in %@, touches written to %@", flight[@"kind"], flight[@"id"], bundle, folder);
    }
    return flight;
}

static void Append(const char *path, const void *bytes, size_t length) {
    int file = open(path, O_WRONLY | O_APPEND | O_CREAT, 0644);
    if (file < 0) return;
    write(file, bytes, length);
    close(file);
}

// One line of touches.ndjson, written in one call to the end of the file; at once when the app is ending.
static void Write(NSMutableDictionary *line, NSDictionary *flight, BOOL now) {
    line[@"flight"] = flight[@"id"];
    line[@"kind"] = flight[@"kind"] ?: @"recording";
    line[@"pid"] = @(getpid());
    NSMutableData *whole = [[NSJSONSerialization dataWithJSONObject:line options:0 error:NULL] mutableCopy];
    if (!whole) return;
    [whole appendBytes:"\n" length:1];
    NSString *path = [Folder() stringByAppendingPathComponent:@"touches.ndjson"];
    if (now) Append(path.fileSystemRepresentation, whole.bytes, whole.length);
    else dispatch_async(Queue(), ^{ Append(path.fileSystemRepresentation, whole.bytes, whole.length); });
}

// The signals that end an app at a fault, and what each did before.
static const int Ending[] = {SIGABRT, SIGBUS, SIGFPE, SIGILL, SIGSEGV, SIGTRAP};
static struct sigaction Before[NSIG];

// How long a fault waits, while a flight is held, before it goes on. CFNetwork writes its record of a load to the log
// a moment after the load is over, on a thread of its own, and a fault that the load's answer set off can come first:
// in flight-crash-19 CFNetwork said the load had finished, and the app ended at the fault before CFNetwork wrote its
// record, which the replay was to answer from (flight-har-3). The other threads go on meanwhile.
static const struct timespec Grace = {0, 250000000};

static char *Put(char *at, const char *text) {
    while (*text) *at++ = *text++;
    return at;
}

static char *Number(char *at, unsigned long long value) {
    char digits[24];
    int count = 0;
    do digits[count++] = (char)('0' + value % 10); while ((value /= 10));
    while (count) *at++ = digits[--count];
    return at;
}

// In a signal handler: only what is safe there, a line made by hand and write(2), for a flight that is still held.
static void Signalled(int signal, siginfo_t *info, void *context) {
    struct stat state;
    if (EndFlight[0] && EndPath[0] && stat(EndState, &state) == 0) {
        char line[384], *at = line;
        unsigned long long thousandths = (unsigned long long)(mach_absolute_time() * EndTick * 1000);
        at = Put(at, "{\"event\":\"ended\",\"signal\":");
        at = Number(at, (unsigned long long)signal);
        at = Put(at, ",\"uptime\":");
        at = Number(at, thousandths / 1000);
        *at++ = '.';
        *at++ = (char)('0' + thousandths / 100 % 10);
        *at++ = (char)('0' + thousandths / 10 % 10);
        *at++ = (char)('0' + thousandths % 10);
        at = Put(at, ",\"pid\":");
        at = Number(at, (unsigned long long)getpid());
        at = Put(at, ",\"flight\":\"");
        at = Put(at, EndFlight);
        at = Put(at, "\",\"kind\":\"");
        at = Put(at, EndKind);
        at = Put(at, "\"}\n");
        Append(EndPath, line, (size_t)(at - line));
        EndFlight[0] = 0;                            // once, though the signal comes again below
        nanosleep(&Grace, NULL);
    }
    sigaction(signal, &Before[signal], NULL);
    // macOS never says SI_USER: a SIGTRAP that a process sent, abort()'s among them, names it, and a trap instruction's
    // names none. That one happens again where it happened, to the handler before, as it came. SIGSEGV, SIGBUS, SIGILL
    // and SIGFPE carry the thread's last fault however they came, so raised again they are what they were.
    if (signal == SIGTRAP && info && info->si_pid == 0) return;
    raise(signal);
}

static NSUncaughtExceptionHandler *Uncaught;

static void Thrown(NSException *exception) {
    NSDictionary *flight = Flight();
    if (flight) {
        dispatch_sync(Queue(), ^{});                 // the touches before it, written first
        Write([@{@"event": @"ended", @"uptime": @(NSProcessInfo.processInfo.systemUptime), @"exception": exception.name ?: @"",
                 @"reason": exception.reason ?: @""} mutableCopy], flight, YES);
        EndFlight[0] = 0;                            // the abort that follows is this exception's
        nanosleep(&Grace, NULL);
    }
    if (Uncaught) Uncaught(exception);
}

// Which finger a touch is, the lowest number that no other touch of the hand has, from its beginning to its end.
static NSNumber *FingerOf(UITouch *touch, BOOL ends) {
    static NSMapTable<UITouch *, NSNumber *> *fingers;
    if (!fingers) fingers = [NSMapTable weakToStrongObjectsMapTable];
    NSNumber *finger = [fingers objectForKey:touch];
    if (!finger) {
        NSSet *taken = [NSSet setWithArray:fingers.objectEnumerator.allObjects];
        NSInteger free = 1;
        while ([taken containsObject:@(free)]) free++;
        finger = @(free);
        [fingers setObject:finger forKey:touch];
    }
    if (ends) [fingers removeObjectForKey:touch];
    return finger;
}

// What a touch began on: the view's class, and the nearest accessibility identifier and the nearest label on the way
// up from it, with the class of the view that has the identifier when that is another.
static NSDictionary *Target(UIView *view) {
    if (!view) return @{};
    NSMutableDictionary *target = [@{@"class": NSStringFromClass(view.class)} mutableCopy];
    for (UIView *each = view; each && !(target[@"identifier"] && target[@"label"]); each = each.superview) {
        if (!target[@"identifier"] && each.accessibilityIdentifier.length) {
            target[@"identifier"] = each.accessibilityIdentifier;
            if (each != view) target[@"identified"] = NSStringFromClass(each.class);
        }
        if (!target[@"label"] && each.isAccessibilityElement && each.accessibilityLabel.length) target[@"label"] = each.accessibilityLabel;
    }
    return target;
}

static void Note(UIEvent *event) {
    NSDictionary *flight = Flight();
    if (!flight) return;
    for (UITouch *touch in event.allTouches) {
        NSString *phase = @{@(UITouchPhaseBegan): @"began", @(UITouchPhaseMoved): @"moved", @(UITouchPhaseEnded): @"ended",
                            @(UITouchPhaseCancelled): @"cancelled"}[@(touch.phase)];
        UIWindow *window = touch.window;
        UIScreen *screen = window.windowScene.screen;
        if (!phase || !window || !screen) continue;
        id<UICoordinateSpace> fixed = screen.fixedCoordinateSpace;
        CGPoint at = [window convertPoint:[touch locationInView:nil] toCoordinateSpace:fixed];
        CGSize size = fixed.bounds.size;
        if (size.width <= 0 || size.height <= 0) continue;
        NSMutableDictionary *line = [@{@"uptime": @(touch.timestamp), @"phase": phase,
                                       @"finger": FingerOf(touch, touch.phase == UITouchPhaseEnded || touch.phase == UITouchPhaseCancelled),
                                       @"x": @(round(at.x / size.width * 1e5) / 1e5), @"y": @(round(at.y / size.height * 1e5) / 1e5),
                                       @"points": @[@(round(at.x * 10) / 10), @(round(at.y * 10) / 10)]} mutableCopy];
        if (touch.phase == UITouchPhaseBegan) line[@"target"] = Target(touch.view);
        Write(line, flight, NO);
    }
}

static IMP Sent;

static void SendEvent(UIApplication *self, SEL _cmd, UIEvent *event) {
    if (event.type == UIEventTypeTouches) Note(event);
    ((void (*)(id, SEL, UIEvent *))Sent)(self, _cmd, event);
}

__attribute__((constructor)) static void TakeTheTouches(void) {
    Method method = class_getInstanceMethod(UIApplication.class, @selector(sendEvent:));
    if (!method) {
        NSLog(@"attrapp-flight: UIApplication has no sendEvent:, so no touch is written down");
        return;
    }
    Sent = method_setImplementation(method, (IMP)SendEvent);
    [NSNotificationCenter.defaultCenter addObserverForName:UIApplicationDidBecomeActiveNotification object:nil queue:nil
                                                usingBlock:^(NSNotification *note) {
        NSDictionary *flight = Flight();
        if (!flight) return;
        UIScreen *screen = nil;
        for (UIScene *scene in UIApplication.sharedApplication.connectedScenes)
            if ([scene isKindOfClass:UIWindowScene.class]) screen = ((UIWindowScene *)scene).screen;
        CGSize size = screen.fixedCoordinateSpace.bounds.size;
        NSArray<NSString *> *arguments = NSProcessInfo.processInfo.arguments;
        Write([@{@"event": @"active", @"uptime": @(NSProcessInfo.processInfo.systemUptime), @"bundle": NSBundle.mainBundle.bundleIdentifier ?: @"",
                 @"screen": @[@(size.width), @(size.height), @(screen.scale)],
                 @"arguments": arguments.count > 1 ? [arguments subarrayWithRange:NSMakeRange(1, arguments.count - 1)] : @[]} mutableCopy], flight, NO);
    }];
    mach_timebase_info_data_t base;
    mach_timebase_info(&base);
    EndTick = (double)base.numer / base.denom / 1e9;
    if (Folder()) {
        strlcpy(EndPath, [Folder() stringByAppendingPathComponent:@"touches.ndjson"].fileSystemRepresentation, sizeof EndPath);
        strlcpy(EndState, [Folder() stringByAppendingPathComponent:@"flight.json"].fileSystemRepresentation, sizeof EndState);
    }
    // An app opened again while its flight is held talks to the flight's Bluetooth host, the proxy that writes down what
    // is said or the player that answers from a flight, as its first opening was told to with ATTRAPP_BLUETOOTH: the
    // home screen would give it the device's own (flight_device.py, "bluetooth" in the held flight). attrapp's Bluetooth
    // library reads the variable when the app makes its first central, after this.
    NSDictionary *flight = Flight();
    id via = [flight[@"bluetooth"] isKindOfClass:NSDictionary.class] ? flight[@"bluetooth"][@"via"] : nil;
    if ([via isKindOfClass:NSString.class] && [via length]) setenv("ATTRAPP_BLUETOOTH", [via UTF8String], 1);
    struct sigaction mine = {.sa_sigaction = Signalled, .sa_flags = SA_SIGINFO};
    sigemptyset(&mine.sa_mask);
    for (size_t index = 0; index < sizeof Ending / sizeof *Ending; index++) sigaction(Ending[index], &mine, &Before[Ending[index]]);
    Uncaught = NSGetUncaughtExceptionHandler();
    NSSetUncaughtExceptionHandler(Thrown);
}
