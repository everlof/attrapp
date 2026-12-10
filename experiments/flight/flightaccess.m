// An app's answers that `simctl privacy` does not give, the camera's and speech recognition's among them, given in
// the device through TCC's own calls (experiments/flight_device.py runs it: a flight keeps the app's answers as TCC
// holds them, and its replay's installation is given them again; TODO T55). CoreBluetooth in the Simulator takes
// Bluetooth's answer as allowed always, whatever TCC holds (access-probe-1).
//
//   flightaccess BUNDLE SERVICE allow | deny | limited | reset
//
// SERVICE is TCC's own name, kTCCServiceCamera for one. It says one line of JSON, {"app", "service", "answer",
// "done"}, and exits 0 when TCC took it; else 1, with "error" when a call of TCC's is missing.
//
// limited is TCC's third answer, 3, the photo library's when a person chose some photos: TCC's call takes it as
// "auth_value" in its options and tccd writes it in the newer form, which PhotoKit tells the app as limited
// (tcc-limited-1). A yes to the photo library given here is written in the older form, which PhotoKit tells as no
// answer for reading and writing; `simctl privacy grant photos` gives one it tells as authorized.
//
// tccd changes an app's answer for a process with the entitlement com.apple.private.tcc.manager.access.modify, and
// takes one away for one with .delete, each for the services it names, which a Simulator reads from the executable
// (flightaccess.entitlements); the lab's home-screen process answers contacts' second question so (TODO T41). With
// kTCCSetNoKill, as ContactsUI's prompt sets it: otherwise TCC ends the app whose answer changed (remote-alert-6).
#import <Foundation/Foundation.h>
#import <dlfcn.h>

static int Said(NSDictionary *what, int status) {
    NSData *data = [NSJSONSerialization dataWithJSONObject:what options:NSJSONWritingSortedKeys error:nil];
    printf("%s\n", [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding].UTF8String);
    return status;
}

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        if (argc != 4 || !(strcmp(argv[3], "allow") == 0 || strcmp(argv[3], "deny") == 0 || strcmp(argv[3], "limited") == 0
                           || strcmp(argv[3], "reset") == 0)) {
            fprintf(stderr, "usage: flightaccess BUNDLE SERVICE allow|deny|limited|reset\n");
            return 2;
        }
        NSString *bundle = @(argv[1]), *service = @(argv[2]), *answer = @(argv[3]);
        dlopen("/System/Library/PrivateFrameworks/TCC.framework/TCC", RTLD_NOW);
        Boolean (*set)(CFStringRef, CFStringRef, Boolean, CFDictionaryRef) =
            (Boolean (*)(CFStringRef, CFStringRef, Boolean, CFDictionaryRef))dlsym(RTLD_DEFAULT, "TCCAccessSetForBundleIdWithOptions");
        Boolean (*reset)(CFStringRef, CFStringRef) = (Boolean (*)(CFStringRef, CFStringRef))dlsym(RTLD_DEFAULT, "TCCAccessResetForBundleId");
        CFStringRef *noKill = (CFStringRef *)dlsym(RTLD_DEFAULT, "kTCCSetNoKill");
        NSMutableDictionary *said = [@{@"app": bundle, @"service": service, @"answer": answer} mutableCopy];
        if ([answer isEqualToString:@"reset"] ? !reset : !set) {
            said[@"error"] = @"TCC has no call for it in this runtime";
            return Said(said, 1);
        }
        NSMutableDictionary *options = [NSMutableDictionary dictionary];
        if (noKill) options[(__bridge NSString *)*noKill] = @YES;
        if ([answer isEqualToString:@"limited"]) options[@"auth_value"] = @3;
        Boolean done = [answer isEqualToString:@"reset"]
            ? reset((__bridge CFStringRef)service, (__bridge CFStringRef)bundle)
            : set((__bridge CFStringRef)service, (__bridge CFStringRef)bundle, ![answer isEqualToString:@"deny"], (__bridge CFDictionaryRef)options);
        said[@"done"] = @(done);
        return Said(said, done ? 0 : 1);
    }
}
