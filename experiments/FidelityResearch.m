#import <AppKit/AppKit.h>
#import <objc/message.h>
#import <objc/runtime.h>
#import <QuartzCore/QuartzCore.h>
NSDictionary *KeyboardResearchCommand(NSDictionary *command);
NSDictionary *SoftwareKeyboardResearchCommand(NSDictionary *command);

// Opt-in experiments on our own process. Nothing here is enabled by preview.py.
static id Object(id object, NSString *name) {
    SEL selector = NSSelectorFromString(name);
    return [object respondsToSelector:selector] ? ((id (*)(id, SEL))objc_msgSend)(object, selector) : nil;
}
static void Log(NSString *event, id object, id value) {
    NSDictionary *row = @{@"event": event, @"class": NSStringFromClass([object class]) ?: @"nil", @"value": value ?: NSNull.null};
    NSData *data = [NSJSONSerialization dataWithJSONObject:row options:0 error:nil];
    fprintf(stderr, "FIDELITY %s\n", [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding].UTF8String);
}
static BOOL Mode(NSString *name) {
    return [NSProcessInfo.processInfo.environment[@"SIMULACRUM_FIDELITY"] containsString:name];
}
static void FixedFloat(NSString *className, NSString *name, CGFloat value) {
    Method method = class_getInstanceMethod(NSClassFromString(className), NSSelectorFromString(name));
    if (!method || strcmp(method_getTypeEncoding(method), "d16@0:8")) { Log(@"missing-float", NSClassFromString(className), name); return; }
    method_setImplementation(method, imp_implementationWithBlock(^CGFloat(id object) { return value; }));
}
static void FixedBool(NSString *className, NSString *name, BOOL value) {
    Method method = class_getInstanceMethod(NSClassFromString(className), NSSelectorFromString(name));
    if (!method || strcmp(method_getTypeEncoding(method), "B16@0:8")) { Log(@"missing-bool", NSClassFromString(className), name); return; }
    IMP original = method_getImplementation(method);
    method_setImplementation(method, imp_implementationWithBlock(^BOOL(id object) {
        BOOL old = ((BOOL (*)(id, SEL))original)(object, NSSelectorFromString(name));
        if (old != value) Log(name, object, @{@"old": @(old), @"new": @(value)});
        return value;
    }));
}

__attribute__((constructor)) static void StartResearch(void) {
    if (Mode(@"scrollbars")) {
        NSUserDefaults *defaults = NSUserDefaults.standardUserDefaults;
        NSMutableDictionary *arguments = [[defaults volatileDomainForName:NSArgumentDomain] mutableCopy];
        arguments[@"AppleShowScrollBars"] = @"WhenScrolling";
        [defaults setVolatileDomain:arguments forName:NSArgumentDomain];
    }
    if (Mode(@"palette")) {
        NSData *data = [NSData dataWithContentsOfFile:NSProcessInfo.processInfo.environment[@"SIMULACRUM_PALETTE"]];
        NSDictionary *palette = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
        for (NSString *name in palette) {
            Method method = class_getClassMethod(NSClassFromString(@"UIColor"), NSSelectorFromString(name));
            if (!method) continue;
            NSDictionary *styles = palette[name];
            method_setImplementation(method, imp_implementationWithBlock(^id(id cls) {
                return ((id (*)(id, SEL, id))objc_msgSend)(cls, NSSelectorFromString(@"colorWithDynamicProvider:"), ^id(id traits) {
                    NSInteger style = ((NSInteger (*)(id, SEL))objc_msgSend)(traits, NSSelectorFromString(@"userInterfaceStyle"));
                    NSArray *rgba = styles[style == 2 ? @"2" : @"1"];
                    return ((id (*)(id, SEL, CGFloat, CGFloat, CGFloat, CGFloat))objc_msgSend)(cls,
                        NSSelectorFromString(@"colorWithRed:green:blue:alpha:"), [rgba[0] doubleValue], [rgba[1] doubleValue], [rgba[2] doubleValue], [rgba[3] doubleValue]);
                });
            }));
        }
    }
    if (Mode(@"scale")) {
        for (NSString *name in @[@"scale", @"nativeScale", @"_scale", @"_nativeScale"])
            FixedFloat(@"UIScreen", name, 3);
        FixedFloat(@"UITraitCollection", @"displayScale", 3);
        FixedFloat(@"UINSSceneView", @"fixedBackingScaleFactor", 3);
        Method method = class_getInstanceMethod(NSClassFromString(@"UINSSceneView"), NSSelectorFromString(@"setRasterizationScaleFactor:"));
        if (method) {
            IMP original = method_getImplementation(method);
            method_setImplementation(method, imp_implementationWithBlock(^(id view, CGFloat value) {
                ((void (*)(id, SEL, CGFloat))original)(view, NSSelectorFromString(@"setRasterizationScaleFactor:"), 3);
            }));
        }
    }
    if (Mode(@"provider")) {
        Method method = class_getInstanceMethod(NSClassFromString(@"UIWindowScene"), NSSelectorFromString(@"_remoteSheetClientProvider"));
        if (method) method_setImplementation(method, imp_implementationWithBlock(^id(id scene) { Log(@"nil-sheet-provider", scene, nil); return nil; }));
    }
    if (Mode(@"local")) {
        FixedBool(@"UIViewController", @"_requiresBridgedPresentation", NO);
        FixedBool(@"UISheetPresentationController", @"_isRemote", NO);
        FixedBool(@"UISheetPresentationController", @"_isPresentedRemotely", NO);
        FixedBool(@"UIPresentationController", @"_forcePresentationInPresenterScene", YES);
    }
    if (Mode(@"force-sheet")) FixedBool(@"UIPresentationController", @"_forcePresentationInPresenterScene", YES);
    if (Mode(@"notremote")) {
        FixedBool(@"UISheetPresentationController", @"_isRemote", NO);
        FixedBool(@"UISheetPresentationController", @"_isPresentedRemotely", NO);
    }
    Method present = class_getInstanceMethod(NSClassFromString(@"UIViewController"), NSSelectorFromString(@"presentViewController:animated:completion:"));
    if (present) {
        IMP original = method_getImplementation(present);
        method_setImplementation(present, imp_implementationWithBlock(^(id parent, id controller, BOOL animated, id completion) {
            Log(@"present", controller, [NSThread.callStackSymbols subarrayWithRange:NSMakeRange(0, MIN(12, NSThread.callStackSymbols.count))]);
            ((void (*)(id, SEL, id, BOOL, id))original)(parent, NSSelectorFromString(@"presentViewController:animated:completion:"), controller, animated, completion);
        }));
    }
}

static NSArray *Colors(void) {
    NSMutableArray *rows = [NSMutableArray array];
    for (NSString *name in @[@"systemBackgroundColor", @"secondarySystemBackgroundColor", @"systemGroupedBackgroundColor", @"secondarySystemGroupedBackgroundColor", @"labelColor", @"secondaryLabelColor", @"separatorColor", @"systemBlueColor"]) {
        id color = Object(NSClassFromString(@"UIColor"), name);
        if (!color) continue;
        CGFloat red, green, blue, alpha;
        BOOL success = ((BOOL (*)(id, SEL, CGFloat *, CGFloat *, CGFloat *, CGFloat *))objc_msgSend)(color,
            NSSelectorFromString(@"getRed:green:blue:alpha:"), &red, &green, &blue, &alpha);
        [rows addObject:@{@"name": name, @"description": [color description], @"rgba": success ? @[@(red), @(green), @(blue), @(alpha)] : @[]}];
    }
    return rows;
}

static NSDictionary *View(id view, NSUInteger depth) {
    NSMutableDictionary *row = [@{@"class": NSStringFromClass([view class])} mutableCopy];
    for (NSString *name in @[@"bounds", @"frame", @"accessibilityFrame"])
        if ([view respondsToSelector:NSSelectorFromString(name)])
            row[name] = NSStringFromRect(((CGRect (*)(id, SEL))objc_msgSend)(view, NSSelectorFromString(name)));
    for (NSString *name in @[@"contentScaleFactor", @"rasterizationScaleFactor", @"fixedBackingScaleFactor", @"sceneToSceneViewScaleFactor"])
        if ([view respondsToSelector:NSSelectorFromString(name)])
            row[name] = @(((CGFloat (*)(id, SEL))objc_msgSend)(view, NSSelectorFromString(name)));
    for (NSString *name in @[@"accessibilityLabel", @"accessibilityIdentifier", @"text"])
        if ([Object(view, name) isKindOfClass:NSString.class]) row[name] = Object(view, name);
    CALayer *layer = Object(view, @"layer");
    if (layer) row[@"layer"] = @{@"class": NSStringFromClass(layer.class), @"contentsScale": @(layer.contentsScale),
        @"rasterizationScale": @(layer.rasterizationScale), @"shouldRasterize": @(layer.shouldRasterize)};
    id traits = Object(view, @"traitCollection");
    if (traits) row[@"displayScale"] = @(((CGFloat (*)(id, SEL))objc_msgSend)(traits, NSSelectorFromString(@"displayScale")));
    if (depth < 10) {
        NSMutableArray *children = [NSMutableArray array];
        for (id child in Object(view, @"subviews")) [children addObject:View(child, depth + 1)];
        row[@"children"] = children;
    }
    return row;
}
static NSDictionary *Controller(id controller, NSUInteger depth) {
    if (!controller || depth > 8) return @{};
    NSMutableDictionary *row = [@{@"class": NSStringFromClass([controller class])} mutableCopy];
    id presentation = Object(controller, @"presentationController");
    if (presentation) row[@"presentationClass"] = NSStringFromClass([presentation class]);
    id presented = Object(controller, @"presentedViewController");
    if (presented) row[@"presented"] = Controller(presented, depth + 1);
    NSMutableArray *children = [NSMutableArray array];
    for (id child in Object(controller, @"childViewControllers")) [children addObject:Controller(child, depth + 1)];
    row[@"children"] = children;
    return row;
}

NSDictionary *FidelityResearchCommand(NSDictionary *command) {
    if (command[@"softwareKeyboard"]) return SoftwareKeyboardResearchCommand(command);
    if (command[@"keyboardAction"]) return KeyboardResearchCommand(command);
    NSMutableDictionary *result = [NSMutableDictionary dictionary];
    id app = Object(NSClassFromString(@"UIApplication"), @"sharedApplication");
    NSMutableArray *windows = [NSMutableArray array];
    for (id scene in Object(app, @"connectedScenes")) {
        for (id window in Object(scene, @"windows")) {
            NSMutableDictionary *row = [View(window, 0) mutableCopy];
            row[@"controller"] = Controller(Object(window, @"rootViewController"), 0);
            [windows addObject:row];
        }
    }
    result[@"uiWindows"] = windows;
    NSMutableArray *native = [NSMutableArray array];
    for (NSWindow *window in NSApp.windows) if (window.visible) {
        [native addObject:@{@"class": NSStringFromClass(window.class), @"frame": NSStringFromRect(window.frame),
            @"backingScale": @(window.backingScaleFactor), @"content": View(window.contentView, 0)}];
    }
    result[@"nativeWindows"] = native;
    result[@"colors"] = Colors();
    NSMutableDictionary *methods = [NSMutableDictionary dictionary];
    for (NSString *name in command[@"classes"]) {
        NSMutableArray *rows = [NSMutableArray array];
        for (NSNumber *meta in @[@NO, @YES]) {
            Class cls = meta.boolValue ? object_getClass(NSClassFromString(name)) : NSClassFromString(name);
            unsigned int count;
            Method *list = class_copyMethodList(cls, &count);
            for (unsigned int i = 0; i < count; i++) [rows addObject:@{@"selector": NSStringFromSelector(method_getName(list[i])),
                @"encoding": @(method_getTypeEncoding(list[i])), @"classMethod": meta}];
            free(list);
        }
        methods[name] = rows;
    }
    result[@"methods"] = methods;
    NSMutableDictionary *ivars = [NSMutableDictionary dictionary];
    for (NSString *name in command[@"classes"]) {
        unsigned count; Ivar *items = class_copyIvarList(NSClassFromString(name), &count);
        NSMutableArray *rows = [NSMutableArray array];
        for (unsigned i=0;i<count;i++) [rows addObject:@{@"name": @(ivar_getName(items[i])), @"type": @(ivar_getTypeEncoding(items[i]) ?: ""), @"offset": @(ivar_getOffset(items[i]))}];
        free(items); ivars[name] = rows;
    }
    result[@"ivars"] = ivars;
    NSMutableArray *sheetClasses = [NSMutableArray array];
    unsigned int count;
    Class *classes = objc_copyClassList(&count);
    for (unsigned int i = 0; i < count; i++) {
        NSString *name = NSStringFromClass(classes[i]);
        if ([name containsString:@"Sheet"] && ([name hasPrefix:@"UI"] || [name hasPrefix:@"_UI"]))
            [sheetClasses addObject:@{@"name": name, @"superclass": NSStringFromClass(class_getSuperclass(classes[i])) ?: @"nil"}];
    }
    free(classes);
    result[@"sheetClasses"] = sheetClasses;
    return result;
}
