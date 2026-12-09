// The libraries an app was opened with, handed on to the extension processes that its WebKit starts (TODO T48).
//
// WebKit's networking, content and GPU processes are ExtensionKit extensions of the runtime
// (System/Library/ExtensionKit/Extensions/NetworkingExtension.appex and the others). The app's own ExtensionFoundation
// asks RunningBoard to launch one with an RBSLaunchContext made in the app's process, and the context carries an
// additional environment (-[RBSLaunchContext _setAdditionalEnvironment:], which ExtensionFoundation itself sends for an
// extension's configured variables; read on 9 December 2026). Just before such a context is encoded to be sent, this adds
// DYLD_INSERT_LIBRARIES as the app has it, to put attrapp's network library into WebKit's networking process as it is in
// the app. It does not get there: the environment was handed over for all three processes and none of them loaded the
// library (web-run-2). Whether RunningBoard or launchd leaves DYLD_ variables out of an extension's environment is not
// known; this is kept for telling that apart.
//
// Only contexts for WebKit's processes are changed (ATTRAPP_EXTENSIONS=all widens it to every extension the app starts);
// every context is named in the log, `attrapp-extensions: …`, so that where launches go is seen.
#import <Foundation/Foundation.h>
#import <objc/message.h>
#import <objc/runtime.h>
#include <dlfcn.h>
#include <stdlib.h>

static void (*OriginalEncode)(id, SEL, id);

static void Encode(id context, SEL selector, id coder) {
    @try {
        const char *inserted = getenv("DYLD_INSERT_LIBRARIES"), *widen = getenv("ATTRAPP_EXTENSIONS");
        NSString *identity = [[context valueForKey:@"identity"] description] ?: @"?";
        BOOL wanted = [identity containsString:@"com.apple.WebKit"] || (widen && !strcmp(widen, "all") && ![identity hasPrefix:@"app<"]);
        if (inserted && *inserted && wanted && [context respondsToSelector:@selector(_setAdditionalEnvironment:)]) {
            NSDictionary *had = ((id (*)(id, SEL))objc_msgSend)(context, @selector(_additionalEnvironment));
            NSMutableDictionary *environment = [had isKindOfClass:NSDictionary.class] ? had.mutableCopy : [NSMutableDictionary dictionary];
            NSString *libraries = @(inserted), *given = environment[@"DYLD_INSERT_LIBRARIES"];
            if (![given containsString:libraries]) {
                environment[@"DYLD_INSERT_LIBRARIES"] = given.length ? [NSString stringWithFormat:@"%@:%@", given, libraries] : libraries;
                ((void (*)(id, SEL, id))objc_msgSend)(context, @selector(_setAdditionalEnvironment:), environment);
            }
            NSLog(@"attrapp-extensions: the app's libraries handed to %@", identity);
        } else {
            NSLog(@"attrapp-extensions: a launch context for %@, left as it was", identity);
        }
    } @catch (NSException *exception) {
        NSLog(@"attrapp-extensions: %@", exception.reason);
    }
    OriginalEncode(context, selector, coder);
}

__attribute__((constructor)) static void Start(void) {
    dlopen("/System/Library/PrivateFrameworks/RunningBoardServices.framework/RunningBoardServices", RTLD_LAZY);
    Method method = class_getInstanceMethod(objc_getClass("RBSLaunchContext"), sel_registerName("encodeWithRBSXPCCoder:"));
    if (!method) {
        NSLog(@"attrapp-extensions: RBSLaunchContext has no encodeWithRBSXPCCoder:, so extensions get nothing");
        return;
    }
    OriginalEncode = (void (*)(id, SEL, id))method_setImplementation(method, (IMP)Encode);
    NSLog(@"attrapp-extensions: in %@", NSBundle.mainBundle.bundleIdentifier ?: NSProcessInfo.processInfo.processName);
}
