// A library for the home-screen process (homescreen.m, {"ask": "library"}) that says where its views and their
// accessibility frames are, as UIKit has them inside the process. {"ask": "ax"} answers with the root window's
// geometry, the status bars' frames converted every way UIKit has, the accessibility tree under the page with each
// element's frame, and the accessibility methods about frames and screens with the image each comes from.
// Built for the question of the status bar's tap points (TODO T34, item 12): their frames came out about three
// times too large in Threading's snapshot, the display's pixels for points.
#import <UIKit/UIKit.h>
#import <objc/message.h>
#import <objc/runtime.h>
#import <dlfcn.h>

static UIViewController *home;

void HomeLibraryStart(UIViewController *controller, void (*say)(NSString *, id)) {
    home = controller;
    say(@"axframes", @"loaded");
}

static NSString *Described(CGRect rect) { return NSStringFromCGRect(rect); }

static NSDictionary *Transform(CATransform3D t) {
    return @{@"m11": @(t.m11), @"m12": @(t.m12), @"m21": @(t.m21), @"m22": @(t.m22), @"m41": @(t.m41), @"m42": @(t.m42), @"m33": @(t.m33)};
}

static NSString *ImageOf(IMP implementation) {
    Dl_info info;
    return dladdr((void *)implementation, &info) && info.dli_fname ? @(info.dli_fname).lastPathComponent : @"?";
}

static NSArray *MethodsMatching(Class cls, NSRegularExpression *pattern) {
    NSMutableArray *found = [NSMutableArray array];
    for (int meta = 0; meta < 2 && cls; meta++) {
        unsigned count = 0;
        Method *methods = class_copyMethodList(meta ? object_getClass(cls) : cls, &count);
        for (unsigned i = 0; i < count; i++) {
            NSString *name = NSStringFromSelector(method_getName(methods[i]));
            if ([pattern firstMatchInString:name options:0 range:NSMakeRange(0, name.length)])
                [found addObject:[NSString stringWithFormat:@"%@%@ %s (%@)", meta ? @"+" : @"-", name, method_getTypeEncoding(methods[i]),
                                  ImageOf(method_getImplementation(methods[i]))]];
        }
        free(methods);
    }
    return [found sortedArrayUsingSelector:@selector(compare:)];
}

static CGRect Converted(id object, NSString *selector, CGRect rect, BOOL *done) {
    SEL chosen = NSSelectorFromString(selector);
    *done = [object respondsToSelector:chosen];
    return *done ? ((CGRect (*)(id, SEL, CGRect))objc_msgSend)(object, chosen, rect) : CGRectNull;
}

static NSDictionary *Geometry(UIView *view) {
    UIWindow *window = view.window;
    CGRect inWindow = [view convertRect:view.bounds toView:nil];
    NSMutableDictionary *said = [@{@"class": NSStringFromClass(view.class), @"hidden": @(view.hidden), @"frame": Described(view.frame),
                                   @"inWindow": Described(inWindow), @"toWindowNil": Described([window convertRect:inWindow toWindow:nil]),
                                   @"toScreenSpace": Described([view convertRect:view.bounds toCoordinateSpace:window.screen.coordinateSpace]),
                                   @"toFixedSpace": Described([view convertRect:view.bounds toCoordinateSpace:window.screen.fixedCoordinateSpace]),
                                   @"accessibilityFrame": Described(view.accessibilityFrame),
                                   @"convertToScreenCoordinates": Described(UIAccessibilityConvertFrameToScreenCoordinates(view.bounds, view))} mutableCopy];
    for (NSString *selector in @[@"_convertRectToSceneReferenceSpace:", @"_convertRectFromSceneReferenceSpace:"]) {
        BOOL done;
        CGRect rect = Converted(window, selector, inWindow, &done);
        if (done) said[selector] = Described(rect);
    }
    return said;
}

// What UIKit's accessibility makes of an element's frame on the way out of the process: each of its conversions
// between the scene's space, the screen's and the display's, with the context and display it names.
static NSDictionary *Conversions(id element) {
    NSMutableDictionary *said = [NSMutableDictionary dictionary];
    CGRect frame = [element accessibilityFrame];
    for (NSString *selector in @[@"_accessibilityDisplayRectForSceneReferenceRect:", @"_accessibilityScreenRectForSceneReferenceRect:",
                                 @"_accessibilityConvertSystemBoundedScreenRectToContextSpace:", @"accessibilityConvertRectToSceneReferenceCoordinates:"]) {
        BOOL done;
        CGRect rect = Converted(element, selector, frame, &done);
        if (done) said[selector] = Described(rect);
    }
    for (NSString *selector in @[@"_accessibilityContextId", @"_accessibilityDisplayId"])
        if ([element respondsToSelector:NSSelectorFromString(selector)])
            said[selector] = @(((unsigned (*)(id, SEL))objc_msgSend)(element, NSSelectorFromString(selector)));
    SEL attribute = NSSelectorFromString(@"_iosAccessibilityAttributeValue:");
    if ([element respondsToSelector:attribute])
        for (NSNumber *number in @[@2003, @2057, @2021, @2123]) {
            id value = ((id (*)(id, SEL, long))objc_msgSend)(element, attribute, number.longValue);
            if (value) said[[NSString stringWithFormat:@"attribute %@", number]] = [value description];
        }
    return said;
}

static void Walk(id element, NSInteger depth, NSMutableArray *out) {
    if (depth > 14 || out.count > 300) return;
    NSMutableDictionary *entry = [@{@"class": NSStringFromClass([element class]), @"depth": @(depth),
                                    @"isElement": @([element isAccessibilityElement]), @"frame": Described([element accessibilityFrame])} mutableCopy];
    NSString *label = [element accessibilityLabel];
    if (label) entry[@"label"] = label;
    if ([element isKindOfClass:UIView.class]) {
        UIView *view = element;
        entry[@"inWindow"] = Described([view convertRect:view.bounds toView:nil]);
        if (view.hidden) entry[@"hidden"] = @YES;
    }
    if ([element isAccessibilityElement]) entry[@"conversions"] = Conversions(element);
    [out addObject:entry];
    NSArray *children = [element accessibilityElements];
    if (!children) {
        NSInteger count = [element accessibilityElementCount];
        if (count != NSNotFound && count > 0) {
            NSMutableArray *listed = [NSMutableArray array];
            for (NSInteger i = 0; i < count && i < 100; i++) {
                id child = [element accessibilityElementAtIndex:i];
                if (child) [listed addObject:child];
            }
            children = listed;
        }
    }
    if (!children && [element isKindOfClass:UIView.class]) children = [element subviews];
    for (id child in children) Walk(child, depth + 1, out);
}

// The layers from the window's transform layer, which accessibility converts from (AXUIConvertRectFromScreenToContextSpace:
// [window._transformLayer convertRect:rect toLayer:nil]), up to the root of the window's context.
static NSArray *LayersUp(UIWindow *window) {
    NSMutableArray *said = [NSMutableArray array];
    CALayer *layer = [window valueForKey:@"_transformLayer"];
    for (NSInteger depth = 0; layer && depth < 12; depth++, layer = layer.superlayer)
        [said addObject:@{@"class": NSStringFromClass(layer.class), @"name": layer.name ?: @"", @"isWindowLayer": @(layer == window.layer),
                          @"bounds": Described(layer.bounds), @"position": NSStringFromCGPoint(layer.position),
                          @"anchorPoint": NSStringFromCGPoint(layer.anchorPoint), @"transform": Transform(layer.transform),
                          @"sublayerTransform": Transform(layer.sublayerTransform), @"contentsScale": @(layer.contentsScale),
                          @"rasterizationScale": @(layer.rasterizationScale)}];
    CALayer *root = [[window.layer valueForKey:@"context"] valueForKey:@"layer"];
    if (root) [said addObject:@{@"contextRoot": NSStringFromClass(root.class), @"bounds": Described(root.bounds), @"transform": Transform(root.transform),
                                @"sublayerTransform": Transform(root.sublayerTransform), @"isWindowLayer": @(root == window.layer)}];
    return said;
}

static NSDictionary *Answer(NSDictionary *request) {
    UIWindow *window = home.view.window;
    UIScreen *screen = window.screen;
    NSMutableDictionary *answer = [NSMutableDictionary dictionary];
    BOOL (*springBoard)(void) = dlsym(RTLD_DEFAULT, "AXProcessIsSpringBoard");
    answer[@"processIsSpringBoard"] = springBoard ? @(springBoard()) : @"no such function";
    answer[@"program"] = @(getprogname());
    answer[@"axLoaded"] = @{@"UIKit.axbundle": @(dlopen("/System/Library/AccessibilityBundles/UIKit.axbundle/UIKit", RTLD_NOLOAD) != NULL),
                            @"SystemStatusUI.axbundle": @(dlopen("/System/Library/AccessibilityBundles/SystemStatusUI.axbundle/SystemStatusUI", RTLD_NOLOAD) != NULL)};
    unsigned context = [window respondsToSelector:NSSelectorFromString(@"_contextId")]
        ? ((unsigned (*)(id, SEL))objc_msgSend)(window, NSSelectorFromString(@"_contextId")) : 0;
    answer[@"window"] = @{@"class": NSStringFromClass(window.class), @"frame": Described(window.frame), @"bounds": Described(window.bounds),
                          @"transform": NSStringFromCGAffineTransform(window.transform), @"layerTransform": Transform(window.layer.transform),
                          @"layerSublayerTransform": Transform(window.layer.sublayerTransform),
                          @"layerBounds": Described(window.layer.bounds), @"layerPosition": NSStringFromCGPoint(window.layer.position),
                          @"contentsScale": @(window.layer.contentsScale), @"windowScene": window.windowScene ? NSStringFromClass(window.windowScene.class) : @"nil",
                          @"contextId": @(context), @"screenBounds": Described(screen.bounds), @"screenNativeBounds": Described(screen.nativeBounds),
                          @"screenScale": @(screen.scale), @"pageInWindow": Described([home.view convertRect:home.view.bounds toView:nil]),
                          @"page": Geometry(home.view)};
    NSMutableArray *bars = [NSMutableArray array];
    for (UIView *view in home.view.subviews)
        if ([NSStringFromClass(view.class) containsString:@"StatusBar"]) [bars addObject:Geometry(view)];
    answer[@"bars"] = bars;
    answer[@"layers"] = LayersUp(window);
    NSMutableArray *tree = [NSMutableArray array];
    Walk(home.view, 0, tree);
    answer[@"tree"] = tree;
    if ([request[@"methods"] boolValue]) {
        NSRegularExpression *pattern = [NSRegularExpression regularExpressionWithPattern:
            @"(?i)((ccessibility|^_ax).*(frame|screen|convert|scene|display|context|statusbar))|(convert.*(screen|scene|display|context))" options:0 error:nil];
        NSMutableDictionary *methods = [NSMutableDictionary dictionary];
        for (NSString *name in @[@"NSObject", @"UIView", @"UIWindow", @"UIRootSceneWindow", @"_UIRootWindow", @"UIApplication", @"UIScreen",
                                 @"UIAccessibilityElement", @"UIWindowScene", @"UIScene"]) {
            Class cls = NSClassFromString(name);
            methods[name] = cls ? MethodsMatching(cls, pattern) : @"no such class";
        }
        answer[@"methods"] = methods;
    }
    return answer;
}

// {"ask": "hosted"}: a plain window of the root window's scene, whose context is not on the display, shown in the
// root window through a CALayerHost as a scene's layers are; with a label in it. Its elements' frames are in the
// hosted context's space, which is in points, where the root window's is the display's pixels.
static UIWindow *hosted;
static CALayer *host;

static NSDictionary *Hosted(void) {
    UIWindow *root = home.view.window;
    if (!hosted) {
        hosted = [[UIWindow alloc] initWithWindowScene:root.windowScene];
        hosted.frame = root.screen.bounds;
        UIViewController *controller = [UIViewController new];
        controller.view.backgroundColor = UIColor.clearColor;
        UILabel *label = [[UILabel alloc] initWithFrame:CGRectMake(100, 400, 200, 40)];
        label.text = @"Hosted probe";
        label.backgroundColor = UIColor.systemYellowColor;
        [controller.view addSubview:label];
        hosted.rootViewController = controller;
        hosted.hidden = NO;
        host = [NSClassFromString(@"CALayerHost") layer];
        unsigned context = ((unsigned (*)(id, SEL))objc_msgSend)(hosted, NSSelectorFromString(@"_contextId"));
        [host setValue:@(context) forKey:@"contextId"];
        host.frame = home.view.bounds;
        [home.view.layer addSublayer:host];
    }
    UILabel *label = hosted.rootViewController.view.subviews.firstObject;
    NSMutableDictionary *said = [@{@"window": NSStringFromClass(hosted.class), @"contextId": [host valueForKey:@"contextId"],
                                   @"accessibilityFrame": Described(label.accessibilityFrame), @"layers": LayersUp(hosted)} mutableCopy];
    [said addEntriesFromDictionary:Conversions(label)];
    return said;
}

NSDictionary *HomeLibraryAnswer(NSDictionary *request) {
    if ([request[@"ask"] isEqual:@"hosted"]) return Hosted();
    if (![request[@"ask"] isEqual:@"ax"]) return @{@"error": @"this library answers {\"ask\": \"ax\"} and {\"ask\": \"hosted\"}"};
    @try {
        return Answer(request);
    } @catch (NSException *exception) {
        return @{@"error": [NSString stringWithFormat:@"%@: %@", exception.name, exception.reason]};
    }
}
