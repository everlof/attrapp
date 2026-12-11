// attrapp's motion for an app in a Simulator, which has no motion sensors (TODO T50). Put into an app with
// DYLD_INSERT_LIBRARIES, it lets CoreMotion's classes answer from a motion that is set in the device, while the app
// runs: the phone lying flat or tilted, turning, shaken, carried on a walk or a run or in a car, floors climbed, a
// change of height, or a recording of samples played back.
//
// What CoreMotion in the runtime (iOS 27.2) does without it, read in its code and measured on 8 December 2026:
//   - Every sensor of CMMotionManager is unavailable, decided in the app's own process: CoreMotion asks MobileGestalt
//     "IsSimulator", makes its platform 4 and offers sensors only on platform 1. Nothing is asked of locationd, so
//     nothing in the device can be set that would change it. The start methods return at once and never call back,
//     the pull properties stay nil, and the Simulator's setMagnetometerUpdateInterval: is a bare `ret`.
//   - CMPedometer, CMMotionActivityManager and CMAltimeter say they are unavailable too. Their start and query methods
//     first ask TCC for Motion & Fitness through CoreMotion's own +[CMMotionUtils tccServiceMotionAccessWithBlock:],
//     and then answer CMErrorMotionActivityNotAvailable (104); locationd answers the activity request with the same.
//   - locationd runs in the lab's almost-empty device and has its motion code (CLMotionCoprocessor, even settings for
//     simulated steps), but no sensors: those come from the motion coprocessor's HID driver, which a Simulator has not.
//
// So the classes are answered here, from a file in the device: Library/attrapp/motion/motion.json under its data
// folder (or in the folder that ATTRAPP_MOTION names), which `motion_device.py set DEVICE …` writes in one move. It is
// read again whenever it has changed. Without the file the library steps aside and the app is told what a Simulator
// tells it.
//
// The samples are CoreMotion's own classes, made with their own initializers (read in the runtime; none is public):
// CMAccelerometerData initWithAcceleration:andTimestamp:, CMGyroData initWithRotationRate:andTimestamp:,
// CMMagnetometerData initWithMagneticField:andTimestamp:, CMDeviceMotion initWithDeviceMotion:internal:timestamp: (a
// quaternion, user acceleration, rotation rate and calibrated field; CoreMotion works out the gravity and the attitude
// from the quaternion itself), CMAltitudeData initWithTimestamp:pressure:relativeAltitude:, CMAbsoluteAltitudeData
// initWithAltitude:accuracy:precision:filteredPressure:status:timestamp:, CMPedometerData's initializer with every
// field, CMPedometerEvent initWithEventDate:type: and CMMotionActivity initWithMotionActivity: (locationd's
// CLMotionActivity, of which the type, the confidence and the two times are filled in). Their timestamps are on
// systemUptime, the clock CoreMotion's own are on. Each update comes at the interval the app asked for, on the queue
// it gave.
//
// The motion: a pose (pitch and roll, degrees), a heading that turns at a rate, a gait (still, walk, run, cycle,
// drive) whose cadence bounces the accelerometer and counts the pedometer's steps, a shake, a height that moves at a
// rate, steps and floors added at a time, a recording, and a real phone's motion as it moves ("live", from attrapp's
// phone host; TODO T54). The device's motion is the same for every app in it. Its
// times are the Mac's clock's, whatever clock attrapp gives the app (MacNow).
//
// Permission: Motion & Fitness is asked the way CoreMotion asks it, through its own TCC helper, before the pedometer,
// the activity or the altimeter answers; denied, they answer CMErrorMotionActivityNotAuthorized (105) as on a phone.
// With no device there is no tccd: ATTRAPP_MOTION_PERMISSION=granted answers for it.
//
// AirPods' head motion (CMHeadphoneMotionManager), read in the runtime on 10 December 2026: the Simulator's CoreMotion has
// the whole class, but -isDeviceMotionAvailable is a bare NO and its link to the service is four empty methods of
// CMHeadphoneMotionManagerInternal (connect, disconnect, connectStatus, disconnectStatus). On a phone or a Mac that link is
// an XPC connection to relatived (com.apple.relatived.public for the motion, com.apple.relatived.status for the
// connection), whose messages reach the manager on its own queue as -onStatusEventPrivate: (EventType Connect, with
// AvailableReferenceFrames, or Disconnect) and -onDeviceMotionPrivate: (a CMDeviceMotion). The rest is CoreMotion's: the
// start asks TCC for Motion & Fitness and goes on whatever the answer, keeps the app's queue and handler, tells the
// delegate of the connection on that queue, sets the first sample's attitude as the reference of the ones after, and
// hands each on. So the library plays relatived: available while a motion is set, and while CoreMotion streams it sends
// the connection as the device's headphones are put on or taken off, and a sample every 1/25 s while they are on and
// Motion & Fitness is allowed (25 Hz is what developers and studies report of AirPods; not measured here).
//
// The compass (CLLocationManager's heading), read in the runtime on 11 December 2026: it comes from locationd, which
// has no magnetometer in a Simulator, so +headingAvailable says no and -startUpdatingHeading starts nothing that comes
// back. On a phone locationd sends the manager's client an event, and -[CLLocationManager onClientEventHeading:], on
// the manager's own silo (the run loop of the thread that made it), asks the client for the heading, makes a CLHeading
// of it with -initWithClientHeading: and hands it to the delegate's locationManager:didUpdateHeading:. So the library
// plays locationd's part from the motion: while one is set the heading is available, and the silo hands the delegate a
// CLHeading made with that initializer whenever the heading has moved by the manager's headingFilter (each time, with
// kCLHeadingFilterNone). True north is the magnetic heading and the declination where the manager was last told it is,
// by the World Magnetic Model that CoreLocation carries for locationd.
//
// Not here: CMHeadphoneActivityManager, CMBatchedSensorManager, the private managers, and a phone's noise and biases:
// the samples are exact.
#import <CoreMotion/CoreMotion.h>
#import <Foundation/Foundation.h>
#import <objc/message.h>
#import <objc/runtime.h>
#include <dlfcn.h>
#include <mach-o/dyld.h>
#include <netinet/in.h>
#include <os/lock.h>
#include <pthread.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <unistd.h>

static void Say(NSString *format, ...) NS_FORMAT_FUNCTION(1, 2);
static void Say(NSString *format, ...) {
    va_list arguments;
    va_start(arguments, format);
    NSString *text = [[NSString alloc] initWithFormat:format arguments:arguments];
    va_end(arguments);
    NSLog(@"attrapp-motion: %@", text);
}

#pragma mark - The motion in the device

static NSString *Folder(void) {
    static NSString *folder;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        const char *named = getenv("ATTRAPP_MOTION"), *device = getenv("SIMULATOR_SHARED_RESOURCES_DIRECTORY");
        if (named && *named) folder = @(named);
        else if (device && *device) folder = [@(device) stringByAppendingPathComponent:@"Library/attrapp/motion"];
    });
    return folder;
}

static BOOL Stamp(NSString *path, struct stat *stamp) {
    memset(stamp, 0, sizeof *stamp);
    return path && stat(path.fileSystemRepresentation, stamp) == 0;
}

static BOOL Same(const struct stat *one, const struct stat *other) {
    return one->st_ino == other->st_ino && one->st_size == other->st_size && one->st_mtimespec.tv_sec == other->st_mtimespec.tv_sec &&
           one->st_mtimespec.tv_nsec == other->st_mtimespec.tv_nsec;
}

static double Number(id value, double otherwise) {
    return [value isKindOfClass:NSNumber.class] ? [value doubleValue] : otherwise;
}

static NSDictionary *Dictionary(id value) {
    return [value isKindOfClass:NSDictionary.class] ? value : nil;
}

static NSArray *List(id value) {
    return [value isKindOfClass:NSArray.class] ? value : @[];
}

// A recording: samples in order of their time "t", seconds from the start.
@interface AttrappRecording : NSObject
@property (nonatomic) NSArray<NSDictionary *> *samples;
@property (nonatomic) double length;
@end

@implementation AttrappRecording
@end

// The motion that is set, read again when the file has changed; nil with no file.
static os_unfair_lock MotionLock = OS_UNFAIR_LOCK_INIT;
static NSDictionary *Held;
static AttrappRecording *HeldRecording;
static struct stat HeldStamp, RecordingStamp;
static double LastLook;

static AttrappRecording *ReadRecording(NSString *path) {
    NSData *data = [NSData dataWithContentsOfFile:path];
    id parsed = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:NULL] : nil;
    NSArray *listed = [parsed isKindOfClass:NSDictionary.class] ? List(parsed[@"samples"]) : List(parsed);
    NSMutableArray *samples = [NSMutableArray array];
    for (id sample in listed)
        if ([sample isKindOfClass:NSDictionary.class] && [sample[@"t"] isKindOfClass:NSNumber.class]) [samples addObject:sample];
    [samples sortUsingComparator:^NSComparisonResult(NSDictionary *one, NSDictionary *other) { return [one[@"t"] compare:other[@"t"]]; }];
    AttrappRecording *recording = [AttrappRecording new];
    recording.samples = samples;
    recording.length = samples.count ? [samples.lastObject[@"t"] doubleValue] : 0;
    Say(@"%lu samples over %.1f s in %@", (unsigned long)samples.count, recording.length, path);
    return recording;
}

#pragma mark - A phone's motion, as it moves (TODO T54)

// With "live": {"port": N} in the motion, the samples of a phone, which attrapp's phone host passes on
// (experiments/phone_device.py): a link to 127.0.0.1:N, a first line asking for the motion, and then a line of JSON for
// each sample, in the form of a recording's samples without their time. The newest stands for the phone's motion while
// it is under a second old; after that the motion that is set answers again, as when the phone stops sending. One link
// for the process, made again every second for as long as the motion asks for it.
static os_unfair_lock LiveLock = OS_UNFAIR_LOCK_INIT;
static int LivePort;                       // the port the motion names; 0 for none
static BOOL LiveRunning;                   // whether the thread that reads it runs
static NSDictionary *LiveSample;
static double LiveAt;                      // systemUptime when it came

static void Took(NSMutableData *pending) {
    // The newest whole line, and nothing before it, since only the newest counts.
    const char *bytes = pending.bytes;
    NSInteger end = (NSInteger)pending.length - 1;
    while (end >= 0 && bytes[end] != '\n') end--;
    if (end < 0) return;
    NSInteger start = end - 1;
    while (start >= 0 && bytes[start] != '\n') start--;
    NSData *line = [pending subdataWithRange:NSMakeRange((NSUInteger)(start + 1), (NSUInteger)(end - start - 1))];
    [pending replaceBytesInRange:NSMakeRange(0, (NSUInteger)end + 1) withBytes:NULL length:0];
    NSDictionary *sample = Dictionary(line.length ? [NSJSONSerialization JSONObjectWithData:line options:0 error:NULL] : nil);
    if (!sample) return;
    os_unfair_lock_lock(&LiveLock);
    LiveSample = sample;
    LiveAt = NSProcessInfo.processInfo.systemUptime;
    os_unfair_lock_unlock(&LiveLock);
}

static int LiveAsked(void) {
    os_unfair_lock_lock(&LiveLock);
    int port = LivePort;
    if (!port) LiveRunning = NO;
    os_unfair_lock_unlock(&LiveLock);
    return port;
}

static void *ReadLive(void *unused) {
    int port;
    while ((port = LiveAsked())) {
        @autoreleasepool {
            int link = socket(AF_INET, SOCK_STREAM, 0);
            struct sockaddr_in address = {.sin_len = sizeof address, .sin_family = AF_INET, .sin_port = htons((uint16_t)port),
                                          .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
            if (link >= 0 && connect(link, (struct sockaddr *)&address, sizeof address) == 0) {
                int on = 1;
                setsockopt(link, SOL_SOCKET, SO_NOSIGPIPE, &on, sizeof on);
                struct timeval wait = {1, 0};
                setsockopt(link, SOL_SOCKET, SO_RCVTIMEO, &wait, sizeof wait);
                NSMutableData *hello = [[NSJSONSerialization dataWithJSONObject:@{@"want": @"motion", @"pid": @(getpid()),
                                                                                 @"app": NSBundle.mainBundle.bundleIdentifier ?: @"?"}
                                                                       options:0 error:NULL] mutableCopy];
                [hello appendBytes:"\n" length:1];
                if (send(link, hello.bytes, hello.length, 0) == (ssize_t)hello.length) {
                    Say(@"the phone's motion, from 127.0.0.1:%d", port);
                    NSMutableData *pending = [NSMutableData data];
                    char buffer[16384];
                    while (LiveAsked() == port) {
                        ssize_t got = recv(link, buffer, sizeof buffer, 0);
                        if (got == 0 || (got < 0 && errno != EAGAIN && errno != EINTR)) break;
                        if (got < 0) continue;
                        [pending appendBytes:buffer length:(NSUInteger)got];
                        Took(pending);
                        if (pending.length > (1 << 20)) [pending setLength:0];
                    }
                    Say(@"the phone's motion ended");
                }
            }
            if (link >= 0) close(link);
        }
        if (LiveAsked() == port) sleep(1);
    }
    return NULL;
}

// The port the motion names, from the thread that reads the motion; the reading thread is started when it is wanted.
static void WantLive(int port) {
    os_unfair_lock_lock(&LiveLock);
    LivePort = port;
    BOOL start = port && !LiveRunning;
    if (start) LiveRunning = YES;
    if (!port) LiveSample = nil;
    os_unfair_lock_unlock(&LiveLock);
    if (!start) return;
    pthread_t thread;
    if (pthread_create(&thread, NULL, ReadLive, NULL) == 0) {
        pthread_detach(thread);
    } else {
        os_unfair_lock_lock(&LiveLock);
        LiveRunning = NO;
        os_unfair_lock_unlock(&LiveLock);
    }
}

static NSDictionary *LiveNow(void) {
    os_unfair_lock_lock(&LiveLock);
    NSDictionary *sample = LiveSample && NSProcessInfo.processInfo.systemUptime - LiveAt < 1.0 ? LiveSample : nil;
    os_unfair_lock_unlock(&LiveLock);
    return sample;
}

// What is set now. Looked at no more often than every 50 ms, however many streams ask.
static NSDictionary *Motion(AttrappRecording **recording) {
    double now = NSProcessInfo.processInfo.systemUptime;
    os_unfair_lock_lock(&MotionLock);
    if (now - LastLook > 0.05) {
        LastLook = now;
        NSString *path = [Folder() stringByAppendingPathComponent:@"motion.json"];
        struct stat stamp;
        if (!Stamp(path, &stamp)) {
            if (Held) Say(@"no motion is set: CoreMotion answers as in any Simulator");
            Held = nil;
            memset(&HeldStamp, 0, sizeof HeldStamp);
        } else if (!Same(&stamp, &HeldStamp)) {
            NSData *data = [NSData dataWithContentsOfFile:path];
            id parsed = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:NULL] : nil;
            if ([parsed isKindOfClass:NSDictionary.class]) {
                Held = parsed;
                HeldStamp = stamp;
                Say(@"motion from %@: %@", path, [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding]);
            }
        }
        // The recording is named by its path, or by its name in the motion's folder.
        NSString *played = [Dictionary(Held[@"play"])[@"file"] isKindOfClass:NSString.class] ? Held[@"play"][@"file"] : nil;
        if (played && !played.isAbsolutePath) played = [Folder() stringByAppendingPathComponent:played];
        struct stat recordingStamp;
        if (!played || !Stamp(played, &recordingStamp)) {
            HeldRecording = nil;
            memset(&RecordingStamp, 0, sizeof RecordingStamp);
        } else if (!Same(&recordingStamp, &RecordingStamp)) {
            HeldRecording = ReadRecording(played);
            RecordingStamp = recordingStamp;
        }
        WantLive((int)Number(Dictionary(Held[@"live"])[@"port"], 0));
    }
    NSDictionary *motion = Held;
    if (recording) *recording = HeldRecording;
    os_unfair_lock_unlock(&MotionLock);
    return motion;
}

static BOOL IsSet(void) {
    return Motion(NULL) != nil;
}

#pragma mark - Vectors and the phone's attitude

typedef struct { double x, y, z; } Vector3;
typedef struct { double w, x, y, z; } Quaternion;

static Vector3 V(double x, double y, double z) { return (Vector3){x, y, z}; }
static Vector3 Add(Vector3 a, Vector3 b) { return V(a.x + b.x, a.y + b.y, a.z + b.z); }
static Vector3 Scale(Vector3 a, double s) { return V(a.x * s, a.y * s, a.z * s); }

static Quaternion Times(Quaternion a, Quaternion b) {
    return (Quaternion){a.w * b.w - a.x * b.x - a.y * b.y - a.z * b.z, a.w * b.x + a.x * b.w + a.y * b.z - a.z * b.y,
                        a.w * b.y - a.x * b.z + a.y * b.w + a.z * b.x, a.w * b.z + a.x * b.y - a.y * b.x + a.z * b.w};
}

// CoreMotion's Euler angles: the attitude is the yaw about the vertical, then the pitch about the phone's x axis, then
// the roll about its y axis (checked against CMAttitude's own pitch, roll and yaw, `motion_device.py probe`).
static Quaternion Attitude(double pitch, double roll, double yaw) {
    Quaternion z = {cos(yaw / 2), 0, 0, sin(yaw / 2)}, x = {cos(pitch / 2), sin(pitch / 2), 0, 0}, y = {cos(roll / 2), 0, sin(roll / 2), 0};
    return Times(Times(z, x), y);
}

// A turn about the vertical, or about the phone's own z axis when it multiplies an attitude from the right.
static Quaternion AboutZ(double angle) {
    return (Quaternion){cos(angle / 2), 0, 0, sin(angle / 2)};
}

// A vector of the reference frame (x to the reference, z up) in the phone's frame: the attitude's inverse rotation.
static Vector3 IntoPhone(Quaternion q, Vector3 v) {
    Quaternion conjugate = {q.w, -q.x, -q.y, -q.z}, pure = {0, v.x, v.y, v.z};
    Quaternion r = Times(Times(conjugate, pure), q);
    return V(r.x, r.y, r.z);
}

#pragma mark - The motion at a moment

// Earth's field where the lab is supposed to be, in microtesla, in a frame with x to magnetic north and z up.
static const Vector3 EarthField = {19.0, 0.0, -44.0};
static const double FloorHeight = 3.0;

typedef struct {
    Quaternion attitude;                 // from the frame with x to magnetic north and z up to the phone's
    double yaw;                          // the heading alone, radians from magnetic north, counter-clockwise from above
    Vector3 user, rotation;              // in g and radians per second, in the phone's frame
    Vector3 acceleration;                // what the accelerometer reads: gravity and the user's acceleration
    Vector3 field;                       // microtesla, in the phone's frame
    double height;                       // metres above where the motion began
    BOOL fromRecording;
} Moment;

// The Mac's own clock now, in seconds since 1970, which the motion file's times are on: motion_device.py writes them
// by it. An app whose clock attrapp-clock.m moves reads another with NSDate, and a flight's replay moves it to the
// flight's (TODO T55). So the file's times are compared with the Mac's clock, and the dates the app is handed, and
// those it hands in, are moved by as much as its clock is ahead (Ahead). Without the clock's library the two are one.
static double MacNow(void) {
    static int64_t (*mac)(void);
    static dispatch_once_t once;
    dispatch_once(&once, ^{ mac = (int64_t (*)(void))dlsym(RTLD_DEFAULT, "AttrappClockMacNow"); });
    return mac ? mac() / 1e9 : NSDate.date.timeIntervalSince1970;
}

static double Ahead(void) {
    return NSDate.date.timeIntervalSince1970 - MacNow();
}

static double Epoch(double uptime) {
    return MacNow() - (NSProcessInfo.processInfo.systemUptime - uptime);
}

static NSDictionary *Gait(NSDictionary *motion) {
    return Dictionary(motion[@"gait"]) ?: @{@"kind": @"still"};
}

static double HeightAt(NSDictionary *motion, double epoch) {
    NSDictionary *height = Dictionary(motion[@"height"]);
    if (!height) return 0;
    double from = Number(height[@"from"], 0), to = Number(height[@"to"], from), at = Number(height[@"at"], epoch), rate = fabs(Number(height[@"rate"], 1));
    double moved = rate > 0 ? MAX(epoch - at, 0) * rate : fabs(to - from);
    return fabs(to - from) <= moved ? to : from + (to > from ? moved : -moved);
}

// A recorded sample's value, or nil: a list of three numbers.
static BOOL Recorded(NSDictionary *sample, NSString *key, Vector3 *value) {
    NSArray *three = List(sample[key]);
    if (three.count != 3) return NO;
    *value = V(Number(three[0], 0), Number(three[1], 0), Number(three[2], 0));
    return YES;
}

static NSDictionary *SampleAt(AttrappRecording *recording, NSDictionary *play, double epoch) {
    if (!recording.samples.count) return nil;
    double t = epoch - Number(play[@"at"], epoch);
    if (t < 0) return nil;
    if ([play[@"loop"] boolValue] && recording.length > 0) t = fmod(t, recording.length);
    // The newest sample at or before t; after the last, the last.
    NSArray<NSDictionary *> *samples = recording.samples;
    NSUInteger low = 0, high = samples.count;
    while (high - low > 1) {
        NSUInteger middle = (low + high) / 2;
        if ([samples[middle][@"t"] doubleValue] <= t) low = middle;
        else high = middle;
    }
    return samples[low];
}

// What a gait does to the body at a time: a sway of the hips about the vertical (its angle and rate), and the user's
// acceleration given the body's up and side in the frame of what it moves, the phone or the head.
typedef struct {
    NSString *kind;
    double since, cadence, phase;
    BOOL stepping;
    double sway, swayRate;
} Stride;

static Stride StrideAt(NSDictionary *motion, double epoch) {
    NSDictionary *gait = Gait(motion);
    Stride stride = {0};
    stride.kind = [gait[@"kind"] isKindOfClass:NSString.class] ? gait[@"kind"] : @"still";
    stride.since = epoch - Number(gait[@"since"], epoch);
    stride.cadence = Number(gait[@"cadence"], 0) / 60;
    stride.phase = 2 * M_PI * stride.cadence * stride.since;
    stride.stepping = ([stride.kind isEqual:@"walk"] || [stride.kind isEqual:@"run"]) && stride.cadence > 0;
    stride.swayRate = stride.stepping ? 0.12 * cos(stride.phase / 2) : 0;
    stride.sway = stride.stepping ? 0.12 * sin(stride.phase / 2) / (M_PI * stride.cadence) : 0;
    return stride;
}

static Vector3 StrideAcceleration(Stride stride, Vector3 up, Vector3 side) {
    double phase = stride.phase;
    if (stride.stepping) {
        double bounce = [stride.kind isEqual:@"run"] ? 0.9 : 0.28;
        return Add(Scale(up, bounce * sin(phase)), Scale(side, bounce * 0.3 * sin(phase / 2)));
    }
    if ([stride.kind isEqual:@"cycle"]) return Add(Scale(side, 0.08 * sin(phase)), Scale(up, 0.04 * sin(2 * phase)));
    if ([stride.kind isEqual:@"drive"])
        return Add(Scale(up, 0.02 * sin(2 * M_PI * 11 * stride.since)), Scale(side, 0.03 * sin(2 * M_PI * 0.4 * stride.since)));
    return V(0, 0, 0);
}

// The motion at a moment, consistent in itself: the accelerometer reads gravity, which follows the attitude, and the
// user's acceleration; the rotation rate is what turns the attitude, so a turn, a walk's sway and a shake move the
// attitude as much as the gyroscope says.
static Moment MomentAt(double uptime) {
    AttrappRecording *recording;
    NSDictionary *motion = Motion(&recording) ?: @{};
    double epoch = Epoch(uptime);
    Moment moment = {0};
    NSDictionary *pose = Dictionary(motion[@"pose"]), *heading = Dictionary(motion[@"heading"]);
    double pitch = Number(pose[@"pitch"], 0) * M_PI / 180, roll = Number(pose[@"roll"], 0) * M_PI / 180;
    double turn = Number(heading[@"rate"], 0) * M_PI / 180;
    // With no heading the top points to magnetic north.
    moment.yaw = Number(heading[@"yaw"], 270) * M_PI / 180 + turn * MAX(epoch - Number(heading[@"at"], epoch), 0);
    moment.height = HeightAt(motion, epoch);
    // The gait: one bounce of the body for each step, up and down along gravity, and a sway of the hips to the side and
    // about the vertical at half the cadence. A car hums and sways a little; a bicycle is pedalled at its cadence.
    Stride stride = StrideAt(motion, epoch);
    double swayRate = stride.swayRate, sway = stride.sway;
    // A shake: the phone thrown left and right along its x axis, five times a second, and twisted about its z axis
    // with it, for the shake's seconds.
    NSDictionary *shake = Dictionary(motion[@"shake"]);
    double shaken = epoch - Number(shake[@"at"], -1e12), lasting = Number(shake[@"seconds"], 0.8);
    double envelope = shake && shaken >= 0 && shaken <= lasting ? sin(M_PI * shaken / lasting) : 0, w = 2 * M_PI * 5;
    moment.attitude = Times(Attitude(pitch, roll, moment.yaw + sway), AboutZ(envelope * 3.0 * sin(w * shaken) / w));
    Vector3 up = IntoPhone(moment.attitude, V(0, 0, 1));
    Vector3 side = IntoPhone(moment.attitude, V(cos(moment.yaw), sin(moment.yaw), 0));     // the phone's x axis, level
    moment.rotation = Add(Scale(up, turn + swayRate), V(0, 0, envelope * 3.0 * cos(w * shaken)));
    moment.user = StrideAcceleration(stride, up, side);
    if (envelope > 0) moment.user = Add(moment.user, V(2.4 * envelope * sin(w * shaken), 0.4 * envelope * sin(2 * w * shaken), 0));
    // A phone's sample, or else a recording's, overrides whatever it has: an attitude (pitch, roll and yaw in degrees),
    // the user's acceleration (g), the rotation rate (rad/s), the field (µT), the raw accelerometer (g) and a height (m).
    NSDictionary *sample = LiveNow() ?: SampleAt(recording, Dictionary(motion[@"play"]), epoch);
    Vector3 value;
    if (sample) {
        moment.fromRecording = YES;
        if (Recorded(sample, @"attitude", &value)) {
            moment.yaw = value.z * M_PI / 180;
            moment.attitude = Attitude(value.x * M_PI / 180, value.y * M_PI / 180, moment.yaw);
        }
        if (Recorded(sample, @"user", &value)) moment.user = value;
        if (Recorded(sample, @"rotation", &value)) moment.rotation = value;
        if ([sample[@"height"] isKindOfClass:NSNumber.class]) moment.height = [sample[@"height"] doubleValue];
    }
    moment.acceleration = Add(IntoPhone(moment.attitude, V(0, 0, -1)), moment.user);
    moment.field = IntoPhone(moment.attitude, EarthField);
    if (sample && Recorded(sample, @"acceleration", &value)) moment.acceleration = value;
    if (sample && Recorded(sample, @"field", &value)) moment.field = value;
    return moment;
}

// The head's motion at a moment, for AirPods: the body turns with the motion's heading and its gait's sway and bounces
// with its steps, as the phone's holder does, and the head has a pose of its own on top (degrees: pitch lifts the chin,
// roll the left ear, yaw turns it to the left) and may nod or shake for a moment, 20 degrees each way twice. An upright
// head looking ahead has the attitude of a phone lying face up with its top ahead, x through the right ear, y ahead and
// z up (not compared with AirPods). Headphones have no magnetometer: no field.
static Moment HeadAt(double uptime) {
    NSDictionary *motion = Motion(NULL) ?: @{};
    NSDictionary *headphones = Dictionary(motion[@"headphones"]), *pose = Dictionary(headphones[@"pose"]), *heading = Dictionary(motion[@"heading"]);
    NSDictionary *gesture = Dictionary(headphones[@"gesture"]);
    double epoch = Epoch(uptime);
    Moment moment = {0};
    double turn = Number(heading[@"rate"], 0) * M_PI / 180;
    double body = Number(heading[@"yaw"], 0) * M_PI / 180 + turn * MAX(epoch - Number(heading[@"at"], epoch), 0);
    Stride stride = StrideAt(motion, epoch);
    double since = epoch - Number(gesture[@"at"], -1e12), lasting = MAX(Number(gesture[@"seconds"], 1), 0.1), w = 2 * M_PI * 2 / lasting;
    BOOL moving = gesture && since >= 0 && since <= lasting, nod = [gesture[@"kind"] isEqual:@"nod"];
    double envelope = moving ? sin(M_PI * since / lasting) : 0, envelopeRate = moving ? M_PI / lasting * cos(M_PI * since / lasting) : 0;
    double swing = 20 * M_PI / 180 * envelope * sin(w * since), swingRate = 20 * M_PI / 180 * (envelopeRate * sin(w * since) + envelope * w * cos(w * since));
    double pitch = Number(pose[@"pitch"], 0) * M_PI / 180 + (nod ? swing : 0), roll = Number(pose[@"roll"], 0) * M_PI / 180;
    moment.yaw = body + Number(pose[@"yaw"], 0) * M_PI / 180 + stride.sway + (nod ? 0 : swing);
    moment.attitude = Attitude(pitch, roll, moment.yaw);
    Vector3 up = IntoPhone(moment.attitude, V(0, 0, 1)), side = IntoPhone(moment.attitude, V(cos(body), sin(body), 0));
    moment.rotation = Add(Scale(up, turn + stride.swayRate + (nod ? 0 : swingRate)), V(nod ? swingRate : 0, 0, 0));
    moment.user = StrideAcceleration(stride, up, side);
    moment.acceleration = Add(IntoPhone(moment.attitude, V(0, 0, -1)), moment.user);
    return moment;
}

#pragma mark - CoreMotion's own samples, made with their own initializers

typedef struct { float x, y, z; } Float3;
// What -[CMDeviceMotion initWithDeviceMotion:internal:timestamp:] is handed, as -[CMDeviceMotionInternal
// setDeviceMotion:internal:] reads it (88 and 24 bytes).
typedef struct {
    Quaternion quaternion;
    Float3 userAcceleration, rotationRate, magneticField;
    int magneticFieldCalibrationLevel;
    bool doingYawCorrection, doingBiasEstimation, isInitialized;
    float heading;
    bool fusedWithVision, usingVisionCorrections;
    int sensorLocation;
} DeviceMotionSample;
typedef struct {
    float headingAccuracy;
    Float3 magnetometerBiasEstimateVariance;
    float unknown1, unknown2;
} DeviceMotionInternal;
// locationd's CLMotionActivity as CMMotionActivity keeps it (136 bytes): the getters read the type at 0 and the
// confidence at 4; initWithMotionActivity: hands the double at 40 to CMLogItem as its timestamp, and startDate is the
// double at 80, from the reference date.
typedef struct {
    int type, confidence;
    unsigned char rest[32];
    double timestamp;                    // 40
    unsigned char more[32];
    double startTime;                    // 80
    unsigned char last[48];
} MotionActivity;
_Static_assert(sizeof(DeviceMotionSample) == 88, "CMDeviceMotion's sample is 88 bytes");
_Static_assert(sizeof(DeviceMotionInternal) == 24, "CMDeviceMotion's internal sample is 24 bytes");
_Static_assert(sizeof(MotionActivity) == 136, "CLMotionActivity is 136 bytes");

static Float3 F(Vector3 v) { return (Float3){(float)v.x, (float)v.y, (float)v.z}; }

static CMAccelerometerData *MakeAcceleration(Moment moment, double uptime) {
    return ((id (*)(id, SEL, Float3, double))objc_msgSend)([CMAccelerometerData alloc], sel_registerName("initWithAcceleration:andTimestamp:"),
                                                           F(moment.acceleration), uptime);
}

// CMGyroData is handed degrees a second, as the gyroscope gives them, and says radians (measured, motion-3).
static CMGyroData *MakeRotation(Moment moment, double uptime) {
    return ((id (*)(id, SEL, Float3, double))objc_msgSend)([CMGyroData alloc], sel_registerName("initWithRotationRate:andTimestamp:"),
                                                           F(Scale(moment.rotation, 180 / M_PI)), uptime);
}

static CMMagnetometerData *MakeField(Moment moment, double uptime) {
    return ((id (*)(id, SEL, Float3, double))objc_msgSend)([CMMagnetometerData alloc], sel_registerName("initWithMagneticField:andTimestamp:"),
                                                           F(moment.field), uptime);
}

// The compass heading of a yaw: where the phone's top points, in degrees clockwise from magnetic north, from 0 up to
// 360. The yaw is CoreMotion's, from magnetic north to the phone's x axis counter-clockwise, and the top is a quarter
// turn on from the x axis, so a phone whose top points north has a yaw of -90 degrees.
static double Compass(double yaw) {
    double compass = fmod(270 - yaw * 180 / M_PI, 360);
    return compass < 0 ? compass + 360 : compass;
}

// The attitude in a reference frame: in an arbitrary one the yaw starts at nought when the updates start.
static CMDeviceMotion *MakeDeviceMotion(Moment moment, double uptime, CMAttitudeReferenceFrame frame, double yawBase) {
    BOOL north = frame == CMAttitudeReferenceFrameXMagneticNorthZVertical || frame == CMAttitudeReferenceFrameXTrueNorthZVertical;
    DeviceMotionSample sample = {0};
    sample.quaternion = north ? moment.attitude : Times(AboutZ(-yawBase), moment.attitude);
    sample.userAcceleration = F(moment.user);
    sample.rotationRate = F(moment.rotation);
    sample.magneticField = F(moment.field);
    // CoreMotion's levels: 0 is no field at all (uncalibrated), 1 and 2 low, 3 and 4 medium, 5 and 6 high (measured).
    sample.magneticFieldCalibrationLevel = north ? 5 : 0;
    sample.doingYawCorrection = north;
    sample.isInitialized = true;
    sample.heading = north ? (float)Compass(moment.yaw) : -1;
    DeviceMotionInternal internal = {north ? 5 : -1, {0, 0, 0}, 0, 0};
    return ((id (*)(id, SEL, DeviceMotionSample, DeviceMotionInternal, double))objc_msgSend)(
        [CMDeviceMotion alloc], sel_registerName("initWithDeviceMotion:internal:timestamp:"), sample, internal, uptime);
}

// A sample of the headphones' as relatived hands CoreMotion one: the attitude in a frame with z up (CoreMotion makes it
// relative to the first sample itself), no field and no heading, and the bud whose sensors it came from (1 left,
// 2 right: CMDeviceMotionSensorLocation).
static CMDeviceMotion *MakeHeadMotion(Moment moment, double uptime, int location) {
    DeviceMotionSample sample = {0};
    sample.quaternion = moment.attitude;
    sample.userAcceleration = F(moment.user);
    sample.rotationRate = F(moment.rotation);
    sample.isInitialized = true;
    sample.heading = -1;
    sample.sensorLocation = location;
    DeviceMotionInternal internal = {-1, {0, 0, 0}, 0, 0};
    return ((id (*)(id, SEL, DeviceMotionSample, DeviceMotionInternal, double))objc_msgSend)(
        [CMDeviceMotion alloc], sel_registerName("initWithDeviceMotion:internal:timestamp:"), sample, internal, uptime);
}

static double Pressure(double metres) {
    return 101325 * pow(1 - 2.25577e-5 * metres, 5.25588);      // pascal, the standard atmosphere
}

// CMAltitudeData takes pascals and gives kilopascals (measured).
static CMAltitudeData *MakeAltitude(double relative, double absolute, double uptime) {
    return ((id (*)(id, SEL, double, float, float))objc_msgSend)([CMAltitudeData alloc], sel_registerName("initWithTimestamp:pressure:relativeAltitude:"),
                                                                 uptime, (float)Pressure(absolute), (float)relative);
}

static CMAbsoluteAltitudeData *MakeAbsoluteAltitude(double absolute, double uptime) {
    return ((id (*)(id, SEL, double, double, double, double, long, double))objc_msgSend)(
        [CMAbsoluteAltitudeData alloc], sel_registerName("initWithAltitude:accuracy:precision:filteredPressure:status:timestamp:"), absolute, 8.0, 0.5,
        Pressure(absolute), 0L, uptime);
}

// CLMotionActivity's types, as CMMotionActivity's getters read them: 2 stationary, 4 walking, 5 automotive, 6 cycling,
// 8 running.
static int ActivityType(NSString *kind) {
    if ([kind isEqual:@"walk"]) return 4;
    if ([kind isEqual:@"run"]) return 8;
    if ([kind isEqual:@"drive"]) return 5;
    if ([kind isEqual:@"cycle"]) return 6;
    if ([kind isEqual:@"unknown"]) return 0;
    return 2;
}

// The start on the Mac's clock; the app is handed it on its own.
static CMMotionActivity *MakeActivity(NSString *kind, double startEpoch, double uptime) {
    MotionActivity state = {0};
    state.type = ActivityType(kind);
    state.confidence = CMMotionActivityConfidenceHigh;
    state.timestamp = uptime;
    state.startTime = startEpoch + Ahead() - NSTimeIntervalSince1970;
    return ((id (*)(id, SEL, const MotionActivity *))objc_msgSend)([CMMotionActivity alloc], sel_registerName("initWithMotionActivity:"), &state);
}

static CMPedometerEvent *MakePedometerEvent(double epoch, CMPedometerEventType type) {
    return ((id (*)(id, SEL, NSDate *, long))objc_msgSend)([CMPedometerEvent alloc], sel_registerName("initWithEventDate:type:"),
                                                           [NSDate dateWithTimeIntervalSince1970:epoch + Ahead()], (long)type);
}

#pragma mark - Steps, floors and activities over time

// The gaits since the motion began, oldest first, each with its start; the newest lasts until now.
static NSArray<NSDictionary *> *Segments(NSDictionary *motion) {
    NSMutableArray *segments = [NSMutableArray array];
    for (id segment in List(motion[@"history"]))
        if ([segment isKindOfClass:NSDictionary.class] && [segment[@"since"] isKindOfClass:NSNumber.class]) [segments addObject:segment];
    if (!segments.count) [segments addObject:Gait(motion)];
    return segments;
}

static BOOL Stepping(NSString *kind) {
    return [kind isEqual:@"walk"] || [kind isEqual:@"run"];
}

typedef struct { double steps, distance, up, down, cadence, pace, firstStep; } Walked;

// What the pedometer counts between two times (seconds since 1970 on the Mac's clock): steps at each gait's cadence
// while walking or running, and the steps and floors that were added at a time.
static Walked WalkedBetween(NSDictionary *motion, double from, double to) {
    Walked walked = {0};
    walked.firstStep = -1;
    NSArray *segments = Segments(motion);
    for (NSUInteger index = 0; index < segments.count; index++) {
        NSDictionary *segment = segments[index];
        double start = Number(segment[@"since"], to), end = index + 1 < segments.count ? Number(segments[index + 1][@"since"], to) : to;
        double overlap = MIN(end, to) - MAX(start, from);
        if (!Stepping(segment[@"kind"]) || overlap <= 0) continue;
        double steps = Number(segment[@"cadence"], 0) / 60 * overlap;
        walked.steps += steps;
        walked.distance += steps * Number(segment[@"stride"], 0.7);
        if (walked.firstStep < 0) walked.firstStep = MAX(start, from);
    }
    for (id event in List(motion[@"events"])) {
        double at = Number(Dictionary(event)[@"at"], -1);
        if (at < from || at > to) continue;
        walked.steps += Number(event[@"steps"], 0);
        walked.distance += Number(event[@"steps"], 0) * Number(event[@"stride"], 0.7);
        walked.up += Number(event[@"up"], 0);
        walked.down += Number(event[@"down"], 0);
        if (Number(event[@"steps"], 0) > 0 && (walked.firstStep < 0 || at < walked.firstStep)) walked.firstStep = at;
    }
    NSDictionary *gait = Gait(motion);
    if (Stepping(gait[@"kind"]) && Number(gait[@"since"], to) <= to) {
        walked.cadence = Number(gait[@"cadence"], 0) / 60;
        walked.pace = walked.cadence > 0 ? 1 / (walked.cadence * Number(gait[@"stride"], 0.7)) : 0;
    }
    return walked;
}

static CMPedometerData *MakePedometerData(NSDictionary *motion, double from, double to) {
    Walked walked = WalkedBetween(motion, from, to);
    double reference = NSTimeIntervalSince1970 - Ahead();          // the dates on the app's clock
    typedef id (*Initializer)(id, SEL, double, double, int, double, id, id, long, id, id, double, id, id, id, id, int, int, id, id, int);
    return ((Initializer)objc_msgSend)(
        [CMPedometerData alloc],
        sel_registerName("initWithStartDate:endDate:steps:distance:floorsAscended:floorsDescended:recordID:currentPace:currentCadence:"
                         "firstStepTime:activeTime:sourceId:isOdometerDistance:isOdometerPace:pushes:workoutType:elevationAscended:"
                         "elevationDescended:distanceSource:"),
        from - reference, to - reference, (int)floor(walked.steps), walked.distance, @((int)walked.up), @((int)walked.down), 0L,
        walked.pace > 0 ? @(walked.pace) : nil, walked.cadence > 0 ? @(walked.cadence) : nil, walked.firstStep < 0 ? 0 : walked.firstStep - reference,
        nil, nil, @NO, @NO, 0, 0, @(walked.up * FloorHeight), @(walked.down * FloorHeight), 0);
}

#pragma mark - Permission

// Motion & Fitness, asked as CoreMotion asks it (TCCAccessRequest through its own helper, once a process), then read.
static void WithPermission(void (^then)(BOOL allowed)) {
    const char *given = getenv("ATTRAPP_MOTION_PERMISSION");
    if (given && *given) {
        then(!strcmp(given, "granted"));
        return;
    }
    void (^read)(void) = ^{
        CMAuthorizationStatus status = CMPedometer.authorizationStatus;
        then(status == CMAuthorizationStatusAuthorized);
    };
    Class utilities = NSClassFromString(@"CMMotionUtils");
    SEL ask = sel_registerName("tccServiceMotionAccessWithBlock:");
    if ([utilities respondsToSelector:ask]) ((void (*)(id, SEL, id))objc_msgSend)(utilities, ask, read);
    else read();
}

static NSError *MotionError(NSInteger code) {
    return [NSError errorWithDomain:CMErrorDomain code:code userInfo:nil];
}

#pragma mark - Streams: samples at an interval, to a handler on its queue

@interface AttrappStream : NSObject
@property (nonatomic) dispatch_source_t timer;
@property (nonatomic) NSOperationQueue *queue;
@property (nonatomic, copy) id handler;
@property (atomic) id latest;
@property (nonatomic) double interval;
@property (nonatomic, copy) id (^make)(AttrappStream *stream, double uptime);
@property (nonatomic) CMAttitudeReferenceFrame frame;
@property (nonatomic) double yawBase, heightBase, lastCalled, began;
@property (nonatomic) NSInteger lastSteps;
@property (nonatomic) NSString *lastKind, *lastCounted;
@end

@implementation AttrappStream

- (void)startEvery:(double)interval {
    [self stop];
    self.interval = MAX(interval, 0.01);
    dispatch_queue_t queue = dispatch_queue_create("attrapp.motion.stream", DISPATCH_QUEUE_SERIAL);
    self.timer = dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER, 0, 0, queue);
    dispatch_source_set_timer(self.timer, DISPATCH_TIME_NOW, (uint64_t)(self.interval * NSEC_PER_SEC), (uint64_t)(self.interval * NSEC_PER_SEC / 20));
    __weak AttrappStream *weak = self;
    dispatch_source_set_event_handler(self.timer, ^{ [weak tick]; });
    dispatch_resume(self.timer);
}

- (void)tick {
    if (!IsSet()) return;                    // as in any Simulator: nothing comes
    double uptime = NSProcessInfo.processInfo.systemUptime;
    id sample = self.make(self, uptime);
    if (!sample) return;
    self.latest = sample;
    id handler = self.handler;
    if (!handler) return;
    void (^call)(void) = ^{ ((void (^)(id, NSError *))handler)(sample, nil); };
    if (self.queue) [self.queue addOperationWithBlock:call];
    else call();
}

- (void)stop {
    if (self.timer) dispatch_source_cancel(self.timer);
    self.timer = nil;
}

- (BOOL)active {
    return self.timer != nil;
}

- (void)dealloc {
    [self stop];
}

@end

static const void *StreamsKey = &StreamsKey;

static AttrappStream *StreamOf(id owner, NSString *name) {
    @synchronized (owner) {
        NSMutableDictionary *streams = objc_getAssociatedObject(owner, StreamsKey);
        if (!streams) {
            streams = [NSMutableDictionary dictionary];
            objc_setAssociatedObject(owner, StreamsKey, streams, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
        }
        if (!streams[name]) streams[name] = [AttrappStream new];
        return streams[name];
    }
}

static AttrappStream *ExistingStream(id owner, NSString *name) {
    @synchronized (owner) {
        return [objc_getAssociatedObject(owner, StreamsKey) objectForKey:name];
    }
}

#pragma mark - CMMotionManager

static NSMutableDictionary<NSString *, NSValue *> *Originals;

static IMP Original(Class class, SEL selector) {
    return [Originals[[NSString stringWithFormat:@"%s %s", class_getName(class), sel_getName(selector)]] pointerValue];
}

static BOOL OriginalBool(id self, SEL _cmd) {
    IMP original = Original(object_getClass(self), _cmd) ?: Original([self class], _cmd);
    return original ? ((BOOL (*)(id, SEL))original)(self, _cmd) : NO;
}

static double IntervalFor(id manager, NSString *name) {
    if ([name isEqual:@"magnetometer"]) {
        NSNumber *kept = objc_getAssociatedObject(manager, @selector(magnetometerUpdateInterval));
        if (kept) return kept.doubleValue;
    }
    SEL getter = NSSelectorFromString([name stringByAppendingString:@"UpdateInterval"]);
    return ((double (*)(id, SEL))objc_msgSend)(manager, getter);
}

static id (^Maker(NSString *name))(AttrappStream *, double) {
    if ([name isEqual:@"accelerometer"]) return ^id(AttrappStream *stream, double uptime) { return MakeAcceleration(MomentAt(uptime), uptime); };
    if ([name isEqual:@"gyro"]) return ^id(AttrappStream *stream, double uptime) { return MakeRotation(MomentAt(uptime), uptime); };
    if ([name isEqual:@"magnetometer"]) return ^id(AttrappStream *stream, double uptime) { return MakeField(MomentAt(uptime), uptime); };
    return ^id(AttrappStream *stream, double uptime) { return MakeDeviceMotion(MomentAt(uptime), uptime, stream.frame, stream.yawBase); };
}

// The stream runs from the start whether a motion is set or not, and delivers only while one is: an app that started
// its updates before the motion was set gets them once it is.
static void Start(id manager, NSString *name, NSOperationQueue *queue, id handler, CMAttitudeReferenceFrame frame) {
    AttrappStream *stream = StreamOf(manager, name);
    stream.queue = queue;
    stream.handler = handler;
    stream.make = Maker(name);
    stream.frame = frame ?: CMAttitudeReferenceFrameXArbitraryZVertical;
    stream.yawBase = MomentAt(NSProcessInfo.processInfo.systemUptime).yaw;
    [stream startEvery:IntervalFor(manager, name)];
    Say(@"%@ updates every %.3f s%@", name, stream.interval, handler ? @" to a handler" : @", pulled");
}

static void Stop(id manager, NSString *name) {
    [ExistingStream(manager, name) stop];
}

static BOOL Available(id self, SEL _cmd) {
    return IsSet() ? YES : OriginalBool(self, _cmd);
}

static BOOL AccelerometerActive(id self, SEL _cmd) { return [ExistingStream(self, @"accelerometer") active] && IsSet(); }
static BOOL GyroActive(id self, SEL _cmd) { return [ExistingStream(self, @"gyro") active] && IsSet(); }
static BOOL MagnetometerActive(id self, SEL _cmd) { return [ExistingStream(self, @"magnetometer") active] && IsSet(); }
static BOOL DeviceMotionActive(id self, SEL _cmd) { return [ExistingStream(self, @"deviceMotion") active] && IsSet(); }

static void StartAccelerometerTo(id self, SEL _cmd, NSOperationQueue *queue, CMAccelerometerHandler handler) { Start(self, @"accelerometer", queue, handler, 0); }
static void StartGyroTo(id self, SEL _cmd, NSOperationQueue *queue, CMGyroHandler handler) { Start(self, @"gyro", queue, handler, 0); }
static void StartMagnetometerTo(id self, SEL _cmd, NSOperationQueue *queue, CMMagnetometerHandler handler) { Start(self, @"magnetometer", queue, handler, 0); }
static void StartDeviceMotionTo(id self, SEL _cmd, NSOperationQueue *queue, CMDeviceMotionHandler handler) { Start(self, @"deviceMotion", queue, handler, 0); }
static void StartDeviceMotionInFrameTo(id self, SEL _cmd, CMAttitudeReferenceFrame frame, NSOperationQueue *queue, CMDeviceMotionHandler handler) {
    Start(self, @"deviceMotion", queue, handler, frame);
}
static void StartAccelerometer(id self, SEL _cmd) { Start(self, @"accelerometer", nil, nil, 0); }
static void StartGyro(id self, SEL _cmd) { Start(self, @"gyro", nil, nil, 0); }
static void StartMagnetometer(id self, SEL _cmd) { Start(self, @"magnetometer", nil, nil, 0); }
static void StartDeviceMotion(id self, SEL _cmd) { Start(self, @"deviceMotion", nil, nil, 0); }
static void StartDeviceMotionInFrame(id self, SEL _cmd, CMAttitudeReferenceFrame frame) { Start(self, @"deviceMotion", nil, nil, frame); }
static void StopAccelerometer(id self, SEL _cmd) { Stop(self, @"accelerometer"); }
static void StopGyro(id self, SEL _cmd) { Stop(self, @"gyro"); }
static void StopMagnetometer(id self, SEL _cmd) { Stop(self, @"magnetometer"); }
static void StopDeviceMotion(id self, SEL _cmd) { Stop(self, @"deviceMotion"); }

static id AccelerometerData(id self, SEL _cmd) { return ExistingStream(self, @"accelerometer").latest; }
static id GyroData(id self, SEL _cmd) { return ExistingStream(self, @"gyro").latest; }
static id MagnetometerData(id self, SEL _cmd) { return ExistingStream(self, @"magnetometer").latest; }
static id DeviceMotion(id self, SEL _cmd) { return ExistingStream(self, @"deviceMotion").latest; }

static CMAttitudeReferenceFrame ReferenceFrame(id self, SEL _cmd) {
    AttrappStream *stream = ExistingStream(self, @"deviceMotion");
    return stream.frame ?: CMAttitudeReferenceFrameXArbitraryZVertical;
}

static CMAttitudeReferenceFrame AvailableFrames(id self, SEL _cmd) {
    if (!IsSet()) return ((CMAttitudeReferenceFrame (*)(id, SEL))Original(object_getClass(self), _cmd))(self, _cmd);
    return CMAttitudeReferenceFrameXArbitraryZVertical | CMAttitudeReferenceFrameXArbitraryCorrectedZVertical |
           CMAttitudeReferenceFrameXMagneticNorthZVertical | CMAttitudeReferenceFrameXTrueNorthZVertical;
}

// The Simulator's setter is a bare `ret`; a phone's keeps the interval, as the others do here, 100 Hz at the most.
static void SetMagnetometerInterval(id self, SEL _cmd, double interval) {
    objc_setAssociatedObject(self, @selector(magnetometerUpdateInterval), @(MAX(interval, 0.01)), OBJC_ASSOCIATION_RETAIN_NONATOMIC);
}

static double MagnetometerInterval(id self, SEL _cmd) {
    NSNumber *kept = objc_getAssociatedObject(self, @selector(magnetometerUpdateInterval));
    return kept ? kept.doubleValue : ((double (*)(id, SEL))Original(CMMotionManager.class, _cmd))(self, _cmd);
}

// A change of interval while the updates run takes effect at once, as on a phone.
static void SetInterval(id self, SEL _cmd, double interval) {
    ((void (*)(id, SEL, double))Original(CMMotionManager.class, _cmd))(self, _cmd, interval);
    NSString *name = [[NSStringFromSelector(_cmd) substringFromIndex:3] stringByReplacingOccurrencesOfString:@"UpdateInterval:" withString:@""];
    name = [[name substringToIndex:1].lowercaseString stringByAppendingString:[name substringFromIndex:1]];
    AttrappStream *stream = ExistingStream(self, name);
    if (stream.active) [stream startEvery:IntervalFor(self, name)];
}

#pragma mark - CMPedometer

static BOOL PedometerAvailable(id self, SEL _cmd) {
    return IsSet() ? YES : OriginalBool(self, _cmd);
}

// Updates: the steps since the date given, each time they change and at least every few seconds while walking, as a
// phone's come, on a queue of CoreMotion's choosing (here a queue of the library's).
static void StartPedometer(id self, SEL _cmd, NSDate *from, CMPedometerHandler handler) {
    if (!IsSet()) {
        ((void (*)(id, SEL, NSDate *, CMPedometerHandler))Original(CMPedometer.class, _cmd))(self, _cmd, from, handler);
        return;
    }
    double since = from ? from.timeIntervalSince1970 - Ahead() : MacNow();
    AttrappStream *stream = StreamOf(self, @"pedometer");
    [stream stop];
    WithPermission(^(BOOL allowed) {
        if (!allowed) {
            handler(nil, MotionError(CMErrorMotionActivityNotAuthorized));
            return;
        }
        stream.queue = nil;
        stream.lastSteps = -1;
        stream.lastCounted = nil;
        stream.handler = ^(CMPedometerData *data, NSError *error) { handler(data, error); };
        stream.make = ^id(AttrappStream *each, double uptime) {
            NSDictionary *motion = Motion(NULL);
            double now = Epoch(uptime);
            CMPedometerData *data = MakePedometerData(motion, since, now);
            // A change in the steps or the floors is told, at most once a second: floors climbed while standing too.
            NSString *counted = [NSString stringWithFormat:@"%@ %@ %@", data.numberOfSteps, data.floorsAscended, data.floorsDescended];
            BOOL changed = ![counted isEqual:each.lastCounted] && uptime - each.lastCalled >= 1;
            BOOL due = uptime - each.lastCalled >= 2.5 && Stepping(Gait(motion)[@"kind"]);
            if (!changed && !due && each.lastSteps >= 0) return nil;
            each.lastCounted = counted;
            each.lastSteps = data.numberOfSteps.integerValue;
            each.lastCalled = uptime;
            return data;
        };
        [stream startEvery:0.5];
    });
}

static void StopPedometer(id self, SEL _cmd) {
    if (!ExistingStream(self, @"pedometer")) ((void (*)(id, SEL))Original(CMPedometer.class, _cmd))(self, _cmd);
    [ExistingStream(self, @"pedometer") stop];
}

static void QueryPedometer(id self, SEL _cmd, NSDate *from, NSDate *to, CMPedometerHandler handler) {
    if (!IsSet()) {
        ((void (*)(id, SEL, NSDate *, NSDate *, CMPedometerHandler))Original(CMPedometer.class, _cmd))(self, _cmd, from, to, handler);
        return;
    }
    WithPermission(^(BOOL allowed) {
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_DEFAULT, 0), ^{
            double ahead = Ahead();
            if (!allowed) handler(nil, MotionError(CMErrorMotionActivityNotAuthorized));
            else handler(MakePedometerData(Motion(NULL), from.timeIntervalSince1970 - ahead, MIN(to.timeIntervalSince1970 - ahead, MacNow())), nil);
        });
    });
}

// Pause and resume, when a walk or a run begins or ends.
static void StartPedometerEvents(id self, SEL _cmd, CMPedometerEventHandler handler) {
    if (!IsSet()) {
        ((void (*)(id, SEL, CMPedometerEventHandler))Original(CMPedometer.class, _cmd))(self, _cmd, handler);
        return;
    }
    AttrappStream *stream = StreamOf(self, @"pedometerEvents");
    WithPermission(^(BOOL allowed) {
        if (!allowed) {
            handler(nil, MotionError(CMErrorMotionActivityNotAuthorized));
            return;
        }
        stream.lastKind = nil;
        stream.handler = ^(CMPedometerEvent *event, NSError *error) { handler(event, error); };
        stream.make = ^id(AttrappStream *each, double uptime) {
            NSDictionary *gait = Gait(Motion(NULL));
            NSString *kind = Stepping(gait[@"kind"]) ? @"moving" : @"still";
            NSString *before = each.lastKind;
            each.lastKind = kind;
            if (!before || [before isEqual:kind]) return nil;
            return MakePedometerEvent(Number(gait[@"since"], Epoch(uptime)), [kind isEqual:@"moving"] ? CMPedometerEventTypeResume : CMPedometerEventTypePause);
        };
        [stream startEvery:0.25];
    });
}

static void StopPedometerEvents(id self, SEL _cmd) {
    if (!ExistingStream(self, @"pedometerEvents")) ((void (*)(id, SEL))Original(CMPedometer.class, _cmd))(self, _cmd);
    [ExistingStream(self, @"pedometerEvents") stop];
}

#pragma mark - CMAltimeter

static void StartRelativeAltitude(id self, SEL _cmd, NSOperationQueue *queue, CMAltitudeHandler handler) {
    if (!IsSet()) {
        ((void (*)(id, SEL, NSOperationQueue *, CMAltitudeHandler))Original(CMAltimeter.class, _cmd))(self, _cmd, queue, handler);
        return;
    }
    AttrappStream *stream = StreamOf(self, @"relativeAltitude");
    [stream stop];
    WithPermission(^(BOOL allowed) {
        if (!allowed) {
            [queue addOperationWithBlock:^{ handler(nil, MotionError(CMErrorMotionActivityNotAuthorized)); }];
            return;
        }
        stream.queue = queue;
        stream.handler = handler;
        stream.heightBase = MomentAt(NSProcessInfo.processInfo.systemUptime).height;
        stream.make = ^id(AttrappStream *each, double uptime) {
            Moment moment = MomentAt(uptime);
            double ground = Number(Motion(NULL)[@"ground"], 0);
            return MakeAltitude(moment.height - each.heightBase, ground + moment.height, uptime);
        };
        [stream startEvery:1.0];
    });
}

static void StopRelativeAltitude(id self, SEL _cmd) {
    if (!ExistingStream(self, @"relativeAltitude")) ((void (*)(id, SEL))Original(CMAltimeter.class, _cmd))(self, _cmd);
    [ExistingStream(self, @"relativeAltitude") stop];
}

static void StartAbsoluteAltitude(id self, SEL _cmd, NSOperationQueue *queue, CMAbsoluteAltitudeHandler handler) {
    if (!IsSet()) {
        ((void (*)(id, SEL, NSOperationQueue *, CMAbsoluteAltitudeHandler))Original(CMAltimeter.class, _cmd))(self, _cmd, queue, handler);
        return;
    }
    AttrappStream *stream = StreamOf(self, @"absoluteAltitude");
    [stream stop];
    WithPermission(^(BOOL allowed) {
        if (!allowed) {
            [queue addOperationWithBlock:^{ handler(nil, MotionError(CMErrorMotionActivityNotAuthorized)); }];
            return;
        }
        stream.queue = queue;
        stream.handler = handler;
        stream.make = ^id(AttrappStream *each, double uptime) {
            return MakeAbsoluteAltitude(Number(Motion(NULL)[@"ground"], 0) + MomentAt(uptime).height, uptime);
        };
        [stream startEvery:1.0];
    });
}

static void StopAbsoluteAltitude(id self, SEL _cmd) {
    if (!ExistingStream(self, @"absoluteAltitude")) ((void (*)(id, SEL))Original(CMAltimeter.class, _cmd))(self, _cmd);
    [ExistingStream(self, @"absoluteAltitude") stop];
}

#pragma mark - CMMotionActivityManager

// The activity now, at once, then each time it changes.
static void StartActivities(id self, SEL _cmd, NSOperationQueue *queue, CMMotionActivityHandler handler) {
    if (!IsSet()) {
        ((void (*)(id, SEL, NSOperationQueue *, CMMotionActivityHandler))Original(CMMotionActivityManager.class, _cmd))(self, _cmd, queue, handler);
        return;
    }
    AttrappStream *stream = StreamOf(self, @"activity");
    [stream stop];
    WithPermission(^(BOOL allowed) {
        if (!allowed) return;                    // a phone's handler is not called then either; the query says why
        stream.queue = queue;
        stream.lastKind = nil;
        stream.handler = ^(CMMotionActivity *activity, NSError *error) { handler(activity); };
        stream.make = ^id(AttrappStream *each, double uptime) {
            NSDictionary *gait = Gait(Motion(NULL));
            NSString *kind = [gait[@"kind"] isKindOfClass:NSString.class] ? gait[@"kind"] : @"still";
            NSString *mark = [NSString stringWithFormat:@"%@ %@", kind, gait[@"since"]];
            if ([each.lastKind isEqual:mark]) return nil;
            each.lastKind = mark;
            return MakeActivity(kind, Number(gait[@"since"], Epoch(uptime)), uptime);
        };
        [stream startEvery:0.25];
    });
}

static void StopActivities(id self, SEL _cmd) {
    if (!ExistingStream(self, @"activity")) ((void (*)(id, SEL))Original(CMMotionActivityManager.class, _cmd))(self, _cmd);
    [ExistingStream(self, @"activity") stop];
}

// Every activity that began or lasted in the time asked about, oldest first.
static void QueryActivities(id self, SEL _cmd, NSDate *from, NSDate *to, NSOperationQueue *queue, CMMotionActivityQueryHandler handler) {
    if (!IsSet()) {
        ((void (*)(id, SEL, NSDate *, NSDate *, NSOperationQueue *, CMMotionActivityQueryHandler))Original(CMMotionActivityManager.class, _cmd))(
            self, _cmd, from, to, queue, handler);
        return;
    }
    WithPermission(^(BOOL allowed) {
        if (!allowed) {
            [queue addOperationWithBlock:^{ handler(nil, MotionError(CMErrorMotionActivityNotAuthorized)); }];
            return;
        }
        NSArray *segments = Segments(Motion(NULL));
        NSMutableArray *found = [NSMutableArray array];
        double ahead = Ahead(), start = from.timeIntervalSince1970 - ahead, end = to.timeIntervalSince1970 - ahead;
        double uptime = NSProcessInfo.processInfo.systemUptime;
        for (NSUInteger index = 0; index < segments.count; index++) {
            double since = Number(segments[index][@"since"], 0), until = index + 1 < segments.count ? Number(segments[index + 1][@"since"], end) : end;
            if (until < start || since > end) continue;
            [found addObject:MakeActivity(segments[index][@"kind"], since, uptime - (MacNow() - since))];
        }
        [queue addOperationWithBlock:^{ handler(found, nil); }];
    });
}

#pragma mark - CMHeadphoneMotionManager: relatived's part

// The service's part for one manager: while CoreMotion streams (its internal object's _deviceMotionStreaming or
// _statusStreaming, set when it would have connected), a timer on the manager's own queue, which its private methods
// insist on, tells it of the connection as the device's headphones are put on or taken off, and of a sample every 1/25 s
// while they are on and its motion streams.
@interface AttrappHeadphoneLink : NSObject
@property (nonatomic, weak) id manager;
@property (nonatomic) dispatch_source_t timer;
@property (nonatomic) BOOL connected, allowed;
@property (nonatomic) double askedAt;
@end

@implementation AttrappHeadphoneLink

- (void)dealloc {
    if (_timer) dispatch_source_cancel(_timer);
}

@end

static const void *LinkKey = &LinkKey;
static const double HeadphoneInterval = 1.0 / 25;

static id IvarOf(id object, const char *name) {
    Ivar ivar = object ? class_getInstanceVariable(object_getClass(object), name) : NULL;
    return ivar ? object_getIvar(object, ivar) : nil;
}

static BOOL FlagOf(id object, const char *name) {
    Ivar ivar = object ? class_getInstanceVariable(object_getClass(object), name) : NULL;
    return ivar && *((BOOL *)((char *)(__bridge void *)object + ivar_getOffset(ivar)));
}

static NSString *HeadphoneKey(const char *symbol, NSString *otherwise) {
    NSString *__unsafe_unretained *named = (NSString *__unsafe_unretained *)dlsym(RTLD_DEFAULT, symbol);
    return named && *named ? *named : otherwise;
}

// Motion & Fitness, which relatived would check: what TCC says, read as the app may read it, or with no device what
// ATTRAPP_MOTION_PERMISSION says.
static BOOL HeadphonesAllowed(void) {
    const char *given = getenv("ATTRAPP_MOTION_PERMISSION");
    if (given && *given) return !strcmp(given, "granted");
    return CMHeadphoneMotionManager.authorizationStatus == CMAuthorizationStatusAuthorized;
}

static void HeadphoneTick(AttrappHeadphoneLink *link) {
    id manager = link.manager, internal = IvarOf(manager, "_internal");
    if (!internal) return;
    BOOL streaming = FlagOf(internal, "_deviceMotionStreaming"), status = FlagOf(internal, "_statusStreaming");
    double uptime = NSProcessInfo.processInfo.systemUptime;
    if (uptime - link.askedAt > 1) {
        link.allowed = HeadphonesAllowed();
        link.askedAt = uptime;
    }
    NSDictionary *headphones = Dictionary(Motion(NULL)[@"headphones"]);
    BOOL on = [headphones[@"connected"] boolValue] && link.allowed;
    if (status && on != link.connected) {
        link.connected = on;
        Say(@"headphones %@", on ? @"put on: connected" : @"taken off: disconnected");
        NSString *type = HeadphoneKey("kCMHeadphoneEventTypeKey", @"EventType");
        NSDictionary *event = on ? @{type: HeadphoneKey("kCMHeadphoneEventTypeConnect", @"Connect"),
                                     HeadphoneKey("kCMHeadphoneAvailableReferenceFramesKey", @"AvailableReferenceFrames"): @(CMAttitudeReferenceFrameXArbitraryZVertical)}
                                 : @{type: HeadphoneKey("kCMHeadphoneEventTypeDisconnect", @"Disconnect")};
        ((void (*)(id, SEL, id))objc_msgSend)(manager, sel_registerName("onStatusEventPrivate:"), event);
    }
    if (!on || !streaming || !link.connected) return;
    int location = [headphones[@"location"] isEqual:@"right"] ? 2 : 1;
    ((void (*)(id, SEL, id))objc_msgSend)(manager, sel_registerName("onDeviceMotionPrivate:"), MakeHeadMotion(HeadAt(uptime), uptime, location));
}

// After CoreMotion resumed or paused its streaming: the service on while either streams, off when neither does.
static void Link(id manager) {
    id internal = IvarOf(manager, "_internal");
    BOOL streaming = FlagOf(internal, "_deviceMotionStreaming"), status = FlagOf(internal, "_statusStreaming");
    AttrappHeadphoneLink *link = objc_getAssociatedObject(manager, LinkKey);
    if (!status) link.connected = NO;
    if (!streaming && !status) {
        if (link.timer) {
            dispatch_source_cancel(link.timer);
            link.timer = nil;
            Say(@"headphones: the service let go");
        }
        return;
    }
    if (!link) {
        link = [AttrappHeadphoneLink new];
        link.manager = manager;
        link.askedAt = -1e9;
        objc_setAssociatedObject(manager, LinkKey, link, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
    }
    if (link.timer) return;
    dispatch_queue_t queue = IvarOf(internal, "_dispatchQueue");
    link.timer = dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER, 0, 0, queue);
    dispatch_source_set_timer(link.timer, DISPATCH_TIME_NOW, (uint64_t)(HeadphoneInterval * NSEC_PER_SEC), (uint64_t)(HeadphoneInterval * NSEC_PER_SEC / 20));
    __weak AttrappHeadphoneLink *weak = link;
    dispatch_source_set_event_handler(link.timer, ^{ HeadphoneTick(weak); });
    dispatch_resume(link.timer);
    Say(@"headphones: the service is on, for %@", streaming ? @"the motion" : @"the connection");
}

// -resumeDeviceMotionStreamingPrivate, -pauseDeviceMotionStreamingPrivate, -resumeStatusStreamingPrivate and
// -pauseStatusStreamingPrivate: CoreMotion's own, then the service follows.
static void Streamed(id self, SEL _cmd) {
    IMP original = Original(CMHeadphoneMotionManager.class, _cmd);
    if (original) ((void (*)(id, SEL))original)(self, _cmd);
    Link(self);
}

// With no device there is no tccd: CoreMotion's own question, which the headphones' start asks before it goes on
// whatever the answer, goes on at once when ATTRAPP_MOTION_PERMISSION answers instead.
static void AskedNobody(id self, SEL _cmd, BOOL allowingMac, void (^block)(void)) {
    void (^then)(void) = [block copy];             // CoreMotion's is on its stack
    if (then) dispatch_async(dispatch_get_global_queue(QOS_CLASS_DEFAULT, 0), then);
}

#pragma mark - CLLocationManager's heading: locationd's compass

// What -[CLHeading initWithClientHeading:] is handed, as CLHeadingInternal keeps it and CLHeading's getters and
// -encodeWithCoder: read it (88 bytes): the field in microtesla, the magnetic and the true heading and their accuracy in
// degrees, the time from the reference date, then 28 bytes of locationd's that CLHeading neither reads nor codes, and the
// heading's mode.
typedef struct {
    double x, y, z;
    double magneticHeading, trueHeading, accuracy;
    double timestamp;
    unsigned char unread[28];
    int headingMode;
} ClientHeading;
_Static_assert(sizeof(ClientHeading) == 88, "CLHeading's client heading is 88 bytes");

// A calibrated compass's accuracy, as the device motion's in a frame toward north: the motion's field is exact.
static const double CompassAccuracy = 5;
// How often the heading is looked at for a change (not measured on a phone).
static const double CompassInterval = 1.0 / 25;

// The World Magnetic Model that CoreLocation carries for locationd, Support/WMM.dat in its bundle (WMM-2025 in iOS
// 27.2, in the text form NOAA publishes), read once: the Gauss coefficients to degree 12 in nanotesla at the model's
// epoch, and how much each changes in a year.
enum { ModelDegree = 12 };
typedef struct {
    double epoch;
    double g[ModelDegree + 1][ModelDegree + 1], h[ModelDegree + 1][ModelDegree + 1];
    double dg[ModelDegree + 1][ModelDegree + 1], dh[ModelDegree + 1][ModelDegree + 1];
} MagneticModel;

static const MagneticModel *Model(void) {
    static MagneticModel model;
    static BOOL read;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        Class manager = objc_getClass("CLLocationManager");
        NSString *path = [[NSBundle bundleForClass:manager].bundlePath stringByAppendingPathComponent:@"Support/WMM.dat"];
        NSString *text = manager ? [NSString stringWithContentsOfFile:path encoding:NSASCIIStringEncoding error:NULL] : nil;
        int coefficients = 0;
        for (NSString *line in [text componentsSeparatedByCharactersInSet:NSCharacterSet.newlineCharacterSet]) {
            int n, m;
            double g, h, dg, dh;
            if (!model.epoch) sscanf(line.UTF8String, "%lf", &model.epoch);
            else if (sscanf(line.UTF8String, "%d %d %lf %lf %lf %lf", &n, &m, &g, &h, &dg, &dh) == 6 && n >= 1 && n <= ModelDegree && m >= 0 && m <= n) {
                model.g[n][m] = g;
                model.h[n][m] = h;
                model.dg[n][m] = dg;
                model.dh[n][m] = dh;
                coefficients++;
            }
        }
        read = model.epoch > 0 && coefficients == ModelDegree * (ModelDegree + 3) / 2;
        Say(@"the World Magnetic Model of %.1f from %@: %@", model.epoch, path, read ? @"read" : @"not read; no true heading");
    });
    return read ? &model : NULL;
}

// The model's field at a geodetic latitude and longitude (degrees), a height above the ellipsoid (kilometres) and a
// decimal year, by the equations of the WMM's report: the place in geocentric spherical coordinates, Schmidt's
// semi-normalised Legendre functions by Gauss's recursion, the sums of the spherical harmonics, and the field turned
// back into geodetic north, east and down. Into out: those three in nanotesla and the declination in degrees.
static BOOL FieldOfTheEarth(double latitude, double longitude, double kilometres, double year, double out[4]) {
    const MagneticModel *model = Model();
    if (!model) return NO;
    enum { N = ModelDegree };
    const double a = 6378.137, flattening = 1 / 298.257223563, e2 = flattening * (2 - flattening), reference = 6371.2;
    double phi = latitude * M_PI / 180, lambda = longitude * M_PI / 180;
    double rc = a / sqrt(1 - e2 * sin(phi) * sin(phi));
    double p = (rc + kilometres) * cos(phi), z = (rc * (1 - e2) + kilometres) * sin(phi);
    double r = sqrt(p * p + z * z), geocentric = asin(z / r);
    double c = sin(geocentric), s = cos(geocentric);            // the cosine and the sine of the colatitude
    double P[N + 1][N + 1] = {{0}}, dP[N + 1][N + 1] = {{0}}, S[N + 1][N + 1] = {{0}};
    P[0][0] = S[0][0] = 1;
    for (int n = 1; n <= N; n++) {
        S[n][0] = S[n - 1][0] * (2 * n - 1) / n;
        for (int m = 0; m <= n; m++) {
            if (m > 0) S[n][m] = S[n][m - 1] * sqrt((double)(n - m + 1) * (m == 1 ? 2 : 1) / (n + m));
            if (n == m) {
                P[n][m] = s * P[n - 1][m - 1];
                dP[n][m] = s * dP[n - 1][m - 1] + c * P[n - 1][m - 1];
            } else {
                double k = n > 1 ? ((n - 1) * (n - 1) - m * m) / (double)((2 * n - 1) * (2 * n - 3)) : 0;
                P[n][m] = c * P[n - 1][m] - (n > 1 ? k * P[n - 2][m] : 0);
                dP[n][m] = c * dP[n - 1][m] - s * P[n - 1][m] - (n > 1 ? k * dP[n - 2][m] : 0);
            }
        }
    }
    double t = year - model->epoch, ratio = reference / r, power = ratio * ratio, radial = 0, south = 0, east = 0;
    for (int n = 1; n <= N; n++) {
        power *= ratio;
        for (int m = 0; m <= n; m++) {
            double g = (model->g[n][m] + t * model->dg[n][m]) * S[n][m], h = (model->h[n][m] + t * model->dh[n][m]) * S[n][m];
            double cm = cos(m * lambda), sm = sin(m * lambda);
            radial += power * (n + 1) * (g * cm + h * sm) * P[n][m];
            south -= power * (g * cm + h * sm) * dP[n][m];
            east += power * m * (g * sm - h * cm) * P[n][m];
        }
    }
    if (s < 1e-10) return NO;                                    // at a pole east is nowhere
    double north = -south, down = -radial, psi = geocentric - phi;
    out[0] = north * cos(psi) - down * sin(psi);
    out[1] = east / s;
    out[2] = north * sin(psi) + down * cos(psi);
    out[3] = atan2(out[1], out[0]) * 180 / M_PI;
    return YES;
}

// For the probe: the model's field and declination at a place and time, as the WMM's published test values give them.
__attribute__((visibility("default"))) BOOL AttrappMotionFieldOfTheEarth(double latitude, double longitude, double kilometres, double year,
                                                                         double *out) {
    return FieldOfTheEarth(latitude, longitude, kilometres, year, out);
}

// Where the manager was last told it is: CLLocationManagerInternal keeps the last location it handed on in fLocation,
// a CLClientLocation (two ints, the coordinate, the horizontal accuracy, the altitude, …), whose horizontal accuracy is
// negative while it has none. Its type is checked before it is read.
static BOOL WhereTheManagerIs(id manager, double *latitude, double *longitude, double *metres) {
    static const char *expected = "{?=\"padding1\"i\"suitability\"i\"coordinate\"{?=\"latitude\"d\"longitude\"d}\"horizontalAccuracy\"d\"altitude\"d";
    id internal = IvarOf(manager, "_internal");
    Ivar ivar = internal ? class_getInstanceVariable(object_getClass(internal), "fLocation") : NULL;
    const char *type = ivar ? ivar_getTypeEncoding(ivar) : NULL;
    if (!type || strncmp(type, expected, strlen(expected))) return NO;
    const double *location = (const double *)((const char *)(__bridge void *)internal + ivar_getOffset(ivar) + 8);
    if (location[2] < 0) return NO;
    *latitude = location[0];
    *longitude = location[1];
    *metres = location[3];
    return YES;
}

static id MakeHeading(Moment moment, double magnetic, double trueHeading) {
    ClientHeading heading = {0};
    heading.x = moment.field.x;
    heading.y = moment.field.y;
    heading.z = moment.field.z;
    heading.magneticHeading = magnetic;
    heading.trueHeading = trueHeading;
    heading.accuracy = CompassAccuracy;
    heading.timestamp = NSDate.date.timeIntervalSinceReferenceDate;    // the app's clock, as the library's other dates
    return ((id (*)(id, SEL, ClientHeading))objc_msgSend)([objc_getClass("CLHeading") alloc], sel_registerName("initWithClientHeading:"), heading);
}

@interface AttrappCompass : NSObject
@property (nonatomic, weak) id manager;
@property (nonatomic) id silo;                   // the manager's CLSilo, which CoreLocation hands its events on
@property (atomic) NSInteger round;              // which start the looks belong to: a stop or another start ends them
@property (nonatomic) double last;               // the magnetic heading last handed on, or -1 before the first
@property (atomic) id latest;                    // that CLHeading, which -heading answers
@end

@implementation AttrappCompass
@end

static const void *CompassKey = &CompassKey;
static IMP HeadingAvailableAsked, InstanceHeadingAvailableAsked, HeadingAsked;

static void LookAtTheHeading(AttrappCompass *compass, NSInteger round);

// The next look, handed to the silo with -async:, as CoreLocation hands it its events, once the interval has passed;
// one at a time, so that a silo whose thread is busy is not handed a heap of them. (CLRunLoopSilo's own
// -afterInterval:async: sends -async: to its NSRunLoop, which has none, and ends the app.)
static void LookAgain(AttrappCompass *compass, NSInteger round, double seconds) {
    __weak AttrappCompass *weak = compass;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(seconds * NSEC_PER_SEC)), dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        AttrappCompass *strong = weak;
        if (!strong || round != strong.round) return;
        void (^look)(void) = ^{ LookAtTheHeading(weak, round); };
        SEL async = sel_registerName("async:");
        if ([strong.silo respondsToSelector:async]) ((void (*)(id, SEL, id))objc_msgSend)(strong.silo, async, look);
        else dispatch_async(dispatch_get_main_queue(), look);
    });
}

// On the manager's silo: the heading now, referenced from the side of the phone that headingOrientation says is up
// (portrait, upside down, landscape left with the phone's right side up, landscape right), handed on when it has
// moved by the filter, then another look.
static void LookAtTheHeading(AttrappCompass *compass, NSInteger round) {
    id manager = compass.manager;
    if (!manager || round != compass.round) return;
    if (IsSet()) {
        Moment moment = MomentAt(NSProcessInfo.processInfo.systemUptime);
        int orientation = ((int (*)(id, SEL))objc_msgSend)(manager, sel_registerName("headingOrientation"));
        double magnetic = fmod(Compass(moment.yaw) + (orientation == 2 ? 180 : orientation == 3 ? 90 : orientation == 4 ? 270 : 0), 360);
        double filter = ((double (*)(id, SEL))objc_msgSend)(manager, sel_registerName("headingFilter"));
        if (compass.last < 0 || filter <= 0 || fabs(remainder(magnetic - compass.last, 360)) >= filter) {
            double latitude, longitude, metres, field[4], trueHeading = -1;
            if (WhereTheManagerIs(manager, &latitude, &longitude, &metres)
                && FieldOfTheEarth(latitude, longitude, metres / 1000, 1970 + MacNow() / (365.2425 * 86400), field))
                trueHeading = fmod(magnetic + field[3] + 360, 360);
            id heading = MakeHeading(moment, magnetic, trueHeading);
            compass.last = magnetic;
            compass.latest = heading;
            id delegate = ((id (*)(id, SEL))objc_msgSend)(manager, sel_registerName("delegate"));
            SEL told = sel_registerName("locationManager:didUpdateHeading:");
            if ([delegate respondsToSelector:told]) ((void (*)(id, SEL, id, id))objc_msgSend)(delegate, told, manager, heading);
        }
    }
    LookAgain(compass, round, CompassInterval);
}

// Each start begins a new round of looks, whose first hands on the heading as it is; a phone's first comes as soon.
static void StartHeading(id self, SEL _cmd) {
    AttrappCompass *compass;
    @synchronized (self) {
        compass = objc_getAssociatedObject(self, CompassKey);
        if (!compass) {
            compass = [AttrappCompass new];
            compass.manager = self;
            objc_setAssociatedObject(self, CompassKey, compass, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
        }
    }
    compass.silo = IvarOf(IvarOf(self, "_internal"), "fSilo");
    compass.round += 1;
    compass.last = -1;
    LookAgain(compass, compass.round, 0);
    Say(@"heading updates, looked at every %.3f s, filter %.1f, on %@", CompassInterval,
        ((double (*)(id, SEL))objc_msgSend)(self, sel_registerName("headingFilter")), compass.silo ? NSStringFromClass([compass.silo class]) : @"the main queue");
}

static void StopHeading(id self, SEL _cmd) {
    AttrappCompass *compass = objc_getAssociatedObject(self, CompassKey);
    compass.round += 1;
}

// While a motion is set the library is the compass: the newest heading it handed on, or nil before the first.
static id Heading(id self, SEL _cmd) {
    if (IsSet()) return [objc_getAssociatedObject(self, CompassKey) latest];
    return HeadingAsked ? ((id (*)(id, SEL))HeadingAsked)(self, _cmd) : nil;
}

static BOOL HeadingAvailable(id self, SEL _cmd) {
    return IsSet() || (HeadingAvailableAsked && ((BOOL (*)(id, SEL))HeadingAvailableAsked)(self, _cmd));
}

static BOOL InstanceHeadingAvailable(id self, SEL _cmd) {
    return IsSet() || (InstanceHeadingAvailableAsked && ((BOOL (*)(id, SEL))InstanceHeadingAvailableAsked)(self, _cmd));
}

static IMP Swap(Class target, const char *name, IMP replacement) {
    Method method = class_getInstanceMethod(target, sel_registerName(name));
    if (!method) {
        Say(@"%s has no %s", class_getName(target), name);
        return NULL;
    }
    return method_setImplementation(method, replacement);
}

// On the main thread, at the start or once CoreLocation is loaded, if the app did not link it.
static BOOL CompassTaken;

static void TakeTheCompass(void) {
    Class manager = objc_getClass("CLLocationManager");
    if (CompassTaken || !manager) return;
    CompassTaken = YES;
    HeadingAvailableAsked = Swap(object_getClass(manager), "headingAvailable", (IMP)HeadingAvailable);
    InstanceHeadingAvailableAsked = Swap(manager, "headingAvailable", (IMP)InstanceHeadingAvailable);
    HeadingAsked = Swap(manager, "heading", (IMP)Heading);
    Swap(manager, "startUpdatingHeading", (IMP)StartHeading);
    Swap(manager, "stopUpdatingHeading", (IMP)StopHeading);
}

static void ImageAdded(const struct mach_header *header, intptr_t slide) {
    Dl_info info;
    if (!CompassTaken && dladdr(header, &info) && info.dli_fname && strstr(info.dli_fname, "/CoreLocation.framework/"))
        dispatch_async(dispatch_get_main_queue(), ^{ TakeTheCompass(); });
}

#pragma mark - Taking the classes

static void Take(Class class, BOOL meta, NSString *name, IMP replacement) {
    Class target = meta ? object_getClass(class) : class;
    SEL selector = NSSelectorFromString(name);
    Method method = class_getInstanceMethod(target, selector);
    if (!method) {
        Say(@"%s has no %@", class_getName(class), name);
        return;
    }
    Originals[[NSString stringWithFormat:@"%s %@", class_getName(target), name]] = [NSValue valueWithPointer:method_getImplementation(method)];
    Originals[[NSString stringWithFormat:@"%s %@", class_getName(class), name]] = [NSValue valueWithPointer:method_getImplementation(method)];
    method_setImplementation(method, replacement);
}

__attribute__((constructor)) static void TakeTheMotion(void) {
    Originals = [NSMutableDictionary dictionary];
    Class manager = CMMotionManager.class;
    for (NSString *name in @[@"isAccelerometerAvailable", @"isGyroAvailable", @"isMagnetometerAvailable", @"isDeviceMotionAvailable"])
        Take(manager, NO, name, (IMP)Available);
    Take(manager, NO, @"isAccelerometerActive", (IMP)AccelerometerActive);
    Take(manager, NO, @"isGyroActive", (IMP)GyroActive);
    Take(manager, NO, @"isMagnetometerActive", (IMP)MagnetometerActive);
    Take(manager, NO, @"isDeviceMotionActive", (IMP)DeviceMotionActive);
    Take(manager, NO, @"startAccelerometerUpdatesToQueue:withHandler:", (IMP)StartAccelerometerTo);
    Take(manager, NO, @"startGyroUpdatesToQueue:withHandler:", (IMP)StartGyroTo);
    Take(manager, NO, @"startMagnetometerUpdatesToQueue:withHandler:", (IMP)StartMagnetometerTo);
    Take(manager, NO, @"startDeviceMotionUpdatesToQueue:withHandler:", (IMP)StartDeviceMotionTo);
    Take(manager, NO, @"startDeviceMotionUpdatesUsingReferenceFrame:toQueue:withHandler:", (IMP)StartDeviceMotionInFrameTo);
    Take(manager, NO, @"startAccelerometerUpdates", (IMP)StartAccelerometer);
    Take(manager, NO, @"startGyroUpdates", (IMP)StartGyro);
    Take(manager, NO, @"startMagnetometerUpdates", (IMP)StartMagnetometer);
    Take(manager, NO, @"startDeviceMotionUpdates", (IMP)StartDeviceMotion);
    Take(manager, NO, @"startDeviceMotionUpdatesUsingReferenceFrame:", (IMP)StartDeviceMotionInFrame);
    Take(manager, NO, @"stopAccelerometerUpdates", (IMP)StopAccelerometer);
    Take(manager, NO, @"stopGyroUpdates", (IMP)StopGyro);
    Take(manager, NO, @"stopMagnetometerUpdates", (IMP)StopMagnetometer);
    Take(manager, NO, @"stopDeviceMotionUpdates", (IMP)StopDeviceMotion);
    Take(manager, NO, @"accelerometerData", (IMP)AccelerometerData);
    Take(manager, NO, @"gyroData", (IMP)GyroData);
    Take(manager, NO, @"magnetometerData", (IMP)MagnetometerData);
    Take(manager, NO, @"deviceMotion", (IMP)DeviceMotion);
    Take(manager, NO, @"attitudeReferenceFrame", (IMP)ReferenceFrame);
    Take(manager, YES, @"availableAttitudeReferenceFrames", (IMP)AvailableFrames);
    Take(manager, NO, @"setMagnetometerUpdateInterval:", (IMP)SetMagnetometerInterval);
    Take(manager, NO, @"magnetometerUpdateInterval", (IMP)MagnetometerInterval);
    for (NSString *name in @[@"setAccelerometerUpdateInterval:", @"setGyroUpdateInterval:", @"setDeviceMotionUpdateInterval:"])
        Take(manager, NO, name, (IMP)SetInterval);

    Class pedometer = CMPedometer.class;
    for (NSString *name in @[@"isStepCountingAvailable", @"isDistanceAvailable", @"isFloorCountingAvailable", @"isPaceAvailable", @"isCadenceAvailable",
                             @"isPedometerEventTrackingAvailable"])
        Take(pedometer, YES, name, (IMP)PedometerAvailable);
    Take(pedometer, NO, @"startPedometerUpdatesFromDate:withHandler:", (IMP)StartPedometer);
    Take(pedometer, NO, @"stopPedometerUpdates", (IMP)StopPedometer);
    Take(pedometer, NO, @"queryPedometerDataFromDate:toDate:withHandler:", (IMP)QueryPedometer);
    Take(pedometer, NO, @"startPedometerEventUpdatesWithHandler:", (IMP)StartPedometerEvents);
    Take(pedometer, NO, @"stopPedometerEventUpdates", (IMP)StopPedometerEvents);

    Class altimeter = CMAltimeter.class;
    Take(altimeter, YES, @"isRelativeAltitudeAvailable", (IMP)PedometerAvailable);
    Take(altimeter, YES, @"isAbsoluteAltitudeAvailable", (IMP)PedometerAvailable);
    Take(altimeter, NO, @"startRelativeAltitudeUpdatesToQueue:withHandler:", (IMP)StartRelativeAltitude);
    Take(altimeter, NO, @"stopRelativeAltitudeUpdates", (IMP)StopRelativeAltitude);
    Take(altimeter, NO, @"startAbsoluteAltitudeUpdatesToQueue:withHandler:", (IMP)StartAbsoluteAltitude);
    Take(altimeter, NO, @"stopAbsoluteAltitudeUpdates", (IMP)StopAbsoluteAltitude);

    Class activities = CMMotionActivityManager.class;
    Take(activities, YES, @"isActivityAvailable", (IMP)PedometerAvailable);
    Take(activities, NO, @"startActivityUpdatesToQueue:withHandler:", (IMP)StartActivities);
    Take(activities, NO, @"stopActivityUpdates", (IMP)StopActivities);
    Take(activities, NO, @"queryActivityStartingFromDate:toDate:toQueue:withHandler:", (IMP)QueryActivities);

    Class headphones = CMHeadphoneMotionManager.class;
    Take(headphones, NO, @"isDeviceMotionAvailable", (IMP)Available);
    for (NSString *name in @[@"resumeDeviceMotionStreamingPrivate", @"pauseDeviceMotionStreamingPrivate", @"resumeStatusStreamingPrivate",
                             @"pauseStatusStreamingPrivate"])
        Take(headphones, NO, name, (IMP)Streamed);
    const char *given = getenv("ATTRAPP_MOTION_PERMISSION");
    if (given && *given) Take(NSClassFromString(@"CMMotionUtils"), YES, @"tccServiceMotionAccessAllowingMac:block:", (IMP)AskedNobody);

    TakeTheCompass();
    if (!CompassTaken) _dyld_register_func_for_add_image(ImageAdded);

    Say(@"in %@: motion from %@, %@", NSBundle.mainBundle.bundleIdentifier ?: NSProcessInfo.processInfo.processName, Folder(),
        IsSet() ? @"set" : @"none set yet");
}
