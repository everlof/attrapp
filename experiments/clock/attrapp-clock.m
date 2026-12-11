// attrapp's clock for an app in a Simulator (TODO T51). Put into an app with DYLD_INSERT_LIBRARIES, it moves the
// app's wall clock, lets it run faster or slower, and sets its time zone, from what is set in the device. The
// monotonic clocks that timers, animations and `ContinuousClock` go by are left alone.
//
// Where "now" comes from, read in the runtime's code (iOS 27.2) with experiments/audit/disassemble.py:
//   - Swift's `Date()` and `Date.now`, `-[NSDate init]`, `+[NSDate date]`, `+[NSDate timeIntervalSinceReferenceDate]`
//     and `CFAbsoluteTimeGetCurrent` all call `clock_gettime(CLOCK_REALTIME)` in libsystem_c, from Foundation or
//     CoreFoundation, so through a stub that interposing reaches.
//   - libsystem_c's `clock_gettime(CLOCK_REALTIME)`, `clock_gettime_nsec_np(CLOCK_REALTIME)` and `time()` call its own
//     `gettimeofday` directly, inside the image, where interposing does not reach; `gettimeofday` asks the kernel's
//     page (`__commpage_gettimeofday` in libsystem_kernel). So each of the four is replaced for callers in other
//     images: `clock_gettime`, `gettimeofday`, `time` and `clock_gettime_nsec_np`, each for CLOCK_REALTIME only.
//   - `__commpage_gettimeofday` alone would move all four with one replacement, but libsystem_c's CLOCK_MONOTONIC is
//     that wall clock less the boot time (`_mach_boottime_usec` calls `gettimeofday`), so it would move too.
//   - Swift's `ContinuousClock` and `SuspendingClock` are `clock_gettime(CLOCK_MONOTONIC_RAW)` and
//     `clock_gettime(CLOCK_UPTIME_RAW)` (`swift_get_time` in libswift_Concurrency), and `ProcessInfo.systemUptime`,
//     `CACurrentMediaTime` and `DispatchTime` are mach time: none of them is changed.
//   - libdispatch reads the wall clock for its wall-clock timers with `clock_gettime_nsec_np(CLOCK_REALTIME)` and hands
//     the kernel an absolute deadline on the kernel's own clock. So libdispatch is given the real clock, and
//     `dispatch_walltime`, which turns a wall-clock time into such a deadline, is given the moved one and turns it back.
//     CoreFoundation's midnight timer, behind NSCalendarDayChangedNotification, is armed through it.
//   - `pthread_cond_timedwait` compares its deadline with the kernel's clock (`__gettimeofday`), so a deadline on the
//     moved clock (`NSCondition.wait(until:)`) is turned back the same way.
//
// The state is kept in the device: the file Library/attrapp/clock.json in the device's data folder (the folder that
// SIMULATOR_SHARED_RESOURCES_DIRECTORY names to every process of the device), which experiments/clock_device.py writes
// and the library reads at start and again each time dev.attrapp.clock is posted in the device:
//   {"device": {"offset": SECONDS, "anchor": UNIX SECONDS, "rate": 1.0, "zone": "Europe/Stockholm"}, "apps": {BUNDLE: {…}}}
// "device" is for every app with the library, an entry under "apps" for that app alone. The moved clock is
//   moved(real) = real + offset + (rate - 1) * (real - anchor)
// It is not kept in notify states, as the battery's is: notifyd keeps a name's state only while some process has the
// name registered (measured, clock-explore-1: a state set with notifyutil was 0 for the next notifyutil, and kept while
// a third waited on the name). Apple's names are held by its daemons and frameworks; these would be held by nobody
// until an app with the library runs, so a clock set before the app starts would be lost. A file in the device's own
// folder stays across the app's launches and the device's boots, as a phone's own clock setting does, holds a time
// zone's name of any length, and goes when the device is erased.
//
// The time zone is given where Foundation and the C library look first, in the process's TZ (Foundation's
// `TimeZoneCache.State.findCurrentTimeZone()` reads TZFILE, then TZ, then the link /etc/localtime, which in a Simulator
// is the Mac's). For apps that start later, clock_device.py also sets TZ in the device's launchd, which gives it to
// every process launched afterwards with no library at all (measured). Nothing else is answered: after the state,
// clock_device.py posts the device's own Darwin notifications, com.apple.system.clock_set, com.apple.system.timezone and
// SignificantTimeChangeNotification, and CoreFoundation and UIKit post NSSystemClockDidChangeNotification,
// NSSystemTimeZoneDidChangeNotification, NSCalendarDayChangedNotification and
// UIApplicationSignificantTimeChangeNotification themselves (measured: each Darwin name brought its own notification).
// It posts them a moment after the state, so that the library has the new state before the frameworks read the clock.
//
// On a phone SpringBoard posts SignificantTimeChangeNotification at midnight and when summer time begins or ends. For
// a clock moved here nobody would, so the library calls UIKit's own handler for it, in this app only, at the moved
// clock's midnight and the time zone's transitions: the time zone reset, UIKit's private notification, then
// `-[UIApplication significantTimeChange]`, which tells the delegate and posts the public notification.
//
// ATTRAPP_CLOCK_FUNCTIONS in the app's environment names the replacements that answer (default all; `none` for none),
// to show which reader each one moves.
#import <Foundation/Foundation.h>
#import <objc/message.h>
#include <dispatch/dispatch.h>
#include <dlfcn.h>
#include <mach-o/getsect.h>
#include <notify.h>
#include <os/lock.h>
#include <pthread.h>
#include <sys/time.h>
#include <time.h>

#define NSEC 1000000000LL

enum {
    ClockGettime = 1 << 0,
    Gettimeofday = 1 << 1,
    Time = 1 << 2,
    ClockGettimeNsec = 1 << 3,
    DispatchWalltime = 1 << 4,
    CondTimedwait = 1 << 5,
    All = (1 << 6) - 1,
};
static const char *FunctionNames[] = {"clock_gettime", "gettimeofday", "time", "clock_gettime_nsec_np", "dispatch_walltime",
                                      "pthread_cond_timedwait"};

typedef struct {
    BOOL moved;            // the clock is not the device's
    int64_t offset;        // nanoseconds
    int64_t anchor;        // nanoseconds since 1970, real
    int64_t rate;          // thousandths
    char zone[64];         // empty for the zone the app would have had
    BOOL perApp;
} Setting;

static Setting Now = {.rate = 1000};
static os_unfair_lock Lock = OS_UNFAIR_LOCK_INIT;
static unsigned Functions = All;
static uintptr_t DispatchStart, DispatchEnd;
static NSString *StatePath, *Bundle;
static char *OriginalZone;
static char Applied[64];
static BOOL ZoneApplied;  // whether Zone has set TZ yet: the first one is always set, as the TZ the app was opened with
                          // may be launchd's, the device's zone, which an app's own clock without a zone is not to keep
static dispatch_queue_t Queue;
static dispatch_source_t Turn;

static void Say(NSString *format, ...) NS_FORMAT_FUNCTION(1, 2);
static void Say(NSString *format, ...) {
    va_list arguments;
    va_start(arguments, format);
    NSString *text = [[NSString alloc] initWithFormat:format arguments:arguments];
    va_end(arguments);
    NSLog(@"attrapp-clock: %@", text);
}

static Setting Current(void) {
    os_unfair_lock_lock(&Lock);
    Setting setting = Now;
    os_unfair_lock_unlock(&Lock);
    return setting;
}

static int64_t Moved(Setting s, int64_t real) {
    if (!s.moved) return real;
    __int128 extra = (__int128)(s.rate - 1000) * (real - s.anchor) / 1000;
    return real + s.offset + (int64_t)extra;
}

// The real time at which the moved clock shows `moved`; INT64_MAX when it never will (a stopped clock), INT64_MIN when
// it already has.
static int64_t Real(Setting s, int64_t moved) {
    if (!s.moved) return moved;
    if (s.rate <= 0) return moved <= s.anchor + s.offset ? INT64_MIN : INT64_MAX;
    __int128 real = ((__int128)(moved - s.offset) * 1000 + (__int128)(s.rate - 1000) * s.anchor) / s.rate;
    return real > INT64_MAX ? INT64_MAX : real < INT64_MIN ? INT64_MIN : (int64_t)real;
}

static int64_t Floor(int64_t value, int64_t by) {
    return value / by - (value % by < 0);
}

static struct timespec Spec(int64_t nanoseconds) {
    return (struct timespec){.tv_sec = Floor(nanoseconds, NSEC), .tv_nsec = nanoseconds - Floor(nanoseconds, NSEC) * NSEC};
}

static int64_t RealNow(void) {
    struct timespec now;
    clock_gettime(CLOCK_REALTIME, &now);     // inside the interposing image: the real one
    return (int64_t)now.tv_sec * NSEC + now.tv_nsec;
}

// For attrapp's other libraries in the app, which read the moved clock as every other image does: the Mac's own wall
// clock, in nanoseconds since 1970. The network's library stamps what it writes down with it, beside the app's time.
int64_t AttrappClockMacNow(void) {
    return RealNow();
}

// The replacements. Each asks the real function first and moves only the wall clock's answer.

static int AttrappClockGettime(clockid_t clock, struct timespec *spec) {
    int result = clock_gettime(clock, spec);
    if (result == 0 && clock == CLOCK_REALTIME && spec && (Functions & ClockGettime))
        *spec = Spec(Moved(Current(), (int64_t)spec->tv_sec * NSEC + spec->tv_nsec));
    return result;
}

static int AttrappGettimeofday(struct timeval *value, void *zone) {
    int result = gettimeofday(value, zone);
    if (result == 0 && value && (Functions & Gettimeofday)) {
        struct timespec moved = Spec(Moved(Current(), (int64_t)value->tv_sec * NSEC + (int64_t)value->tv_usec * 1000));
        value->tv_sec = moved.tv_sec;
        value->tv_usec = (suseconds_t)(moved.tv_nsec / 1000);
    }
    return result;
}

static time_t AttrappTime(time_t *out) {
    if (!(Functions & Time)) return time(out);
    time_t now = (time_t)Floor(Moved(Current(), RealNow()), NSEC);
    if (out) *out = now;
    return now;
}

static uint64_t AttrappClockGettimeNsec(clockid_t clock) {
    uint64_t value = clock_gettime_nsec_np(clock);
    uintptr_t caller = (uintptr_t)__builtin_return_address(0);
    if (value && clock == CLOCK_REALTIME && (Functions & ClockGettimeNsec) && !(caller >= DispatchStart && caller < DispatchEnd))
        value = (uint64_t)Moved(Current(), (int64_t)value);
    return value;
}

static dispatch_time_t AttrappWalltime(const struct timespec *when, int64_t delta) {
    Setting s = Current();
    if (!s.moved || !(Functions & DispatchWalltime)) return dispatch_walltime(when, delta);
    int64_t moved = when ? (int64_t)when->tv_sec * NSEC + when->tv_nsec : Moved(s, RealNow()), target;
    if (__builtin_add_overflow(moved, delta, &target)) return DISPATCH_TIME_FOREVER;
    int64_t real = Real(s, target);
    if (real == INT64_MAX) return DISPATCH_TIME_FOREVER;
    if (real == INT64_MIN) real = RealNow();
    struct timespec spec = Spec(real);
    return dispatch_walltime(&spec, 0);
}

static int AttrappCondTimedwait(pthread_cond_t *condition, pthread_mutex_t *mutex, const struct timespec *deadline) {
    Setting s = Current();
    if (!s.moved || !deadline || !(Functions & CondTimedwait)) return pthread_cond_timedwait(condition, mutex, deadline);
    int64_t real = Real(s, (int64_t)deadline->tv_sec * NSEC + deadline->tv_nsec);
    if (real == INT64_MIN) real = RealNow();
    if (real == INT64_MAX) real = RealNow() + 100LL * 365 * 86400 * NSEC;
    struct timespec spec = Spec(real);
    return pthread_cond_timedwait(condition, mutex, &spec);
}

__attribute__((used, section("__DATA,__interpose"))) static const struct {
    const void *replacement;
    const void *original;
} Interposed[] = {
    {(const void *)AttrappClockGettime, (const void *)clock_gettime},
    {(const void *)AttrappGettimeofday, (const void *)gettimeofday},
    {(const void *)AttrappTime, (const void *)time},
    {(const void *)AttrappClockGettimeNsec, (const void *)clock_gettime_nsec_np},
    {(const void *)AttrappWalltime, (const void *)dispatch_walltime},
    {(const void *)AttrappCondTimedwait, (const void *)pthread_cond_timedwait},
};

// The state in the device.

static NSDictionary *Entry(id value) {
    return [value isKindOfClass:NSDictionary.class] ? value : nil;
}

static Setting Read(void) {
    Setting s = {.rate = 1000};
    NSData *data = StatePath ? [NSData dataWithContentsOfFile:StatePath] : nil;
    NSDictionary *all = Entry(data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil);
    NSDictionary *mine = Bundle ? Entry(Entry(all[@"apps"])[Bundle]) : nil, *chosen = mine ?: Entry(all[@"device"]);
    if (!chosen) return s;
    s.perApp = mine != nil;
    s.offset = llround([chosen[@"offset"] doubleValue] * NSEC);
    s.anchor = [chosen[@"anchor"] longLongValue] * NSEC;
    s.rate = chosen[@"rate"] ? llround([chosen[@"rate"] doubleValue] * 1000) : 1000;
    NSString *zone = [chosen[@"zone"] isKindOfClass:NSString.class] ? chosen[@"zone"] : nil;
    if (zone) snprintf(s.zone, sizeof s.zone, "%s", zone.UTF8String);
    s.moved = s.offset != 0 || s.rate != 1000;
    return s;
}

// The device's data folder, as every process in it is told; an app's home is inside it.
static NSString *DeviceFolder(void) {
    const char *named = getenv("SIMULATOR_SHARED_RESOURCES_DIRECTORY");
    if (named) return @(named);
    NSRange containers = [NSHomeDirectory() rangeOfString:@"/Containers/"];
    return containers.location == NSNotFound ? nil : [NSHomeDirectory() substringToIndex:containers.location];
}

// TZ in the process's environment, where Foundation and the C library look first.
static void Zone(const char *zone) {
    if (ZoneApplied && !strcmp(zone, Applied)) return;
    if (zone[0]) setenv("TZ", zone, 1);
    else if (OriginalZone) setenv("TZ", OriginalZone, 1);
    else unsetenv("TZ");
    tzset();
    snprintf(Applied, sizeof Applied, "%s", zone);
    ZoneApplied = YES;
}

static BOOL Load(void) {
    Setting s = Read();
    os_unfair_lock_lock(&Lock);
    BOOL changed = s.moved != Now.moved || s.offset != Now.offset || s.anchor != Now.anchor || s.rate != Now.rate ||
                   s.perApp != Now.perApp || strcmp(s.zone, Now.zone);
    Now = s;
    os_unfair_lock_unlock(&Lock);
    Zone(s.zone);
    return changed;
}

static NSString *Describe(Setting s) {
    NSDate *moved = [NSDate dateWithTimeIntervalSince1970:(double)Moved(s, RealNow()) / NSEC];
    return [NSString stringWithFormat:@"%@ (%@): offset %.3f s, rate %.3f, zone %s", moved, s.perApp ? @"this app's" : @"the device's",
                                      (double)s.offset / NSEC, (double)s.rate / 1000, s.zone[0] ? s.zone : "as it was"];
}

// The zone a setting gives: its own, or the one the app had before the library set any, from its TZ at launch or the
// link /etc/localtime, which is how Foundation finds it (not Foundation's own answer, which may not be reset yet).
static NSTimeZone *ZoneOf(Setting s) {
    NSTimeZone *zone = s.zone[0] ? [NSTimeZone timeZoneWithName:@(s.zone)] : nil;
    if (!zone && OriginalZone) zone = [NSTimeZone timeZoneWithName:@(OriginalZone)];
    char link[1024];
    ssize_t length = zone ? 0 : readlink("/etc/localtime", link, sizeof link - 1);
    if (length > 0) {
        link[length] = 0;
        char *name = strstr(link, "zoneinfo/");
        if (name) zone = [NSTimeZone timeZoneWithName:@(name + strlen("zoneinfo/"))];
    }
    return zone ?: [NSTimeZone timeZoneForSecondsFromGMT:0];
}

// The local day as CoreFoundation counts it for NSCalendarDayChangedNotification: (seconds + offset from GMT) / 86400.
static long long Day(Setting s, int64_t real) {
    NSDate *moved = [NSDate dateWithTimeIntervalSince1970:(double)Moved(s, real) / NSEC];
    return (long long)floor((moved.timeIntervalSince1970 + [ZoneOf(s) secondsFromGMTForDate:moved]) / 86400);
}

// UIKit's handler for SignificantTimeChangeNotification, in this app only, at the moved clock's midnight and the time
// zone's transitions, where SpringBoard would post the notification on a phone.

static void SignificantTimeChange(void) {
    Class kind = NSClassFromString(@"UIApplication");
    SEL shared = NSSelectorFromString(@"sharedApplication"), handler = NSSelectorFromString(@"significantTimeChange");
    id application = kind ? ((id (*)(id, SEL))objc_msgSend)(kind, shared) : nil;
    [NSTimeZone resetSystemTimeZone];
    [NSNotificationCenter.defaultCenter postNotificationName:@"_UIApplicationSignificantTimeChangeNotification" object:application];
    if ([application respondsToSelector:handler]) ((void (*)(id, SEL))objc_msgSend)(application, handler);
    Say(@"significant time change at %@", Describe(Current()));
}

static void Arm(void) {
    Setting s = Current();
    if (!s.moved || s.rate <= 0) {
        dispatch_source_set_timer(Turn, DISPATCH_TIME_FOREVER, DISPATCH_TIME_FOREVER, 0);
        return;
    }
    NSTimeZone *zone = ZoneOf(s);
    NSCalendar *calendar = [NSCalendar calendarWithIdentifier:NSCalendarIdentifierGregorian];
    calendar.timeZone = zone;
    NSDate *now = [NSDate dateWithTimeIntervalSince1970:(double)Moved(s, RealNow()) / NSEC];
    NSDate *midnight = [calendar startOfDayForDate:[calendar dateByAddingUnit:NSCalendarUnitDay value:1 toDate:now options:0]];
    NSDate *transition = [zone nextDaylightSavingTimeTransitionAfterDate:now];
    NSDate *next = transition && [transition compare:midnight] == NSOrderedAscending ? transition : midnight;
    double seconds = MAX(0, next.timeIntervalSince1970 - now.timeIntervalSince1970) * 1000 / (double)s.rate;
    dispatch_source_set_timer(Turn, dispatch_time(DISPATCH_TIME_NOW, (int64_t)(seconds * NSEC)), DISPATCH_TIME_FOREVER, NSEC / 20);
}

// CoreFoundation posts NSCalendarDayChangedNotification itself when the clock is set back over midnight
// (com.apple.system.clock_set), when the time zone moves the day either way (com.apple.system.timezone), and when its
// midnight timer fires (`__postAndResetMidnight`, read). On a phone a clock set forward over midnight is caught by that
// timer, a wall-clock deadline the kernel fires once its own clock has passed it; here only this app's clock moved, so
// the timer is still where it was, and CoreFoundation's clock_set handler takes the new day without posting. In that
// one case the library posts the notification, before the device's own notifications arrive.
static void Changed(void) {
    Setting before = Current();
    if (!Load()) return;
    Setting after = Current();
    int64_t real = RealNow();
    dispatch_async(dispatch_get_main_queue(), ^{
        Say(@"now %@", Describe(after));
        if (Day(after, real) > Day(before, real)) {
            [NSNotificationCenter.defaultCenter postNotificationName:NSCalendarDayChangedNotification object:nil];
            Say(@"the day went forward: NSCalendarDayChangedNotification");
        }
        Arm();
    });
}

__attribute__((constructor)) static void TakeTheClock(void) {
    if (getenv("ATTRAPP_CLOCK_FUNCTIONS")) {
        Functions = 0;
        char *named = strdup(getenv("ATTRAPP_CLOCK_FUNCTIONS")), *rest = named, *word;
        while ((word = strsep(&rest, ",")))
            for (unsigned index = 0; index < sizeof FunctionNames / sizeof *FunctionNames; index++)
                if (!strcmp(word, FunctionNames[index])) Functions |= 1u << index;
        free(named);
    }
    Dl_info info;
    if (dladdr((const void *)dispatch_walltime, &info) && info.dli_fbase) {
        unsigned long size = 0;
        uint8_t *start = getsegmentdata((const struct mach_header_64 *)info.dli_fbase, "__TEXT", &size);
        DispatchStart = (uintptr_t)start;
        DispatchEnd = (uintptr_t)start + size;
    }
    Bundle = NSBundle.mainBundle.bundleIdentifier;
    StatePath = [DeviceFolder() stringByAppendingPathComponent:@"Library/attrapp/clock.json"];
    // The app's own TZ, unless it is the one clock_device.py gave the device's launchd ("launchd" in the state), which
    // is the device's setting and not the app's: without the setting the app has the Mac's zone again.
    NSData *data = StatePath ? [NSData dataWithContentsOfFile:StatePath] : nil;
    id given = Entry(data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil)[@"launchd"];
    if (getenv("TZ") && !([given isKindOfClass:NSString.class] && !strcmp([given UTF8String], getenv("TZ")))) OriginalZone = strdup(getenv("TZ"));
    Load();
    Queue = dispatch_queue_create("dev.attrapp.clock", DISPATCH_QUEUE_SERIAL);
    int token;
    uint32_t status = notify_register_dispatch("dev.attrapp.clock", &token, Queue, ^(int which) { Changed(); });
    Turn = dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER, 0, 0, dispatch_get_main_queue());
    dispatch_source_set_event_handler(Turn, ^{
        SignificantTimeChange();
        Arm();
    });
    dispatch_source_set_timer(Turn, DISPATCH_TIME_FOREVER, DISPATCH_TIME_FOREVER, 0);
    dispatch_resume(Turn);
    dispatch_async(dispatch_get_main_queue(), ^{ Arm(); });
    Say(@"in %@: %@; state in %@; replacements 0x%x; libdispatch at 0x%lx-0x%lx; notify %u", Bundle, Describe(Current()), StatePath,
        Functions, (unsigned long)DispatchStart, (unsigned long)DispatchEnd, status);
}
