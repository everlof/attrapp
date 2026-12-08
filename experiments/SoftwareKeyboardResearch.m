#import <AppKit/AppKit.h>
#import <objc/message.h>
#import <objc/runtime.h>
#import <QuartzCore/QuartzCore.h>

// Only linked into explicitly requested research drivers. All hooks are process-local.
static id Object(id target, NSString *name) {
    SEL selector = NSSelectorFromString(name);
    Method method = class_getInstanceMethod(object_getClass(target), selector);
    if (!method || strcmp(method_getTypeEncoding(method), "@16@0:8")) return nil;
    return ((id (*)(id, SEL))objc_msgSend)(target, selector);
}
static void Require(id target, NSString *name, const char *encoding) {
    Method method = class_getInstanceMethod(object_getClass(target), NSSelectorFromString(name));
    if (!method || strcmp(method_getTypeEncoding(method), encoding))
        @throw [NSException exceptionWithName:@"SoftwareKeyboardResearch" reason:name userInfo:nil];
}
static void Call(id target, NSString *name) {
    Require(target, name, "v16@0:8");
    ((void (*)(id, SEL))objc_msgSend)(target, NSSelectorFromString(name));
}
static void SetBool(id target, NSString *name, BOOL value) {
    Require(target, name, "v20@0:8B16");
    ((void (*)(id, SEL, BOOL))objc_msgSend)(target, NSSelectorFromString(name), value);
}
static void SetObject(id target, NSString *name, id value) {
    Require(target, name, "v24@0:8@16");
    ((void (*)(id, SEL, id))objc_msgSend)(target, NSSelectorFromString(name), value);
}
static void FindViews(id view, NSString *className, NSMutableArray *result) {
    if ([view isKindOfClass:NSClassFromString(className)]) [result addObject:view];
    for (id child in Object(view, @"subviews")) FindViews(child, className, result);
}
static id FirstResponder(id view) {
    SEL selector = NSSelectorFromString(@"isFirstResponder");
    Method method = class_getInstanceMethod(object_getClass(view), selector);
    if (method && !strcmp(method_getTypeEncoding(method), "B16@0:8") &&
        ((BOOL (*)(id, SEL))objc_msgSend)(view, selector)) return view;
    for (id child in Object(view, @"subviews")) {
        id match = FirstResponder(child);
        if (match) return match;
    }
    return nil;
}
static NSDictionary *PaintState(id view) {
    NSMutableDictionary *result = [NSMutableDictionary dictionary];
    for (NSString *name in @[@"renderConfig", @"renderingContext", @"screenTraits", @"factory", @"key", @"keyplane",
        @"backingKey", @"representedKey", @"unsplitFactory", @"liveContentView", @"activeKeyCap", @"window"])
        result[name] = [Object(view, name) description] ?: @"nil";
    for (NSString *name in @[@"isHidden", @"hasRendered", @"_canDrawContent", @"_shouldUpdateLayers"]) {
        Method method = class_getInstanceMethod(object_getClass(view), NSSelectorFromString(name));
        if (method && !strcmp(method_getTypeEncoding(method), "B16@0:8"))
            result[name] = @(((BOOL (*)(id, SEL))objc_msgSend)(view, NSSelectorFromString(name)));
    }
    CALayer *layer = Object(view, @"layer");
    result[@"layer"] = @{@"contents": [layer.contents description] ?: @"nil", @"sublayers": @(layer.sublayers.count),
        @"hidden": @(layer.hidden), @"opacity": @(layer.opacity), @"frame":NSStringFromRect(layer.frame)};
    return result;
}
static NSMutableArray *hooks;
static IMP originalFactory;
static id researchKeyplane;
static id researchKeyboard;
static id researchLayout;
static NSDictionary *TreeState(id tree, NSUInteger depth) {
    if (!tree) return @{};
    if (![tree isKindOfClass:NSClassFromString(@"UIKBTree")])
        return @{@"class":NSStringFromClass([tree class]), @"description":[tree description]};
    Require(tree, @"type", "i16@0:8");
    NSMutableDictionary *result = [@{@"name":Object(tree, @"name") ?: @"", @"type":@(((int (*)(id, SEL))objc_msgSend)(tree, NSSelectorFromString(@"type")))} mutableCopy];
    if (depth < 5) {
        NSMutableArray *children = [NSMutableArray array];
        for (id child in Object(tree, @"subtrees")) [children addObject:TreeState(child, depth+1)];
        result[@"subtrees"] = children;
    }
    return result;
}
static void SetResearchIvar(id object, NSString *name, id value) {
    Ivar ivar = class_getInstanceVariable([object class], name.UTF8String);
    if (!ivar || ivar_getTypeEncoding(ivar)[0] != '@')
        @throw [NSException exceptionWithName:@"SoftwareKeyboardResearch" reason:name userInfo:nil];
    object_setIvar(object, ivar, value);
}
static void Override(Class cls, NSString *name, BOOL value) {
    SEL selector = NSSelectorFromString(name);
    Method method = class_getInstanceMethod(cls, selector);
    if (!method || strcmp(method_getTypeEncoding(method), "B16@0:8"))
        @throw [NSException exceptionWithName:@"SoftwareKeyboardResearch" reason:name userInfo:nil];
    if (!hooks) hooks = [NSMutableArray array];
    for (NSDictionary *row in hooks) if (row[@"class"] == cls && [row[@"name"] isEqual:name]) return;
    IMP original = method_getImplementation(method);
    [hooks addObject:@{@"class":cls, @"name":name, @"original":[NSValue valueWithPointer:original]}];
    method_setImplementation(method, imp_implementationWithBlock(^BOOL(id object) { return value; }));
}
static NSDictionary *Describe(id object) {
    if (!object) return @{@"class":@"nil"};
    NSMutableDictionary *row = [@{@"class":NSStringFromClass(object_getClass(object))} mutableCopy];
    for (NSString *name in @[@"isInHardwareKeyboardMode", @"hardwareKeyboardAttached", @"canToggleSoftwareKeyboard",
        @"_shouldSuppressSoftwareKeyboard", @"isActive", @"isAutomatic", @"isMinimized", @"isKeyboardOnEmbeddedScreen",
        @"keyboardVisible", @"automaticAppearanceReallyEnabled", @"softwareKeyboardAllowedForActiveKeyboardSceneDelegate",
        @"softwareKeyboardAllowedOnExternalScreen", @"usesInputSystemUI", @"hardwareKeyboardMode", @"keyboardLayoutIsInAnotherProcess"] ) {
        SEL selector = NSSelectorFromString(name);
        Method method = class_getInstanceMethod(object_getClass(object), selector);
        if (method && !strcmp(method_getTypeEncoding(method), "B16@0:8"))
            row[name] = @(((BOOL (*)(id, SEL))objc_msgSend)(object, selector));
    }
    for (NSString *name in @[@"frame", @"bounds"]) {
        Method method = class_getInstanceMethod(object_getClass(object), NSSelectorFromString(name));
        if (method && !strcmp(method_getTypeEncoding(method), "{CGRect={CGPoint=dd}{CGSize=dd}}16@0:8"))
            row[name] = NSStringFromRect(((CGRect (*)(id, SEL))objc_msgSend)(object, NSSelectorFromString(name)));
    }
    for (NSString *name in @[@"layout", @"keyplaneView", @"window", @"superview", @"inputDelegate", @"geometryDelegate",
        @"remoteTextInputPartner", @"rtiInputSourceState", @"keyboardState", @"containerRootController", @"existingContainerRootController"] ) {
        id value = Object(object, name);
        row[name] = value ? NSStringFromClass([value class]) : @"nil";
    }
    return row;
}
NSDictionary *SoftwareKeyboardResearchCommand(NSDictionary *command) {
    id impl = Object(NSClassFromString(@"UIKeyboardImpl"), @"sharedInstance");
    id manager = Object(impl, @"keyboardStateManager");
    id scene = Object(NSClassFromString(@"UIKeyboardSceneDelegate"), @"activeKeyboardSceneDelegate");
    NSString *action = command[@"softwareKeyboard"];
    if ([action isEqual:@"paint-base"]) {
        if (![researchKeyplane isKindOfClass:NSClassFromString(@"UIKBKeyplaneView")])
            return @{@"error":@"Requires the static iPhone keyplane"};
        Call(researchKeyplane, @"prepareForDisplay");
        Call(researchKeyplane, @"setNeedsDisplay");
        Call(researchKeyplane, @"layoutIfNeeded");
        return @{@"keyplane":PaintState(researchKeyplane)};
    }
    if ([action isEqual:@"bind-input"]) {
        id field = FirstResponder(Object(researchKeyplane, @"window"));
        if (!field) return @{@"error":@"No focused responder in the research window"};
        Require(impl, @"setDelegate:force:delayEndInputSession:", "v32@0:8@16B24B28");
        ((void (*)(id, SEL, id, BOOL, BOOL))objc_msgSend)(impl,
            NSSelectorFromString(@"setDelegate:force:delayEndInputSession:"), field, YES, NO);
        return @{@"impl":Describe(impl), @"field":Describe(field)};
    }
    if ([action isEqual:@"key-shapes"]) {
        NSMutableArray *rows = [NSMutableArray array];
        for (id key in Object(Object(researchKeyplane, @"keyplane"), @"keys")) {
            NSMutableDictionary *row = [@{@"name":Object(key, @"name") ?: @""} mutableCopy];
            for (NSString *name in @[@"shape", @"geometry", @"displayImage", @"displayString", @"geometries", @"listShapes", @"keyAttributes"])
                row[name] = [Object(key, name) description] ?: @"nil";
            for (NSString *name in @[@"frame", @"paddedFrame", @"originalFrame"]) {
                Require(key, name, "{CGRect={CGPoint=dd}{CGSize=dd}}16@0:8");
                row[name] = NSStringFromRect(((CGRect (*)(id, SEL))objc_msgSend)(key, NSSelectorFromString(name)));
            }
            [rows addObject:row];
        }
        return @{@"keys":rows};
    }
    if ([action isEqual:@"tree-inspect"]) return TreeState(Object(researchKeyplane, @"keyplane"), 0);
    if ([action isEqual:@"iphone-keys"]) {
        if (!researchKeyplane) return @{@"error":@"No research keyplane"};
        id config = Object(NSClassFromString(@"UIKBRenderConfig"), @"darkConfig");
        id context = Object(researchKeyplane, @"renderingContext");
        SetObject(context, @"setRenderConfig:", config);
        id allocated = [NSClassFromString(@"UIKBRenderFactoryiPhoneTruffle") alloc];
        Require(allocated, @"initWithRenderingContext:skipLayoutSegments:", "@28@0:8@16B24");
        id factory = ((id (*)(id, SEL, id, BOOL))objc_msgSend)(allocated, NSSelectorFromString(@"initWithRenderingContext:skipLayoutSegments:"), context, NO);
        Require(factory, @"setScale:", "v24@0:8d16");
        ((void (*)(id, SEL, double))objc_msgSend)(factory, NSSelectorFromString(@"setScale:"), 3);
        Require(factory, @"setStretchFactor:", "v32@0:8{CGSize=dd}16");
        ((void (*)(id, SEL, CGSize))objc_msgSend)(factory, NSSelectorFromString(@"setStretchFactor:"), CGSizeMake(1,1));
        SetObject(researchKeyplane, @"setFactory:", factory);
        SetObject(researchKeyplane, @"setKeyViewAnimator:", [NSClassFromString(@"UIKBKeyViewAnimator") new]);
        NSMutableDictionary *keyViews = [NSMutableDictionary dictionary];
        NSMutableArray *rows = [NSMutableArray array];
        for (id key in Object(Object(researchKeyplane, @"keyplane"), @"keys")) {
            Require(key, @"frame", "{CGRect={CGPoint=dd}{CGSize=dd}}16@0:8");
            CGRect frame = ((CGRect (*)(id, SEL))objc_msgSend)(key, NSSelectorFromString(@"frame"));
            id allocatedKey = [NSClassFromString(@"UIKBKeyView") alloc];
            Require(allocatedKey, @"initWithFrame:keyplane:key:", "@64@0:8{CGRect={CGPoint=dd}{CGSize=dd}}16@48@56");
            id view = ((id (*)(id, SEL, CGRect, id, id))objc_msgSend)(allocatedKey,
                NSSelectorFromString(@"initWithFrame:keyplane:key:"), frame, Object(researchKeyplane, @"keyplane"), key);
            SetBool(view, @"setContainedInDynamicKey:", YES);
            Require(view, @"setDrawFrame:", "v48@0:8{CGRect={CGPoint=dd}{CGSize=dd}}16");
            // Apple's shapes use keyplane coordinates; drawFrame supplies the
            // origin to subtract when rendering into this individual key view.
            ((void (*)(id, SEL, CGRect))objc_msgSend)(view, NSSelectorFromString(@"setDrawFrame:"), frame);
            SetObject(view, @"setRenderConfig:", config);
            SetObject(view, @"setFactory:", factory);
            SetObject(researchKeyplane, @"addSubview:", view);
            Call(view, @"resetRenderedKeyState");
            Call(view, @"prepareForDisplay");
            Call(view, @"setNeedsDisplay");
            NSString *name = Object(key, @"name");
            if (name) keyViews[name] = view;
            [rows addObject:@{@"key":Object(key, @"name") ?: @"", @"display":Object(key, @"displayString") ?: @"", @"view":Describe(view)}];
        }
        // viewForKey: is an index lookup, not a factory. Touch handling needs
        // the same views that we attached above to be registered by tree name.
        SetResearchIvar(researchKeyplane, @"_subviewIndex", keyViews);
        return @{@"keyplane":PaintState(researchKeyplane), @"keys":rows};
    }
    if ([action isEqual:@"attach-input"] || [action isEqual:@"attach-live-input"]) {
        if (!researchKeyplane || !researchKeyboard) return @{@"error":@"No research keyboard"};
        Require(researchKeyplane, @"setDelegate:", "v24@0:8@16");
        id window = Object(researchKeyplane, @"window");
        BOOL live = [action isEqual:@"attach-live-input"];
        if (live) {
            SoftwareKeyboardResearchCommand(@{@"softwareKeyboard":@"render"});
            researchLayout = Object(impl, @"layout");
            if (!researchLayout) return @{@"error":@"Host did not create a layout"};
        } else {
            id allocated = [NSClassFromString(@"UIKeyboardLayoutStar") alloc];
            Require(allocated, @"initWithFrame:", "@48@0:8{CGRect={CGPoint=dd}{CGSize=dd}}16");
            researchLayout = ((id (*)(id, SEL, CGRect))objc_msgSend)(allocated, NSSelectorFromString(@"initWithFrame:"), CGRectMake(0,538,402,302));
        }
        SetObject(researchLayout, @"setDelegate:", impl);
        SetResearchIvar(researchLayout, @"_keyboard", researchKeyboard);
        SetResearchIvar(researchLayout, @"_keyplane", Object(researchKeyplane, @"keyplane"));
        SetResearchIvar(researchLayout, @"_keyplaneView", researchKeyplane);
        SetResearchIvar(researchLayout, @"_keyboardName", Object(researchKeyboard, @"name"));
        SetResearchIvar(researchLayout, @"_keyplaneName", Object(Object(researchKeyplane, @"keyplane"), @"name"));
        SetResearchIvar(researchLayout, @"_allKeyplaneViews", [@{Object(Object(researchKeyplane, @"keyplane"), @"name"):researchKeyplane} mutableCopy]);
        SetObject(researchKeyplane, @"setDelegate:", researchLayout);
        if (!live) SetObject(window, @"addSubview:", researchLayout);
        else {
            ((void (*)(id, SEL, CGRect))objc_msgSend)(researchLayout, NSSelectorFromString(@"setFrame:"), CGRectMake(0,0,402,302));
            id automatic = Object(NSClassFromString(@"UIKeyboardAutomatic"), @"activeInstance");
            Require(automatic, @"setFrame:", "v48@0:8{CGRect={CGPoint=dd}{CGSize=dd}}16");
            ((void (*)(id, SEL, CGRect))objc_msgSend)(automatic, NSSelectorFromString(@"setFrame:"), CGRectMake(0,538,402,336));
        }
        SetObject(researchLayout, @"addSubview:", researchKeyplane);
        ((void (*)(id, SEL, CGRect))objc_msgSend)(researchKeyplane, NSSelectorFromString(@"setFrame:"), CGRectMake(0,0,402,302));
        SetObject(Object(researchKeyplane, @"renderingContext"), @"setLayoutView:", researchLayout);
        SetObject(impl, @"setActiveLayout:", researchLayout);
        SetObject(impl, @"setLayoutForKeyHitTest:", researchLayout);
        SetBool(impl, @"setInHardwareKeyboardMode:", NO);
        return @{@"layout":Describe(researchLayout), @"impl":Describe(impl)};
    }
    if ([action isEqual:@"simulate-key"]) {
        if (!researchLayout) return @{@"error":@"No research input controller"};
        id target = nil;
        for (id key in Object(Object(researchKeyplane, @"keyplane"), @"keys"))
            if ([[Object(key, @"representedString") uppercaseString] isEqual:@"Q"]) { target = key; break; }
        if (!target) return @{@"error":@"No Q key in the decoded layout"};
        Require(target, @"frame", "{CGRect={CGPoint=dd}{CGSize=dd}}16@0:8");
        CGRect frame = ((CGRect (*)(id, SEL))objc_msgSend)(target, NSSelectorFromString(@"frame"));
        CGPoint point = CGPointMake(CGRectGetMidX(frame), CGRectGetMidY(frame));
        Require(researchLayout, @"simulateTouch:", "@32@0:8{CGPoint=dd}16");
        id result = ((id (*)(id, SEL, CGPoint))objc_msgSend)(researchLayout, NSSelectorFromString(@"simulateTouch:"), point);
        return @{@"point":NSStringFromPoint(point), @"result":[result description] ?: @"nil", @"impl":Describe(impl)};
    }
    if ([action isEqual:@"hardware"] || [action isEqual:@"software"]) {
        if (!researchKeyplane) return @{@"error":@"No research keyplane"};
        BOOL hardware = [action isEqual:@"hardware"];
        SetBool(impl, @"setInHardwareKeyboardMode:", hardware);
        SetBool(researchKeyplane, @"setHidden:", hardware);
        if (!hardware) {
            NSMutableArray *keys = [NSMutableArray array];
            FindViews(researchKeyplane, @"UIKBKeyView", keys);
            for (id key in keys) {
                Call(key, @"resetRenderedKeyState");
                Call(key, @"prepareForDisplay");
                Call(key, @"setNeedsDisplay");
            }
        }
        return @{@"impl":Describe(impl), @"keyplane":PaintState(researchKeyplane)};
    }
    if ([action hasPrefix:@"paint-"]) {
        id plane = researchKeyplane;
        if (!plane) return @{@"error":@"No research keyplane"};
        id window = Object(plane, @"window");
        if (!window) return @{@"error":@"Research keyplane is not attached to a window"};
        NSMutableArray *keys = [NSMutableArray array];
        FindViews(plane, @"UIKBKeyView", keys);
        if ([action isEqual:@"paint-repair"] || [action isEqual:@"paint-phone"]) {
            if ([action isEqual:@"paint-phone"]) {
                Class traitsClass = NSClassFromString(@"UIKBScreenTraits");
                Require(traitsClass, @"traitsForPopoverEmulatingWidth:minorEdge:orientation:idiom:", "@44@0:8d16B24q28q36");
                id traits = ((id (*)(id, SEL, double, BOOL, NSInteger, NSInteger))objc_msgSend)(traitsClass,
                    NSSelectorFromString(@"traitsForPopoverEmulatingWidth:minorEdge:orientation:idiom:"), 402, YES, 1, 0);
                Require(traits, @"setBounds:", "v48@0:8{CGRect={CGPoint=dd}{CGSize=dd}}16");
                ((void (*)(id, SEL, CGRect))objc_msgSend)(traits, NSSelectorFromString(@"setBounds:"), CGRectMake(0,0,402,874));
                Require(traits, @"setKeyboardWidth:", "v24@0:8d16");
                ((void (*)(id, SEL, double))objc_msgSend)(traits, NSSelectorFromString(@"setKeyboardWidth:"), 402);
                SetObject(plane, @"setOverrideScreenTraits:", traits);
                SetObject(plane, @"setScreenTraits:", traits);
                Call(plane, @"_updateRenderingContext");
                Require(plane, @"generateFactoryForKeyplane:landscape:", "v28@0:8@16B24");
                ((void (*)(id, SEL, id, BOOL))objc_msgSend)(plane, NSSelectorFromString(@"generateFactoryForKeyplane:landscape:"), Object(plane, @"keyplane"), NO);
                Require(plane, @"updateToSpecifiedSize:", "v32@0:8{CGSize=dd}16");
                ((void (*)(id, SEL, CGSize))objc_msgSend)(plane, NSSelectorFromString(@"updateToSpecifiedSize:"), CGSizeMake(402,216));
                Call(plane, @"setNeedsLayout");
                Call(plane, @"layoutIfNeeded");
            }
            SetObject(plane, @"setRenderConfig:", Object(NSClassFromString(@"UIKBRenderConfig"), @"darkConfig"));
            Call(plane, @"_generateRenderingContextIfNeeded");
            Call(plane, @"_generateFactoryIfNeeded");
            id factory = Object(plane, @"factory");
            SetBool(factory, @"setPreferStringKeycapOverImage:", YES);
            for (id key in keys) {
                SetObject(key, @"setFactory:", factory);
                Call(key, @"resetRenderedKeyState");
                Call(key, @"prepareForDisplay");
                Call(key, @"setNeedsDisplay");
            }
            Call(plane, @"layoutIfNeeded");
        }
        NSMutableArray *states = [NSMutableArray array];
        for (id key in [keys subarrayWithRange:NSMakeRange(0, MIN(2, keys.count))])
            [states addObject:PaintState(key)];
        return @{@"keyplane":PaintState(plane), @"keyCount":@(keys.count), @"keys":states};
    }
    if ([action isEqual:@"data-render"] || [action isEqual:@"iphone-render"]) {
        BOOL phone = [action isEqual:@"iphone-render"];
        NSString *path = command[@"layoutData"];
        NSString *containerData = [NSHomeDirectory() stringByAppendingPathComponent:@"tmp/simulacrum-keyboard-research/"];
        BOOL installedData = [path containsString:@".simruntime/Contents/Resources/RuntimeRoot/System/Library/PrivateFrameworks/TextInputUI.framework/KBLayouts_"];
        BOOL researchCopy = [[path stringByStandardizingPath] hasPrefix:containerData] && [path.lastPathComponent hasPrefix:@"KBLayouts_"];
        if (!installedData && !researchCopy)
            @throw [NSException exceptionWithName:@"SoftwareKeyboardResearch" reason:@"Expected installed Simulator keyboard data" userInfo:nil];
        NSData *data = [NSData dataWithContentsOfFile:path];
        if (!data || data.length > 10 * 1024 * 1024)
            @throw [NSException exceptionWithName:@"SoftwareKeyboardResearch" reason:@"Missing or oversized layout data" userInfo:nil];
        id factory = Object(NSClassFromString(@"TUIKeyboardLayoutFactory"), @"sharedKeyboardFactory");
        NSString *name = phone ? @"iPhone-PortraitTruffle-QWERTY" : @"Dynamic-QWERTY-Small";
        Require(factory, @"setData:forKeyboard:", "v32@0:8@16@24");
        Require(factory, @"keyboardWithName:inCache:", "@32@0:8@16@24");
        ((void (*)(id, SEL, id, id))objc_msgSend)(factory, NSSelectorFromString(@"setData:forKeyboard:"), data, name);
        id tree = ((id (*)(id, SEL, id, id))objc_msgSend)(factory, NSSelectorFromString(@"keyboardWithName:inCache:"), name, nil);
        researchKeyboard = tree;
        NSMutableDictionary *result = [@{@"dataBytes":@(data.length), @"tree":Describe(tree)} mutableCopy];
        id decoder = Object(factory, @"overlayDecoders")[name];
        NSDictionary *offsets = Object(decoder, @"keyboardOffsets");
        result[@"nameInData"] = @(offsets[name] != nil);
        result[@"layoutCount"] = @(offsets.count);
        result[@"treeName"] = Object(tree, @"name") ?: NSNull.null;
        result[@"subtreeCount"] = @([Object(tree, @"subtrees") count]);
        if (tree) {
            Require(tree, @"type", "i16@0:8");
            result[@"treeType"] = @(((int (*)(id, SEL))objc_msgSend)(tree, NSSelectorFromString(@"type")));
        }
        if (tree) {
            id view;
            if (phone) {
                NSMutableArray *subtrees = [NSMutableArray array];
                id plane = nil;
                for (id child in Object(tree, @"subtrees")) {
                    [subtrees addObject:@{@"name":Object(child, @"name") ?: @"", @"tree":Describe(child)}];
                    if (!plane && ((int (*)(id, SEL))objc_msgSend)(child, NSSelectorFromString(@"type")) == 2) plane = child;
                }
                result[@"subtrees"] = subtrees;
                Call(plane, @"zipGeometry");
                result[@"planeKeyCount"] = @([Object(plane, @"keys") count]);
                id allocated = [NSClassFromString(@"UIKBKeyplaneView") alloc];
                Require(allocated, @"initWithFrame:keyplane:", "@56@0:8{CGRect={CGPoint=dd}{CGSize=dd}}16@48");
                view = ((id (*)(id, SEL, CGRect, id))objc_msgSend)(allocated, NSSelectorFromString(@"initWithFrame:keyplane:"), CGRectMake(0,0,402,302), plane);
            } else {
                Class cls = NSClassFromString(@"TUIKeyplaneView");
                Require(cls, @"keyplaneViewForKeyboard:size:isLandscape:", "@44@0:8@16{CGSize=dd}24B40");
                // This testing entry point takes a name, prefixes Dynamic-, then loads its tree.
                view = ((id (*)(id, SEL, id, CGSize, BOOL))objc_msgSend)(cls, NSSelectorFromString(@"keyplaneViewForKeyboard:size:isLandscape:"), @"QWERTY-Small", CGSizeMake(402, 302), NO);
            }
            result[@"keyplane"] = Describe(view);
            if (view) {
                if (researchKeyplane) Call(researchKeyplane, @"removeFromSuperview");
                researchKeyplane = view;
                id window = Object(Object(impl, @"inputDelegate"), @"window");
                Require(window, @"addSubview:", "v24@0:8@16");
                ((void (*)(id, SEL, id))objc_msgSend)(window, NSSelectorFromString(@"addSubview:"), view);
                Require(view, @"setFrame:", "v48@0:8{CGRect={CGPoint=dd}{CGSize=dd}}16");
                ((void (*)(id, SEL, CGRect))objc_msgSend)(view, NSSelectorFromString(@"setFrame:"), CGRectMake(0,538,402,302));
                Call(view, @"layoutIfNeeded");
                if (phone) {
                    SetObject(view, @"setRenderConfig:", Object(NSClassFromString(@"UIKBRenderConfig"), @"darkConfig"));
                    Call(view, @"prepareForDisplay");
                    Call(view, @"setNeedsDisplay");
                    result[@"paint"] = PaintState(view);
                }
            }
        }
        return result;
    }
    if ([action isEqual:@"render"]) {
        Override(NSClassFromString(@"UIKeyboardImpl"), @"keyboardLayoutIsInAnotherProcess", NO);
        Override(object_getClass(NSClassFromString(@"UIKeyboard")), @"usesLocalKeyboard", YES);
        Class cls = NSClassFromString(@"UIKeyboardImpl");
        NSString *name = @"layoutClassForInputMode:keyboardType:screenTraits:";
        Require(cls, name, "#40@0:8@16q24@32");
        Method method = class_getClassMethod(cls, NSSelectorFromString(name));
        if (!originalFactory) originalFactory = method_setImplementation(method,
            imp_implementationWithBlock(^Class(id target, id mode, NSInteger type, id traits) {
                return NSClassFromString(@"UIKeyboardLayoutStar");
            }));
        id automatic = Object(NSClassFromString(@"UIKeyboardAutomatic"), @"sharedInstance");
        id window = Object(Object(impl, @"inputDelegate"), @"window");
        Require(window, @"addSubview:", "v24@0:8@16");
        Require(automatic, @"setFrame:", "v48@0:8{CGRect={CGPoint=dd}{CGSize=dd}}16");
        Require(impl, @"setFrame:", "v48@0:8{CGRect={CGPoint=dd}{CGSize=dd}}16");
        ((void (*)(id, SEL, id))objc_msgSend)(window, NSSelectorFromString(@"addSubview:"), automatic);
        ((void (*)(id, SEL, CGRect))objc_msgSend)(automatic, NSSelectorFromString(@"setFrame:"), CGRectMake(0,538,402,336));
        ((void (*)(id, SEL, id))objc_msgSend)(automatic, NSSelectorFromString(@"addSubview:"), impl);
        ((void (*)(id, SEL, CGRect))objc_msgSend)(impl, NSSelectorFromString(@"setFrame:"), CGRectMake(0,0,402,336));
        Call(impl, @"updateLayout");
        Call(automatic, @"layoutIfNeeded");
    }
    if ([action isEqual:@"policy"]) {
        Override(object_getClass(NSClassFromString(@"UIKeyboardVisualModeManager")), @"softwareKeyboardAllowedForActiveKeyboardSceneDelegate", YES);
        Override(NSClassFromString(@"UIKeyboardSceneDelegate"), @"isKeyboardOnEmbeddedScreen", YES);
        Override(NSClassFromString(@"UIKeyboardImpl"), @"isInHardwareKeyboardMode", NO);
        Override(NSClassFromString(@"UIKeyboardImpl"), @"hardwareKeyboardAttached", NO);
    }
    if ([action isEqual:@"show"] || [action isEqual:@"policy"]) {
        SetBool(impl, @"setInHardwareKeyboardMode:", NO);
        SetBool(impl, @"_setShouldSuppressSoftwareKeyboard:", NO);
        Call(impl, @"showKeyboardWithoutSuppressionPolicy");
        Call(scene, @"createAutomaticKeyboardIfNeeded");
        SetBool(scene, @"forceOrderInAutomaticAnimated:", NO);
    }
    if ([action isEqual:@"restore"]) {
        if (originalFactory) {
            Method method = class_getClassMethod(NSClassFromString(@"UIKeyboardImpl"), NSSelectorFromString(@"layoutClassForInputMode:keyboardType:screenTraits:"));
            imp_removeBlock(method_setImplementation(method, originalFactory));
            originalFactory = NULL;
        }
        for (NSDictionary *row in hooks) {
            Method method = class_getInstanceMethod(row[@"class"], NSSelectorFromString(row[@"name"]));
            IMP replacement = method_setImplementation(method, [row[@"original"] pointerValue]);
            imp_removeBlock(replacement);
        }
        [hooks removeAllObjects];
        SetBool(impl, @"setInHardwareKeyboardMode:", YES);
    }
    NSMutableDictionary *result = [@{@"impl":Describe(impl), @"manager":Describe(manager),
        @"automatic":Describe(Object(NSClassFromString(@"UIKeyboardAutomatic"), @"activeInstance")),
        @"scene":Describe(scene), @"visualPolicy":Describe(NSClassFromString(@"UIKeyboardVisualModeManager")),
        @"remoteState":Describe(Object(Object(manager, @"remoteTextInputPartner"), @"rtiInputSourceState")),
        @"localState":Describe(Object(manager, @"keyboardState")), @"hookCount":@(hooks.count)} mutableCopy];
    NSMutableArray *classes = [NSMutableArray array];
    unsigned count; Class *list = objc_copyClassList(&count);
    for (unsigned i=0;i<count;i++) {
        NSString *name = NSStringFromClass(list[i]);
        if ([name hasPrefix:@"TUI"] && ([name containsString:@"Keyplane"] || [name containsString:@"Keyboard"]))
            [classes addObject:name];
    }
    free(list); result[@"renderClasses"] = classes;
    return result;
}
