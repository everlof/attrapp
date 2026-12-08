// The studio's Live Activities in the almost-empty device (TODO T43): a library that the home-screen process loads
// (homescreen.m, HOMESCREEN_LIBRARY or {"ask": "library"}).
//
// On a phone SpringBoard shows an app's Live Activity, and draws none of the activity itself. liveactivitiesd tells it
// which activities there are (ActivityKit's ACActivityCenter, for a process with SpringBoard's entitlement
// com.apple.private.sessionkit.listener), and for each place an activity is shown in, the Lock Screen's list among
// them, SpringBoard hosts a view controller of ActivityUIServices. That host has FrontBoard start the system's renderer
// (WidgetRenderer_Activities) with a scene, and the renderer draws in it the views the app's widget extension made of
// the activity's content, which chronod has the extension archive. This library does the same, in the home-screen
// process: each activity liveactivitiesd tells of gets a host of the Lock Screen's kind (scene type 0, the list item),
// told that it is shown ("live", presentation mode 1: a host left at "none" has its scene in the background, and the
// renderer ignores every update, "foreground: false"). Scene types 1, 2, 3 and 7 are the banner, StandBy, StandBy
// compact and full screen; the Dynamic Island has hosts of another kind (ACUISSystemApertureSceneHandle), not made here.
//
// The hosts are on the screen, under the apps, at an opacity of 1/255; the Mac has one drawn into a surface as it
// changes ({"ask": "stream", "layer": NAME}, homescreen.m), at full opacity from its own layer. On the screen they
// must be: a renderer draws a view's frames into a queue that the render server takes from only as it puts the view on
// the display. Kept off the screen, the queue was full after the first frame and every change after it was dropped
// ("RBLayer: full image queue", "RBDrawable: no surface, dropping frame", studio-demo-9). Under an app that covers
// them they are still on the display, and the queue is taken from (studio-demo-11). Above the apps, as they were
// first, they added one or two levels in 255 to the pixels of the app under them, which a picture of the screen
// showed with its contrast raised (studio-demo-10). With no app in front they add as much to the home screen's
// background. What the renderer draws has no background: the activity's background colour (activityBackgroundTint) is handed to the host,
// and on a phone SpringBoard's platter has it. Here it is the colour of a plain rounded view behind the host, of the
// corner radius the host was given: drawn by attrapp (docs/knowledge/real-or-drawn.md); SpringBoard's platter is not.
//
// Requests, the ones the home-screen process has no answer of its own for:
//   {"ask": "activities"}                     the activities liveactivitiesd has told of, each with its host's size and
//                                             colours, and the last content updates told
//   {"ask": "activity host", "identifier": ID, "scene": N, "width": W, "height": H}
//                                             one more host for an activity (the newest without ID), of scene type N,
//                                             on the stage with the others; {"remove": NAME} takes one away, and
//                                             {"host": NAME, "set": SELECTOR, "value": N} calls a setter of one with an
//                                             integer
//   {"ask": "widgets"}                        the widgets hosted, each with its size, and what ChronoServices calls each
//                                             family number
//   {"ask": "widget host", "family": F, "kind": K, "extension": E, "container": C, "width": W, "height": H}
//                                             a host for a widget of the app's (Leverans's without E and C) of family F
//                                             (a name, "systemSmall", or a number), on the stage with the others;
//                                             {"remove": NAME} takes one away
//   {"ask": "stage", "place": "over"|"under", "alpha": A}
//                                             where the hosts are: under the apps (the default) or above them, and how
//                                             opaque
//   {"ask": "island"}                         the Dynamic Island as it is: which activity, where, and what the renderer
//                                             says of its element
//   {"ask": "frames", "what": "screen"|"island"|LAYER, "pixels": W, "rate": R}
//                                             whole pictures of the screen, of its top as far down as the island is, or
//                                             of a layer by its name, W pixels wide and R times a second, for a window
//                                             on the Mac to show as they are ("Whole pictures", below); asked again every
//                                             few seconds for as long as they are wanted, and with a rate of 0 to stop them
//
// Widgets: SpringBoard's home screen has a host of ChronoUIServices for each widget on it (CHUISWidgetHostViewController),
// made of the widget (CHSWidget: the extension, the widget's kind and its family), its size and corner radius there
// (CHSWidgetMetrics) and an identifier of that one placement. chronod has the extension make the widget's timeline, and
// FrontBoard starts the system's renderer for the host's scene, as for an activity. An app's widget changes when the
// app asks WidgetKit to reload its timeline.
//
// Layers by name, for the Mac's stream: "activity" is the newest activity's Lock Screen view, "activity:ID" one's,
// "widget:FAMILY" a widget's.
//
// The system's own widget extensions are ended once they have been suspended a while (EndSuspendedExtensions, below):
// chronod starts some 35 of them in a device it is new to, and a Simulator neither suspends nor ends one.
//
// The newest activity is also shown in the Dynamic Island, in its compact form ("The Dynamic Island", below).
#import <UIKit/UIKit.h>
#import <IOSurface/IOSurfaceRef.h>
#import <dlfcn.h>
#import <objc/message.h>
#import <objc/runtime.h>
#import <stdatomic.h>
#import <sys/sysctl.h>

// The private classes' initialisers this calls, declared so that ARC knows them for what they are: one called through
// a cast of objc_msgSend is taken to leave the object it was sent to alone, and an initialiser that hands back another
// object than the one it was given, as CHSExtensionIdentity's does, had that one released twice (studio-6).
typedef struct { double top, leading, bottom, trailing; } Insets;   // ChronoServices' CHSEdgeInsets

@interface NSObject (NotInTheSDK)
- (instancetype)initWithMinimum:(double)minimum maximum:(double)maximum;
- (instancetype)initWithWidth:(id)width height:(id)height cornerRadius:(double)corner;
- (instancetype)initWithLockScreenMetrics:(id)metrics;
- (instancetype)initWithExtensionBundleIdentifier:(NSString *)extension containerBundleIdentifier:(NSString *)container deviceIdentifier:(NSString *)device;
- (instancetype)initWithExtensionIdentity:(id)identity kind:(NSString *)kind family:(NSInteger)family intent:(id)intent activityIdentifier:(NSString *)activity;
- (instancetype)initWithSize:(CGSize)size cornerRadius:(double)corner scaleFactor:(double)scale fontStyle:(NSInteger)font safeAreaInsets:(Insets)safeArea
                layoutInsets:(Insets)layout contentMargins:(Insets)margins supportsDynamicText:(NSUInteger)dynamicText;
- (instancetype)initWithWidget:(id)widget metrics:(id)metrics widgetConfigurationIdentifier:(NSString *)identifier;
- (id)context;                                           // a layer's CAContext,
- (uint32_t)contextId;                                   // its number,
- (NSString *)_name;                                     // and a screen's name: what the compositor is told to draw
- (instancetype)initWithElementViewProvider:(id)provider;                // SystemApertureUI's view of an island element
- (void)setDelegate:(id)delegate;
- (instancetype)initWithDescriptor:(id)descriptor metricsRequest:(id)request;   // ActivityUIServices' scene for the island
- (void)updateSettingsWithBlock:(void (^)(id settings))block;                   // FrontBoard's scene, and its settings
- (void)activateWithTransitionContext:(id)context;
- (void)invalidate;
- (void)setObject:(id)object forSetting:(NSUInteger)setting;
- (NSInteger)SBUISA_layoutMode;                          // SpringBoardUIServices' names for what a scene's settings say of an element
- (CGRect)avoidanceFrame;                                // a status bar: what its contents keep clear of
- (void)setAvoidanceFrame:(CGRect)frame;
@end

static const double Margin = 16;                         // the Lock Screen's list is this far from the screen's sides
static const double Tallest = 220;                       // the height a Lock Screen view may take; the renderer says how much it does
static const double Corner = 24;

static void (*Said)(NSString *, id);
static __weak UIViewController *Home;
static UIView *Stage;                                    // where the hosts are, on the screen and all but transparent
static BOOL StageOver;                                   // above the apps rather than under them ({"ask": "stage"})
static id Center, Watching, WatchingContent;             // ActivityKit's centre and what it was asked to tell
static NSMutableDictionary<NSString *, id> *Descriptors;              // by activity identifier
static NSMutableArray *Updates;                          // the last content updates, as they were told
static NSTimer *Following;

// A host and what it is in: the view of the activity's colour, and around it a view of the most it may take, which is
// what the Mac has drawn.
@interface Card : NSObject
@property (nonatomic, copy) NSString *name, *identifier;
@property (nonatomic) NSInteger scene;
@property (nonatomic, strong) UIViewController *host;
@property (nonatomic, strong) UIView *frame, *platter;
@property (nonatomic) CGSize size;
@property (nonatomic, strong) UIColor *tint, *text;
@end
@implementation Card
@end

static NSMutableDictionary<NSString *, Card *> *Cards;   // by name: "activity:ID" for an activity's Lock Screen view

static NSString *const Leverans = @"dev.scratch.simulacrum.leverans";

static void Say(NSString *step, id detail) {
    if (Said) Said(step, detail);
}

static NSString *Short(id object) {
    NSString *text = object ? [object description] : @"nil";
    return text.length > 600 ? [text substringToIndex:600] : text;
}

static id Value(id object, NSString *key) {
    @try {
        return [object valueForKey:key];
    } @catch (NSException *exception) {
        return nil;
    }
}

static id Colour(UIColor *colour) {
    CGFloat red, green, blue, alpha;
    if (![colour getRed:&red green:&green blue:&blue alpha:&alpha]) return NSNull.null;
    return @[@(round(red * 1000) / 1000), @(round(green * 1000) / 1000), @(round(blue * 1000) / 1000), @(round(alpha * 1000) / 1000)];
}

static NSDictionary *Describe(id descriptor) {
    NSMutableDictionary *found = [NSMutableDictionary dictionary];
    for (NSString *key in @[@"activityIdentifier", @"platterTargetBundleIdentifier", @"localizedAppName", @"createdDate"])
        found[key] = Short(Value(descriptor, key));
    return found;
}

static NSDictionary *CardState(Card *card) {
    return @{@"name": card.name, @"identifier": card.identifier, @"scene": @(card.scene), @"host": NSStringFromClass(card.host.childViewControllers.firstObject.class ?: card.host.class),
             @"width": @(card.size.width), @"height": @(card.size.height), @"layerWidth": @(card.frame.bounds.size.width),
             @"layerHeight": @(card.frame.bounds.size.height), @"tint": Colour(card.tint), @"text": Colour(card.text),
             @"presentationMode": Short(Value(card.host, @"presentationMode"))};
}

// In the home screen's view, where its view controller's children must be: under the apps, or above them and above
// the ones that come after it (Following, ten times a second).
static void KeepStageInPlace(void) {
    if (!Stage) return;
    if (StageOver && Home.view.subviews.lastObject != Stage) [Home.view bringSubviewToFront:Stage];
    if (!StageOver && Home.view.subviews.firstObject != Stage) [Home.view sendSubviewToBack:Stage];
}

static UIView *StageView(void) {
    if (Stage) return Stage;
    Stage = [[UIView alloc] initWithFrame:Home.view.bounds];
    Stage.userInteractionEnabled = NO;
    Stage.alpha = 1.0 / 255;
    [Home.view addSubview:Stage];
    KeepStageInPlace();
    return Stage;
}

// Where a host of that height goes: under the others, and from the top again where the screen ends, since a host must
// be on it.
static double Top(double height) {
    double top = 0, screen = Home.view.bounds.size.height;
    for (Card *other in Cards.allValues) top = MAX(top, CGRectGetMaxY(other.frame.frame) + 8);
    return top + MIN(height, 40) > screen ? 0 : top;
}

static id Exactly(double value) {
    return ((id (*)(id, SEL, double))objc_msgSend)(NSClassFromString(@"ACUISSizeDimensionRequest"), sel_registerName("fixed:"), value);
}

static id Between(double minimum, double maximum) {
    return [[NSClassFromString(@"ACUISSizeDimensionRequest") alloc] initWithMinimum:minimum maximum:maximum];
}

// The host's size and colours as the renderer has told them, on the views around it: SpringBoard is told the same and
// sizes and colours its platter so.
static void Follow(Card *card) {
    CGSize size = card.host.preferredContentSize;
    UIColor *tint = Value(card.host, @"backgroundTintColor"), *text = Value(card.host, @"textColor");
    if ([tint isKindOfClass:UIColor.class] ? ![tint isEqual:card.tint] : card.tint != nil) {
        card.tint = [tint isKindOfClass:UIColor.class] ? tint : nil;
        card.platter.backgroundColor = card.tint ?: UIColor.clearColor;
        Say(@"activity colour", @{@"name": card.name, @"tint": Colour(card.tint)});
    }
    if ([text isKindOfClass:UIColor.class] && ![text isEqual:card.text]) card.text = text;
    if (size.height > 0 && !CGSizeEqualToSize(size, card.size)) {
        card.size = size;
        card.platter.frame = CGRectMake(0, 0, card.frame.bounds.size.width, MIN(size.height, card.frame.bounds.size.height));
        card.host.view.frame = card.platter.bounds;
        Say(@"activity size", @{@"name": card.name, @"width": @(size.width), @"height": @(size.height)});
    }
}

static void Remove(Card *card) {
    [card.host willMoveToParentViewController:nil];
    [card.host.view removeFromSuperview];
    [card.host removeFromParentViewController];
    if ([card.host respondsToSelector:NSSelectorFromString(@"invalidate")]) ((void (*)(id, SEL))objc_msgSend)(card.host, NSSelectorFromString(@"invalidate"));
    [card.frame removeFromSuperview];
    [Cards removeObjectForKey:card.name];
    Say(@"activity host gone", card.name);
}

// A host for an activity, of scene type `scene`, in a view `width` wide and at most `height` high, under the others.
static Card *MakeCard(NSString *name, NSString *identifier, NSInteger scene, double width, double height) {
    id descriptor = Descriptors[identifier];
    if (!descriptor) return nil;
    id item = [[NSClassFromString(@"ACUISActivityItemMetricsRequest") alloc] initWithWidth:Exactly(width) height:Between(40, height) cornerRadius:Corner];
    id metrics = [[NSClassFromString(@"ACUISActivityMetricsRequest") alloc] initWithLockScreenMetrics:item];
    UIViewController *host;
    @try {
        host = ((id (*)(id, SEL, id, NSInteger, id))objc_msgSend)(NSClassFromString(@"ACUISActivityHostViewControllerFactory"),
                                                                 sel_registerName("activityHostViewControllerWithDescriptor:sceneType:metricsRequest:"), descriptor, scene, metrics);
    } @catch (NSException *exception) {
        Say(@"activity host not made", [NSString stringWithFormat:@"%@: %@", exception.name, exception.reason]);
        return nil;
    }
    if (!host) return nil;
    UIView *stage = StageView();
    double top = Top(height);
    Card *card = [Card new];
    card.name = name, card.identifier = identifier, card.scene = scene, card.host = host;
    card.frame = [[UIView alloc] initWithFrame:CGRectMake(0, top, width, height)];
    card.platter = [[UIView alloc] initWithFrame:card.frame.bounds];
    card.platter.layer.cornerRadius = Corner;
    card.platter.layer.cornerCurve = kCACornerCurveContinuous;
    card.platter.clipsToBounds = YES;
    [card.frame addSubview:card.platter];
    [stage addSubview:card.frame];
    UIViewController *parent = Home;
    [parent addChildViewController:host];
    host.view.frame = card.platter.bounds;
    [card.platter addSubview:host.view];
    [host didMoveToParentViewController:parent];
    // Shown: SpringBoard says so as an activity comes on the Lock Screen.
    if ([host respondsToSelector:NSSelectorFromString(@"setPresentationMode:")]) ((void (*)(id, SEL, NSUInteger))objc_msgSend)(host, NSSelectorFromString(@"setPresentationMode:"), 1);
    Cards[name] = card;
    CFAbsoluteTime began = CFAbsoluteTimeGetCurrent();
    if ([host respondsToSelector:NSSelectorFromString(@"ensureContent:queue:completion:")])
        ((void (*)(id, SEL, double, id, id))objc_msgSend)(host, sel_registerName("ensureContent:queue:completion:"), 20.0, dispatch_get_main_queue(), ^(id error) {
            Follow(card);
            Say(@"activity content ready", @{@"name": name, @"seconds": @(round((CFAbsoluteTimeGetCurrent() - began) * 100) / 100), @"error": Short(error),
                                             @"state": CardState(card)});
        });
    Say(@"activity host made", CardState(card));
    return card;
}

// Every activity told of has its Lock Screen view; one that has ended loses it. The widgets' hosts are not the
// activities' to take away: they went with every change of activities (studio-demo-12).
static void ArrangeIsland(void);
static void FollowIsland(void);

static void Arrange(void) {
    double width = Home.view.bounds.size.width - 2 * Margin;
    for (NSString *identifier in Descriptors) {
        NSString *name = [@"activity:" stringByAppendingString:identifier];
        if (!Cards[name]) MakeCard(name, identifier, 0, width, Tallest);
    }
    for (Card *card in Cards.allValues.copy)
        if ([card.name hasPrefix:@"activity:"] && !Descriptors[card.identifier]) Remove(card);
    ArrangeIsland();
}

// A dismissed activity leaves the Lock Screen at once, the app's own or one that an install over the app ended, but
// liveactivitiesd does not tell the descriptors again for it: it says so only in the content update, as state 2,
// which the app's activityStateUpdates called "dismissed" at the same moment (studio-demo-12).
static void Dismissed(NSString *identifier) {
    for (NSString *key in Descriptors.allKeys)
        if ([key.description isEqualToString:identifier]) [Descriptors removeObjectForKey:key];
    Arrange();
}

static void Watch(void) {
    if (Center) return;
    dlopen("/System/Library/Frameworks/ActivityKit.framework/ActivityKit", RTLD_NOW);
    dlopen("/System/Library/PrivateFrameworks/ActivityUIServices.framework/ActivityUIServices", RTLD_NOW);
    Center = [NSClassFromString(@"ACActivityCenter") new];
    if (!Center) return Say(@"activities", @"ActivityKit has no ACActivityCenter");
    // observeDescriptors(handler:) -> CancellableAssertion?, the handler taking [ACActivityDescriptor] (its Swift name).
    Watching = ((id (*)(id, SEL, id))objc_msgSend)(Center, sel_registerName("observeDescriptorsWithHandler:"), ^(NSArray *descriptors) {
        dispatch_async(dispatch_get_main_queue(), ^{
            NSMutableDictionary *now = [NSMutableDictionary dictionary];
            NSMutableArray *told = [NSMutableArray array];
            for (id descriptor in descriptors) {
                NSString *identifier = Value(descriptor, @"activityIdentifier");
                if (identifier) now[identifier] = descriptor;
                [told addObject:Describe(descriptor)];
            }
            Descriptors = now;
            Say(@"activities told", told);
            Arrange();
        });
    });
    WatchingContent = ((id (*)(id, SEL, id))objc_msgSend)(Center, sel_registerName("observeContentUpdatesWithHandler:"), ^(id update) {
        NSDictionary *told = @{@"identifier": Short(Value(update, @"identifier")), @"state": Short(Value(update, @"state")),
                               @"at": @(CFAbsoluteTimeGetCurrent())};
        dispatch_async(dispatch_get_main_queue(), ^{
            [Updates addObject:told];
            if (Updates.count > 20) [Updates removeObjectAtIndex:0];
            Say(@"activity content told", told);
            if ([told[@"state"] isEqual:@"2"]) Dismissed(told[@"identifier"]);
        });
    });
    Following = [NSTimer scheduledTimerWithTimeInterval:0.1 repeats:YES block:^(NSTimer *timer) {
        KeepStageInPlace();
        for (Card *card in Cards.allValues) Follow(card);
        FollowIsland();
    }];
    Say(@"activities watched", @{@"centre": Short(Center), @"descriptors": Short(Watching), @"content": Short(WatchingContent)});
}

static NSDictionary *HostRequest(NSDictionary *request) {
    if ([request[@"remove"] isKindOfClass:NSString.class]) {
        Card *card = Cards[request[@"remove"]];
        if (!card) return @{@"error": @"no such host", @"hosts": Cards.allKeys};
        Remove(card);
        return @{@"removed": request[@"remove"]};
    }
    if ([request[@"set"] isKindOfClass:NSString.class]) {
        UIViewController *host = Cards[request[@"host"]].host;
        SEL setter = NSSelectorFromString(request[@"set"]);
        if (!host || ![host respondsToSelector:setter]) return @{@"error": @"no such host, or it has no such setter", @"hosts": Cards.allKeys};
        ((void (*)(id, SEL, NSUInteger))objc_msgSend)(host, setter, [request[@"value"] unsignedIntegerValue]);
        return @{@"set": request[@"set"], @"value": request[@"value"] ?: @0, @"state": CardState(Cards[request[@"host"]])};
    }
    NSString *identifier = [request[@"identifier"] isKindOfClass:NSString.class] ? request[@"identifier"] : nil;
    if (!identifier)
        for (NSString *key in Descriptors)
            if (!identifier || [Value(Descriptors[key], @"createdDate") compare:Value(Descriptors[identifier], @"createdDate")] == NSOrderedDescending) identifier = key;
    if (!identifier || !Descriptors[identifier]) return @{@"error": @"liveactivitiesd has told of no such activity", @"activities": Descriptors.allKeys ?: @[]};
    NSInteger scene = [request[@"scene"] integerValue];
    NSString *name = [NSString stringWithFormat:@"%@:%ld:%lu", identifier, (long)scene, (unsigned long)Cards.count];
    Card *card = MakeCard(name, identifier, scene, request[@"width"] ? [request[@"width"] doubleValue] : Home.view.bounds.size.width - 2 * Margin,
                          request[@"height"] ? [request[@"height"] doubleValue] : Tallest);
    return card ? CardState(card) : @{@"error": @"ActivityUIServices made no host"};
}

static void LoadChrono(void) {
    dlopen("/System/Library/PrivateFrameworks/ChronoServices.framework/ChronoServices", RTLD_NOW);
    dlopen("/System/Library/PrivateFrameworks/ChronoUIServices.framework/ChronoUIServices", RTLD_NOW);
}

// What ChronoServices calls a widget family's number, from what a widget of it says it is ("family: systemSmall").
static NSString *FamilyName(long family) {
    LoadChrono();
    id identity = [[NSClassFromString(@"CHSExtensionIdentity") alloc] initWithExtensionBundleIdentifier:@"x.widgets" containerBundleIdentifier:@"x" deviceIdentifier:nil];
    id widget = [[NSClassFromString(@"CHSWidget") alloc] initWithExtensionIdentity:identity kind:@"x" family:family intent:nil activityIdentifier:nil];
    NSString *said = [widget description];
    if (!said) return nil;
    NSRange found = [said rangeOfString:@"(system|accessory)[A-Za-z]+" options:NSRegularExpressionSearch];
    return found.location == NSNotFound ? nil : [said substringWithRange:found];
}

static NSDictionary *Families(void) {
    static NSDictionary *families;
    if (families.count) return families;
    NSMutableDictionary *found = [NSMutableDictionary dictionary];
    for (long family = 0; family < 24; family++) {
        NSString *name = FamilyName(family);
        if (name && !found[name]) found[name] = @(family);
    }
    return families = found;
}

static id WidgetDescription(Card *card) {
    NSMutableDictionary *state = [CardState(card) mutableCopy];
    [state removeObjectsForKeys:@[@"tint", @"text"]];
    for (NSString *key in @[@"visibility", @"presentationMode", @"colorScheme", @"_effectiveCornerRadius", @"_effectiveBackgroundColor", @"widget", @"metrics"])
        state[key] = Short(Value(card.host, key));
    return state;
}

// A host for a widget, in a view of its size under the others.
static Card *MakeWidget(NSString *name, NSString *extension, NSString *container, NSString *kind, long family, CGSize size, double corner) {
    LoadChrono();
    id identity = [[NSClassFromString(@"CHSExtensionIdentity") alloc] initWithExtensionBundleIdentifier:extension containerBundleIdentifier:container deviceIdentifier:nil];
    id widget = [[NSClassFromString(@"CHSWidget") alloc] initWithExtensionIdentity:identity kind:kind family:family intent:nil activityIdentifier:nil];
    // With the margins a widget's content has on an iPhone's home screen, 16 points on every side: without them it
    // went to the widget's edges (studio-9).
    Insets none = {0, 0, 0, 0}, margins = {16, 16, 16, 16};
    id metrics = [[NSClassFromString(@"CHSWidgetMetrics") alloc] initWithSize:size cornerRadius:corner scaleFactor:1 fontStyle:0 safeAreaInsets:none
                                                                  layoutInsets:none contentMargins:margins supportsDynamicText:0];
    UIViewController *host;
    @try {
        host = [[NSClassFromString(@"CHUISWidgetHostViewController") alloc] initWithWidget:widget metrics:metrics widgetConfigurationIdentifier:NSUUID.UUID.UUIDString];
    } @catch (NSException *exception) {
        Say(@"widget host not made", [NSString stringWithFormat:@"%@: %@", exception.name, exception.reason]);
        return nil;
    }
    if (!host) return nil;
    UIView *stage = StageView();
    double top = Top(size.height);
    Card *card = [Card new];
    card.name = name, card.identifier = [NSString stringWithFormat:@"%@/%@/%ld", extension, kind, family], card.scene = family, card.host = host, card.size = size;
    card.frame = [[UIView alloc] initWithFrame:CGRectMake(0, top, size.width, size.height)];
    card.platter = card.frame;                           // no view of attrapp's behind a widget: its host draws its background
    [stage addSubview:card.frame];
    [Home addChildViewController:host];
    host.view.frame = card.frame.bounds;
    [card.frame addSubview:host.view];
    [host didMoveToParentViewController:Home];
    // On the screen and live, as a widget on the home screen's first page is. A widget host's presentation modes are
    // not an activity host's: 1 is "static", a picture kept from before, and 2 "live" (the host's log says which).
    if ([host respondsToSelector:NSSelectorFromString(@"setVisibility:")]) ((void (*)(id, SEL, NSUInteger))objc_msgSend)(host, NSSelectorFromString(@"setVisibility:"), 2);
    if ([host respondsToSelector:NSSelectorFromString(@"setPresentationMode:")]) ((void (*)(id, SEL, NSUInteger))objc_msgSend)(host, NSSelectorFromString(@"setPresentationMode:"), 2);
    Cards[name] = card;
    CFAbsoluteTime began = CFAbsoluteTimeGetCurrent();
    if ([host respondsToSelector:NSSelectorFromString(@"ensureContentWithTimeout:completion:")])
        ((void (*)(id, SEL, double, id))objc_msgSend)(host, sel_registerName("ensureContentWithTimeout:completion:"), 20.0, ^(void *answer) {
            dispatch_async(dispatch_get_main_queue(), ^{
                Say(@"widget content ready", @{@"name": name, @"seconds": @(round((CFAbsoluteTimeGetCurrent() - began) * 100) / 100),
                                               @"answer": @((uintptr_t)answer), @"state": WidgetDescription(card)});
            });
        });
    Say(@"widget host made", WidgetDescription(card));
    return card;
}

static NSDictionary *WidgetRequest(NSDictionary *request) {
    if ([request[@"remove"] isKindOfClass:NSString.class]) {
        Card *card = Cards[request[@"remove"]];
        if (!card) return @{@"error": @"no such host", @"hosts": Cards.allKeys};
        Remove(card);
        return @{@"removed": request[@"remove"]};
    }
    id given = request[@"family"] ?: @"systemSmall";
    NSNumber *family = [given isKindOfClass:NSNumber.class] ? given : Families()[given];
    if (!family) return @{@"error": @"no family of that name", @"families": Families()};
    NSString *name = [@"widget:" stringByAppendingString:FamilyName(family.longValue) ?: family.stringValue];
    if (Cards[name]) Remove(Cards[name]);
    NSString *container = request[@"container"] ?: Leverans;
    Card *card = MakeWidget(name, request[@"extension"] ?: [container stringByAppendingString:@".widgets"], container, request[@"kind"] ?: @"Leverans",
                            family.longValue, CGSizeMake([request[@"width"] doubleValue] ?: 170, [request[@"height"] doubleValue] ?: 170),
                            request[@"corner"] ? [request[@"corner"] doubleValue] : 22);
    return card ? WidgetDescription(card) : @{@"error": @"ChronoUIServices made no host"};
}

// The system's widget extensions, ended when they have been suspended for Idle seconds (TODO T43, "Found" 16). When
// chronod starts in a device it has not been in, it asks each of the system's 38 widget extensions for its widgets,
// and RunningBoard starts a process of 30 to 120 MB for each. Each has answered within seconds, chronod lets go of it,
// and RunningBoard calls it suspended. On a phone such a process uses no processor, and the system ends it when it
// wants the memory. In a Simulator neither happens: the suspending fails ("pid_suspend() failed with error 1: Operation
// not permitted"), nothing wants the memory, and 35 of them stayed at 2.6 GB for as long as the device was up
// (studio-window-1). Ended by hand they did not come back in twenty minutes, and the activity and the widget went on
// changing. So this ends an extension of the system's that RunningBoard has had suspended that long, and chronod has
// it started again when it next asks it something. An installed app's extension is left as it is: it is the one that
// is looked at, and its start would be seen as a change that took longer.
static const double Idle = 30;

static void EndSuspendedExtensions(void) {
    static int (*program)(int, void *, uint32_t);
    static dispatch_once_t once;
    dispatch_once(&once, ^{ program = dlsym(RTLD_DEFAULT, "proc_pidpath"); });       // the Mac's libproc has no header in the iPhone's SDK
    Class identifiers = NSClassFromString(@"RBSProcessIdentifier"), handles = NSClassFromString(@"RBSProcessHandle");
    if (!program || !identifiers || !handles) return;
    int query[] = {CTL_KERN, KERN_PROC, KERN_PROC_UID, (int)geteuid()};
    size_t size = 0;
    if (sysctl(query, 4, NULL, &size, NULL, 0) != 0) return;
    size += size / 4;
    struct kinfo_proc *all = malloc(size);
    if (!all || sysctl(query, 4, all, &size, NULL, 0) != 0) {
        free(all);
        return;
    }
    pid_t launchd = getppid();
    for (size_t index = 0; index < size / sizeof(struct kinfo_proc); index++) {
        pid_t pid = all[index].kp_proc.p_pid;
        char path[4096];
        // The device's own processes are its launchd's children; an extension's program is in an .appex, and an
        // installed app's is in the device's containers.
        if (all[index].kp_eproc.e_ppid != launchd || program(pid, path, sizeof path) <= 0) continue;
        if (!strstr(path, ".appex/") || strstr(path, "/Containers/Bundle/")) continue;
        id identifier = ((id (*)(id, SEL, int))objc_msgSend)(identifiers, sel_registerName("identifierWithPid:"), pid);
        id handle = ((id (*)(id, SEL, id, NSError **))objc_msgSend)(handles, sel_registerName("handleForIdentifier:error:"), identifier, NULL);
        id state = Value(handle, @"currentState");
        NSDate *since = Value(state, @"lastStateChangeTimestamp");
        // RBSTaskStateRunningSuspended is 3 ("task:running-suspended" in the state's own words).
        if ([Value(state, @"taskState") intValue] != 3 || ![since isKindOfClass:NSDate.class] || -since.timeIntervalSinceNow < Idle) continue;
        if (kill(pid, SIGKILL) == 0)
            Say(@"suspended extension ended", @{@"pid": @(pid), @"name": @(all[index].kp_proc.p_comm), @"suspendedFor": @(round(-since.timeIntervalSinceNow))});
    }
    free(all);
}

static void WatchSuspended(void) {
    static dispatch_source_t timer;
    if (timer) return;
    dlopen("/System/Library/PrivateFrameworks/RunningBoardServices.framework/RunningBoardServices", RTLD_NOW);
    timer = dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER, 0, 0, dispatch_get_global_queue(QOS_CLASS_UTILITY, 0));
    dispatch_source_set_timer(timer, dispatch_time(DISPATCH_TIME_NOW, 10 * NSEC_PER_SEC), 10 * NSEC_PER_SEC, NSEC_PER_SEC);
    dispatch_source_set_event_handler(timer, ^{ EndSuspendedExtensions(); });
    dispatch_resume(timer);
    Say(@"suspended extensions of the system's end after", @(Idle));
}

// Whole pictures, for a window on the Mac to show as they are (TODO T43). The home-screen process's own stream draws
// into one surface again and again, which is right for a reader that takes the pixels when the surface's seed has
// moved. A window that gives the surface to a layer shows it whenever the Mac's window server composes, also while
// the compositor here is halfway through the next picture: the screen flickered (studio-window-3). So a picture is
// drawn into a surface that nobody is looking at, and only when it is whole is it said to be the newest. There are
// four surfaces for one stream, and a fifth of a few words that both sides read and write as memory:
//   word 0   the newest whole picture: its surface's place among the four in the low byte, and above it the number of
//            pictures drawn, so that the word is another for every picture
//   word 1   the place of the surface the window shows, and 1 more (0 for none); written by the window
//   word 2   the same for the one it showed before, which the window server may have on the screen for a frame more
// A picture is drawn into a surface that is none of those three, the one drawn into longest ago. The window takes the
// newest by writing word 1 and then reading word 0 again; this writes word 0 and reads word 1 before its next picture.
// Each side writes before it reads, with the order kept (seq_cst here, a memory barrier there), so one of them sees
// what the other wrote: either the window sees that a newer picture has come and takes that one, or this sees what
// the window shows and leaves it alone. Nothing is drawn any more once nobody has asked for five seconds.
//
// A picture is drawn only when the compositor has put a frame on the display since the last one
// (CARenderServerGetFrameCounter; the pictures drawn here do not count as frames, studio-window-4), and once a second
// all the same. A picture costs the compositor 4 to 6 ms whatever its size, and 60 of them a second for a screen at
// rest took 15 % of a core of backboardd's and as much of the Mac's Metal host, for nothing; the compositor then has
// that much less time for the device's own frames. At rest nothing is drawn now, and while something moves, a picture
// for each frame of it, `rate` a second at the most.
static const int Places = 4;

@interface Frames : NSObject {
@public
    IOSurfaceRef surfaces[4], control;
    _Atomic uint32_t *words;
    dispatch_source_t timer;
    uint32_t context, count;
    uint64_t layer;
    int newest;
    size_t width, height;
    double scale, rate, milliseconds, worst;
    unsigned long drawn, failed, skipped, rested;
    uint32_t frame;                                      // the compositor's count of frames when the last picture was drawn
    CFAbsoluteTime began, asked, last;
}
@end
@implementation Frames
- (void)dealloc {
    for (int place = 0; place < Places; place++)
        if (surfaces[place]) CFRelease(surfaces[place]);
    if (control) CFRelease(control);
}
@end

static NSMutableDictionary<NSString *, Frames *> *Streams;

// A surface that a process on the Mac can open by its number, as the home-screen process makes its own (homescreen.m).
static IOSurfaceRef MakeSurface(size_t width, size_t height) {
    return IOSurfaceCreate((__bridge CFDictionaryRef)@{(id)kIOSurfaceWidth: @(width), (id)kIOSurfaceHeight: @(height), (id)kIOSurfaceBytesPerElement: @4,
                                                       (id)kIOSurfacePixelFormat: @0x42475241,      // 'BGRA'
                                                       @"IOSurfaceIsGlobal": @YES});
}

// The compositor draws one layer of this process, with everything under it, into a surface: the call the home-screen
// process's own pictures are made with (DrawLayerInto in homescreen.m, CARenderServerSnapshot in its layer mode).
static BOOL DrawLayer(IOSurfaceRef surface, uint32_t context, uint64_t layer, double scale) {
    static bool (*snapshot)(mach_port_t, CFDictionaryRef);
    static NSString *mode, *layerMode, *displayName, *contextId, *layerId, *destination, *transform, *display;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        NSString *(^named)(const char *) = ^NSString *(const char *name) {       // QuartzCore's names for the options, which no header has
            void **found = dlsym(RTLD_DEFAULT, name);
            return found ? (__bridge NSString *)*found : nil;
        };
        snapshot = dlsym(RTLD_DEFAULT, "CARenderServerSnapshot");
        mode = named("kCASnapshotMode"), layerMode = named("kCASnapshotModeLayer"), displayName = named("kCASnapshotDisplayName");
        contextId = named("kCASnapshotContextId"), layerId = named("kCASnapshotLayerId");
        destination = named("kCASnapshotDestination"), transform = named("kCASnapshotTransform");
        display = [UIScreen.mainScreen respondsToSelector:@selector(_name)] ? [UIScreen.mainScreen _name] : nil;
    });
    if (!snapshot || !mode || !layerMode || !displayName || !contextId || !layerId || !destination || !transform || !surface) return NO;
    NSMutableDictionary *options = [@{mode: layerMode, contextId: @(context), layerId: @(layer), destination: (__bridge id)surface,
                                      transform: [NSValue valueWithCATransform3D:CATransform3DMakeScale(scale, scale, 1)]} mutableCopy];
    if (display) options[displayName] = display;
    return snapshot(0, (__bridge CFDictionaryRef)options);
}

static NSDictionary *StopFrames(NSString *what) {
    Frames *frames = Streams[what];
    if (!frames) return nil;
    dispatch_source_cancel(frames->timer);
    [Streams removeObjectForKey:what];
    double seconds = CFAbsoluteTimeGetCurrent() - frames->began;
    NSDictionary *went = @{@"what": what, @"pictures": @(frames->drawn), @"failed": @(frames->failed), @"skipped": @(frames->skipped),
                           @"atRest": @(frames->rested), @"seconds": @(round(seconds * 10) / 10), @"aSecond": @(seconds > 0 ? round(frames->drawn / seconds * 10) / 10 : 0),
                           @"millisecondsEach": @(frames->drawn ? round(frames->milliseconds / frames->drawn * 100) / 100 : 0),
                           @"worstMilliseconds": @(round(frames->worst * 10) / 10), @"width": @(frames->width), @"height": @(frames->height)};
    Say(@"whole pictures stopped", went);
    return went;
}

static void DrawNext(Frames *frames, NSString *what) {
    CFAbsoluteTime now = CFAbsoluteTimeGetCurrent();
    if (now - frames->asked > 5) {                       // nobody looks any more
        dispatch_async(dispatch_get_main_queue(), ^{
            if (Streams[what] == frames) StopFrames(what);
        });
        return;
    }
    static uint32_t (*counter)(mach_port_t);
    static dispatch_once_t once;
    dispatch_once(&once, ^{ counter = dlsym(RTLD_DEFAULT, "CARenderServerGetFrameCounter"); });
    // Read before the picture is drawn: a frame that comes while it is drawn is one more picture.
    uint32_t frame = counter ? counter(0) : frames->frame + 1;
    if (frames->drawn && frame == frames->frame && now - frames->last < 1) {
        frames->rested++;
        return;
    }
    uint32_t shown = atomic_load(&frames->words[1]), before = atomic_load(&frames->words[2]);
    int place = -1;
    for (int step = 1; step < Places && place < 0; step++) {         // from the one drawn into longest ago
        int candidate = (frames->newest + step) % Places;
        if ((uint32_t)candidate + 1 != shown && (uint32_t)candidate + 1 != before) place = candidate;
    }
    if (place < 0) {
        frames->skipped++;
        return;
    }
    BOOL drawn = DrawLayer(frames->surfaces[place], frames->context, frames->layer, frames->scale);
    double took = (CFAbsoluteTimeGetCurrent() - now) * 1000;
    if (!drawn) {
        frames->failed++;
        return;
    }
    frames->drawn++, frames->milliseconds += took;
    if (took > frames->worst) frames->worst = took;
    frames->frame = frame, frames->last = now;
    frames->newest = place;
    atomic_store(&frames->words[0], (++frames->count << 8) | (uint32_t)place);
}

static CALayer *LayerNamed(NSString *name);
static double IslandStrip(void);

static NSDictionary *FramesRequest(NSDictionary *request) {
    NSString *what = request[@"what"];
    NSNumber *rate = request[@"rate"], *pixels = request[@"pixels"];
    if (![what isKindOfClass:NSString.class] || ![rate isKindOfClass:NSNumber.class])
        return @{@"error": @"whole pictures take a \"what\", \"screen\" or a layer's name, and a \"rate\", pictures a second; 0 stops them"};
    if (!Streams) Streams = [NSMutableDictionary dictionary];
    Frames *frames = Streams[what];
    if (rate.doubleValue <= 0) return StopFrames(what) ?: @{@"stopped": @NO, @"error": @"no whole pictures of that are drawn"};
    // The island is pictured as it is on the screen, with the status bar beside it and the app behind: the screen
    // drawn into surfaces that are only as tall as the strip, which leaves what is below it out.
    BOOL strip = [what isEqual:@"island"];
    if (strip && IslandStrip() <= 0) return @{@"error": @"there is no island"};
    CALayer *layer = [what isEqual:@"screen"] || strip ? Home.view.layer : LayerNamed(what);
    if (!layer) return @{@"error": @"there is no layer of that name"};
    double most = UIScreen.mainScreen.scale;
    double scale = [pixels isKindOfClass:NSNumber.class] && pixels.doubleValue > 0 ? MIN(most, pixels.doubleValue / MAX(layer.bounds.size.width, 1)) : most;
    size_t width = (size_t)lround(layer.bounds.size.width * scale), height = (size_t)lround((strip ? IslandStrip() : layer.bounds.size.height) * scale);
    if (!width || !height) return @{@"error": @"the layer has no size"};
    if (frames && (frames->layer != (uint64_t)(uintptr_t)layer || frames->width != width || frames->height != height)) {
        StopFrames(what);                                // another layer (another activity) or another size
        frames = nil;
    }
    if (frames && frames->rate != rate.doubleValue) {    // the same surfaces, drawn into at another pace
        frames->rate = rate.doubleValue;
        dispatch_source_set_timer(frames->timer, DISPATCH_TIME_NOW, (uint64_t)(NSEC_PER_SEC / frames->rate), 0);
    }
    if (!frames) {
        frames = [Frames new];
        for (int place = 0; place < Places; place++) frames->surfaces[place] = MakeSurface(width, height);
        frames->control = MakeSurface(4, 1);
        if (!frames->control || !frames->surfaces[Places - 1]) return @{@"error": @"no surface could be made"};
        IOSurfaceLock(frames->control, 0, NULL);         // mapped, and from here on read and written as memory
        frames->words = (_Atomic uint32_t *)IOSurfaceGetBaseAddress(frames->control);
        memset(frames->words, 0, IOSurfaceGetAllocSize(frames->control));
        IOSurfaceUnlock(frames->control, 0, NULL);
        // The layer and its context are named by numbers, which is all the compositor is told: nothing of UIKit is
        // touched off the main thread.
        frames->context = [[layer context] contextId], frames->layer = (uint64_t)(uintptr_t)layer;
        frames->width = width, frames->height = height, frames->scale = scale, frames->rate = rate.doubleValue;
        frames->newest = Places - 1, frames->began = CFAbsoluteTimeGetCurrent();
        dispatch_queue_t queue = dispatch_queue_create("whole pictures", dispatch_queue_attr_make_with_qos_class(DISPATCH_QUEUE_SERIAL, QOS_CLASS_USER_INITIATED, 0));
        frames->timer = dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER, 0, DISPATCH_TIMER_STRICT, queue);
        dispatch_source_set_timer(frames->timer, DISPATCH_TIME_NOW, (uint64_t)(NSEC_PER_SEC / frames->rate), 0);
        Frames *drawing = frames;
        dispatch_source_set_event_handler(frames->timer, ^{ DrawNext(drawing, what); });
        Streams[what] = frames;
        frames->asked = CFAbsoluteTimeGetCurrent();
        dispatch_resume(frames->timer);
        Say(@"whole pictures drawn", @{@"what": what, @"width": @(width), @"height": @(height), @"rate": rate});
    }
    frames->asked = CFAbsoluteTimeGetCurrent();
    NSMutableArray *numbers = [NSMutableArray array];
    for (int place = 0; place < Places; place++) [numbers addObject:@(IOSurfaceGetID(frames->surfaces[place]))];
    return @{@"surfaces": numbers, @"control": @(IOSurfaceGetID(frames->control)), @"width": @(width), @"height": @(height), @"rate": rate, @"pixels": @"BGRA"};
}

static Card *Newest(void) {
    Card *newest = nil;
    for (NSString *identifier in Descriptors) {
        Card *card = Cards[[@"activity:" stringByAppendingString:identifier]];
        if (card && (!newest || [Value(Descriptors[identifier], @"createdDate") compare:Value(Descriptors[newest.identifier], @"createdDate")] == NSOrderedDescending))
            newest = card;
    }
    return newest;
}

// The Dynamic Island, in its compact form (TODO T43). On a phone the island is SpringBoard's: its own framework draws the
// black shape and moves it, and that framework refuses to be loaded by any other process ("This process should not
// be linking or loading SpringBoardUI.framework", studio-island-1). What is in the island is not SpringBoard's, and is
// had here the way SpringBoard has it:
//   - ActivityUIServices makes a scene for an activity's island (ACUISSystemApertureSceneHandle), which the system's
//     renderer joins as it joins the Lock Screen's.
//   - SpringBoard tells that scene which layout the element is in and how much room it has, in settings that
//     SpringBoardUIServices reads by number (SBUISA_layoutMode and the others; the numbers were seen as the getters
//     asked for them, studio-island-2). The renderer answers with the sizes its leading and trailing views want, and
//     with the numbers of their layers.
//   - Each view is shown through a portal onto its layer (CAPortalLayer), and SystemApertureUI's own view for an
//     element (SAUIElementView) says how far the island reaches on either side of the sensor housing and lays the
//     two views out in it: 12 points in from either end, and as far to the left as to the right.
//   - The sizes, the housing's among them, are SpringBoardUIServices' for this display.
//   - The status bars make way by themselves when they are told where the island is, as SpringBoard tells its bar
//     over an app (TellBars, below).
// Drawn by attrapp (docs/knowledge/real-or-drawn.md): the black shape itself, a view of the size and place that the
// above gives, with the corners SpringBoard's sizes name. Not there: the island growing and shrinking as it does on
// a phone, its expanded and its minimal form, and anything a finger does to it.
// The scene's own view is on the stage with the other hosts, for the reason they are: the renderer draws only what
// is on the display.
static const NSUInteger IslandLayoutMode = 3213009, IslandContainerFrame = 3213010, IslandLeadingFrame = 3213011, IslandTrailingFrame = 3213012,
                        IslandObstructedArea = 3213015, IslandLayoutMetrics = 3213019;
static const NSInteger Compact = 3;                      // SpringBoard's number for the layout: 2 is minimal, 4 the expanded one

// What an element says of itself to SystemApertureUI's view, and what that view tells as it lays the views out.
@interface IslandElement : NSObject
@property (nonatomic, strong) UIView *leadingView, *trailingView, *minimalView;
@property (nonatomic) CGSize most, mostMinimal;
@end
@implementation IslandElement
- (id)element {
    return self;
}
- (NSString *)elementIdentifier {
    return @"attrapp.activity";
}
- (NSInteger)layoutModeForElementView:(id)view {
    return Compact;
}
- (void)elementView:(id)view didLayoutResizedLeadingTransformView:(id)transform {
}
- (void)elementView:(id)view didLayoutResizedTrailingTransformView:(id)transform {
}
- (void)elementView:(id)view didLayoutResizedMinimalTransformView:(id)transform {
}
- (CGSize)maximumSizeOfLeadingViewForElementView:(id)view {
    return self.most;
}
- (CGSize)maximumSizeOfTrailingViewForElementView:(id)view {
    return self.most;
}
- (CGSize)maximumSizeOfMinimalViewForElementView:(id)view {
    return self.mostMinimal;
}
@end

@interface Island : NSObject
@property (nonatomic, copy) NSString *identifier;
@property (nonatomic, strong) id handle, presenter;
@property (nonatomic, strong) UIView *sceneView, *shape, *elementView;
@property (nonatomic, strong) IslandElement *element;
@property (nonatomic) CGRect sensor;                     // the housing, in the screen's points
@property (nonatomic) double most, corner;               // how far the island may reach on either side of it, and how round it is
@property (nonatomic) CGSize mostMinimal;                // and how large its smallest form may be
@property (nonatomic) uint32_t context;                  // the renderer's context and the layers of its views in it,
@property (nonatomic) uint64_t leading, trailing, minimal;               // as it last told them,
@property (nonatomic) CGSize leadingSize, trailingSize, minimalSize;     // and the sizes the views want
@end
@implementation Island
@end

static Island *TheIsland;

// How far down the screen the island's strip reaches: as far under the housing as the housing is from the top.
static double IslandStrip(void) {
    return TheIsland ? CGRectGetMaxY(TheIsland.sensor) + CGRectGetMinY(TheIsland.sensor) : 0;
}
static NSString *NoIslandFor;                            // the activity whose island could not be made or laid out: not tried again

// The home-screen process gives each of its status bars the cut-out's frame to keep clear of (homescreen.m,
// MakeStatusBar), which is the island's at rest. While there is an island they are given its frame instead, and what
// they had when it has gone; a bar's own layout then moves the time, the signal and the battery aside. Without, the
// island lay over the signal's dots (studio-island-7).
static NSMapTable *BarsAtRest;                           // each bar told so far, and what it kept clear of before

static void Bars(UIView *view, NSMutableArray *into) {
    if ([view respondsToSelector:@selector(setAvoidanceFrame:)] && [view respondsToSelector:@selector(avoidanceFrame)]) {
        [into addObject:view];
        return;
    }
    for (UIView *each in view.subviews) Bars(each, into);
}

static NSArray *TellBars(Island *island) {
    NSMutableArray *bars = [NSMutableArray array], *kept = [NSMutableArray array];
    Bars(Home.view, bars);
    if (!BarsAtRest) BarsAtRest = [NSMapTable weakToStrongObjectsMapTable];
    for (UIView *bar in bars) {
        CGRect now = [(id)bar avoidanceFrame];
        if (![BarsAtRest objectForKey:bar]) {
            if (!island) continue;                       // never told of an island
            [BarsAtRest setObject:[NSValue valueWithCGRect:now] forKey:bar];
        }
        CGRect rest = [[BarsAtRest objectForKey:bar] CGRectValue];
        CGRect wanted = island ? CGRectMake(island.shape.frame.origin.x, rest.origin.y, island.shape.frame.size.width, rest.size.height) : rest;
        if (!CGRectEqualToRect(now, wanted)) [(id)bar setAvoidanceFrame:wanted];
        [kept addObject:@[@(wanted.origin.x), @(wanted.origin.y), @(wanted.size.width), @(wanted.size.height)]];
    }
    if (!island) [BarsAtRest removeAllObjects];
    return kept;
}

static CGSize SizeOf(id object, const char *getter) {
    SEL selector = sel_registerName(getter);
    return [object respondsToSelector:selector] ? ((CGSize (*)(id, SEL))objc_msgSend)(object, selector) : CGSizeZero;
}

static void RemoveIsland(void) {
    Island *island = TheIsland;
    if (!island) return;
    TheIsland = nil;
    TellBars(nil);
    [island.shape removeFromSuperview];
    [island.sceneView removeFromSuperview];
    if ([island.presenter respondsToSelector:@selector(invalidate)]) [island.presenter invalidate];
    if ([island.handle respondsToSelector:@selector(invalidate)]) [island.handle invalidate];
    Say(@"island gone", island.identifier);
}

static void MakeIsland(NSString *identifier) {
    id descriptor = Descriptors[identifier];
    dlopen("/System/Library/PrivateFrameworks/SystemApertureUI.framework/SystemApertureUI", RTLD_NOW);
    dlopen("/System/Library/PrivateFrameworks/SpringBoardUIServices.framework/SpringBoardUIServices", RTLD_NOW);
    id sizes = [NSClassFromString(@"SBUISystemApertureLayoutMetrics") respondsToSelector:sel_registerName("sharedInstanceForEmbeddedDisplay")]
        ? ((id (*)(id, SEL))objc_msgSend)(NSClassFromString(@"SBUISystemApertureLayoutMetrics"), sel_registerName("sharedInstanceForEmbeddedDisplay")) : nil;
    Class handles = NSClassFromString(@"ACUISSystemApertureSceneHandle"), items = NSClassFromString(@"ACUISActivityItemMetricsRequest");
    CGSize sensor = SizeOf(sizes, "sensorRegionSize");
    NoIslandFor = identifier;                            // until it is there
    if (!descriptor || !handles || !items || !NSClassFromString(@"SAUIElementView") || !NSClassFromString(@"CAPortalLayer") || sensor.width <= 0)
        return Say(@"island not made", @{@"sizes": Short(sizes), @"sensor": NSStringFromCGSize(sensor), @"why": @"this iOS or this display has not what an island is made of"});
    CGSize view = SizeOf(sizes, "maximumLeadingTrailingViewSize"), minimal = SizeOf(sizes, "minimumMinimalSize"), wide = SizeOf(sizes, "maximumHorizontalMinimalViewSize");
    CGSize small = SizeOf(sizes, "minimumExpandedSize"), large = SizeOf(sizes, "maximumExpandedSize");
    CGSize narrow = SizeOf(sizes, "minimumCompactSize"), broad = SizeOf(sizes, "maximumCompactSize");
    double top = [sizes respondsToSelector:sel_registerName("minimumScreenEdgeInsets")]
        ? ((NSDirectionalEdgeInsets (*)(id, SEL))objc_msgSend)(sizes, sel_registerName("minimumScreenEdgeInsets")).top : 11;
    double round = [Value(sizes, @"minimumContinuousCornerRadius") doubleValue], rounder = [Value(sizes, @"maximumContinuousCornerRadius") doubleValue];
    id (^item)(double, double, double, double, double) = ^id(double narrowest, double widest, double lowest, double tallest, double corner) {
        return [[items alloc] initWithWidth:Between(narrowest, widest) height:Between(lowest, tallest) cornerRadius:corner];
    };
    Island *island = [Island new];
    island.identifier = identifier;
    island.sensor = CGRectMake((Home.view.bounds.size.width - sensor.width) / 2, top, sensor.width, sensor.height);
    island.most = (broad.width - sensor.width) / 2;
    island.corner = round > 0 ? round : sensor.height / 2;
    island.mostMinimal = wide;
    @try {
        // What SpringBoard asks of the renderer: the views' most and least, around a housing of that size.
        id aperture = ((id (*)(id, SEL, CGSize, double, id, id, id, id))objc_msgSend)(
            [NSClassFromString(@"ACUISSystemApertureMetricsRequest") alloc],
            sel_registerName("initWithObstructionSize:obstructionTopMargin:expandedMetricsRequest:compactLeadingMetricsRequest:compactTrailingMetricsRequest:minimalMetricsRequest:"),
            sensor, top, item(large.width, large.width, small.height, large.height, rounder), item(0, view.width, sensor.height, sensor.height, round),
            item(0, view.width, sensor.height, sensor.height, round), item(minimal.width, wide.width, sensor.height, sensor.height, round));
        id all = [[NSClassFromString(@"ACUISActivityMetricsRequest") alloc] initWithLockScreenMetrics:item(Home.view.bounds.size.width - 2 * Margin, Home.view.bounds.size.width - 2 * Margin, 40, Tallest, Corner)];
        ((void (*)(id, SEL, id))objc_msgSend)(all, sel_registerName("setSystemApertureMetrics:"), aperture);
        island.handle = [[handles alloc] initWithDescriptor:descriptor metricsRequest:all];
        id scene = Value(island.handle, @"scene");
        id layout = ((id (*)(id, SEL, CGSize, CGSize, CGSize, CGSize, CGSize, CGSize, CGSize, CGSize))objc_msgSend)(
            [NSClassFromString(@"SBUISystemApertureElementLayoutMetrics") alloc],
            sel_registerName("initWithMinimumExpandedSize:maximumExpandedSize:minimumMinimalSize:maximumMinimalSize:minimumCompactSize:maximumCompactSize:maximumHorizontalMinimalViewSize:maximumLeadingTrailingViewSize:"),
            small, large, minimal, wide, narrow, broad, wide, view);
        // The layout's sizes are kept as an archive; kept as they are, the renderer could not read them (studio-island-2).
        NSData *kept = layout ? [NSKeyedArchiver archivedDataWithRootObject:layout requiringSecureCoding:YES error:nil] : nil;
        CGRect room = CGRectMake(0, 0, Home.view.bounds.size.width, Tallest), place = island.sensor;
        // Before the scene is activated: a renderer that has its views ready before it is told the layout says so to
        // nobody, and the island stayed empty until the activity next changed (studio-island-4).
        [scene updateSettingsWithBlock:^(id settings) {
            ((void (*)(id, SEL, CGRect))objc_msgSend)(settings, sel_registerName("setFrame:"), room);
            ((void (*)(id, SEL, BOOL))objc_msgSend)(settings, sel_registerName("setForeground:"), YES);
            id other = Value(settings, @"otherSettings");
            [other setObject:@(Compact) forSetting:IslandLayoutMode];
            [other setObject:[NSValue valueWithCGRect:place] forSetting:IslandContainerFrame];
            [other setObject:[NSValue valueWithCGRect:place] forSetting:IslandObstructedArea];
            if (kept) [other setObject:kept forSetting:IslandLayoutMetrics];
        }];
        id now = Value(scene, @"settings");
        if (!scene || ![now respondsToSelector:@selector(SBUISA_layoutMode)] || [now SBUISA_layoutMode] != Compact) {
            [island.handle invalidate];
            return Say(@"island not made", @{@"why": @"SpringBoard's settings for an island element are not kept under the numbers this knows on this iOS"});
        }
        [scene activateWithTransitionContext:nil];
        island.presenter = ((id (*)(id, SEL, id))objc_msgSend)(Value(scene, @"uiPresentationManager"), sel_registerName("createPresenterWithIdentifier:"), @"attrapp-island");
        ((void (*)(id, SEL))objc_msgSend)(island.presenter, sel_registerName("activate"));
        island.sceneView = Value(island.presenter, @"presentationView");
        if ([island.sceneView isKindOfClass:UIView.class]) {
            island.sceneView.frame = room;
            [StageView() addSubview:island.sceneView];
        }
    } @catch (NSException *exception) {
        return Say(@"island not made", [NSString stringWithFormat:@"%@: %@", exception.name, exception.reason]);
    }
    island.shape = [[UIView alloc] initWithFrame:island.sensor];
    island.shape.backgroundColor = UIColor.blackColor;
    island.shape.layer.cornerRadius = island.corner;
    island.shape.layer.cornerCurve = kCACornerCurveContinuous;
    island.shape.clipsToBounds = YES;
    island.shape.userInteractionEnabled = NO;
    [Home.view addSubview:island.shape];
    TheIsland = island, NoIslandFor = nil;
    Say(@"island made", @{@"activity": identifier, @"sensor": NSStringFromCGRect(island.sensor), @"most": @(island.most)});
}

// A view of one layer of the renderer's, as SpringBoard shows an element's leading and trailing views.
static UIView *PortalOnto(uint32_t context, uint64_t layer, CGSize size) {
    UIView *view = [[UIView alloc] initWithFrame:CGRectMake(0, 0, size.width, size.height)];
    CALayer *portal = [NSClassFromString(@"CAPortalLayer") new];
    portal.frame = view.bounds;
    ((void (*)(id, SEL, uint32_t))objc_msgSend)(portal, sel_registerName("setSourceContextId:"), context);
    ((void (*)(id, SEL, uint64_t))objc_msgSend)(portal, sel_registerName("setSourceLayerRenderId:"), layer);
    for (NSString *name in @[@"setHidesSourceLayer:", @"setMatchesPosition:", @"setMatchesTransform:", @"setMatchesOpacity:"])
        if ([portal respondsToSelector:NSSelectorFromString(name)]) ((void (*)(id, SEL, BOOL))objc_msgSend)(portal, NSSelectorFromString(name), NO);
    [view.layer addSublayer:portal];
    return view;
}

// What the renderer says of its element, followed ten times a second: when the views' layers or the sizes they want
// are others, the island is laid out again by SystemApertureUI's own view, and the renderer told where its views are.
static void FollowIsland(void) {
    Island *island = TheIsland;
    if (!island) return;
    static int tick;
    if (Home.view.subviews.lastObject != island.shape) [Home.view bringSubviewToFront:island.shape];
    if (++tick % 10 == 0) TellBars(island);              // an app that has just been opened has a new bar
    id scene = Value(island.handle, @"scene"), client = Value(scene, @"clientSettings");
    uint32_t context = [Value(client, @"SBUISA_contextId") unsignedIntValue];
    uint64_t leading = [Value(client, @"SBUISA_leadingViewRenderingId") unsignedLongLongValue], trailing = [Value(client, @"SBUISA_trailingViewRenderingId") unsignedLongLongValue];
    uint64_t minimal = [Value(client, @"SBUISA_minimalViewRenderingId") unsignedLongLongValue];
    CGSize (^wanted)(NSString *) = ^CGSize(NSString *name) {
        id size = Value(client, name);
        return [size isKindOfClass:NSValue.class] ? [size CGSizeValue] : CGSizeZero;
    };
    CGSize leadingSize = wanted(@"SBUISA_preferredLeadingViewSize"), trailingSize = wanted(@"SBUISA_preferredTrailingViewSize"), minimalSize = wanted(@"SBUISA_preferredMinimalViewSize");
    if (!context || (context == island.context && leading == island.leading && trailing == island.trailing && minimal == island.minimal
                     && CGSizeEqualToSize(leadingSize, island.leadingSize) && CGSizeEqualToSize(trailingSize, island.trailingSize)
                     && CGSizeEqualToSize(minimalSize, island.minimalSize))) return;
    island.context = context, island.leading = leading, island.trailing = trailing, island.minimal = minimal;
    island.leadingSize = leadingSize, island.trailingSize = trailingSize, island.minimalSize = minimalSize;
    @try {
        IslandElement *element = [IslandElement new];
        element.most = CGSizeMake(island.most, island.sensor.size.height);
        element.mostMinimal = island.mostMinimal;
        element.leadingView = leading ? PortalOnto(context, leading, leadingSize) : nil;
        element.trailingView = trailing ? PortalOnto(context, trailing, trailingSize) : nil;
        element.minimalView = minimal ? PortalOnto(context, minimal, minimalSize) : nil;
        UIView *own = [[NSClassFromString(@"SAUIElementView") alloc] initWithElementViewProvider:element];
        [own setDelegate:element];
        NSDirectionalEdgeInsets reach = ((NSDirectionalEdgeInsets (*)(id, SEL, NSInteger, NSDirectionalEdgeInsets))objc_msgSend)(
            own, sel_registerName("suggestedOutsetsForLayoutMode:maximumOutsets:"), Compact, NSDirectionalEdgeInsetsMake(0, island.most, 0, island.most));
        CGRect frame = CGRectMake(island.sensor.origin.x + reach.leading, island.sensor.origin.y + reach.top, island.sensor.size.width - reach.leading - reach.trailing,
                                  island.sensor.size.height - reach.top - reach.bottom);
        [island.elementView removeFromSuperview];
        island.shape.frame = frame;
        own.frame = island.shape.bounds;
        [island.shape addSubview:own];
        [island.shape layoutIfNeeded];
        // SystemApertureUI's view keeps the element's views in a content view of its own, one on another in its top
        // left corner, and shows each where it belongs through a portal. Seen there they showed beside the leading
        // view (studio-island-6); hidden, the portals show them all the same. What keeps them out of sight in
        // SpringBoard is not known.
        UIView *originals = Value(own, @"contentView");
        if ([originals isKindOfClass:UIView.class]) originals.hidden = YES;
        island.elementView = own, island.element = element;
        UIView *first = Value(own, @"leadingTransformView"), *last = Value(own, @"trailingTransformView");
        CGRect leadingFrame = [first isKindOfClass:UIView.class] ? [Home.view convertRect:first.bounds fromView:first] : CGRectZero;
        CGRect trailingFrame = [last isKindOfClass:UIView.class] ? [Home.view convertRect:last.bounds fromView:last] : CGRectZero;
        [scene updateSettingsWithBlock:^(id settings) {
            id other = Value(settings, @"otherSettings");
            [other setObject:[NSValue valueWithCGRect:frame] forSetting:IslandContainerFrame];
            [other setObject:[NSValue valueWithCGRect:leadingFrame] forSetting:IslandLeadingFrame];
            [other setObject:[NSValue valueWithCGRect:trailingFrame] forSetting:IslandTrailingFrame];
        }];
        NSArray *bars = TellBars(island);
        Say(@"island laid out", @{@"frame": NSStringFromCGRect(frame), @"leading": NSStringFromCGRect(leadingFrame), @"trailing": NSStringFromCGRect(trailingFrame),
                                  @"reach": NSStringFromDirectionalEdgeInsets(reach), @"statusBars": @(bars.count)});
    } @catch (NSException *exception) {
        Say(@"island not laid out", [NSString stringWithFormat:@"%@: %@", exception.name, exception.reason]);
        NoIslandFor = island.identifier;
        RemoveIsland();
    }
}

// The newest activity has the island; one that has ended loses it.
static void ArrangeIsland(void) {
    NSString *newest = Newest().identifier;
    if (TheIsland && ![TheIsland.identifier isEqual:newest]) RemoveIsland();
    if (newest && !TheIsland && ![newest isEqual:NoIslandFor]) MakeIsland(newest);
}

static NSDictionary *IslandState(void) {
    Island *island = TheIsland;
    if (!island) return @{@"island": NSNull.null, @"notFor": NoIslandFor ?: NSNull.null};
    id client = Value(Value(island.handle, @"scene"), @"clientSettings");
    UIView *first = Value(island.elementView, @"leadingTransformView"), *last = Value(island.elementView, @"trailingTransformView");
    NSArray *(^numbers)(CGRect) = ^NSArray *(CGRect rect) {
        return @[@(rect.origin.x), @(rect.origin.y), @(rect.size.width), @(rect.size.height)];
    };
    NSMutableArray *bars = [NSMutableArray array], *clear = [NSMutableArray array];
    Bars(Home.view, bars);
    for (UIView *bar in bars) [clear addObject:numbers([(id)bar avoidanceFrame])];
    return @{@"island": @{@"activity": island.identifier, @"frame": numbers(island.shape.frame), @"sensor": numbers(island.sensor), @"statusBarsKeepClearOf": clear,
                          @"screen": @[@(Home.view.bounds.size.width), @(Home.view.bounds.size.height)],
                          @"leading": numbers([first isKindOfClass:UIView.class] ? [Home.view convertRect:first.bounds fromView:first] : CGRectZero),
                          @"trailing": numbers([last isKindOfClass:UIView.class] ? [Home.view convertRect:last.bounds fromView:last] : CGRectZero),
                          @"applied": Short(Value(client, @"SBUISA_appliedLayoutMode")), @"onTop": @(Home.view.subviews.lastObject == island.shape),
                          @"views": [island.shape respondsToSelector:sel_registerName("recursiveDescription")]
                              ? ((id (*)(id, SEL))objc_msgSend)(island.shape, sel_registerName("recursiveDescription")) : @"",
                          @"element": Short([client respondsToSelector:sel_registerName("SBUI_systemApertureDescription")]
                                            ? ((id (*)(id, SEL))objc_msgSend)(client, sel_registerName("SBUI_systemApertureDescription")) : nil)}};
}

void HomeLibraryStart(UIViewController *home, void (*say)(NSString *, id)) {
    Home = home, Said = say;
    Descriptors = [NSMutableDictionary dictionary], Cards = [NSMutableDictionary dictionary], Updates = [NSMutableArray array];
    Say(@"live host", @{@"home": NSStringFromClass(home.class)});
    // At once, as SpringBoard does: an activity started before anybody asks is shown as well.
    dispatch_async(dispatch_get_main_queue(), ^{ Watch(); });
    WatchSuspended();
}

CALayer *HomeLibraryLayer(NSString *name) {
    Card *card = [name isEqual:@"activity"] ? Newest() : Cards[name];
    return card.frame.layer;
}

static CALayer *LayerNamed(NSString *name) {
    return HomeLibraryLayer(name);
}

NSDictionary *HomeLibraryAnswer(NSDictionary *request) {
    NSString *ask = request[@"ask"];
    if ([ask isEqual:@"activities"]) {
        Watch();
        NSMutableArray *activities = [NSMutableArray array];
        for (id descriptor in Descriptors.allValues) [activities addObject:Describe(descriptor)];
        NSMutableDictionary *hosts = [NSMutableDictionary dictionary];
        for (NSString *name in Cards) hosts[name] = CardState(Cards[name]);
        Card *newest = Newest();
        return @{@"activities": activities, @"hosts": hosts, @"newest": newest ? CardState(newest) : NSNull.null, @"updates": Updates ?: @[]};
    }
    if ([ask isEqual:@"activity host"]) {
        Watch();
        return HostRequest(request);
    }
    if ([ask isEqual:@"widgets"]) {
        NSMutableDictionary *widgets = [NSMutableDictionary dictionary];
        for (NSString *name in Cards)
            if ([name hasPrefix:@"widget:"]) widgets[name] = WidgetDescription(Cards[name]);
        LoadChrono();
        id compatibility = ((id (*)(id, SEL))objc_msgSend)(NSClassFromString(@"CHUISWidgetHostViewController"), sel_registerName("_compatibilityMetrics"));
        return @{@"widgets": widgets, @"families": Families(), @"compatibility": Short(compatibility)};
    }
    if ([ask isEqual:@"widget host"]) return WidgetRequest(request);
    if ([ask isEqual:@"frames"]) return FramesRequest(request);
    if ([ask isEqual:@"island"]) return IslandState();
    if ([ask isEqual:@"stage"]) {
        if ([request[@"place"] isEqual:@"over"] || [request[@"place"] isEqual:@"under"]) StageOver = [request[@"place"] isEqual:@"over"];
        if ([request[@"alpha"] isKindOfClass:NSNumber.class]) StageView().alpha = [request[@"alpha"] doubleValue];
        KeepStageInPlace();
        return @{@"place": StageOver ? @"over" : @"under", @"alpha": @(StageView().alpha), @"index": @([Home.view.subviews indexOfObject:Stage]),
                 @"views": @(Home.view.subviews.count)};
    }
    return @{@"error": @"the home-screen process and its library have no answer for that",
             @"library": @"ask for \"activities\", \"activity host\", \"widgets\", \"widget host\", \"frames\", \"island\" or \"stage\""};
}
