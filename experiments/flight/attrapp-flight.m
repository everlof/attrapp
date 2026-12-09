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
// such line of a flight is the moment its touches are timed from.
//
// The screen's keyboard is here: its keys are views of the app's (UIKeyboardLayoutStar), so the app is given their
// touches (flight-run-9). Not here: a touch that the system takes before the app gets it (the home gesture), a touch on
// a question of the system's, which is another process's, the pencil's and the mouse's extras, and keys on a hardware
// keyboard. The watcher (flightwatch.m) writes down what the device is given, these among it.
#import <UIKit/UIKit.h>
#import <objc/runtime.h>
#include <fcntl.h>
#include <sys/stat.h>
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
    if (flight && !said) {
        said = YES;
        NSLog(@"attrapp-flight: %@ %@ in %@, touches written to %@", flight[@"kind"], flight[@"id"], bundle, folder);
    }
    return flight;
}

// One line of touches.ndjson, written in one call to the end of the file.
static void Write(NSMutableDictionary *line, NSDictionary *flight) {
    line[@"flight"] = flight[@"id"];
    line[@"kind"] = flight[@"kind"] ?: @"recording";
    line[@"pid"] = @(getpid());
    NSData *data = [NSJSONSerialization dataWithJSONObject:line options:0 error:NULL];
    if (!data) return;
    NSString *path = [Folder() stringByAppendingPathComponent:@"touches.ndjson"];
    dispatch_async(Queue(), ^{
        int file = open(path.fileSystemRepresentation, O_WRONLY | O_APPEND | O_CREAT, 0644);
        if (file < 0) return;
        NSMutableData *whole = [data mutableCopy];
        [whole appendBytes:"\n" length:1];
        write(file, whole.bytes, whole.length);
        close(file);
    });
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
        Write(line, flight);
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
        Write([@{@"event": @"active", @"uptime": @(NSProcessInfo.processInfo.systemUptime), @"bundle": NSBundle.mainBundle.bundleIdentifier ?: @"",
                 @"screen": @[@(size.width), @(size.height), @(screen.scale)]} mutableCopy], flight);
    }];
}
