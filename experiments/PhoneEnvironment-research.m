#import "PhoneEnvironment.h"
#import <objc/message.h>
#import <objc/runtime.h>

static BOOL exactScale, localSheets, phoneInsets;
static NSEdgeInsets requestedInsets;
static BOOL bootstrapPhone;
static NSInteger virtualOrientation;
static NSInteger sheetStyle = 1;

__attribute__((constructor)) static void BootstrapPhone(void) {
    bootstrapPhone = [NSProcessInfo.processInfo.environment[@"SIMULACRUM_PHONE_BOOTSTRAP"] boolValue];
    if (!bootstrapPhone) return;
    Method method = class_getInstanceMethod(NSClassFromString(@"UIDevice"), NSSelectorFromString(@"userInterfaceIdiom"));
    if (method) method_setImplementation(method, imp_implementationWithBlock(^NSInteger(id device) { return 0; }));
}

static void InstallExperiments(void) {
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        Class sceneView = NSClassFromString(@"UINSSceneView");
        SEL scaleSetter = NSSelectorFromString(@"setFixedSceneToSceneViewScaleFactor:");
        Method method = class_getInstanceMethod(sceneView, scaleSetter);
        IMP originalScale = method_getImplementation(method);
        method_setImplementation(method, imp_implementationWithBlock(^(id view, CGFloat value) {
            ((void (*)(id, SEL, CGFloat))originalScale)(view, scaleSetter, exactScale ? 1 : value);
        }));
        SEL bridgeSelector = NSSelectorFromString(@"_requiresBridgedPresentation");
        method = class_getInstanceMethod(NSClassFromString(@"UIViewController"), bridgeSelector);
        IMP originalBridge = method_getImplementation(method);
        method_setImplementation(method, imp_implementationWithBlock(^BOOL(id controller) {
            return localSheets ? NO : ((BOOL (*)(id, SEL))originalBridge)(controller, bridgeSelector);
        }));
        unsigned int count;
        Class *classes = objc_copyClassList(&count);
        for (unsigned int i = 0; i < count; i++) {
            unsigned int methodCount;
            Method *methods = class_copyMethodList(classes[i], &methodCount);
            for (unsigned int j = 0; j < methodCount; j++) {
                if (method_getName(methods[j]) != bridgeSelector || classes[i] == NSClassFromString(@"UIViewController")) continue;
                IMP implementation = method_getImplementation(methods[j]);
                method_setImplementation(methods[j], imp_implementationWithBlock(^BOOL(id controller) {
                    return localSheets ? NO : ((BOOL (*)(id, SEL))implementation)(controller, bridgeSelector);
                }));
            }
            free(methods);
        }
        free(classes);
        SEL presentSelector = NSSelectorFromString(@"presentViewController:animated:completion:");
        method = class_getInstanceMethod(NSClassFromString(@"UIViewController"), presentSelector);
        IMP originalPresent = method_getImplementation(method);
        method_setImplementation(method, imp_implementationWithBlock(^(id parent, id controller, BOOL animated, id completion) {
            if (localSheets) {
                NSLog(@"PHONE_PRESENT %@ bridge=%d", NSStringFromClass([controller class]), ((BOOL (*)(id, SEL))objc_msgSend)(controller, bridgeSelector));
                class_addMethod([controller class], bridgeSelector, imp_implementationWithBlock(^BOOL(id unused) { return NO; }), "B@:");
                ((void (*)(id, SEL, NSInteger))objc_msgSend)(controller, NSSelectorFromString(@"setModalPresentationStyle:"), sheetStyle);
                SEL styleSelector = NSSelectorFromString(@"modalPresentationStyle");
                Method styleMethod = class_getInstanceMethod([controller class], styleSelector);
                IMP oldStyle = method_getImplementation(styleMethod);
                IMP newStyle = imp_implementationWithBlock(^NSInteger(id instance) {
                    return localSheets ? sheetStyle : ((NSInteger (*)(id, SEL))oldStyle)(instance, styleSelector);
                });
                class_replaceMethod([controller class], styleSelector, newStyle, method_getTypeEncoding(styleMethod));
                NSLog(@"PHONE_STYLE %@ = %ld", NSStringFromClass([controller class]), ((NSInteger (*)(id, SEL))objc_msgSend)(controller, styleSelector));
            }
            ((void (*)(id, SEL, id, BOOL, id))originalPresent)(parent, presentSelector, controller, animated, completion);
        }));
        SEL insetsSelector = NSSelectorFromString(@"_sceneSafeAreaInsetsIncludingStatusBar:");
        method = class_getInstanceMethod(NSClassFromString(@"UIWindow"), insetsSelector);
        IMP originalInsets = method_getImplementation(method);
        method_setImplementation(method, imp_implementationWithBlock(^NSEdgeInsets(id window, BOOL statusBar) {
            return phoneInsets ? requestedInsets : ((NSEdgeInsets (*)(id, SEL, BOOL))originalInsets)(window, insetsSelector, statusBar);
        }));
        SEL orientationSelector = NSSelectorFromString(@"orientation");
        method = class_getInstanceMethod(NSClassFromString(@"UIDevice"), orientationSelector);
        IMP originalOrientation = method_getImplementation(method);
        method_setImplementation(method, imp_implementationWithBlock(^NSInteger(id device) {
            return virtualOrientation ? (virtualOrientation == 3 ? 4 : virtualOrientation == 4 ? 3 : 1) : ((NSInteger (*)(id, SEL))originalOrientation)(device, orientationSelector);
        }));
        SEL geometrySelector = NSSelectorFromString(@"effectiveGeometry");
        method = class_getInstanceMethod(NSClassFromString(@"UIWindowScene"), geometrySelector);
        IMP originalGeometry = method_getImplementation(method);
        method_setImplementation(method, imp_implementationWithBlock(^id(id scene) {
            id geometry = ((id (*)(id, SEL))originalGeometry)(scene, geometrySelector);
            if (!virtualOrientation) return geometry;
            geometry = [geometry copy];
            ((void (*)(id, SEL, NSInteger))objc_msgSend)(geometry, NSSelectorFromString(@"setInterfaceOrientation:"), virtualOrientation);
            return geometry;
        }));
    });
}

static id Object(id target, NSString *name) {
    SEL selector = NSSelectorFromString(name);
    return [target respondsToSelector:selector] ? ((id (*)(id, SEL))objc_msgSend)(target, selector) : nil;
}

static NSArray *Methods(Class cls) {
    NSMutableArray *result = [NSMutableArray array];
    for (Class current = cls; current && current != NSObject.class; current = class_getSuperclass(current)) {
        unsigned int count;
        Method *methods = class_copyMethodList(current, &count);
        for (unsigned int i = 0; i < count; i++) {
            NSString *name = NSStringFromSelector(method_getName(methods[i]));
            BOOL relevant = NO;
            for (NSString *word in @[@"scale", @"idiom", @"orientation", @"geometry", @"sheet", @"safeArea", @"traitOverride", @"remote", @"presentation"])
                relevant |= [name rangeOfString:word options:NSCaseInsensitiveSearch].location != NSNotFound;
            if (relevant) [result addObject:@{@"class": NSStringFromClass(current), @"selector": name,
                @"encoding": @(method_getTypeEncoding(methods[i]))}];
        }
        free(methods);
    }
    return result;
}

static NSDictionary *ViewTree(id view, NSUInteger depth) {
    NSMutableDictionary *result = [@{@"class": NSStringFromClass([view class])} mutableCopy];
    if ([view respondsToSelector:NSSelectorFromString(@"bounds")])
        result[@"bounds"] = NSStringFromRect(((CGRect (*)(id, SEL))objc_msgSend)(view, NSSelectorFromString(@"bounds")));
    for (NSString *key in @[@"sceneToSceneViewScaleFactor", @"fixedSceneToSceneViewScaleFactor", @"rasterizationScaleFactor", @"fixedBackingScaleFactor"])
        if ([view respondsToSelector:NSSelectorFromString(key)]) result[key] = @(((CGFloat (*)(id, SEL))objc_msgSend)(view, NSSelectorFromString(key)));
    if (depth < 4) {
        NSMutableArray *children = [NSMutableArray array];
        for (id child in Object(view, @"subviews")) [children addObject:ViewTree(child, depth + 1)];
        result[@"children"] = children;
    }
    return result;
}

NSDictionary *InspectPhoneEnvironment(void) {
    NSMutableDictionary *result = [NSMutableDictionary dictionary];
    for (NSString *name in @[@"UIDevice", @"UIWindow", @"UIWindowScene", @"UIScreen", @"UIViewController",
                            @"UINSSceneView", @"UINSWindow", @"UISheetPresentationController", @"_UIRootWindow"])
        result[name] = Methods(NSClassFromString(name));
    NSMutableArray *trees = [NSMutableArray array];
    for (NSWindow *window in NSApp.windows) if (window.visible) [trees addObject:ViewTree(window.contentView, 0)];
    result[@"appkitTrees"] = trees;
    NSMutableDictionary *sheetClasses = [NSMutableDictionary dictionary];
    unsigned int classCount;
    Class *classes = objc_copyClassList(&classCount);
    for (unsigned int i = 0; i < classCount; i++) {
        NSString *name = NSStringFromClass(classes[i]);
        if (([name hasPrefix:@"UI"] || [name hasPrefix:@"_UI"]) &&
            ([name containsString:@"Presentation"] || [name containsString:@"Sheet"])) {
            NSMutableArray *matches = [NSMutableArray array];
            for (NSDictionary *method in Methods(classes[i]))
                if ([method[@"class"] isEqual:name] && ([method[@"selector"] rangeOfString:@"remote" options:NSCaseInsensitiveSearch].location != NSNotFound ||
                    [method[@"selector"] rangeOfString:@"local" options:NSCaseInsensitiveSearch].location != NSNotFound)) [matches addObject:method];
            if (matches.count) sheetClasses[name] = matches;
        }
    }
    free(classes);
    result[@"sheetClasses"] = sheetClasses;
    id app = Object(NSClassFromString(@"UIApplication"), @"sharedApplication");
    for (id scene in Object(app, @"connectedScenes")) {
        result[@"sceneClass"] = NSStringFromClass([scene class]);
        result[@"sceneMethods"] = Methods([scene class]);
        result[@"traitOverridesClass"] = NSStringFromClass([Object(scene, @"traitOverrides") class]) ?: @"missing";
        result[@"traitOverrideMethods"] = Methods([Object(scene, @"traitOverrides") class]);
        result[@"geometryMethods"] = Methods([Object(scene, @"effectiveGeometry") class]);
    }
    return result;
}

void ApplyPhoneEnvironment(NSDictionary *command) {
    InstallExperiments();
    if (command[@"exactScale"]) exactScale = [command[@"exactScale"] boolValue];
    if (command[@"localSheets"]) localSheets = [command[@"localSheets"] boolValue];
    if (command[@"sheetStyle"]) sheetStyle = [command[@"sheetStyle"] integerValue];
    if (command[@"virtualOrientation"]) virtualOrientation = [command[@"virtualOrientation"] integerValue];
    if (command[@"windowInsets"]) {
        NSArray *values = command[@"windowInsets"];
        phoneInsets = YES;
        requestedInsets = NSEdgeInsetsMake([values[0] doubleValue], [values[1] doubleValue], [values[2] doubleValue], [values[3] doubleValue]);
    }
    id app = Object(NSClassFromString(@"UIApplication"), @"sharedApplication");
    id device = Object(NSClassFromString(@"UIDevice"), @"currentDevice");
    if (command[@"deviceIdiom"]) ((void (*)(id, SEL, NSInteger))objc_msgSend)(device, NSSelectorFromString(@"_setActiveUserInterfaceIdiom:"), [command[@"deviceIdiom"] integerValue]);
    if (command[@"deviceOrientation"]) {
        ((void (*)(id, SEL))objc_msgSend)(device, NSSelectorFromString(@"beginGeneratingDeviceOrientationNotifications"));
        ((void (*)(id, SEL, NSInteger))objc_msgSend)(device, NSSelectorFromString(@"setOrientation:"), [command[@"deviceOrientation"] integerValue]);
    }
    if (command[@"scale"] || command[@"backingScale"]) {
        for (NSWindow *window in NSApp.windows) for (NSView *view in window.contentView.subviews) {
            SEL setter = NSSelectorFromString(@"setFixedSceneToSceneViewScaleFactor:");
            if (![view respondsToSelector:setter]) continue;
            if (command[@"scale"]) ((void (*)(id, SEL, CGFloat))objc_msgSend)(view, setter, [command[@"scale"] doubleValue]);
            if (command[@"backingScale"]) ((void (*)(id, SEL, CGFloat))objc_msgSend)(view, NSSelectorFromString(@"setFixedBackingScaleFactor:"), [command[@"backingScale"] doubleValue]);
            ((void (*)(id, SEL))objc_msgSend)(view, NSSelectorFromString(@"_invalidateCachedScaleFactor"));
            ((void (*)(id, SEL))objc_msgSend)(view, NSSelectorFromString(@"_recalculateCachedScaleFactor"));
            ((void (*)(id, SEL))objc_msgSend)(view, NSSelectorFromString(@"_updateRasterizationScaleFactor"));
            view.needsLayout = YES;
        }
    }
    for (id scene in Object(app, @"connectedScenes")) {
        if (command[@"requestOrientation"]) {
            id preferences = ((id (*)(id, SEL, NSUInteger))objc_msgSend)([NSClassFromString(@"UIWindowSceneGeometryPreferencesIOS") alloc], NSSelectorFromString(@"initWithInterfaceOrientations:"), 1 << [command[@"requestOrientation"] integerValue]);
            ((void (*)(id, SEL, id, id))objc_msgSend)(scene, NSSelectorFromString(@"requestGeometryUpdateWithPreferences:errorHandler:"), preferences, ^(NSError *error) { NSLog(@"PHONE_GEOMETRY_ERROR %@", error); });
        }
        if (command[@"interfaceOrientation"]) {
            id geometry = Object(scene, @"effectiveGeometry");
            ((void (*)(id, SEL, NSInteger))objc_msgSend)(geometry, NSSelectorFromString(@"setInterfaceOrientation:"), [command[@"interfaceOrientation"] integerValue]);
        }
        NSMutableArray *environments = [NSMutableArray arrayWithObject:scene];
        for (id window in Object(scene, @"windows")) {
            [environments addObject:window];
            id controller = Object(window, @"rootViewController");
            if (controller) [environments addObject:controller];
            if (command[@"windowInsets"] && controller) {
                ((void (*)(id, SEL, NSEdgeInsets))objc_msgSend)(controller, NSSelectorFromString(@"setAdditionalSafeAreaInsets:"), NSEdgeInsetsMake(0, 0, 0, 0));
                ((void (*)(id, SEL))objc_msgSend)(window, NSSelectorFromString(@"_sceneSettingsSafeAreaInsetsDidChange"));
            }
        }
        for (id environment in environments) {
        id overrides = Object(environment, @"traitOverrides");
        if (command[@"displayScale"]) ((void (*)(id, SEL, CGFloat))objc_msgSend)(overrides, NSSelectorFromString(@"setDisplayScale:"), [command[@"displayScale"] doubleValue]);
        for (NSString *key in @[@"userInterfaceIdiom", @"horizontalSizeClass", @"verticalSizeClass", @"userInterfaceStyle"]) {
            if (!command[key] || ([key isEqual:@"userInterfaceIdiom"] && environment != scene)) continue;
            NSString *setter = [NSString stringWithFormat:@"set%@%@:", [[key substringToIndex:1] uppercaseString], [key substringFromIndex:1]];
            SEL selector = NSSelectorFromString(setter);
            if (![overrides respondsToSelector:selector])
                @throw [NSException exceptionWithName:@"UnsupportedTrait" reason:setter userInfo:nil];
            ((void (*)(id, SEL, NSInteger))objc_msgSend)(overrides, selector, [command[key] integerValue]);
        }
        }
    }
    if (command[@"virtualOrientation"]) [NSNotificationCenter.defaultCenter postNotificationName:@"UIDeviceOrientationDidChangeNotification" object:device];
}
