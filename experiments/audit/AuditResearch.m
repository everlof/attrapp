#import <AppKit/AppKit.h>
#import <CoreText/CoreText.h>
#import <objc/message.h>
#import <objc/runtime.h>
#import <QuartzCore/QuartzCore.h>
#import <dlfcn.h>

// Read-only audit of our own preview process. Loaded only by scratch driver builds.
static id Object(id object, NSString *name) {
    SEL selector = NSSelectorFromString(name);
    return [object respondsToSelector:selector] ? ((id (*)(id, SEL))objc_msgSend)(object, selector) : nil;
}
static CGFloat Float(id object, NSString *name) {
    SEL selector = NSSelectorFromString(name);
    return [object respondsToSelector:selector] ? ((CGFloat (*)(id, SEL))objc_msgSend)(object, selector) : NAN;
}
static NSInteger Integer(id object, NSString *name) {
    SEL selector = NSSelectorFromString(name);
    return [object respondsToSelector:selector] ? ((NSInteger (*)(id, SEL))objc_msgSend)(object, selector) : -999;
}
static NSString *RectText(id object, NSString *name) {
    SEL selector = NSSelectorFromString(name);
    return [object respondsToSelector:selector] ? NSStringFromRect(((CGRect (*)(id, SEL))objc_msgSend)(object, selector)) : @"n/a";
}
static NSString *InsetsText(id object, NSString *name) {
    SEL selector = NSSelectorFromString(name);
    if (![object respondsToSelector:selector]) return @"n/a";
    NSEdgeInsets v = ((NSEdgeInsets (*)(id, SEL))objc_msgSend)(object, selector);
    return [NSString stringWithFormat:@"%.2f/%.2f/%.2f/%.2f", v.top, v.left, v.bottom, v.right];
}
static id Safe(id value) {
    if (!value) return NSNull.null;
    if ([value isKindOfClass:NSNumber.class]) return isfinite([value doubleValue]) ? value : [value description];
    if ([value isKindOfClass:NSString.class]) return value;
    if ([value isKindOfClass:NSArray.class]) { NSMutableArray *r = [NSMutableArray array]; for (id v in value) [r addObject:Safe(v)]; return r; }
    if ([value isKindOfClass:NSDictionary.class]) {
        NSMutableDictionary *r = [NSMutableDictionary dictionary];
        for (id key in value) r[[key description]] = Safe(value[key]);
        return r;
    }
    return [value description];
}
static double LineWidth(CTFontRef font, NSString *text) {
    NSAttributedString *s = [[NSAttributedString alloc] initWithString:text attributes:@{(id)kCTFontAttributeName: (__bridge id)font}];
    CTLineRef line = CTLineCreateWithAttributedString((__bridge CFAttributedStringRef)s);
    double width = CTLineGetTypographicBounds(line, NULL, NULL, NULL);
    CFRelease(line);
    return width;
}
static NSDictionary *FontRow(id font) {
    if (!font) return @{@"error": @"nil font"};
    CTFontRef ct = (__bridge CTFontRef)font;
    CTFontDescriptorRef descriptor = CTFontCopyFontDescriptor(ct);
    NSDictionary *attributes = CFBridgingRelease(CTFontDescriptorCopyAttributes(descriptor));
    CFRelease(descriptor);
    NSDictionary *variation = CFBridgingRelease(CTFontCopyVariation(ct));
    NSString *sample = @"Review the remote access work, fix";
    return @{@"description": [font description], @"postScript": CFBridgingRelease(CTFontCopyPostScriptName(ct)) ?: @"",
        @"size": @(CTFontGetSize(ct)), @"ascent": @(CTFontGetAscent(ct)), @"descent": @(CTFontGetDescent(ct)),
        @"leading": @(CTFontGetLeading(ct)), @"lineHeight": @(Float(font, @"lineHeight")),
        @"sampleWidth": @(LineWidth(ct, sample)), @"spaceWidth": @(LineWidth(ct, @" ")),
        @"descriptorAttributes": Safe(attributes), @"variation": Safe(variation)};
}
static NSArray *Methods(NSString *className, NSArray<NSString *> *words) {
    NSMutableArray *rows = [NSMutableArray array];
    for (NSNumber *meta in @[@NO, @YES]) {
        Class cls = meta.boolValue ? object_getClass(NSClassFromString(className)) : NSClassFromString(className);
        unsigned int count = 0;
        Method *list = cls ? class_copyMethodList(cls, &count) : NULL;
        for (unsigned int i = 0; i < count; i++) {
            NSString *name = NSStringFromSelector(method_getName(list[i]));
            BOOL relevant = !words.count;
            for (NSString *word in words) relevant |= [name rangeOfString:word options:NSCaseInsensitiveSearch].location != NSNotFound;
            if (relevant) [rows addObject:[NSString stringWithFormat:@"%@%@ %s", meta.boolValue ? @"+" : @"-", name, method_getTypeEncoding(list[i]) ?: ""]];
        }
        free(list);
    }
    return rows;
}
static void Walk(id view, void (^block)(id view)) {
    block(view);
    for (id child in Object(view, @"subviews")) Walk(child, block);
}
static NSArray *UIWindowsList(void) {
    NSMutableArray *windows = [NSMutableArray array];
    id app = Object(NSClassFromString(@"UIApplication"), @"sharedApplication");
    for (id scene in Object(app, @"connectedScenes")) for (id window in Object(scene, @"windows")) [windows addObject:window];
    return windows;
}


// Composite of this process's own windows as the window server shows them. Own windows need no screen-recording grant.
static NSDictionary *Shot(NSString *path, BOOL everyWindow) {
    CGImageRef (*create)(CGRect, CFArrayRef, uint32_t) = dlsym(RTLD_DEFAULT, "CGWindowListCreateImageFromArray");
    if (!create) return @{@"error": @"CGWindowListCreateImageFromArray unavailable"};
    NSMutableArray<NSWindow *> *windows = [NSMutableArray array];
    for (NSWindow *window in NSApp.windows) if (window.visible && window.frame.size.width > 1 && (everyWindow || ![NSStringFromClass(window.class) hasPrefix:@"_NSAlert"])) [windows addObject:window];
    if (!windows.count) return @{@"error": @"no visible windows"};
    NSRect bounds = NSZeroRect;
    CGWindowID ids[64]; NSUInteger count = 0;
    // The array is composited front to back, so follow the real stacking order.
    for (NSNumber *number in [NSWindow windowNumbersWithOptions:0]) {
        NSWindow *window = [NSApp windowWithWindowNumber:number.integerValue];
        if (!window || ![windows containsObject:window]) continue;
        bounds = NSIsEmptyRect(bounds) ? window.frame : NSUnionRect(bounds, window.frame);
        if (count < 64) ids[count++] = (CGWindowID)window.windowNumber;
    }
    bounds = NSInsetRect(bounds, -24, -24);
    CGFloat primaryHeight = NSScreen.screens.firstObject.frame.size.height;
    CGRect rect = CGRectMake(bounds.origin.x, primaryHeight - NSMaxY(bounds), bounds.size.width, bounds.size.height);
    CFArrayRef array = CFArrayCreate(NULL, (const void **)(void *)NULL, 0, NULL);
    CFMutableArrayRef list = CFArrayCreateMutable(NULL, 0, NULL);
    for (NSUInteger i = 0; i < count; i++) CFArrayAppendValue(list, (void *)(uintptr_t)ids[i]);
    CGImageRef image = create(rect, list, 1 << 3 /* best resolution */);
    CFRelease(list); CFRelease(array);
    if (!image) return @{@"error": @"window server returned no image"};
    NSBitmapImageRep *bitmap = [[NSBitmapImageRep alloc] initWithCGImage:image];
    BOOL written = [[bitmap representationUsingType:NSBitmapImageFileTypePNG properties:@{}] writeToFile:path atomically:YES];
    NSDictionary *result = @{@"path": path, @"written": @(written), @"pixels": @[@(CGImageGetWidth(image)), @(CGImageGetHeight(image))],
        @"rect": NSStringFromRect(bounds), @"windows": @(count)};
    CGImageRelease(image);
    return result;
}

static NSMutableArray *fixLog;
#include "StyleAnswers.h"

static void FixNote(NSString *note) { if (!fixLog) fixLog = [NSMutableArray array]; [fixLog addObject:note]; }
static BOOL Fix(NSString *name) { return [NSProcessInfo.processInfo.environment[@"AUDIT_FIX"] containsString:name]; }
static CGSize auditScreen = {402, 874};
__attribute__((constructor)) static void AuditFixes(void) {
    if (Fix(@"scale")) {
        Class manager = NSClassFromString(@"_UIiOSMacIdiomManager");
        Method method = manager ? class_getClassMethod(manager, NSSelectorFromString(@"sceneScaleFactor")) : NULL;
        if (method && !strcmp(method_getTypeEncoding(method), "d16@0:8")) {
            method_setImplementation(method, imp_implementationWithBlock(^CGFloat(id cls) { return 1; }));
            FixNote(@"sceneScaleFactor -> 1");
        } else FixNote([NSString stringWithFormat:@"sceneScaleFactor unavailable (%s)", method ? method_getTypeEncoding(method) : "missing"]);
    }
    if (Fix(@"ctscale")) {
        // CoreText caches UIKit's Catalyst scale once. Give it our value, force that one read, then restore UIKit's own answer.
        Class manager = NSClassFromString(@"_UIiOSMacIdiomManager");
        Method method = manager ? class_getClassMethod(manager, NSSelectorFromString(@"sceneScaleFactor")) : NULL;
        if (method && !strcmp(method_getTypeEncoding(method), "d16@0:8")) {
            double value = [NSProcessInfo.processInfo.environment[@"AUDIT_SCALE"] doubleValue] ?: 1;
            IMP original = method_setImplementation(method, imp_implementationWithBlock(^CGFloat(id cls) { return value; }));
            int (*platform)(void) = dlsym(RTLD_DEFAULT, "CTFontDescriptorGetDefaultTextStylePlatform");
            int before = platform ? platform() : -1;
            CTFontRef font = CTFontCreateUIFontForLanguage(kCTFontUIFontSystem, 17, NULL);
            double width = LineWidth(font, @"Review the remote access work, fix");
            CFRelease(font);
            method_setImplementation(method, original);
            FixNote([NSString stringWithFormat:@"CoreText ratio primed with %.9f: textStylePlatform %d, 17pt sample %.3f", value, before, width]);
        } else FixNote(@"ctscale unavailable");
    }
    if (Fix(@"idiom")) {
        Class manager = NSClassFromString(@"_UIiOSMacIdiomManager");
        Method method = manager ? class_getClassMethod(manager, NSSelectorFromString(@"sceneUserInterfaceIdiom")) : NULL;
        if (method && !strcmp(method_getTypeEncoding(method), "q16@0:8")) {
            method_setImplementation(method, imp_implementationWithBlock(^NSInteger(id cls) { return 0; }));
            FixNote(@"sceneUserInterfaceIdiom -> 0");
        } else FixNote([NSString stringWithFormat:@"sceneUserInterfaceIdiom unavailable (%s)", method ? method_getTypeEncoding(method) : "missing"]);
    }
    if (Fix(@"alert")) {
        // On a Mac UIKit asks whether an alert can be handed to the host, and AppKit then shows it. Answer no, and see what UIKit does itself.
        Method method = class_getInstanceMethod(NSClassFromString(@"UIAlertController"), NSSelectorFromString(@"_bridgeAlertToHostIfPossibleOnWindow:"));
        if (method && !strcmp(method_getTypeEncoding(method), "B24@0:8@16")) {
            method_setImplementation(method, imp_implementationWithBlock(^BOOL(id controller, id window) { return NO; }));
            FixNote(@"_bridgeAlertToHostIfPossibleOnWindow: -> NO");
        } else FixNote(@"_bridgeAlertToHostIfPossibleOnWindow: unavailable");
    }
    if (Fix(@"alertlog") || Fix(@"alertplain")) {
        // Which platform style providers get registered for alerts, and for which idioms. With "alertplain" none is kept.
        BOOL plain = Fix(@"alertplain");
        Class cls = object_getClass(NSClassFromString(@"UIAlertController"));
        Method method = cls ? class_getInstanceMethod(cls, NSSelectorFromString(@"registerPlatformStyleProvider:forIdiom:")) : NULL;
        if (method && !strcmp(method_getTypeEncoding(method), "v32@0:8@16q24")) {
            IMP original = method_getImplementation(method);
            method_setImplementation(method, imp_implementationWithBlock(^(id target, id provider, NSInteger idiom) {
                FixNote([NSString stringWithFormat:@"alert style provider %@ for idiom %ld%@", NSStringFromClass([provider class]), (long)idiom, plain ? @" (dropped)" : @""]);
                if (!plain) ((void (*)(id, SEL, id, NSInteger))original)(target, NSSelectorFromString(@"registerPlatformStyleProvider:forIdiom:"), provider, idiom);
            }));
            FixNote(@"watching registerPlatformStyleProvider:forIdiom:");
        } else FixNote(@"registerPlatformStyleProvider:forIdiom: unavailable");
    }
    if (Fix(@"alertios")) {
        // UIKit's factory returns the Mac's variant of the alert button style. Hand back the class it derives from, the iPhone's own.
        Class factory = object_getClass(NSClassFromString(@"UIInterfaceActionConcreteVisualStyleFactory_iOS"));
        SEL selector = NSSelectorFromString(@"styleForTraitCollection:presentationStyle:");
        Method method = factory ? class_getInstanceMethod(factory, selector) : NULL;
        if (method && !strcmp(method_getTypeEncoding(method), "@32@0:8@16q24")) {
            IMP original = method_getImplementation(method);
            method_setImplementation(method, imp_implementationWithBlock(^id(id cls, id traits, NSInteger style) {
                id host = ((id (*)(id, SEL, id, NSInteger))original)(cls, selector, traits, style);
                Class parent = class_getSuperclass([host class]);
                return [NSStringFromClass([host class]) containsString:@"_iOSMac"] && parent ? [[parent alloc] init] : host;
            }));
            FixNote(@"action style factory: the iOSMac variants replaced by their iOS superclass");
        } else FixNote(@"action style factory unavailable");
    }
    if (Fix(@"styleprofile")) {
        // The iPhone's own answers about a design, asked of the Simulator runtime's UIKit and written to a file by
        // ask_uikit.py, given in place of the Mac's. AUDIT_STYLE_PROFILE names the file. See StyleAnswers.h.
        NSString *path = NSProcessInfo.processInfo.environment[@"AUDIT_STYLE_PROFILE"];
        NSData *data = path ? [NSData dataWithContentsOfFile:path] : nil;
        NSDictionary *profile = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
        if (!profile) FixNote(@"style profile: no file");
        for (NSString *note in StyleProfileApply(profile ?: @{})) FixNote(note);
    }
    if (Fix(@"alertdim")) {
        // The Mac's build of the alert's presentation animation hides the dimming view (setHidden:YES, unconditionally);
        // the iPhone's fades it in. Let the Mac's run, then show the view again. The fade itself is not reproduced.
        SEL selector = NSSelectorFromString(@"animateAlertControllerView:ofAlertController:forPresentation:inContainerView:descendantOfContainerView:duration:completionBlock:");
        Method method = class_getInstanceMethod(NSClassFromString(@"UIAlertControllerVisualStyleAlert"), selector);
        if (method && !strcmp(method_getTypeEncoding(method), "v68@0:8@16@24B32@36@44d52@?60")) {
            void (*original)(id, SEL, id, id, BOOL, id, id, double, id) = (void *)method_getImplementation(method);
            method_setImplementation(method, imp_implementationWithBlock(^(id style, id view, id alert, BOOL presenting, id container, id descendant, double duration, id completion) {
                original(style, selector, view, alert, presenting, container, descendant, duration, completion);
                if (presenting) ((void (*)(id, SEL, BOOL))objc_msgSend)(Object(alert, @"_dimmingView"), NSSelectorFromString(@"setHidden:"), NO);
            }));
            FixNote(@"alert presentation animation: the dimming view is shown again after the Mac's code hid it");
        } else FixNote([NSString stringWithFormat:@"alert presentation animation unavailable (%s)", method ? method_getTypeEncoding(method) : "missing"]);
    }
    if (Fix(@"alerthorizontal")) {
        // In the Mac's UIKit this method is a compiled constant, 1: actions may only be stacked. The base class says 3.
        Method method = class_getInstanceMethod(NSClassFromString(@"UIAlertControllerVisualStyleAlert"), NSSelectorFromString(@"permittedActionLayoutDirection"));
        if (method && !strcmp(method_getTypeEncoding(method), "q16@0:8")) {
            method_setImplementation(method, imp_implementationWithBlock(^NSInteger(id style) { return 3; }));
            FixNote(@"alert style permits both action layout directions");
        } else FixNote([NSString stringWithFormat:@"permittedActionLayoutDirection unavailable (%s)", method ? method_getTypeEncoding(method) : "missing"]);
    }
    if (Fix(@"notcatalyst")) {
        // A probe, not a candidate: does UIKit pick the Mac's alert button style by asking NSProcessInfo what kind of app this is?
        Method method = class_getInstanceMethod(NSProcessInfo.class, @selector(isMacCatalystApp));
        if (method) {
            method_setImplementation(method, imp_implementationWithBlock(^BOOL(id info) { return NO; }));
            FixNote(@"-[NSProcessInfo isMacCatalystApp] -> NO");
        }
    }
    if (Fix(@"screen")) {
        Class screen = NSClassFromString(@"UIScreen");
        for (NSString *name in @[@"bounds", @"_referenceBounds", @"_unjailedReferenceBounds", @"_mainSceneReferenceBounds", @"_interfaceOrientedMainSceneBounds"]) {
            Method method = class_getInstanceMethod(screen, NSSelectorFromString(name));
            if (!method || strcmp(method_getTypeEncoding(method), "{CGRect={CGPoint=dd}{CGSize=dd}}16@0:8")) { FixNote([name stringByAppendingString:@" unavailable"]); continue; }
            method_setImplementation(method, imp_implementationWithBlock(^CGRect(id target) { return CGRectMake(0, 0, auditScreen.width, auditScreen.height); }));
            FixNote([name stringByAppendingString:@" -> phone"]);
        }
        Method native = class_getInstanceMethod(screen, NSSelectorFromString(@"nativeBounds"));
        if (native) method_setImplementation(native, imp_implementationWithBlock(^CGRect(id target) { return CGRectMake(0, 0, auditScreen.width * 3, auditScreen.height * 3); }));
        for (NSString *name in @[@"_displayCornerRadius", @"_displayCornerRadiusIgnoringZoom", @"_traitCollectionDisplayCornerRadius"]) {
            Method method = class_getInstanceMethod(screen, NSSelectorFromString(name));
            if (!method || strcmp(method_getTypeEncoding(method), "d16@0:8")) { FixNote([name stringByAppendingString:@" unavailable"]); continue; }
            method_setImplementation(method, imp_implementationWithBlock(^CGFloat(id target) { return 62; }));
            FixNote([name stringByAppendingString:@" -> 62"]);
        }
    }
}

NSDictionary *FidelityResearchCommand(NSDictionary *command) {
    NSMutableDictionary *result = [NSMutableDictionary dictionary];
    NSString *audit = command[@"audit"] ?: @"all";
    Class UIFont = NSClassFromString(@"UIFont");
    if ([audit isEqual:@"all"] || [audit isEqual:@"fonts"]) {
        NSMutableDictionary *fonts = [NSMutableDictionary dictionary];
        for (NSNumber *size in @[@12, @13, @15, @17, @20, @28, @34]) {
            id font = ((id (*)(id, SEL, CGFloat))objc_msgSend)(UIFont, NSSelectorFromString(@"systemFontOfSize:"), size.doubleValue);
            fonts[[NSString stringWithFormat:@"system-%@", size]] = FontRow(font);
        }
        for (NSString *style in @[@"UICTFontTextStyleBody", @"UICTFontTextStyleFootnote", @"UICTFontTextStyleHeadline", @"UICTFontTextStyleTitle0", @"UICTFontTextStyleCaption1"]) {
            id font = ((id (*)(id, SEL, id))objc_msgSend)(UIFont, NSSelectorFromString(@"preferredFontForTextStyle:"), style);
            fonts[style] = FontRow(font);
        }
        CTFontRef plain = CTFontCreateUIFontForLanguage(kCTFontUIFontSystem, 17, NULL);
        fonts[@"coretext-ui-17"] = FontRow((__bridge id)plain);
        CFRelease(plain);
        result[@"fonts"] = fonts;
        result[@"fontMethods"] = @{@"UIFont": Methods(@"UIFont", @[@"scale", @"idiom", @"mac", @"optical", @"track", @"platform", @"catalyst"]),
            @"UIFontDescriptor": Methods(@"UIFontDescriptor", @[@"scale", @"idiom", @"mac", @"optical", @"track", @"platform", @"catalyst"]),
            @"UIFontMetrics": Methods(@"UIFontMetrics", @[@"scale", @"idiom", @"mac", @"optical", @"platform"])};
    }
    if ([audit isEqual:@"all"] || [audit isEqual:@"screen"]) {
        id screen = Object(NSClassFromString(@"UIScreen"), @"mainScreen");
        id device = Object(NSClassFromString(@"UIDevice"), @"currentDevice");
        id app = Object(NSClassFromString(@"UIApplication"), @"sharedApplication");
        NSMutableDictionary *row = [NSMutableDictionary dictionary];
        for (NSString *name in @[@"bounds", @"nativeBounds", @"_referenceBounds", @"_unjailedReferenceBounds", @"_realDisplayBounds"]) row[name] = RectText(screen, name);
        for (NSString *name in @[@"scale", @"nativeScale", @"_pointsPerInch", @"_displayCornerRadius", @"_peripheryInsets"]) row[name] = @(Float(screen, name)).description;
        for (NSString *name in @[@"model", @"localizedModel", @"name", @"systemName", @"systemVersion", @"_currentProduct", @"_deviceInfoForKey:"]) {
            if ([name hasSuffix:@":"]) continue;
            row[[@"device." stringByAppendingString:name]] = Safe(Object(device, name));
        }
        row[@"device.userInterfaceIdiom"] = @(Integer(device, @"userInterfaceIdiom"));
        row[@"preferredContentSizeCategory"] = Safe(Object(app, @"preferredContentSizeCategory"));
        row[@"screen.traits"] = [Object(screen, @"traitCollection") description] ?: @"";
        row[@"statusBarManager"] = Safe([Object([(NSSet *)Object(app, @"connectedScenes") anyObject], @"statusBarManager") description]);
        result[@"screen"] = row;
        result[@"screenMethods"] = Methods(@"UIScreen", @[@"bounds", @"corner", @"reference", @"type", @"class"]);
    }
    if ([audit isEqual:@"all"] || [audit isEqual:@"layout"]) {
        NSMutableArray *rows = [NSMutableArray array];
        for (id window in UIWindowsList()) {
            NSMutableDictionary *row = [@{@"class": NSStringFromClass([window class]), @"bounds": RectText(window, @"bounds"),
                @"layoutMargins": InsetsText(window, @"layoutMargins"), @"safeAreaInsets": InsetsText(window, @"safeAreaInsets"),
                @"traits": [Object(window, @"traitCollection") description] ?: @""} mutableCopy];
            NSMutableArray *controllers = [NSMutableArray array];
            NSMutableArray *queue = [NSMutableArray array];
            if (Object(window, @"rootViewController")) [queue addObject:Object(window, @"rootViewController")];
            while (queue.count && controllers.count < 40) {
                id controller = queue.firstObject; [queue removeObjectAtIndex:0];
                id view = Object(controller, @"viewIfLoaded");
                [controllers addObject:@{@"class": NSStringFromClass([controller class]),
                    @"systemMinimumLayoutMargins": InsetsText(controller, @"systemMinimumLayoutMargins"),
                    @"viewLayoutMargins": InsetsText(view, @"layoutMargins"), @"viewSafeArea": InsetsText(view, @"safeAreaInsets"),
                    @"viewFrame": RectText(view, @"frame")}];
                [queue addObjectsFromArray:Object(controller, @"childViewControllers") ?: @[]];
                if (Object(controller, @"presentedViewController") && Object(Object(controller, @"presentedViewController"), @"presentingViewController") == controller)
                    [queue addObject:Object(controller, @"presentedViewController")];
            }
            row[@"controllers"] = controllers;
            NSMutableArray *sliders = [NSMutableArray array];
            NSMutableArray *scrolls = [NSMutableArray array];
            Walk(window, ^(id view) {
                if ([view isKindOfClass:NSClassFromString(@"UISlider")]) {
                    NSMutableArray *parts = [NSMutableArray array];
                    Walk(view, ^(id part) {
                        CGRect bounds = ((CGRect (*)(id, SEL))objc_msgSend)(part, NSSelectorFromString(@"bounds"));
                        CGRect frame = ((CGRect (*)(id, SEL, CGRect, id))objc_msgSend)(part, NSSelectorFromString(@"convertRect:toView:"), bounds, view);
                        [parts addObject:[NSString stringWithFormat:@"%@ %@", NSStringFromClass([part class]), NSStringFromRect(frame)]];
                    });
                    [sliders addObject:@{@"value": @(((float (*)(id, SEL))objc_msgSend)(view, NSSelectorFromString(@"value"))),
                        @"min": @(((float (*)(id, SEL))objc_msgSend)(view, NSSelectorFromString(@"minimumValue"))),
                        @"max": @(((float (*)(id, SEL))objc_msgSend)(view, NSSelectorFromString(@"maximumValue"))),
                        @"enabled": @(Integer(view, @"isEnabled")), @"sliderStyle": @(Integer(view, @"sliderStyle")),
                        @"behavioralStyle": @(Integer(view, @"behavioralStyle")), @"preferredBehavioralStyle": @(Integer(view, @"preferredBehavioralStyle")),
                        @"tintAdjustmentMode": @(Integer(view, @"tintAdjustmentMode")), @"parts": parts,
                        @"traits": [Object(view, @"traitCollection") description] ?: @""}];
                }
                if ([view isKindOfClass:NSClassFromString(@"UIScrollView")] && scrolls.count < 6)
                    [scrolls addObject:@{@"class": NSStringFromClass([view class]), @"layoutMargins": InsetsText(view, @"layoutMargins"),
                        @"directionalLayoutMargins": InsetsText(view, @"directionalLayoutMargins"), @"contentInset": InsetsText(view, @"contentInset"),
                        @"adjustedContentInset": InsetsText(view, @"adjustedContentInset"), @"safeAreaInsets": InsetsText(view, @"safeAreaInsets"),
                        @"frame": RectText(view, @"frame"), @"indicatorStyle": @(Integer(view, @"indicatorStyle"))}];
            });
            row[@"sliders"] = sliders;
            row[@"scrollViews"] = scrolls;
            [rows addObject:row];
        }
        result[@"windows"] = rows;
    }
    if ([audit isEqual:@"all"] || [audit isEqual:@"probe"]) {
        NSMutableDictionary *probe = [NSMutableDictionary dictionary];
        Class controller = NSClassFromString(@"UIViewController");
        SEL margin = NSSelectorFromString(@"_horizontalContentMarginForViewWidth:safeAreaInsets:traitCollection:");
        id window = UIWindowsList().firstObject;
        id traits = Object(window, @"traitCollection");
        if ([controller respondsToSelector:margin]) {
            NSMutableDictionary *margins = [NSMutableDictionary dictionary];
            for (NSNumber *width in @[@320, @375, @390, @393, @402, @403, @414, @430, @440, @744, @874, @1024])
                margins[width.stringValue] = @(((CGFloat (*)(id, SEL, CGFloat, NSEdgeInsets, id))objc_msgSend)(controller, margin, width.doubleValue, NSEdgeInsetsMake(0, 0, 0, 0), traits));
            probe[@"horizontalContentMarginByWidth"] = margins;
            probe[@"landscapeInsetMargin874"] = @(((CGFloat (*)(id, SEL, CGFloat, NSEdgeInsets, id))objc_msgSend)(controller, margin, 874, NSEdgeInsetsMake(0, 62, 20, 62), traits));
        }
        id scene = [(NSSet *)Object(Object(NSClassFromString(@"UIApplication"), @"sharedApplication"), @"connectedScenes") anyObject];
        probe[@"scene._systemMinimumMargin"] = @(Float(scene, @"_systemMinimumMargin")).description;
        id screen = Object(NSClassFromString(@"UIScreen"), @"mainScreen");
        probe[@"screen._wantsWideContentMargins"] = @(Integer(screen, @"_wantsWideContentMargins") & 0xff);
        probe[@"screen._screenType"] = @(Integer(screen, @"_screenType"));
        id manager = NSClassFromString(@"_UIiOSMacIdiomManager");
        probe[@"manager.sceneUserInterfaceIdiom"] = @(Integer(manager, @"sceneUserInterfaceIdiom"));
        probe[@"manager.deviceUserInterfaceIdiom"] = @(Integer(manager, @"deviceUserInterfaceIdiom"));
        probe[@"manager.sceneScaleFactor"] = @(Float(manager, @"sceneScaleFactor")).description;
        probe[@"window.tintColor"] = [Object(window, @"tintColor") description] ?: @"";
        probe[@"controlAccentColor"] = [Object(NSClassFromString(@"UIColor"), @"_controlAccentColor") description] ?: @"";
        probe[@"NSColor.controlAccentColor"] = NSColor.controlAccentColor.description;
        id font = ((id (*)(id, SEL, CGFloat))objc_msgSend)(NSClassFromString(@"UIFont"), NSSelectorFromString(@"systemFontOfSize:"), 17.0);
        Method isUIFont = class_getInstanceMethod([font class], NSSelectorFromString(@"_isUIFont"));
        Dl_info info = {0};
        if (isUIFont) dladdr((void *)method_getImplementation(isUIFont), &info);
        probe[@"font.class"] = NSStringFromClass([font class]);
        probe[@"font._isUIFont"] = isUIFont ? @(Integer(font, @"_isUIFont") & 0xff) : @"missing";
        probe[@"font._isUIFont.image"] = info.dli_fname ? @(info.dli_fname) : @"";
        probe[@"font._isUIFont.symbol"] = info.dli_sname ? @(info.dli_sname) : @"";
        for (Class cls = [font class]; cls; cls = class_getSuperclass(cls)) {
            unsigned int count; Method *list = class_copyMethodList(cls, &count);
            for (unsigned int i = 0; i < count; i++) if (sel_isEqual(method_getName(list[i]), NSSelectorFromString(@"_isUIFont"))) probe[@"font._isUIFont.implementer"] = NSStringFromClass(cls);
            free(list);
        }
        NSProcessInfo *process = NSProcessInfo.processInfo;
        probe[@"osVersion"] = process.operatingSystemVersionString;
        probe[@"userInterfaceActiveAppearanceTrait"] = @(Integer(traits, @"activeAppearance"));
        probe[@"displayGamut"] = @(Integer(traits, @"displayGamut"));
        result[@"probe"] = probe;
    }
    if (command[@"classes"]) {
        NSMutableDictionary *methods = [NSMutableDictionary dictionary];
        for (NSString *name in command[@"classes"]) methods[name] = Methods(name, command[@"words"] ?: @[]);
        result[@"methods"] = methods;
    }
    if (command[@"classSearch"]) {
        NSMutableArray *names = [NSMutableArray array];
        unsigned int count;
        Class *classes = objc_copyClassList(&count);
        for (unsigned int i = 0; i < count; i++) {
            NSString *name = NSStringFromClass(classes[i]);
            for (NSString *word in command[@"classSearch"])
                if ([name rangeOfString:word options:NSCaseInsensitiveSearch].location != NSNotFound) { [names addObject:name]; break; }
        }
        free(classes);
        result[@"classes"] = [names sortedArrayUsingSelector:@selector(compare:)];
    }
    if ([audit isEqual:@"windows"] || [audit isEqual:@"all"]) {
        NSMutableArray *native = [NSMutableArray array];
        for (NSWindow *window in NSApp.windows)
            [native addObject:@{@"class": NSStringFromClass(window.class), @"number": @(window.windowNumber), @"frame": NSStringFromRect(window.frame),
                @"visible": @(window.visible), @"level": @(window.level), @"backingScale": @(window.backingScaleFactor),
                @"screen": window.screen.localizedName ?: @"", @"screenFrame": NSStringFromRect(window.screen.frame),
                @"movable": @(window.movable), @"movableByBackground": @(window.movableByWindowBackground),
                @"ignoresMouse": @(window.ignoresMouseEvents), @"parent": window.parentWindow ? @(window.parentWindow.windowNumber) : NSNull.null,
                @"opaque": @(window.opaque), @"hasShadow": @(window.hasShadow)}];
        result[@"nsWindows"] = native;
    }
    if ([audit isEqual:@"shot"]) {
        NSString *folder = NSProcessInfo.processInfo.environment[@"SIMULACRUM_OUTPUT"] ?: NSTemporaryDirectory();
        result[@"shot"] = Shot([folder stringByAppendingPathComponent:[(command[@"name"] ?: @"shot") stringByAppendingString:@".png"]], NO);
        result[@"frontToBack"] = [NSWindow windowNumbersWithOptions:0] ?: @[];
        if (command[@"window"]) {
            CGImageRef (*one)(CGRect, uint32_t, uint32_t, uint32_t) = dlsym(RTLD_DEFAULT, "CGWindowListCreateImage");
            CGImageRef image = one ? one(CGRectNull, 1 << 3 /* including window */, (uint32_t)[command[@"window"] unsignedIntValue], command[@"imageOptions"] ? [command[@"imageOptions"] unsignedIntValue] : (1 << 0 | 1 << 3)) : NULL;
            if (image) {
                NSBitmapImageRep *bitmap = [[NSBitmapImageRep alloc] initWithCGImage:image];
                NSString *path = [folder stringByAppendingPathComponent:[NSString stringWithFormat:@"%@-window-%@.png", command[@"name"] ?: @"shot", command[@"window"]]];
                [[bitmap representationUsingType:NSBitmapImageFileTypePNG properties:@{}] writeToFile:path atomically:YES];
                result[@"windowShot"] = @{@"path": path, @"pixels": @[@(CGImageGetWidth(image)), @(CGImageGetHeight(image))]};
                CGImageRelease(image);
            } else result[@"windowShot"] = @"no image";
        }
    }
    if ([audit isEqual:@"drag"]) {
        // Drive the same entry points as the frame's mouse handlers, without a pointer.
        void (*begin)(NSWindow *, NSPoint) = dlsym(RTLD_DEFAULT, "PreviewBeginWindowDrag");
        void (*move)(NSPoint) = dlsym(RTLD_DEFAULT, "PreviewContinueWindowDrag");
        void (*end)(void) = dlsym(RTLD_DEFAULT, "PreviewEndWindowDrag");
        NSWindow *target = nil, *frame = nil;
        for (NSWindow *window in NSApp.windows) {
            if ([NSStringFromClass(window.class) isEqual:@"UINSWindow"] && window.visible) target = window;
            if ([NSStringFromClass(window.class) isEqual:@"DeviceBorderPanel"] && window.visible) frame = window;
        }
        NSMutableDictionary *row = [NSMutableDictionary dictionary];
        NSDictionary *(^frames)(void) = ^NSDictionary *{
            NSMutableDictionary *all = [NSMutableDictionary dictionary];
            for (NSWindow *window in NSApp.windows) if (window.visible && window.frame.size.width > 1) all[NSStringFromClass(window.class)] = NSStringFromRect(window.frame);
            return all;
        };
        row[@"before"] = frames();
        if ([command[@"mode"] isEqual:@"functions"] && begin && move && end && target) {
            NSPoint start = NSMakePoint(NSMinX(frame.frame) + 12, NSMidY(frame.frame));
            begin(target, start);
            move(NSMakePoint(start.x + [command[@"dx"] doubleValue] / 2, start.y + [command[@"dy"] doubleValue] / 2));
            row[@"midway"] = frames();
            move(NSMakePoint(start.x + [command[@"dx"] doubleValue], start.y + [command[@"dy"] doubleValue]));
            end();
        } else if ([command[@"mode"] isEqual:@"events"] && frame) {
            // Real event routing: a mouse-down on the bezel must reach the frame view.
            NSPoint inWindow = NSMakePoint([command[@"x"] doubleValue], [command[@"y"] doubleValue]);
            NSView *hit = [frame.contentView hitTest:[frame.contentView.superview convertPoint:inWindow fromView:nil]];
            row[@"hit"] = hit ? NSStringFromClass(hit.class) : @"none";
            for (NSNumber *type in @[@(NSEventTypeLeftMouseDown), @(NSEventTypeLeftMouseUp)]) {
                NSEvent *event = [NSEvent mouseEventWithType:type.integerValue location:inWindow modifierFlags:0
                    timestamp:NSProcessInfo.processInfo.systemUptime windowNumber:frame.windowNumber context:nil eventNumber:1 clickCount:1 pressure:1];
                [NSApp sendEvent:event];
            }
        } else row[@"error"] = @"drag entry points unavailable";
        row[@"after"] = frames();
        result[@"drag"] = row;
    }
    if ([audit isEqual:@"slider"]) {
        NSMutableArray *rows = [NSMutableArray array];
        for (id window in UIWindowsList()) Walk(window, ^(id view) {
            if (![view isKindOfClass:NSClassFromString(@"UISlider")]) return;
            float before = ((float (*)(id, SEL))objc_msgSend)(view, NSSelectorFromString(@"value"));
            ((void (*)(id, SEL, float, BOOL))objc_msgSend)(view, NSSelectorFromString(@"setValue:animated:"), [command[@"value"] floatValue], NO);
            float after = ((float (*)(id, SEL))objc_msgSend)(view, NSSelectorFromString(@"value"));
            ((void (*)(id, SEL))objc_msgSend)(view, NSSelectorFromString(@"setNeedsLayout"));
            ((void (*)(id, SEL))objc_msgSend)(view, NSSelectorFromString(@"layoutIfNeeded"));
            NSMutableArray *parts = [NSMutableArray array];
            Walk(view, ^(id part) {
                CGRect bounds = ((CGRect (*)(id, SEL))objc_msgSend)(part, NSSelectorFromString(@"bounds"));
                CGRect frame = ((CGRect (*)(id, SEL, CGRect, id))objc_msgSend)(part, NSSelectorFromString(@"convertRect:toView:"), bounds, view);
                [parts addObject:[NSString stringWithFormat:@"%@ %@", NSStringFromClass([part class]), NSStringFromRect(frame)]];
            });
            [rows addObject:@{@"before": @(before), @"after": @(after), @"parts": parts}];
        });
        result[@"sliderSet"] = rows;
    }
    if ([audit isEqual:@"press"]) {
        // Press a control of the preview strip by its accessibility description or title.
        NSMutableArray *pressed = [NSMutableArray array];
        for (NSWindow *window in NSApp.windows) {
            if (![NSStringFromClass(window.class) isEqual:@"PreviewControlsPanel"]) continue;
            for (NSView *view in window.contentView.subviews) {
                if (![view isKindOfClass:NSButton.class]) continue;
                NSButton *button = (NSButton *)view;
                NSString *name = button.image.accessibilityDescription ?: button.title;
                if ([name isEqual:command[@"control"]]) { [button performClick:nil]; [pressed addObject:name]; }
            }
        }
        result[@"pressed"] = pressed;
    }
    if ([audit isEqual:@"tfont"]) {
        // Read-only look at CoreText's internal font record, at the offsets its own accessors use on this build.
        NSMutableDictionary *rows = [NSMutableDictionary dictionary];
        id uiFont = ((id (*)(id, SEL, CGFloat))objc_msgSend)(NSClassFromString(@"UIFont"), NSSelectorFromString(@"systemFontOfSize:"), 17.0);
        CTFontRef plain = CTFontCreateUIFontForLanguage(kCTFontUIFontSystem, 15, NULL);
        for (NSArray *pair in @[@[@"uikit-17", uiFont], @[@"coretext-15", (__bridge id)plain]]) {
            CTFontRef font = (__bridge CTFontRef)pair[1];
            uint8_t *record = *(uint8_t **)((uint8_t *)font + 0x28);
            NSMutableDictionary *row = [NSMutableDictionary dictionary];
            row[@"size"] = @(*(double *)(record + 0x18));
            row[@"matchesPublicSize"] = @(*(double *)(record + 0x18) == CTFontGetSize(font));
            if ([row[@"matchesPublicSize"] boolValue]) {
                id extras = (__bridge id)*(void **)(record + 0xa8);
                row[@"extras"] = extras ? [extras description] : @"nil";
                id object = (__bridge id)*(void **)(record + 0x218);
                row[@"object"] = object ? NSStringFromClass([object class]) : @"nil";
                row[@"objectIsFont"] = @(object == pair[1]);
                SEL selector = NSSelectorFromString(@"_isUIFont");
                if (object && [object respondsToSelector:selector]) {
                    row[@"object._isUIFont"] = @(((BOOL (*)(id, SEL))objc_msgSend)(object, selector));
                    Method method = class_getInstanceMethod([object class], selector);
                    Dl_info info = {0};
                    if (method) dladdr((void *)method_getImplementation(method), &info);
                    row[@"object._isUIFont.implementation"] = [NSString stringWithFormat:@"%s %s", info.dli_fname ?: "?", info.dli_sname ?: "?"];
                    NSMutableArray *chain = [NSMutableArray array];
                    for (Class cls = [object class]; cls; cls = class_getSuperclass(cls)) [chain addObject:NSStringFromClass(cls)];
                    row[@"object.classChain"] = chain;
                }
            }
            row[@"targetEnvironment"] = [CFBridgingRelease(CTFontCopyAttribute(font, CFSTR("NSCTFontTargetEnvironmentAttribute"))) description] ?: @"nil";
            row[@"sample"] = @(LineWidth(font, @"Review the remote access work, fix"));
            rows[pair[0]] = row;
        }
        CFRelease(plain);
        result[@"tfont"] = rows;
    }
    NSDictionary *(*parityDebug)(void) = dlsym(RTLD_DEFAULT, "PhoneParityDebug");
    if ([audit isEqual:@"modal"]) {
        // What UIKit itself has decided about each presented controller, and the methods those decisions could come from.
        NSMutableArray *rows = [NSMutableArray array];
        for (id window in UIWindowsList()) {
            id presenter = Object(window, @"rootViewController");
            for (id presented = Object(presenter, @"presentedViewController"); presented; presented = Object(presented, @"presentedViewController")) {
                id presentation = Object(presented, @"presentationController");
                NSMutableDictionary *row = [@{@"presented": NSStringFromClass([presented class]), @"presentation": presentation ? NSStringFromClass([presentation class]) : @"none"} mutableCopy];
                for (NSString *name in @[@"modalPresentationStyle", @"presentationStyle", @"adaptivePresentationStyle", @"_presentationStyle"])
                    row[name] = @(Integer([name hasPrefix:@"modal"] ? presented : presentation, name));
                for (NSString *name in @[@"_forcePresentationInPresenterScene", @"shouldPresentInFullscreen", @"_shouldDimSourceView", @"_wantsDimmingView", @"_isHosting",
                        @"prefersGrabberVisible", @"_wantsFloatingInRegularWidthCompactHeight", @"_isDimmingEnabled", @"_shouldHideDimmingView", @"_allowsTearOff",
                        @"_wantsBottomAttached", @"_wantsEdgeAttachedInCompactHeight", @"_isInvertedSheet", @"_isRemote", @"widthFollowsPreferredContentSizeWhenEdgeAttached"]) {
                    SEL selector = NSSelectorFromString(name);
                    if (![presentation respondsToSelector:selector]) continue;
                    const char *type = [presentation methodSignatureForSelector:selector].methodReturnType;
                    if (type[0] == 'B' || type[0] == 'c') row[name] = @(((BOOL (*)(id, SEL))objc_msgSend)(presentation, selector));
                }
                for (NSString *name in @[@"largestUndimmedDetentIdentifier", @"selectedDetentIdentifier", @"_largestUndimmedDetentIdentifier", @"_confinedDimmingColor", @"dimmingViewColor", @"_dimmingViewColor"]) {
                    id value = Object(presentation, name);
                    if (value) row[name] = [value description];
                }
                row[@"detents"] = Safe([Object(presentation, @"detents") valueForKey:@"description"]);
                row[@"traits"] = [Object(presentation, @"traitCollection") description] ?: @"none";
                [rows addObject:row];
            }
            NSMutableArray *dimming = [NSMutableArray array];
            Walk(window, ^(id view) {
                if (![NSStringFromClass([view class]) containsString:@"Dimming"]) return;
                NSMutableDictionary *row = [@{@"class": NSStringFromClass([view class]), @"alpha": @(Float(view, @"alpha")),
                    @"background": [Object(view, @"backgroundColor") description] ?: @"nil", @"dimmingColor": [Object(view, @"dimmingColor") description] ?: @"n/a"} mutableCopy];
                for (NSString *name in @[@"displayed", @"ignoresTouches", @"suppressesBackdrops", @"lightened", @"inPassthroughHitTest"]) {
                    SEL selector = NSSelectorFromString(name);
                    if ([view respondsToSelector:selector]) row[name] = @(((BOOL (*)(id, SEL))objc_msgSend)(view, selector));
                }
                for (NSString *name in @[@"percentDisplayed", @"percentLightened"]) if ([view respondsToSelector:NSSelectorFromString(name)]) row[name] = Safe(@(Float(view, name)));
                // What the view's own colour comes to under its own traits, displayed or not.
                id traits = Object(view, @"traitCollection");
                for (id pair in @[@[@"dimmingColor", Object(view, @"dimmingColor") ?: NSNull.null], @[@"defaultDimmingColor", Object([view class], @"defaultDimmingColor") ?: NSNull.null]]) {
                    id color = pair[1];
                    if ([color respondsToSelector:NSSelectorFromString(@"resolvedColorWithTraitCollection:")])
                        row[[@"resolved." stringByAppendingString:pair[0]]] = [((id (*)(id, SEL, id))objc_msgSend)(color, NSSelectorFromString(@"resolvedColorWithTraitCollection:"), traits) description];
                }
                [dimming addObject:row];
            });
            if (dimming.count) [rows addObject:@{@"window": NSStringFromClass([window class]), @"dimmingViews": dimming}];
        }
        result[@"modal"] = rows;
        NSArray *words = command[@"words"] ?: @[@"dimm", @"mac", @"idiom", @"scene", @"platform"];
        NSMutableDictionary *methods = [NSMutableDictionary dictionary];
        for (NSString *name in command[@"classes"] ?: @[@"UISheetPresentationController", @"UIPresentationController", @"UIDimmingView", @"UIAlertController", @"_UISheetLayoutInfo"])
            methods[name] = Methods(name, words);
        result[@"modalMethods"] = methods;
    }
    if ([audit isEqual:@"get"]) {
        // Ask one object a list of getters, so that a new question does not need a new build.
        // target: "presentation" or "presented" (the first presented controller), "dimming" (the first dimming view), or "class:NAME".
        NSString *target = command[@"target"] ?: @"presentation";
        id object = nil;
        if ([target hasPrefix:@"class:"]) object = NSClassFromString([target substringFromIndex:6]);
        else if ([target hasPrefix:@"view:"]) {
            // "view:CLASS:N": the Nth view of that class, counted through all windows from the front of each tree.
            NSArray<NSString *> *parts = [target componentsSeparatedByString:@":"];
            __block NSInteger left = parts.count > 2 ? parts[2].integerValue : 0;
            __block id found = nil;
            for (id window in UIWindowsList()) Walk(window, ^(id view) {
                if (!found && [NSStringFromClass([view class]) isEqual:parts[1]] && left-- == 0) found = view;
            });
            object = found;
        }
        else for (id window in UIWindowsList()) {
            id presented = Object(Object(window, @"rootViewController"), @"presentedViewController");
            if ([target isEqual:@"dimming"]) {
                __block id found = nil;
                Walk(window, ^(id view) { if (!found && [NSStringFromClass([view class]) containsString:@"Dimming"]) found = view; });
                object = found;
            } else if (presented) object = [target isEqual:@"presented"] ? presented : Object(presented, @"presentationController");
            if (object) break;
        }
        // "path" walks on from there through getters that return objects, for example ["_visualStyle"].
        for (NSString *step in command[@"path"]) object = Object(object, step);
        NSMutableDictionary *values = [NSMutableDictionary dictionary];
        for (NSString *name in command[@"selectors"]) {
            SEL selector = NSSelectorFromString(name);
            if (![object respondsToSelector:selector]) { values[name] = @"does not respond"; continue; }
            NSMethodSignature *signature = [object methodSignatureForSelector:selector];
            const char *type = signature.methodReturnType;
            if (signature.numberOfArguments != 2) values[name] = @"takes arguments";
            else if (type[0] == 'B' || type[0] == 'c') values[name] = @(((BOOL (*)(id, SEL))objc_msgSend)(object, selector));
            else if (strchr("qQilLsS", type[0])) values[name] = @(((NSInteger (*)(id, SEL))objc_msgSend)(object, selector));
            else if (type[0] == 'd') values[name] = Safe(@(((double (*)(id, SEL))objc_msgSend)(object, selector)));
            else if (type[0] == '@') {
                id value = ((id (*)(id, SEL))objc_msgSend)(object, selector);
                values[name] = [value description] ?: @"nil";
                // A colour also as what it comes to under the object's own traits.
                if ([value isKindOfClass:NSClassFromString(@"UIColor")] && [object respondsToSelector:NSSelectorFromString(@"traitCollection")]) {
                    id resolved = ((id (*)(id, SEL, id))objc_msgSend)(value, NSSelectorFromString(@"resolvedColorWithTraitCollection:"), Object(object, @"traitCollection"));
                    values[[name stringByAppendingString:@" resolved"]] = [resolved description] ?: @"nil";
                }
            }
            else if (type[0] == 'f') values[name] = Safe(@(((float (*)(id, SEL))objc_msgSend)(object, selector)));
            else if (type[0] == '#') values[name] = NSStringFromClass(((Class (*)(id, SEL))objc_msgSend)(object, selector)) ?: @"Nil";
            else if (!strncmp(type, "^{CGColor=", 10)) {
                CGColorRef color = ((CGColorRef (*)(id, SEL))objc_msgSend)(object, selector);
                NSMutableArray *parts = [NSMutableArray array];
                for (size_t i = 0; color && i < CGColorGetNumberOfComponents(color); i++) [parts addObject:@(CGColorGetComponents(color)[i])];
                values[name] = color ? [NSString stringWithFormat:@"%@ %@", (__bridge NSString *)CGColorSpaceGetName(CGColorGetColorSpace(color)) ?: @"?", [parts componentsJoinedByString:@" "]] : @"NULL";
            }
            else values[name] = [NSString stringWithFormat:@"type %s", type];
        }
        result[@"get"] = @{@"object": object ? NSStringFromClass([object class]) : @"none", @"values": values};
        if (command[@"classesNamed"]) {
            // Every loaded class whose name contains one of the words, with its superclass.
            NSMutableArray *names = [NSMutableArray array];
            unsigned int count = 0;
            Class *all = objc_copyClassList(&count);
            for (unsigned int i = 0; i < count; i++) {
                NSString *name = NSStringFromClass(all[i]);
                for (NSString *word in command[@"classesNamed"]) if ([name rangeOfString:word options:NSCaseInsensitiveSearch].location != NSNotFound) {
                    [names addObject:[NSString stringWithFormat:@"%@ : %@", name, NSStringFromClass(class_getSuperclass(all[i])) ?: @"-"]];
                    break;
                }
            }
            free(all);
            result[@"classes"] = [names sortedArrayUsingSelector:@selector(compare:)];
        }
        if (command[@"words"]) result[@"methods"] = Methods(command[@"class"] ?: NSStringFromClass([object class]), command[@"words"]);
    }
    if ([audit isEqual:@"call"]) {
        // Send messages to a live object, to try what a different answer or setting would do before writing a hook.
        // calls: [["setShouldHaveBackdropView:", false], ["setNeedsLayout"], ...]; one BOOL, integer or double argument at most.
        NSString *target = command[@"target"] ?: @"presented";
        id object = nil;
        for (id window in UIWindowsList()) {
            id presented = Object(Object(window, @"rootViewController"), @"presentedViewController");
            if (presented) { object = [target isEqual:@"presentation"] ? Object(presented, @"presentationController") : presented; break; }
        }
        for (NSString *step in command[@"path"]) object = Object(object, step);
        NSMutableArray *done = [NSMutableArray array];
        for (NSArray *call in command[@"calls"]) {
            SEL selector = NSSelectorFromString(call[0]);
            if (![object respondsToSelector:selector]) { [done addObject:[call[0] stringByAppendingString:@": does not respond"]]; continue; }
            NSMethodSignature *signature = [object methodSignatureForSelector:selector];
            if (signature.numberOfArguments == 2) ((void (*)(id, SEL))objc_msgSend)(object, selector);
            else {
                const char *type = [signature getArgumentTypeAtIndex:2];
                if (type[0] == 'B' || type[0] == 'c') ((void (*)(id, SEL, BOOL))objc_msgSend)(object, selector, [call[1] boolValue]);
                else if (type[0] == 'd') ((void (*)(id, SEL, double))objc_msgSend)(object, selector, [call[1] doubleValue]);
                else if (strchr("qQilL", type[0])) ((void (*)(id, SEL, NSInteger))objc_msgSend)(object, selector, [call[1] integerValue]);
                else { [done addObject:[NSString stringWithFormat:@"%@: argument type %s not supported", call[0], type]]; continue; }
            }
            [done addObject:[call[0] stringByAppendingString:@": sent"]];
        }
        result[@"call"] = @{@"object": object ? NSStringFromClass([object class]) : @"none", @"done": done};
    }
    if (parityDebug) result[@"parityDebug"] = parityDebug();
    result[@"fixes"] = fixLog ?: @[];
    return result;
}
