// A tool that asks CoreMotion for everything an app can ask it, the ways an app asks, and CoreLocation for the
// compass (TODO T50). Run in a booted
// device with `simctl spawn`, it says what the Simulator answers; run against the Simulator runtime with no device
// and attrapp's motion library in it (experiments/motion_device.py `probe`), it is how the library is tried without
// a boot.
//
//   probe ask SECONDS       start every update, wait that long, print one line of JSON and end
//   probe                   start every update, then for each line `ask SECONDS` on standard input, print one line
//                           of JSON about those seconds; end at `quit` or at the end of the input. `headphones stop`
//                           and `headphones start` stop and start the headphones' updates, and `compass stop` and
//                           `compass start` the first compass's, and say so in a line; `field LATITUDE LONGITUDE
//                           KILOMETRES YEAR` prints what the library's World Magnetic Model makes of that place
//
// The JSON has, for each kind: whether it is available, its authorization, how many samples came in the window, at
// what interval, on which queue, the newest one, and how its timestamps stand to ProcessInfo's systemUptime. For AirPods
// (CMHeadphoneMotionManager, started as an app starts it, with a delegate) also what the delegate was told, on which
// queue, and the largest rotation rate about each axis in the window. For the compass, three CLLocationManagers
// started as apps start them, with a delegate: one with no filter, one with a filter of 10 degrees and one in landscape
// left, how often each was told in the window, whether on the main thread, and the newest heading.
#import <CoreLocation/CoreLocation.h>
#import <CoreMotion/CoreMotion.h>
#import <Foundation/Foundation.h>
#include <dlfcn.h>

static double Round(double value, double places) {
    double scale = pow(10, places);
    return round(value * scale) / scale;
}

static NSArray *Vector(double x, double y, double z) {
    return @[@(Round(x, 4)), @(Round(y, 4)), @(Round(z, 4))];
}

static NSString *ActivityWords(CMMotionActivity *activity) {
    if (!activity) return @"none";
    NSMutableArray *words = [NSMutableArray array];
    if (activity.stationary) [words addObject:@"stationary"];
    if (activity.walking) [words addObject:@"walking"];
    if (activity.running) [words addObject:@"running"];
    if (activity.automotive) [words addObject:@"automotive"];
    if (activity.cycling) [words addObject:@"cycling"];
    if (activity.unknown) [words addObject:@"unknown"];
    return [NSString stringWithFormat:@"%@ (confidence %ld)", words.count ? [words componentsJoinedByString:@"+"] : @"nothing",
                                      (long)activity.confidence];
}

static NSDictionary *ErrorWords(NSError *error) {
    return error ? @{@"domain": error.domain ?: @"", @"code": @(error.code)} : nil;
}

// What came of one kind of update in a window: how many, the intervals between their timestamps, whether each came on
// the queue it was asked for, and the newest.
@interface Tally : NSObject
@property (nonatomic) NSInteger count, offQueue;
@property (nonatomic) double first, last, newestLag;
@property (nonatomic) id newest;
@property (nonatomic) NSDictionary *error;
@end

@implementation Tally

- (void)took:(CMLogItem *)item queue:(NSOperationQueue *)queue {
    @synchronized (self) {
        if (NSOperationQueue.currentQueue != queue) self.offQueue++;
        if (!self.count) self.first = item.timestamp;
        self.last = item.timestamp;
        self.count++;
        self.newest = item;
        self.newestLag = NSProcessInfo.processInfo.systemUptime - item.timestamp;
    }
}

- (NSDictionary *)said:(NSDictionary * (^)(id newest))describe {
    @synchronized (self) {
        NSMutableDictionary *said = [@{@"count": @(self.count), @"offQueue": @(self.offQueue)} mutableCopy];
        if (self.count > 1) said[@"interval"] = @(Round((self.last - self.first) / (self.count - 1), 4));
        if (self.newest) {
            said[@"newest"] = describe(self.newest);
            said[@"lag"] = @(Round(self.newestLag, 3));
        }
        if (self.error) said[@"error"] = self.error;
        self.count = 0;
        self.offQueue = 0;
        return said;
    }
}

@end

static NSDictionary *DeviceMotionWords(CMDeviceMotion *motion) {
    CMAttitude *attitude = motion.attitude;
    return @{@"attitude": Vector(attitude.pitch * 180 / M_PI, attitude.roll * 180 / M_PI, attitude.yaw * 180 / M_PI),
             @"gravity": Vector(motion.gravity.x, motion.gravity.y, motion.gravity.z),
             @"user": Vector(motion.userAcceleration.x, motion.userAcceleration.y, motion.userAcceleration.z),
             @"rotation": Vector(motion.rotationRate.x, motion.rotationRate.y, motion.rotationRate.z),
             @"field": Vector(motion.magneticField.field.x, motion.magneticField.field.y, motion.magneticField.field.z),
             @"fieldAccuracy": @(motion.magneticField.accuracy), @"heading": @(Round(motion.heading, 2)), @"class": NSStringFromClass(motion.class),
             @"sensorLocation": @(motion.sensorLocation)};
}

static NSDictionary *HeadingWords(CLHeading *heading) {
    return @{@"magnetic": @(Round(heading.magneticHeading, 3)), @"true": @(Round(heading.trueHeading, 3)), @"accuracy": @(heading.headingAccuracy),
             @"field": Vector(heading.x, heading.y, heading.z), @"lag": @(Round(-heading.timestamp.timeIntervalSinceNow, 3)),
             @"class": NSStringFromClass(heading.class), @"description": heading.description};
}

static NSDictionary *PedometerWords(CMPedometerData *data) {
    return @{@"steps": data.numberOfSteps ?: NSNull.null, @"distance": data.distance ?: NSNull.null, @"up": data.floorsAscended ?: NSNull.null,
             @"down": data.floorsDescended ?: NSNull.null, @"pace": data.currentPace ?: NSNull.null, @"cadence": data.currentCadence ?: NSNull.null,
             @"seconds": @(Round([data.endDate timeIntervalSinceDate:data.startDate], 1)), @"endedAgo": @(Round(-data.endDate.timeIntervalSinceNow, 1)),
             @"class": NSStringFromClass(data.class)};
}

@interface Asker : NSObject <CMHeadphoneMotionManagerDelegate, CLLocationManagerDelegate>
@property (nonatomic) CMMotionManager *pushed, *pulled;
@property (nonatomic) CLLocationManager *compass, *coarse, *sideways;
@property (nonatomic) NSMutableDictionary<NSString *, NSMutableDictionary *> *headings;
@property (nonatomic) CMHeadphoneMotionManager *headphones;
@property (nonatomic) NSMutableArray *headphoneEvents;
@property (nonatomic) CMPedometer *pedometer;
@property (nonatomic) CMAltimeter *altimeter;
@property (nonatomic) CMMotionActivityManager *activities;
@property (nonatomic) NSOperationQueue *queue;
@property (nonatomic) NSDate *began;
@property (nonatomic) NSMutableDictionary<NSString *, Tally *> *tallies;
@property (nonatomic) NSMutableArray *events;
@property (nonatomic) NSInteger activityCount;
@property (nonatomic) CMMotionActivity *activity;
@property (nonatomic) double peak;                  // the largest acceleration in the window, in g
@end

@implementation Asker {
    double _headPeak[3];                            // the largest rotation rate about each axis in the window
}

- (Tally *)tally:(NSString *)name {
    @synchronized (self.tallies) {
        if (!self.tallies[name]) self.tallies[name] = [Tally new];
        return self.tallies[name];
    }
}

- (void)headphoneMotionManagerDidConnect:(CMHeadphoneMotionManager *)manager {
    @synchronized (self.headphoneEvents) {
        [self.headphoneEvents addObject:@{@"event": @"connected", @"onQueue": @(NSOperationQueue.currentQueue == self.queue)}];
    }
}

- (void)headphoneMotionManagerDidDisconnect:(CMHeadphoneMotionManager *)manager {
    @synchronized (self.headphoneEvents) {
        [self.headphoneEvents addObject:@{@"event": @"disconnected", @"onQueue": @(NSOperationQueue.currentQueue == self.queue)}];
    }
}

- (void)locationManager:(CLLocationManager *)manager didUpdateHeading:(CLHeading *)heading {
    NSString *name = manager == self.compass ? @"compass" : manager == self.coarse ? @"coarse" : @"sideways";
    @synchronized (self.headings) {
        NSMutableDictionary *kept = self.headings[name];
        kept[@"count"] = @([kept[@"count"] integerValue] + 1);
        if (!NSThread.isMainThread) kept[@"offMain"] = @([kept[@"offMain"] integerValue] + 1);
        kept[@"newest"] = heading;
    }
}

- (CLLocationManager *)compassWithFilter:(CLLocationDegrees)filter orientation:(CLDeviceOrientation)orientation name:(NSString *)name {
    CLLocationManager *manager = [CLLocationManager new];
    manager.delegate = self;
    manager.headingFilter = filter;
    manager.headingOrientation = orientation;
    self.headings[name] = [NSMutableDictionary dictionary];
    [manager startUpdatingHeading];
    return manager;
}

- (void)startHeadphones {
    [self.headphones startDeviceMotionUpdatesToQueue:self.queue withHandler:^(CMDeviceMotion *motion, NSError *error) {
        if (motion) [[self tally:@"headphones"] took:motion queue:self.queue];
        if (error) [self tally:@"headphones"].error = ErrorWords(error);
        @synchronized (self) {
            double rates[3] = {fabs(motion.rotationRate.x), fabs(motion.rotationRate.y), fabs(motion.rotationRate.z)};
            for (int axis = 0; axis < 3; axis++) _headPeak[axis] = MAX(_headPeak[axis], rates[axis]);
        }
    }];
}

- (void)start {
    self.began = NSDate.date;
    self.tallies = [NSMutableDictionary dictionary];
    self.events = [NSMutableArray array];
    self.queue = [NSOperationQueue new];
    self.queue.name = @"probe";
    self.pushed = [CMMotionManager new];
    self.pushed.accelerometerUpdateInterval = 0.02;
    self.pushed.gyroUpdateInterval = 0.05;
    self.pushed.magnetometerUpdateInterval = 0.1;
    self.pushed.deviceMotionUpdateInterval = 0.02;
    [self.pushed startAccelerometerUpdatesToQueue:self.queue withHandler:^(CMAccelerometerData *data, NSError *error) {
        if (data) [[self tally:@"accelerometer"] took:data queue:self.queue];
        if (error) [self tally:@"accelerometer"].error = ErrorWords(error);
        CMAcceleration a = data.acceleration;
        @synchronized (self) { self.peak = MAX(self.peak, sqrt(a.x * a.x + a.y * a.y + a.z * a.z)); }
    }];
    [self.pushed startGyroUpdatesToQueue:self.queue withHandler:^(CMGyroData *data, NSError *error) {
        if (data) [[self tally:@"gyro"] took:data queue:self.queue];
        if (error) [self tally:@"gyro"].error = ErrorWords(error);
    }];
    [self.pushed startMagnetometerUpdatesToQueue:self.queue withHandler:^(CMMagnetometerData *data, NSError *error) {
        if (data) [[self tally:@"magnetometer"] took:data queue:self.queue];
        if (error) [self tally:@"magnetometer"].error = ErrorWords(error);
    }];
    [self.pushed startDeviceMotionUpdatesUsingReferenceFrame:CMAttitudeReferenceFrameXArbitraryZVertical toQueue:self.queue
                                                 withHandler:^(CMDeviceMotion *motion, NSError *error) {
        if (motion) [[self tally:@"deviceMotion"] took:motion queue:self.queue];
        if (error) [self tally:@"deviceMotion"].error = ErrorWords(error);
    }];
    // The pull way: started with no handler, read when asked.
    self.pulled = [CMMotionManager new];
    [self.pulled startAccelerometerUpdates];
    [self.pulled startGyroUpdates];
    [self.pulled startMagnetometerUpdates];
    [self.pulled startDeviceMotionUpdatesUsingReferenceFrame:CMAttitudeReferenceFrameXMagneticNorthZVertical];

    self.pedometer = [CMPedometer new];
    [self.pedometer startPedometerUpdatesFromDate:self.began withHandler:^(CMPedometerData *data, NSError *error) {
        Tally *tally = [self tally:@"pedometer"];
        @synchronized (tally) {
            tally.count++;
            if (data) tally.newest = data;
            if (error) tally.error = ErrorWords(error);
        }
    }];
    if (CMPedometer.isPedometerEventTrackingAvailable)
        [self.pedometer startPedometerEventUpdatesWithHandler:^(CMPedometerEvent *event, NSError *error) {
            @synchronized (self.events) {
                [self.events addObject:event ? @(event.type) : @{@"error": ErrorWords(error) ?: @{}}];
            }
        }];
    self.altimeter = [CMAltimeter new];
    [self.altimeter startRelativeAltitudeUpdatesToQueue:self.queue withHandler:^(CMAltitudeData *data, NSError *error) {
        if (data) [[self tally:@"altitude"] took:data queue:self.queue];
        if (error) [self tally:@"altitude"].error = ErrorWords(error);
    }];
    if (CMAltimeter.isAbsoluteAltitudeAvailable)
        [self.altimeter startAbsoluteAltitudeUpdatesToQueue:self.queue withHandler:^(CMAbsoluteAltitudeData *data, NSError *error) {
            if (data) [[self tally:@"absoluteAltitude"] took:data queue:self.queue];
            if (error) [self tally:@"absoluteAltitude"].error = ErrorWords(error);
        }];
    self.activities = [CMMotionActivityManager new];
    [self.activities startActivityUpdatesToQueue:self.queue withHandler:^(CMMotionActivity *activity) {
        @synchronized (self) {
            self.activityCount++;
            self.activity = activity;
        }
    }];
    self.headphoneEvents = [NSMutableArray array];
    self.headphones = [CMHeadphoneMotionManager new];
    self.headphones.delegate = self;
    [self startHeadphones];
    self.headings = [NSMutableDictionary dictionary];
    self.compass = [self compassWithFilter:kCLHeadingFilterNone orientation:CLDeviceOrientationPortrait name:@"compass"];
    self.coarse = [self compassWithFilter:10 orientation:CLDeviceOrientationPortrait name:@"coarse"];
    self.sideways = [self compassWithFilter:kCLHeadingFilterNone orientation:CLDeviceOrientationLandscapeLeft name:@"sideways"];
}

- (NSDictionary *)ask:(double)seconds {
    for (Tally *tally in self.tallies.allValues) [tally said:^NSDictionary *(id newest) { return @{}; }];   // a new window
    @synchronized (self.headings) {
        for (NSMutableDictionary *kept in self.headings.allValues) [kept removeObjectsForKeys:@[@"count", @"offMain"]];
    }
    @synchronized (self) {
        self.activityCount = 0;
        self.peak = 0;
        for (int axis = 0; axis < 3; axis++) _headPeak[axis] = 0;
    }
    [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:seconds]];
    NSMutableDictionary *said = [NSMutableDictionary dictionary];
    CMMotionManager *manager = self.pushed;
    said[@"available"] = @{@"accelerometer": @(manager.accelerometerAvailable), @"gyro": @(manager.gyroAvailable),
                           @"magnetometer": @(manager.magnetometerAvailable), @"deviceMotion": @(manager.deviceMotionAvailable),
                           @"steps": @(CMPedometer.isStepCountingAvailable), @"distance": @(CMPedometer.isDistanceAvailable),
                           @"floors": @(CMPedometer.isFloorCountingAvailable), @"pace": @(CMPedometer.isPaceAvailable),
                           @"cadence": @(CMPedometer.isCadenceAvailable), @"pedometerEvents": @(CMPedometer.isPedometerEventTrackingAvailable),
                           @"relativeAltitude": @(CMAltimeter.isRelativeAltitudeAvailable), @"absoluteAltitude": @(CMAltimeter.isAbsoluteAltitudeAvailable),
                           @"activity": @(CMMotionActivityManager.isActivityAvailable),
                           @"headphones": @([CMHeadphoneMotionManager new].deviceMotionAvailable)};
    said[@"active"] = @{@"accelerometer": @(manager.accelerometerActive), @"gyro": @(manager.gyroActive),
                        @"magnetometer": @(manager.magnetometerActive), @"deviceMotion": @(manager.deviceMotionActive)};
    said[@"intervals"] = @[@(manager.accelerometerUpdateInterval), @(manager.gyroUpdateInterval), @(manager.magnetometerUpdateInterval),
                           @(manager.deviceMotionUpdateInterval)];
    said[@"frames"] = @(CMMotionManager.availableAttitudeReferenceFrames);
    said[@"authorization"] = @{@"pedometer": @(CMPedometer.authorizationStatus), @"activity": @(CMMotionActivityManager.authorizationStatus),
                               @"altimeter": @(CMAltimeter.authorizationStatus), @"headphones": @(CMHeadphoneMotionManager.authorizationStatus)};
    said[@"accelerometer"] = [[self tally:@"accelerometer"] said:^NSDictionary *(CMAccelerometerData *data) {
        return @{@"g": Vector(data.acceleration.x, data.acceleration.y, data.acceleration.z), @"class": NSStringFromClass(data.class)};
    }];
    said[@"gyro"] = [[self tally:@"gyro"] said:^NSDictionary *(CMGyroData *data) {
        return @{@"rate": Vector(data.rotationRate.x, data.rotationRate.y, data.rotationRate.z), @"class": NSStringFromClass(data.class)};
    }];
    said[@"magnetometer"] = [[self tally:@"magnetometer"] said:^NSDictionary *(CMMagnetometerData *data) {
        return @{@"field": Vector(data.magneticField.x, data.magneticField.y, data.magneticField.z), @"class": NSStringFromClass(data.class)};
    }];
    said[@"deviceMotion"] = [[self tally:@"deviceMotion"] said:^NSDictionary *(CMDeviceMotion *motion) { return DeviceMotionWords(motion); }];
    said[@"altitude"] = [[self tally:@"altitude"] said:^NSDictionary *(CMAltitudeData *data) {
        return @{@"relative": data.relativeAltitude ?: NSNull.null, @"pressure": data.pressure ?: NSNull.null, @"class": NSStringFromClass(data.class)};
    }];
    said[@"absoluteAltitude"] = [[self tally:@"absoluteAltitude"] said:^NSDictionary *(CMAbsoluteAltitudeData *data) {
        return @{@"altitude": @(Round(data.altitude, 2)), @"accuracy": @(data.accuracy), @"class": NSStringFromClass(data.class)};
    }];
    said[@"pedometer"] = [[self tally:@"pedometer"] said:^NSDictionary *(CMPedometerData *data) { return PedometerWords(data); }];
    said[@"headphones"] = [[self tally:@"headphones"] said:^NSDictionary *(CMDeviceMotion *motion) { return DeviceMotionWords(motion); }];
    @synchronized (self.headphoneEvents) {
        said[@"headphoneEvents"] = self.headphoneEvents.copy;
        [self.headphoneEvents removeAllObjects];
    }
    CMDeviceMotion *head = self.headphones.deviceMotion;
    @synchronized (self) {
        said[@"headphoneState"] = @{@"active": @(self.headphones.deviceMotionActive), @"connectionStatusActive": @(self.headphones.connectionStatusActive),
                                    @"pulled": head ? DeviceMotionWords(head) : NSNull.null,
                                    @"peakRotation": Vector(_headPeak[0], _headPeak[1], _headPeak[2])};
    }
    @synchronized (self.events) {
        said[@"pedometerEvents"] = self.events.copy;
        [self.events removeAllObjects];
    }
    @synchronized (self) {
        said[@"activity"] = @{@"count": @(self.activityCount), @"newest": ActivityWords(self.activity),
                              @"class": self.activity ? NSStringFromClass(self.activity.class) : NSNull.null,
                              @"since": self.activity ? @(Round(-self.activity.startDate.timeIntervalSinceNow, 1)) : NSNull.null};
        said[@"peak"] = @(Round(self.peak, 3));
    }
    // The pull way.
    CMMotionManager *pulled = self.pulled;
    CMAccelerometerData *acceleration = pulled.accelerometerData;
    said[@"pulled"] = @{@"accelerometer": acceleration ? Vector(acceleration.acceleration.x, acceleration.acceleration.y, acceleration.acceleration.z) : NSNull.null,
                        @"gyro": pulled.gyroData ? Vector(pulled.gyroData.rotationRate.x, pulled.gyroData.rotationRate.y, pulled.gyroData.rotationRate.z) : NSNull.null,
                        @"magnetometer": pulled.magnetometerData ? @YES : @NO,
                        @"deviceMotion": pulled.deviceMotion ? DeviceMotionWords(pulled.deviceMotion) : NSNull.null,
                        @"frame": @(pulled.attitudeReferenceFrame)};
    // Queries of what was before.
    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    __block NSDictionary *queried;
    [self.pedometer queryPedometerDataFromDate:[NSDate dateWithTimeIntervalSinceNow:-600] toDate:NSDate.date
                                   withHandler:^(CMPedometerData *data, NSError *error) {
        queried = data ? PedometerWords(data) : @{@"error": ErrorWords(error) ?: @"nothing"};
        dispatch_semaphore_signal(done);
    }];
    long late = dispatch_semaphore_wait(done, dispatch_time(DISPATCH_TIME_NOW, 5 * NSEC_PER_SEC));
    said[@"pedometerQuery"] = late ? @"no answer in 5 s" : queried;
    __block NSArray *activities;
    [self.activities queryActivityStartingFromDate:[NSDate dateWithTimeIntervalSinceNow:-600] toDate:NSDate.date toQueue:self.queue
                                       withHandler:^(NSArray<CMMotionActivity *> *found, NSError *error) {
        NSMutableArray *words = [NSMutableArray array];
        for (CMMotionActivity *each in found) [words addObject:ActivityWords(each)];
        activities = found ? words : @[@{@"error": ErrorWords(error) ?: @"nothing"}];
        dispatch_semaphore_signal(done);
    }];
    late = dispatch_semaphore_wait(done, dispatch_time(DISPATCH_TIME_NOW, 5 * NSEC_PER_SEC));
    said[@"activityQuery"] = late ? @"no answer in 5 s" : activities;
    // The compass: each manager's window, and what the first's heading property says.
    NSMutableDictionary *compass = [NSMutableDictionary dictionary];
    @synchronized (self.headings) {
        for (NSString *name in self.headings) {
            NSMutableDictionary *kept = self.headings[name];
            compass[name] = @{@"count": kept[@"count"] ?: @0, @"offMain": kept[@"offMain"] ?: @0,
                              @"newest": kept[@"newest"] ? HeadingWords(kept[@"newest"]) : NSNull.null};
        }
    }
    said[@"compass"] = compass;
    said[@"compassAvailable"] = @(CLLocationManager.headingAvailable);
    said[@"compassPulled"] = self.compass.heading ? HeadingWords(self.compass.heading) : NSNull.null;
    said[@"uptime"] = @(Round(NSProcessInfo.processInfo.systemUptime, 3));
    said[@"now"] = @(Round(NSDate.date.timeIntervalSince1970, 3));          // the process's own clock, which attrapp's may move
    said[@"seconds"] = @(seconds);
    return said;
}

@end

static void Print(NSDictionary *said) {
    NSData *data = [NSJSONSerialization dataWithJSONObject:said options:NSJSONWritingSortedKeys error:NULL];
    fwrite(data.bytes, 1, data.length, stdout);
    fputc('\n', stdout);
    fflush(stdout);
}

int main(int count, char **arguments) {
    @autoreleasepool {
        Asker *asker = [Asker new];
        [asker start];
        if (count == 3 && !strcmp(arguments[1], "ask")) {
            Print([asker ask:atof(arguments[2])]);
            return 0;
        }
        Print(@{@"ready": @YES});
        char line[256];
        while (fgets(line, sizeof line, stdin)) {
            double seconds = 0;
            if (!strncmp(line, "quit", 4)) break;
            if (sscanf(line, "ask %lf", &seconds) == 1) Print([asker ask:seconds]);
            if (!strncmp(line, "headphones stop", 15)) {
                [asker.headphones stopDeviceMotionUpdates];
                Print(@{@"headphones": @"stopped"});
            }
            if (!strncmp(line, "headphones start", 16)) {
                [asker startHeadphones];
                Print(@{@"headphones": @"started"});
            }
            if (!strncmp(line, "compass stop", 12)) {
                [asker.compass stopUpdatingHeading];
                Print(@{@"compass": @"stopped"});
            }
            if (!strncmp(line, "compass start", 13)) {
                [asker.compass startUpdatingHeading];
                Print(@{@"compass": @"started"});
            }
            double latitude, longitude, kilometres, year, field[4];
            if (sscanf(line, "field %lf %lf %lf %lf", &latitude, &longitude, &kilometres, &year) == 4) {
                BOOL (*made)(double, double, double, double, double *) = (BOOL (*)(double, double, double, double, double *))
                    dlsym(RTLD_DEFAULT, "AttrappMotionFieldOfTheEarth");
                if (made && made(latitude, longitude, kilometres, year, field))
                    Print(@{@"field": @[@(field[0]), @(field[1]), @(field[2])], @"declination": @(field[3])});
                else
                    Print(@{@"field": NSNull.null, @"library": @(made != NULL)});
            }
        }
    }
    return 0;
}
