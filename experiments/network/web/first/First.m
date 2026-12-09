// First: an app that loads a page in a WKWebView as soon as it starts, for the first load of TODO T48 (a host on the
// Mac that reaches a web view through WebKit's inspector can be later than the page's first request). Built and opened
// by experiments/webinspector_device.py (`app`, `atlaunch`).
//
// Launch arguments: -base URL, the page's server (BASE/web/page.html?round=1, the fixture Web's page); -delegate
// none|response|action: no navigation delegate, one that decides only responses (as the fixture Web's does), or one
// that decides navigation actions as well. It writes Documents/first.json: `ready` (pid, when the web view was made and
// when the page was asked for, which is at once) and `page` (what the page said through the message handler `done`, or
// how its navigation failed, with the status and when).
#import <UIKit/UIKit.h>
#import <WebKit/WebKit.h>

static NSMutableDictionary *Results;

static void Report(NSString *part, NSDictionary *said) {
    NSMutableDictionary *entry = [said mutableCopy];
    entry[@"at"] = @([NSDate date].timeIntervalSince1970);
    Results[part] = entry;
    NSURL *folder = [NSFileManager.defaultManager URLsForDirectory:NSDocumentDirectory inDomains:NSUserDomainMask].firstObject;
    NSData *data = [NSJSONSerialization dataWithJSONObject:Results options:NSJSONWritingSortedKeys error:nil];
    [data writeToURL:[folder URLByAppendingPathComponent:@"first.json"] atomically:YES];
}

// What the page and the navigation said, kept until the page is done.
@interface Page : NSObject <WKScriptMessageHandler>
@property (nonatomic) NSMutableDictionary *said;
@property (nonatomic) BOOL ended;
- (void)end:(NSDictionary *)said;
@end

@implementation Page
- (instancetype)init {
    if ((self = [super init])) _said = [NSMutableDictionary dictionary];
    return self;
}

- (void)end:(NSDictionary *)said {
    if (self.ended) return;
    self.ended = YES;
    [self.said addEntriesFromDictionary:said];
    Report(@"page", self.said);
}

- (void)userContentController:(WKUserContentController *)controller didReceiveScriptMessage:(WKScriptMessage *)message {
    if ([message.body isKindOfClass:NSDictionary.class]) [self end:message.body];
}
@end

static Page *ThePage;

// A navigation delegate that decides only responses, as the fixture Web's does.
@interface Responder : NSObject <WKNavigationDelegate>
@end

@implementation Responder
- (void)webView:(WKWebView *)webView decidePolicyForNavigationResponse:(WKNavigationResponse *)response
    decisionHandler:(void (^)(WKNavigationResponsePolicy))decided {
    NSHTTPURLResponse *http = [response.response isKindOfClass:NSHTTPURLResponse.class] ? (NSHTTPURLResponse *)response.response : nil;
    ThePage.said[@"status"] = @(http.statusCode);
    decided(WKNavigationResponsePolicyAllow);
}

- (void)webView:(WKWebView *)webView didFailProvisionalNavigation:(WKNavigation *)navigation withError:(NSError *)error {
    [ThePage end:@{@"document": [NSString stringWithFormat:@"failed %ld", (long)error.code], @"domain": error.domain}];
}
@end

// One that decides navigation actions as well.
@interface Decider : NSObject <WKNavigationDelegate>
@end

@implementation Decider
- (void)webView:(WKWebView *)webView decidePolicyForNavigationAction:(WKNavigationAction *)action
    decisionHandler:(void (^)(WKNavigationActionPolicy))decided {
    decided(WKNavigationActionPolicyAllow);
}

- (void)webView:(WKWebView *)webView decidePolicyForNavigationResponse:(WKNavigationResponse *)response
    decisionHandler:(void (^)(WKNavigationResponsePolicy))decided {
    NSHTTPURLResponse *http = [response.response isKindOfClass:NSHTTPURLResponse.class] ? (NSHTTPURLResponse *)response.response : nil;
    ThePage.said[@"status"] = @(http.statusCode);
    decided(WKNavigationResponsePolicyAllow);
}

- (void)webView:(WKWebView *)webView didFailProvisionalNavigation:(WKNavigation *)navigation withError:(NSError *)error {
    [ThePage end:@{@"document": [NSString stringWithFormat:@"failed %ld", (long)error.code], @"domain": error.domain}];
}
@end

@interface SceneDelegate : UIResponder <UIWindowSceneDelegate>
@property (nonatomic) UIWindow *window;
@property (nonatomic) WKWebView *webView;
@property (nonatomic) id<WKNavigationDelegate> delegate;
@end

@implementation SceneDelegate
- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session options:(UISceneConnectionOptions *)options {
    NSUserDefaults *defaults = NSUserDefaults.standardUserDefaults;
    NSString *base = [defaults stringForKey:@"base"] ?: @"http://127.0.0.1:5860";
    NSString *kind = [defaults stringForKey:@"delegate"] ?: @"none";
    ThePage = [Page new];
    WKWebViewConfiguration *configuration = [WKWebViewConfiguration new];
    configuration.websiteDataStore = WKWebsiteDataStore.nonPersistentDataStore;
    [configuration.userContentController addScriptMessageHandler:ThePage name:@"done"];
    UIWindowScene *windowScene = (UIWindowScene *)scene;
    self.window = [[UIWindow alloc] initWithWindowScene:windowScene];
    UIViewController *controller = [UIViewController new];
    self.webView = [[WKWebView alloc] initWithFrame:windowScene.coordinateSpace.bounds configuration:configuration];
    double made = [NSDate date].timeIntervalSince1970;
    self.webView.autoresizingMask = UIViewAutoresizingFlexibleWidth | UIViewAutoresizingFlexibleHeight;
    controller.view = self.webView;
    if ([kind isEqualToString:@"response"]) self.delegate = [Responder new];
    else if ([kind isEqualToString:@"action"]) self.delegate = [Decider new];
    self.webView.navigationDelegate = self.delegate;
    NSURL *url = [NSURL URLWithString:[base stringByAppendingString:@"/web/page.html?round=1"]];
    [self.webView loadRequest:[NSURLRequest requestWithURL:url cachePolicy:NSURLRequestReloadIgnoringLocalAndRemoteCacheData timeoutInterval:20]];
    double asked = [NSDate date].timeIntervalSince1970;
    self.window.rootViewController = controller;
    [self.window makeKeyAndVisible];
    Report(@"ready", @{@"pid": @(getpid()), @"made": @(made), @"asked": @(asked), @"delegate": kind});
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 30 * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
        [ThePage end:@{@"ended": @"no word from the page in 30 s"}];
    });
}
@end

@interface AppDelegate : UIResponder <UIApplicationDelegate>
@end

@implementation AppDelegate
- (BOOL)application:(UIApplication *)application didFinishLaunchingWithOptions:(NSDictionary *)options {
    return YES;
}

- (UISceneConfiguration *)application:(UIApplication *)application configurationForConnectingSceneSession:(UISceneSession *)session
                              options:(UISceneConnectionOptions *)options {
    UISceneConfiguration *configuration = [[UISceneConfiguration alloc] initWithName:@"Default" sessionRole:session.role];
    configuration.delegateClass = SceneDelegate.class;
    return configuration;
}
@end

int main(int argc, char *argv[]) {
    @autoreleasepool {
        Results = [NSMutableDictionary dictionary];
        return UIApplicationMain(argc, argv, nil, NSStringFromClass(AppDelegate.class));
    }
}
