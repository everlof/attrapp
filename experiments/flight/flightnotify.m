// An app's answer to whether it may send notifications, as the device's notification server holds it, and that answer
// given to the app again (experiments/flight_device.py runs it in the device: a flight notes the app's as it begins,
// and its replay's installation is given it; TODO T55).
//
//   flightnotify BUNDLE [SECTION | none]
//
// With BUNDLE alone it says the answer and the app's section, all the server holds of the app's notifications, as a
// keyed archive in base64; with SECTION, such an archive, it gives the app that section first, and with none, the
// answer of an app that was never asked, which asks again. It says one line of JSON, {"app", "answer", "status": N,
// "section": BASE64 | null, "was"}, each answer "ask", "deny", "allow", "provisional" or "ephemeral", or {"app",
// "error"} and exits 1.
//
// The server is BulletinBoard's, which SpringBoard runs in a whole device and the lab's home-screen process in a light
// device with notifications (empty_device.py, NOTIFICATION_SERVICES). Settings changes an app's notifications through
// its settings gateway, BBSettingsGateway, at com.apple.bulletinboard.settingsconnection, which takes clients with the
// entitlement com.apple.bulletinboard.settings (flightnotify.entitlements). An app's answer is its section's
// authorizationStatus, UNAuthorizationStatus's numbers: 0 never answered, 1 denied, 2 allowed, 3 quietly, 4 for a
// while. The server makes an app's section when the app's question is answered or it asks to send quietly, and drops
// it when the app is uninstalled, so that a new installation has none (flight-notify-3, -4); the gateway has no way to
// take a section away, so none sets the answer of one never asked. A device without the server answers nothing, and
// the tool gives up after five seconds.
#import <Foundation/Foundation.h>
#import <dlfcn.h>

@protocol SectionInfo <NSObject, NSSecureCoding>
@property (nonatomic, copy) NSString *sectionID;
@property (nonatomic) long long authorizationStatus;
@end

@protocol SettingsGateway <NSObject>
- (instancetype)initWithQueue:(dispatch_queue_t)queue;
- (void)getSectionInfoForSectionID:(NSString *)section withCompletion:(void (^)(id<SectionInfo> info))completion;
- (void)setSectionInfo:(id<SectionInfo>)info forSectionID:(NSString *)section withCompletion:(void (^)(void))completion;
@end

static NSString *Answer(long long status) {
    NSArray<NSString *> *answers = @[@"ask", @"deny", @"allow", @"provisional", @"ephemeral"];
    return status >= 0 && status < (long long)answers.count ? answers[status] : [NSString stringWithFormat:@"%lld", status];
}

static int Say(NSDictionary *said) {
    NSData *data = [NSJSONSerialization dataWithJSONObject:said options:NSJSONWritingSortedKeys error:nil];
    printf("%s\n", [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding].UTF8String);
    return said[@"error"] ? 1 : 0;
}

// What the tool says of the app's section, or of none.
static NSDictionary *Said(NSString *bundle, id<SectionInfo> info, NSString *was) {
    NSData *archive = info ? [NSKeyedArchiver archivedDataWithRootObject:info requiringSecureCoding:YES error:nil] : nil;
    long long status = info ? info.authorizationStatus : 0;
    return @{@"app": bundle, @"answer": Answer(status), @"status": @(status), @"section": [archive base64EncodedStringWithOptions:0] ?: NSNull.null,
             @"was": was};
}

// Whether DONE was signalled within five seconds, with the main run loop running meanwhile, which a gateway that
// answers on the main queue needs.
static BOOL Waited(dispatch_semaphore_t done) {
    NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:5];
    while (deadline.timeIntervalSinceNow > 0) {
        if (dispatch_semaphore_wait(done, DISPATCH_TIME_NOW) == 0) return YES;
        [NSRunLoop.currentRunLoop runMode:NSDefaultRunLoopMode beforeDate:[NSDate dateWithTimeIntervalSinceNow:0.05]];
    }
    return NO;
}

// What the server holds of the app, waited for at most five seconds; nil when it holds nothing or said nothing.
static id<SectionInfo> Held(id<SettingsGateway> gateway, NSString *bundle, BOOL *answered) {
    __block id<SectionInfo> found = nil;
    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    [gateway getSectionInfoForSectionID:bundle withCompletion:^(id<SectionInfo> info) {
        found = info;
        dispatch_semaphore_signal(done);
    }];
    *answered = Waited(done);
    return found;
}

int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc < 2 || argc > 3) return Say(@{@"error": @"usage: flightnotify BUNDLE [SECTION | none]"});
        NSString *bundle = @(argv[1]);
        dlopen("/System/Library/PrivateFrameworks/BulletinBoard.framework/BulletinBoard", RTLD_NOW);
        Class gatewayClass = NSClassFromString(@"BBSettingsGateway"), sectionClass = NSClassFromString(@"BBSectionInfo");
        if (!gatewayClass || !sectionClass) return Say(@{@"app": bundle, @"error": @"this runtime has no BBSettingsGateway"});
        id<SettingsGateway> gateway = [[gatewayClass alloc] initWithQueue:dispatch_queue_create("flightnotify", DISPATCH_QUEUE_SERIAL)];
        BOOL answered = NO;
        id<SectionInfo> info = Held(gateway, bundle, &answered);
        if (!answered) return Say(@{@"app": bundle, @"error": @"the notification server did not answer in 5 s: the device runs none"});
        NSString *was = Answer(info ? info.authorizationStatus : 0);
        if (argc == 3) {
            id<SectionInfo> wanted = info;
            if (strcmp(argv[2], "none") == 0) {
                if (!info) return Say(Said(bundle, nil, was));
                wanted.authorizationStatus = 0;
            } else {
                NSData *data = [[NSData alloc] initWithBase64EncodedString:@(argv[2]) options:0];
                NSError *error = nil;
                wanted = data ? [NSKeyedUnarchiver unarchivedObjectOfClass:sectionClass fromData:data error:&error] : nil;
                if (!wanted)
                    return Say(@{@"app": bundle, @"error": [@"SECTION is not a section: " stringByAppendingString:error.localizedDescription ?: @"not base64"]});
                wanted.sectionID = bundle;
            }
            dispatch_semaphore_t set = dispatch_semaphore_create(0);
            [gateway setSectionInfo:wanted forSectionID:bundle withCompletion:^{
                dispatch_semaphore_signal(set);
            }];
            if (!Waited(set)) return Say(@{@"app": bundle, @"error": @"the notification server did not say it was set in 5 s"});
            info = Held(gateway, bundle, &answered);
        }
        return Say(Said(bundle, info, was));
    }
}
