// An app's web views made visible to WebKit's own Web Inspector, so that attrapp can record and answer what a WKWebView
// loads from a host on the Mac through the device's webinspectord, as Safari's Develop menu does (TODO T48).
//
// A web view loads in WebKit's networking process, which attrapp's network library cannot get into (network.md, "Beyond
// data tasks"). WebKit's inspector reaches every load of a page that is inspectable, and since iOS 16.4 a page is
// inspectable only when its app says so (`WKWebView.inspectable`). WebKit decides it when the page is made: the
// WebPageProxy's constructor takes JSRemoteInspectorGetInspectionEnabledByDefault(), which for an app linked against a
// current SDK is false unless the process holds a private entitlement, and for an older SDK follows get-task-allow;
// JSRemoteInspectorSetInspectionEnabledByDefault, which JavaScriptCore exports, overrides it (read in the iOS 27.2
// runtime's JavaScriptCore and WebKit, 9 December 2026). There is no special case for the Simulator.
//
// This library makes that one call as the process starts, before any web view exists, so every web view (and JSContext)
// the app makes is inspectable unless the app itself says it is not: an app's `inspectable = false` still wins, as it
// does on a phone. No method is replaced for it, nothing is drawn, and the app can tell only by reading `isInspectable`.
//
// The first load. A host reaches a page's network through the page's target, which comes with its web content
// process, so a host that attaches only as the page loads can be behind it (5 of 10 first loads missed in
// webinspector-first-1). When the host asks for it before the app starts, by the file Library/attrapp/network/web/hold
// under the device's data folder (ATTRAPP_NETWORK names another folder for its network/), the library holds the first
// navigation of each web view at WebKit's own place for holding a navigation, the navigation delegate's decision, after
// the app's own delegate has decided, until the host says the page's network is set up, until the hold file is gone
// (the host takes it away as it ends), or until the hold's time has passed: the seconds the hold file says, or 2. The
// hold file names the host's process after the seconds, and a hold file whose host has ended holds nothing: a host
// that was killed, or a Mac that was restarted, leaves it behind (every first navigation waited the whole limit for
// such a file in webinspector-atlaunch-4). A Simulator's processes are the Mac's, so the library asks the kernel. The
// host says it by the file ready-PID beside it, which holds the number of the process's pages it has set up; the Nth
// web view the process made waits for N (a JSContext is a page of webinspectord's too, so its numbers are not the web
// views'). Only with the hold file are methods replaced: -[WKWebView setNavigationDelegate:],
// loadRequest:, loadHTMLString:baseURL:, loadData:…, loadFileURL:…, the two initializers, and each delegate class's
// decision once. The navigation object, the app's delegate and its decision are the app's own. WebKit decides by
// itself for a delegate that makes no decision, and for a web view with none, so for those the library decides as
// WebKit's own default does (allowed when NSURLConnection or a scheme handler can load it, else cancelled), save that
// it tries no app link: the delegate's class answers the decision from then on, and a web view that had no delegate
// has the library's. A delegate that answers by forwarding to another object is left alone, and is not held.
//
// The failures. A load that the host fails through the inspector (Network.interceptRequestWithError) reaches the app as
// WebKit's error for it: domain InspectorNetworkAgent, code 0, "Blocked by Web Inspector", which no phone says. One
// that the host sends on to a place on the Mac's loopback that fails in the same way reaches it with CFNetwork's own
// error, whose failing URL names that place. The host writes down each failure before it gives it, in the file
// failed.json beside the hold file: the URL, the rules' word for the error, and the place it was sent to. The error
// crosses into the app's process from WebKit's web content process, and WebKit makes it there with -[NSError
// initWithDomain:code:userInfo:], once as it arrives and again for the navigation delegate with its recovery
// attempter (NavigationState's createErrorWithRecoveryAttempter in WebKit's published source). The library replaces
// that initializer while JavaScriptCore is in the app: of WebKit's error for a load the host failed it makes
// URLSession's (NSURLErrorDomain, the code the rule's word stands for, CFNetwork's own words, and the failing URL as
// an NSURL only, as WebKit hands CFNetwork's errors over), and in CFNetwork's error for a load sent elsewhere it puts
// back the URL the app asked for. Every other error is made as it was. Each change is said in the app's log.
#import <Foundation/Foundation.h>
#import <WebKit/WebKit.h>                               // for the types only: the library does not link WebKit
#import <objc/message.h>
#import <objc/runtime.h>
#include <dlfcn.h>
#include <errno.h>
#include <signal.h>
#include <sys/stat.h>

static void Say(NSString *format, ...) NS_FORMAT_FUNCTION(1, 2);
static void Say(NSString *format, ...) {
    va_list arguments;
    va_start(arguments, format);
    NSString *text = [[NSString alloc] initWithFormat:format arguments:arguments];
    va_end(arguments);
    NSLog(@"attrapp-inspectable: %@", text);
}

static NSString *Folder(void) {
    static NSString *folder;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        const char *named = getenv("ATTRAPP_NETWORK"), *device = getenv("SIMULATOR_SHARED_RESOURCES_DIRECTORY");
        if (named && *named) folder = [@(named) stringByAppendingPathComponent:@"web"];
        else if (device && *device) folder = [@(device) stringByAppendingPathComponent:@"Library/attrapp/network/web"];
    });
    return folder;
}

// The words of the host's hold file, "SECONDS PID", or nil with no file.
static NSArray<NSString *> *HoldWords(void) {
    NSString *path = [Folder() stringByAppendingPathComponent:@"hold"];
    NSData *data = path ? [NSData dataWithContentsOfFile:path] : nil;
    if (!data) return nil;
    NSString *text = [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding] ?: @"";
    return [[text componentsSeparatedByCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet]
        filteredArrayUsingPredicate:[NSPredicate predicateWithFormat:@"length > 0"]];
}

// Whether the host that wrote the hold file still runs; a file that names no process is taken at its word.
static BOOL HostRuns(NSArray<NSString *> *words) {
    pid_t host = words.count > 1 ? (pid_t)words[1].intValue : 0;
    return host <= 0 || kill(host, 0) == 0 || errno == EPERM;
}

// How long a first navigation is held, from the host's hold file: its number of seconds, or 2 when it says none; 0 with
// no file, or when its host has ended.
static double HoldSeconds(void) {
    NSArray<NSString *> *words = HoldWords();
    if (!words) return 0;
    if (!HostRuns(words)) {
        Say(@"the hold file names the host %@, which has ended: no first navigation is held", words[1]);
        return 0;
    }
    double seconds = words.firstObject.doubleValue;
    return seconds > 0 ? MIN(seconds, 30) : 2;
}

// Whether the host still asks for the hold: it takes the file away as it ends, and `attrapp network DEVICE off` does;
// a host that ended without doing so asks for it no more.
static BOOL Holding(void) {
    NSArray<NSString *> *words = HoldWords();
    return words && HostRuns(words);
}

// Whether the host has set up the pages of this process up to the Nth web view's.
static BOOL Ready(NSUInteger number) {
    NSString *path = [Folder() stringByAppendingPathComponent:[NSString stringWithFormat:@"ready-%d", getpid()]];
    NSData *data = path ? [NSData dataWithContentsOfFile:path] : nil;
    return data && (NSUInteger)MAX(0, [[[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding] integerValue]) >= number;
}

static char NumberKey, HeldKey;
static double Limit;

// Each web view's number in the process, counted as they are made, as webinspectord's pages of the process are.
static NSUInteger NumberOf(WKWebView *webView) {
    static NSObject *lock;
    static dispatch_once_t once;
    dispatch_once(&once, ^{ lock = [NSObject new]; });
    @synchronized (lock) {
        NSNumber *number = objc_getAssociatedObject(webView, &NumberKey);
        if (!number) {
            static NSUInteger count;
            number = @(++count);
            objc_setAssociatedObject(webView, &NumberKey, number, OBJC_ASSOCIATION_RETAIN);
        }
        return number.unsignedIntegerValue;
    }
}

// Calls `go` on the main queue once the host has said the page's network is set up, when the host no longer asks for
// the hold, or when the hold's time is over. Only a web view's first navigation waits.
static void AfterTheHost(WKWebView *webView, void (^go)(void)) {
    NSUInteger number = NumberOf(webView);
    if (objc_getAssociatedObject(webView, &HeldKey) || Ready(number) || !Holding()) {
        objc_setAssociatedObject(webView, &HeldKey, @YES, OBJC_ASSOCIATION_RETAIN);
        go();
        return;
    }
    objc_setAssociatedObject(webView, &HeldKey, @YES, OBJC_ASSOCIATION_RETAIN);
    CFAbsoluteTime began = CFAbsoluteTimeGetCurrent();
    __block void (^check)(void) = nil;
    __block __weak void (^again)(void) = nil;
    check = ^{
        BOOL ready = Ready(number), gone = !ready && !Holding(), over = CFAbsoluteTimeGetCurrent() - began >= Limit;
        if (!ready && !gone && !over) {
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 10 * NSEC_PER_MSEC), dispatch_get_main_queue(), again);
            return;
        }
        Say(@"web view %lu's first navigation held %.3f s: %@", (unsigned long)number, CFAbsoluteTimeGetCurrent() - began,
            ready ? @"the host is ready" : gone ? @"the host no longer asks for the hold" : @"the host did not say it was ready in time");
        go();
        check = nil;                                         // the cycle the block keeps with itself ends here
    };
    again = check;
    check();
}

// WebKit's own decision for a delegate that makes none (NavigationState::NavigationClient::decidePolicyForNavigationAction
// in WebKit's published source): a navigation with no target frame, and a request that NSURLConnection or one of the web
// view's scheme handlers can load, are allowed, or downloaded when the action says so; anything else is cancelled. WebKit
// tries an app link first, which this does not.
static WKNavigationActionPolicy DefaultPolicy(WKWebView *webView, WKNavigationAction *action) {
    if (!action.targetFrame) return WKNavigationActionPolicyAllow;
    NSURLRequest *request = action.request;
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
    BOOL loadable = [NSURLConnection canHandleRequest:request];
#pragma clang diagnostic pop
    if (!loadable && request.URL.scheme && ![webView.configuration urlSchemeHandlerForURLScheme:request.URL.scheme]) return WKNavigationActionPolicyCancel;
    if (!loadable && !request.URL.scheme) return WKNavigationActionPolicyCancel;
    return action.shouldPerformDownload ? WKNavigationActionPolicyDownload : WKNavigationActionPolicyAllow;
}

// The navigation delegate's decision for a web view's first main-frame navigation, held after the app's own delegate
// has made it.
static void Policy(IMP original, id delegate, SEL selector, WKWebView *webView, WKNavigationAction *action,
                   void (^decided)(WKNavigationActionPolicy)) {
    void (^handler)(WKNavigationActionPolicy) = ^(WKNavigationActionPolicy policy) {
        if (policy != WKNavigationActionPolicyAllow || !action.targetFrame.isMainFrame) decided(policy);
        else AfterTheHost(webView, ^{ decided(policy); });
    };
    ((void (*)(id, SEL, WKWebView *, WKNavigationAction *, id))original)(delegate, selector, webView, action, handler);
}

static void PolicyWithPreferences(IMP original, id delegate, SEL selector, WKWebView *webView, WKNavigationAction *action,
                                  WKWebpagePreferences *preferences, void (^decided)(WKNavigationActionPolicy, WKWebpagePreferences *)) {
    void (^handler)(WKNavigationActionPolicy, WKWebpagePreferences *) = ^(WKNavigationActionPolicy policy, WKWebpagePreferences *chosen) {
        if (policy != WKNavigationActionPolicyAllow || !action.targetFrame.isMainFrame) decided(policy, chosen);
        else AfterTheHost(webView, ^{ decided(policy, chosen); });
    };
    ((void (*)(id, SEL, WKWebView *, WKNavigationAction *, WKWebpagePreferences *, id))original)(delegate, selector, webView, action, preferences,
                                                                                                handler);
}

// A web view with no navigation delegate is decided at once by WebKit. It gets the library's, which decides as WebKit
// would (DefaultPolicy), once the host is ready.
@interface AttrappHolder : NSObject <WKNavigationDelegate>
@end

@implementation AttrappHolder
- (void)webView:(WKWebView *)webView decidePolicyForNavigationAction:(WKNavigationAction *)action
    decisionHandler:(void (^)(WKNavigationActionPolicy))decided {
    WKNavigationActionPolicy policy = DefaultPolicy(webView, action);
    if (policy != WKNavigationActionPolicyAllow || !action.targetFrame.isMainFrame) decided(policy);
    else AfterTheHost(webView, ^{ decided(policy); });
}
@end

// A delegate's decision made to wait for the host: each class's own decision wrapped once; a delegate that makes none
// gets WebKit's own (DefaultPolicy), added to its class before WebKit asks the delegate what it answers. A delegate that
// answers by forwarding to another object is left as it is, and its web views' first navigations are not held.
static void Prepare(id delegate) {
    static NSMutableSet<NSString *> *wrapped;
    static dispatch_once_t once;
    dispatch_once(&once, ^{ wrapped = [NSMutableSet set]; });
    SEL plain = @selector(webView:decidePolicyForNavigationAction:decisionHandler:);
    SEL withPreferences = @selector(webView:decidePolicyForNavigationAction:preferences:decisionHandler:);
    Class owner = object_getClass(delegate);
    @synchronized (wrapped) {
        if (![delegate respondsToSelector:plain] && ![delegate respondsToSelector:withPreferences]) {
            IMP decision = imp_implementationWithBlock(^(id self, WKWebView *webView, WKNavigationAction *action,
                                                         void (^decided)(WKNavigationActionPolicy)) {
                WKNavigationActionPolicy policy = DefaultPolicy(webView, action);
                if (policy != WKNavigationActionPolicyAllow || !action.targetFrame.isMainFrame) decided(policy);
                else AfterTheHost(webView, ^{ decided(policy); });
            });
            if (class_addMethod(owner, plain, decision, "v@:@@@?")) {
                [wrapped addObject:[NSString stringWithFormat:@"%@ %@", NSStringFromClass(owner), NSStringFromSelector(plain)]];
                Say(@"%@ decides no navigation of its own: it decides as WebKit does, after the host", NSStringFromClass(owner));
            }
            return;
        }
        BOOL found = NO;
        for (Class each = owner; each && each != NSObject.class; each = class_getSuperclass(each)) {
            unsigned int count = 0;
            Method *methods = class_copyMethodList(each, &count);
            for (unsigned int index = 0; index < count; index++) {
                SEL selector = method_getName(methods[index]);
                if (!(sel_isEqual(selector, plain) || sel_isEqual(selector, withPreferences))) continue;
                found = YES;
                NSString *key = [NSString stringWithFormat:@"%@ %@", NSStringFromClass(each), NSStringFromSelector(selector)];
                if ([wrapped containsObject:key]) continue;
                IMP original = method_getImplementation(methods[index]);
                if (sel_isEqual(selector, withPreferences))
                    method_setImplementation(methods[index], imp_implementationWithBlock(^(id delegate, WKWebView *webView, WKNavigationAction *action,
                                                                                            WKWebpagePreferences *preferences, id decided) {
                        PolicyWithPreferences(original, delegate, withPreferences, webView, action, preferences, decided);
                    }));
                else
                    method_setImplementation(methods[index], imp_implementationWithBlock(^(id delegate, WKWebView *webView, WKNavigationAction *action,
                                                                                            id decided) {
                        Policy(original, delegate, plain, webView, action, decided);
                    }));
                [wrapped addObject:key];
            }
            free(methods);
        }
        NSString *forwards = [NSString stringWithFormat:@"%@ forwards", NSStringFromClass(owner)];
        if (!found && ![wrapped containsObject:forwards]) {
            [wrapped addObject:forwards];
            Say(@"%@ decides navigations by forwarding them: its web views' first navigations are not held", NSStringFromClass(owner));
        }
    }
}

static IMP OriginalSetDelegate, OriginalLoadRequest, OriginalLoadHTMLString, OriginalLoadData, OriginalLoadFileURL, OriginalInitWithFrame,
           OriginalInitWithCoder;

static void SetDelegate(WKWebView *webView, SEL selector, id<WKNavigationDelegate> delegate) {
    if (delegate) Prepare(delegate);
    ((void (*)(id, SEL, id))OriginalSetDelegate)(webView, selector, delegate);
}

// A web view that loads with no navigation delegate gets the library's for its first navigation.
static void HolderIfNone(WKWebView *webView) {
    if (webView.navigationDelegate || objc_getAssociatedObject(webView, &HeldKey)) return;
    static AttrappHolder *holder;
    static dispatch_once_t once;
    dispatch_once(&once, ^{ holder = [AttrappHolder new]; });
    ((void (*)(id, SEL, id))OriginalSetDelegate)(webView, @selector(setNavigationDelegate:), holder);
}

static WKNavigation *LoadRequest(WKWebView *webView, SEL selector, NSURLRequest *request) {
    HolderIfNone(webView);
    return ((WKNavigation * (*)(id, SEL, id))OriginalLoadRequest)(webView, selector, request);
}

static WKNavigation *LoadHTMLString(WKWebView *webView, SEL selector, NSString *string, NSURL *base) {
    HolderIfNone(webView);
    return ((WKNavigation * (*)(id, SEL, id, id))OriginalLoadHTMLString)(webView, selector, string, base);
}

static WKNavigation *LoadData(WKWebView *webView, SEL selector, NSData *data, NSString *type, NSString *encoding, NSURL *base) {
    HolderIfNone(webView);
    return ((WKNavigation * (*)(id, SEL, id, id, id, id))OriginalLoadData)(webView, selector, data, type, encoding, base);
}

static WKNavigation *LoadFileURL(WKWebView *webView, SEL selector, NSURL *file, NSURL *readable) {
    HolderIfNone(webView);
    return ((WKNavigation * (*)(id, SEL, id, id))OriginalLoadFileURL)(webView, selector, file, readable);
}

static id InitWithFrame(WKWebView *webView, SEL selector, CGRect frame, WKWebViewConfiguration *configuration) {
    webView = ((id (*)(id, SEL, CGRect, id))OriginalInitWithFrame)(webView, selector, frame, configuration);
    if (webView) NumberOf(webView);
    return webView;
}

static id InitWithCoder(WKWebView *webView, SEL selector, NSCoder *coder) {
    webView = ((id (*)(id, SEL, id))OriginalInitWithCoder)(webView, selector, coder);
    if (webView) NumberOf(webView);
    return webView;
}

// The failures the host has given, newest last, read again when the file changes; nil while there is no file.
static NSArray<NSDictionary *> *Failures(void) {
    static NSArray<NSDictionary *> *failures;
    static struct timespec seen;
    static NSObject *lock;
    static dispatch_once_t once;
    dispatch_once(&once, ^{ lock = [NSObject new]; });
    NSString *path = [Folder() stringByAppendingPathComponent:@"failed.json"];
    struct stat status;
    if (!path || stat(path.fileSystemRepresentation, &status) != 0) return nil;
    @synchronized (lock) {
        if (!failures || status.st_mtimespec.tv_sec != seen.tv_sec || status.st_mtimespec.tv_nsec != seen.tv_nsec) {
            NSData *data = [NSData dataWithContentsOfFile:path];
            id read = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:NULL] : nil;
            id list = [read isKindOfClass:NSDictionary.class] ? read[@"failures"] : nil;
            failures = [list isKindOfClass:NSArray.class] ? list : @[];
            seen = status.st_mtimespec;
        }
        return failures;
    }
}

// A URL as the host and CFNetwork each may write it: with a path of at least "/", without a fragment.
static NSString *Plain(id url) {
    NSString *text = [url isKindOfClass:NSURL.class] ? [url absoluteString] : [url isKindOfClass:NSString.class] ? url : nil;
    NSURLComponents *parts = text ? [NSURLComponents componentsWithString:text] : nil;
    if (!parts) return text;
    if (parts.host.length && !parts.path.length) parts.path = @"/";
    parts.fragment = nil;
    return parts.string ?: text;
}

// The newest failure whose `field` (url or sentTo) is the URL an error names.
static NSDictionary *FailureWhere(NSString *field, NSDictionary *about) {
    NSString *wanted = Plain(about[NSURLErrorFailingURLStringErrorKey] ?: about[NSURLErrorFailingURLErrorKey]);
    if (!wanted) return nil;
    for (NSDictionary *each in Failures().reverseObjectEnumerator) {
        if (![each isKindOfClass:NSDictionary.class] || ![each[field] isKindOfClass:NSString.class]) continue;
        if ([Plain(each[field]) isEqualToString:wanted]) return each;
    }
    return nil;
}

// What URLSession says for each of the rules' errors: the code, and CFNetwork's own words for it, from the table it
// takes the descriptions of its errors from (as attrapp-answers.m does).
static NSInteger CodeFor(id word) {
    NSDictionary<NSString *, NSNumber *> *codes = @{@"offline": @(NSURLErrorNotConnectedToInternet), @"timeout": @(NSURLErrorTimedOut),
                                                    @"dns": @(NSURLErrorCannotFindHost), @"lost": @(NSURLErrorNetworkConnectionLost),
                                                    @"refused": @(NSURLErrorCannotConnectToHost), @"tls": @(NSURLErrorSecureConnectionFailed)};
    NSNumber *code = [word isKindOfClass:NSString.class] ? codes[word] : nil;
    return code ? code.integerValue : NSURLErrorNotConnectedToInternet;
}

static NSString *WordsFor(NSInteger code) {
    NSString *key = [NSString stringWithFormat:@"Err%ld", (long)code];
    NSString *words = [[NSBundle bundleWithIdentifier:@"com.apple.CFNetwork"] localizedStringForKey:key value:@"" table:nil];
    return words.length && ![words isEqual:key] ? words : nil;
}

// The failing URL of an error put back to the one the app asked for, in its underlying error too.
static NSDictionary *WithURL(NSDictionary *about, NSString *url, NSString *sentTo);
static NSError *ErrorWithURL(NSError *error, NSString *url, NSString *sentTo) {
    if (![error isKindOfClass:NSError.class] || ![Plain(error.userInfo[NSURLErrorFailingURLStringErrorKey] ?: error.userInfo[NSURLErrorFailingURLErrorKey])
                                                    isEqualToString:Plain(sentTo)])
        return error;
    return [NSError errorWithDomain:error.domain code:error.code userInfo:WithURL(error.userInfo, url, sentTo)];
}

static NSDictionary *WithURL(NSDictionary *about, NSString *url, NSString *sentTo) {
    NSMutableDictionary *changed = [about mutableCopy];
    NSURL *asked = [NSURL URLWithString:url];
    if (about[NSURLErrorFailingURLStringErrorKey]) changed[NSURLErrorFailingURLStringErrorKey] = url;
    if (about[NSURLErrorFailingURLErrorKey] && asked) changed[NSURLErrorFailingURLErrorKey] = asked;
    if (about[NSUnderlyingErrorKey]) changed[NSUnderlyingErrorKey] = ErrorWithURL(about[NSUnderlyingErrorKey], url, sentTo);
    return changed;
}

static IMP OriginalErrorInit;
static __thread BOOL Translating;

static id ErrorInit(NSError *error, SEL selector, NSErrorDomain domain, NSInteger code, NSDictionary *about) {
    id (*original)(id, SEL, NSErrorDomain, NSInteger, NSDictionary *) = (id (*)(id, SEL, NSErrorDomain, NSInteger, NSDictionary *))OriginalErrorInit;
    BOOL inspectors = code == 0 && [domain isEqualToString:@"InspectorNetworkAgent"];
    BOOL networks = code < 0 && ([domain isEqualToString:NSURLErrorDomain] || [domain isEqualToString:@"kCFErrorDomainCFNetwork"]);
    if (Translating || !(inspectors || networks) || ![about isKindOfClass:NSDictionary.class]) return original(error, selector, domain, code, about);
    Translating = YES;
    NSDictionary *failure = FailureWhere(inspectors ? @"url" : @"sentTo", about);
    if (failure && inspectors) {
        NSInteger told = CodeFor(failure[@"error"]);
        NSMutableDictionary *changed = [about mutableCopy];
        changed[NSLocalizedDescriptionKey] = WordsFor(told);
        if (!changed[NSURLErrorFailingURLErrorKey] && [NSURL URLWithString:failure[@"url"]]) changed[NSURLErrorFailingURLErrorKey] = [NSURL URLWithString:failure[@"url"]];
        [changed removeObjectForKey:NSURLErrorFailingURLStringErrorKey];
        Say(@"WebKit's error for %@, which the host failed (%@), is URLSession's %ld", failure[@"url"], failure[@"error"], (long)told);
        domain = NSURLErrorDomain;
        code = told;
        about = changed;
    } else if (failure && [failure[@"url"] isKindOfClass:NSString.class]) {
        about = WithURL(about, failure[@"url"], failure[@"sentTo"]);
        Say(@"%@ %ld for %@, which the host sent to %@ (%@), names %@ again", domain, (long)code, failure[@"url"], failure[@"sentTo"], failure[@"error"],
            failure[@"url"]);
    }
    Translating = NO;
    return original(error, selector, domain, code, about);
}

static IMP Replace(Class owner, SEL selector, IMP with) {
    Method method = class_getInstanceMethod(owner, selector);
    return method ? method_setImplementation(method, with) : NULL;
}

__attribute__((constructor)) static void Start(void) {
    NSString *name = NSBundle.mainBundle.bundleIdentifier ?: NSProcessInfo.processInfo.processName;
    // JavaScriptCore is loaded already when the app links WebKit: dyld loads every library before it runs any of their
    // initializers. An app with no web view gets no JavaScriptCore from here.
    void *core = dlopen("/System/Library/Frameworks/JavaScriptCore.framework/JavaScriptCore", RTLD_NOLOAD | RTLD_LAZY);
    void (*setDefault)(bool) = core ? (void (*)(bool))dlsym(core, "JSRemoteInspectorSetInspectionEnabledByDefault") : NULL;
    if (!setDefault) {
        Say(@"in %@: no JavaScriptCore, so no web view to show", name);
        return;
    }
    setDefault(true);
    OriginalErrorInit = Replace(NSError.class, @selector(initWithDomain:code:userInfo:), (IMP)ErrorInit);
    Limit = HoldSeconds();
    Class webView = objc_getClass("WKWebView");
    if (Limit > 0 && webView) {
        OriginalSetDelegate = Replace(webView, @selector(setNavigationDelegate:), (IMP)SetDelegate);
        OriginalLoadRequest = Replace(webView, @selector(loadRequest:), (IMP)LoadRequest);
        OriginalLoadHTMLString = Replace(webView, @selector(loadHTMLString:baseURL:), (IMP)LoadHTMLString);
        OriginalLoadData = Replace(webView, @selector(loadData:MIMEType:characterEncodingName:baseURL:), (IMP)LoadData);
        OriginalLoadFileURL = Replace(webView, @selector(loadFileURL:allowingReadAccessToURL:), (IMP)LoadFileURL);
        OriginalInitWithFrame = Replace(webView, @selector(initWithFrame:configuration:), (IMP)InitWithFrame);
        OriginalInitWithCoder = Replace(webView, @selector(initWithCoder:), (IMP)InitWithCoder);
    }
    Say(@"in %@: web views are inspectable unless the app says not%@", name,
        Limit > 0 ? [NSString stringWithFormat:@"; first navigations held up to %.1f s for the host", Limit] : @"");
}
