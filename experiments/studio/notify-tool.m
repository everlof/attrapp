// attrapp's notification tool for a device (TODO T43). It hands the device's notification server a notification as a
// push does, under an identifier of its own choosing, and changes an app's notification settings as the Settings app
// does.
//
// `simctl push` gives every push a new identifier: CoreSimulatorBridge makes the request with
// +[UNNotificationRequest requestWithIdentifier:pushPayload:bundleIdentifier:] and a UUID, so a second push is a second
// notification. On a phone APNs gives a push that has an apns-collapse-id that id as its identifier, and the server
// replaces the notification it has with the same identifier: that is what lets a notification change while it is on
// the screen. This tool makes the same request as the bridge, with the identifier it is given, and hands it to the
// server the bridge's way (a UNUserNotificationCenter for the app's bundle, addNotificationRequest:), with the
// bridge's entitlement for it. The banner style is the app's own setting, Settings' "Banner Style": Temporary or
// Persistent, UNAlertStyleBanner or UNAlertStyleAlert. The tool changes it through UserNotificationsSettings'
// settings centre, with Settings' entitlement for that.
//
//     notify-tool post BUNDLE IDENTIFIER FILE|-   one notification; a later one with the same IDENTIFIER replaces it
//     notify-tool withdraw BUNDLE IDENTIFIER      take a delivered notification away, as the app itself can
//     notify-tool settings BUNDLE [KEY=VALUE …]   the app's notification settings, after changing those named:
//                                                 style=temporary|persistent|none, allowed=yes|no
//     notify-tool serve                           one request of JSON a line on standard input ({"do": "post",
//                                                 "bundle", "identifier", "payload"}, {"do": "withdraw", …},
//                                                 {"do": "settings", "bundle", "style", "allowed"}), one answer a
//                                                 line on standard output, for a page that keeps it running
//     notify-tool describe                        whether this iOS has the classes and methods the tool uses, with
//                                                 their types; asks nothing of a device
#import <Foundation/Foundation.h>
#import <UserNotifications/UserNotifications.h>
#import <dlfcn.h>
#import <objc/message.h>
#import <objc/runtime.h>

@interface UNUserNotificationCenter (AttrappBundle)
- (instancetype)initWithBundleIdentifier:(NSString *)bundleIdentifier;
@end

static NSString *const SettingsFramework = @"/System/Library/PrivateFrameworks/UserNotificationsSettings.framework/UserNotificationsSettings";
static const double Patience = 20;                   // seconds to wait for the server's answer

static NSDictionary *Failure(NSError *error) {
    return @{@"error": error.localizedDescription ?: @"?", @"domain": error.domain ?: @"?", @"code": @(error.code)};
}

// Waits for a call that answers through a completion handler; NO when the server has not answered in time.
static BOOL Wait(dispatch_semaphore_t done) {
    return dispatch_semaphore_wait(done, dispatch_time(DISPATCH_TIME_NOW, (int64_t)(Patience * NSEC_PER_SEC))) == 0;
}

static NSDictionary *Post(NSString *bundle, NSString *identifier, NSDictionary *payload) {
    SEL make = NSSelectorFromString(@"requestWithIdentifier:pushPayload:bundleIdentifier:");
    if (![UNNotificationRequest respondsToSelector:make]) return @{@"error": @"this iOS makes no request from a push payload"};
    if (![payload[@"aps"] isKindOfClass:[NSDictionary class]]) return @{@"error": @"the payload has no aps dictionary"};
    UNNotificationRequest *request = ((id (*)(id, SEL, id, id, id))objc_msgSend)([UNNotificationRequest class], make, identifier, payload, bundle);
    if (!request) return @{@"error": @"the payload made no request"};
    UNUserNotificationCenter *center = [[UNUserNotificationCenter alloc] initWithBundleIdentifier:bundle];
    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    __block NSError *failure = nil;
    [center addNotificationRequest:request withCompletionHandler:^(NSError *error) {
        failure = error;
        dispatch_semaphore_signal(done);
    }];
    if (!Wait(done)) return @{@"error": @"the notification server did not answer"};
    return failure ? Failure(failure) : @{@"posted": identifier, @"bundle": bundle};
}

// Whether the server still has a delivered notification with this identifier, or nil when it did not answer.
static NSNumber *Delivered(UNUserNotificationCenter *center, NSString *identifier) {
    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    __block BOOL found = NO;
    [center getDeliveredNotificationsWithCompletionHandler:^(NSArray<UNNotification *> *notifications) {
        for (UNNotification *notification in notifications) found = found || [notification.request.identifier isEqual:identifier];
        dispatch_semaphore_signal(done);
    }];
    return Wait(done) ? @(found) : nil;
}

// removeDeliveredNotificationsWithIdentifiers: answers nothing, and a request sent right after it can reach the server
// first: a notification sent again at once under the same identifier was then never taken away (studio-demo-5). So
// this waits until the server has no delivered notification of that identifier, for at most two seconds.
static NSDictionary *Withdraw(NSString *bundle, NSString *identifier) {
    UNUserNotificationCenter *center = [[UNUserNotificationCenter alloc] initWithBundleIdentifier:bundle];
    BOOL was = [Delivered(center, identifier) boolValue];
    [center removeDeliveredNotificationsWithIdentifiers:@[identifier]];
    NSDate *began = [NSDate date];
    while (was && [Delivered(center, identifier) boolValue] && -began.timeIntervalSinceNow < 2) [NSThread sleepForTimeInterval:0.02];
    return @{@"withdrawn": identifier, @"bundle": bundle, @"wasDelivered": @(was),
             @"milliseconds": @(round(-began.timeIntervalSinceNow * 1000))};
}

static NSString *Named(NSInteger value, NSArray<NSString *> *names) {
    return value >= 0 && value < (NSInteger)names.count ? names[value] : [NSString stringWithFormat:@"%ld", (long)value];
}

// What the server says the app may do, as the app itself would read it.
static NSDictionary *Read(NSString *bundle) {
    UNUserNotificationCenter *center = [[UNUserNotificationCenter alloc] initWithBundleIdentifier:bundle];
    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    __block UNNotificationSettings *found = nil;
    [center getNotificationSettingsWithCompletionHandler:^(UNNotificationSettings *settings) {
        found = settings;
        dispatch_semaphore_signal(done);
    }];
    if (!Wait(done)) return @{@"error": @"the notification server did not answer"};
    NSArray *setting = @[@"not supported", @"disabled", @"enabled"];
    return @{@"bundle": bundle,
             @"authorization": Named(found.authorizationStatus, @[@"not determined", @"denied", @"authorized", @"provisional", @"ephemeral"]),
             @"style": Named(found.alertStyle, @[@"none", @"temporary", @"persistent"]),
             @"alerts": Named(found.alertSetting, setting), @"lockScreen": Named(found.lockScreenSetting, setting),
             @"notificationCentre": Named(found.notificationCenterSetting, setting), @"sounds": Named(found.soundSetting, setting),
             @"badges": Named(found.badgeSetting, setting)};
}

// Each setter is sent only when the settings object has it; what it had and had not is answered.
static void Set(id settings, NSString *setter, NSInteger value, NSMutableArray *done, NSMutableArray *missing) {
    SEL selector = NSSelectorFromString(setter);
    if (![settings respondsToSelector:selector]) return [missing addObject:setter];
    ((void (*)(id, SEL, NSInteger))objc_msgSend)(settings, selector, value);
    [done addObject:[NSString stringWithFormat:@"%@%ld", setter, (long)value]];
}

// The settings centre hands its block the app's settings to change and keeps what the block leaves in them, as
// Settings changes them when somebody touches a switch there.
static NSDictionary *Change(NSString *bundle, NSString *style, NSString *allowed) {
    if (!dlopen(SettingsFramework.fileSystemRepresentation, RTLD_NOW)) return @{@"error": @"UserNotificationsSettings did not load"};
    id centre = ((id (*)(id, SEL))objc_msgSend)(NSClassFromString(@"UNNotificationSettingsCenter"), NSSelectorFromString(@"currentNotificationSettingsCenter"));
    SEL mutate = NSSelectorFromString(@"mutateNotificationSettingsForSourceIdentifier:mutatingBlock:error:");
    if (![centre respondsToSelector:mutate]) return @{@"error": @"this iOS has no settings centre to change an app's settings with"};
    NSDictionary *styles = @{@"none": @(UNAlertStyleNone), @"temporary": @(UNAlertStyleBanner), @"persistent": @(UNAlertStyleAlert)};
    if (style && !styles[style]) return @{@"error": @"style is none, temporary or persistent"};
    NSMutableArray *done = [NSMutableArray array], *missing = [NSMutableArray array];
    __block NSString *given = nil;
    id (^change)(id) = ^id(id settings) {
        given = NSStringFromClass([settings class]);
        if ([allowed isEqual:@"yes"]) {
            Set(settings, @"setAuthorizationStatus:", UNAuthorizationStatusAuthorized, done, missing);
            for (NSString *setter in @[@"setAlertSetting:", @"setLockScreenSetting:", @"setNotificationCenterSetting:", @"setSoundSetting:", @"setBadgeSetting:"])
                Set(settings, setter, UNNotificationSettingEnabled, done, missing);
        } else if ([allowed isEqual:@"no"]) {
            Set(settings, @"setAuthorizationStatus:", UNAuthorizationStatusDenied, done, missing);
        }
        if (style) Set(settings, @"setAlertStyle:", [styles[style] integerValue], done, missing);
        return settings;
    };
    NSError *error = nil;
    BOOL changed = ((BOOL (*)(id, SEL, id, id, NSError **))objc_msgSend)(centre, mutate, bundle, change, &error);
    NSMutableDictionary *answer = [Read(bundle) mutableCopy];
    answer[@"changed"] = @(changed);
    answer[@"settingsClass"] = given ?: @"the block was not called";
    answer[@"set"] = done;
    if (missing.count) answer[@"notSet"] = missing;
    if (error) answer[@"changeError"] = Failure(error);
    return answer;
}

static NSDictionary *Settings(NSString *bundle, NSString *style, NSString *allowed) {
    return style || allowed ? Change(bundle, style, allowed) : Read(bundle);
}

static NSString *Types(Class owner, SEL selector, BOOL meta) {
    Method method = meta ? class_getClassMethod(owner, selector) : class_getInstanceMethod(owner, selector);
    return method ? @(method_getTypeEncoding(method)) : @"missing";
}

static NSDictionary *Describe(void) {
    dlopen(SettingsFramework.fileSystemRepresentation, RTLD_NOW);
    Class requests = [UNNotificationRequest class], centres = [UNUserNotificationCenter class];
    Class settingsCentre = NSClassFromString(@"UNNotificationSettingsCenter"), mutable = NSClassFromString(@"UNMutableNotificationSettings");
    NSMutableDictionary *setters = [NSMutableDictionary dictionary];
    for (NSString *name in @[@"setAlertStyle:", @"setAuthorizationStatus:", @"setAlertSetting:", @"setLockScreenSetting:", @"setNotificationCenterSetting:",
                             @"setSoundSetting:", @"setBadgeSetting:"])
        setters[name] = mutable ? Types(mutable, NSSelectorFromString(name), NO) : @"no class";
    return @{@"requestWithIdentifier:pushPayload:bundleIdentifier:": Types(requests, NSSelectorFromString(@"requestWithIdentifier:pushPayload:bundleIdentifier:"), YES),
             @"initWithBundleIdentifier:": Types(centres, NSSelectorFromString(@"initWithBundleIdentifier:"), NO),
             @"currentNotificationSettingsCenter": settingsCentre ? Types(settingsCentre, NSSelectorFromString(@"currentNotificationSettingsCenter"), YES) : @"no class",
             @"mutateNotificationSettingsForSourceIdentifier:mutatingBlock:error:":
                 settingsCentre ? Types(settingsCentre, NSSelectorFromString(@"mutateNotificationSettingsForSourceIdentifier:mutatingBlock:error:"), NO) : @"no class",
             @"UNMutableNotificationSettings": mutable ? @"present" : @"missing", @"setters": setters};
}

static void Answer(NSDictionary *answer) {
    NSData *line = [NSJSONSerialization dataWithJSONObject:answer options:NSJSONWritingSortedKeys error:nil];
    fwrite(line.bytes, 1, line.length, stdout);
    fputc('\n', stdout);
    fflush(stdout);
}

static NSDictionary *Request(NSDictionary *request) {
    NSString *what = request[@"do"], *bundle = request[@"bundle"];
    if (![bundle isKindOfClass:[NSString class]] && ![what isEqual:@"describe"]) return @{@"error": @"no bundle"};
    if ([what isEqual:@"post"]) {
        NSString *identifier = request[@"identifier"];
        if (![identifier isKindOfClass:[NSString class]] || !identifier.length) return @{@"error": @"no identifier"};
        return Post(bundle, identifier, request[@"payload"]);
    }
    if ([what isEqual:@"withdraw"]) return Withdraw(bundle, request[@"identifier"]);
    if ([what isEqual:@"settings"]) return Settings(bundle, request[@"style"], request[@"allowed"]);
    if ([what isEqual:@"describe"]) return Describe();
    return @{@"error": [NSString stringWithFormat:@"no such request: %@", what]};
}

static int Serve(void) {
    char *line = NULL;
    size_t size = 0;
    while (getline(&line, &size, stdin) > 0) {
        @autoreleasepool {
            NSData *data = [NSData dataWithBytes:line length:strlen(line)];
            id request = [NSJSONSerialization JSONObjectWithData:data options:0 error:nil];
            if (![request isKindOfClass:[NSDictionary class]]) {
                Answer(@{@"error": @"a request is one JSON object on one line"});
                continue;
            }
            NSMutableDictionary *answer = [Request(request) mutableCopy];
            if (request[@"id"]) answer[@"id"] = request[@"id"];
            Answer(answer);
        }
    }
    free(line);
    return 0;
}

int main(int argc, char **argv) {
    @autoreleasepool {
        NSMutableArray<NSString *> *words = [NSMutableArray array];
        for (int index = 1; index < argc; index++) [words addObject:@(argv[index])];
        NSString *what = words.firstObject;
        if ([what isEqual:@"serve"]) return Serve();
        NSDictionary *answer = nil;
        if ([what isEqual:@"describe"]) {
            answer = Describe();
        } else if ([what isEqual:@"post"] && words.count == 4) {
            NSData *data = [words[3] isEqual:@"-"] ? [[NSFileHandle fileHandleWithStandardInput] readDataToEndOfFile] : [NSData dataWithContentsOfFile:words[3]];
            id payload = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
            answer = [payload isKindOfClass:[NSDictionary class]] ? Post(words[1], words[2], payload) : @{@"error": @"the payload is not a JSON object"};
        } else if ([what isEqual:@"withdraw"] && words.count == 3) {
            answer = Withdraw(words[1], words[2]);
        } else if ([what isEqual:@"settings"] && words.count >= 2) {
            NSMutableDictionary *given = [NSMutableDictionary dictionary];
            for (NSString *word in [words subarrayWithRange:NSMakeRange(2, words.count - 2)]) {
                NSArray *parts = [word componentsSeparatedByString:@"="];
                if (parts.count == 2) given[parts[0]] = parts[1];
            }
            answer = Settings(words[1], given[@"style"], given[@"allowed"]);
        } else {
            fprintf(stderr, "usage: notify-tool post BUNDLE IDENTIFIER FILE|- | withdraw BUNDLE IDENTIFIER | settings BUNDLE [style=…] [allowed=…] | serve | describe\n");
            return 2;
        }
        Answer(answer);
        return answer[@"error"] ? 1 : 0;
    }
}
