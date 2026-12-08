#import <AppKit/AppKit.h>
#import <objc/message.h>
#import <objc/runtime.h>
#import <dlfcn.h>

typedef struct { double top, leading, bottom, trailing; } ResearchInsets;
typedef struct { __unsafe_unretained id view; double height; } ResearchContext;
static ResearchInsets __attribute__((swiftcall)) ContainerInsets(__attribute__((swift_context)) ResearchContext *context) {
    return ((ResearchInsets (*)(id, SEL))objc_msgSend)(context->view, NSSelectorFromString(@"safeAreaInsets"));
}
static double __attribute__((swiftcall)) KeyboardHeight(__attribute__((swift_context)) ResearchContext *context) { return context->height; }
typedef void __attribute__((swiftcall)) (*UpdateSafeArea)(void *, void *, void *, void *, __attribute__((swift_context)) void *);
static void HostingBase(id view, CGFloat height, NSMutableArray *rows) {
    Ivar ivar = class_getInstanceVariable([view class], "_base");
    if (ivar && [NSStringFromClass([view class]) containsString:@"_UIHostingView"]) {
        id base = object_getIvar(view, ivar);
        UpdateSafeArea update = (UpdateSafeArea)dlsym(RTLD_DEFAULT, "$s5UIKit17UIHostingViewBaseC15_updateSafeArea9container14keyboardHeighty7SwiftUI10EdgeInsetsVyXE_12CoreGraphics7CGFloatVyXEtF");
        [rows addObject:@{@"base": base ? NSStringFromClass([base class]) : @"nil", @"symbol": @(update != NULL)}];
        if (base && update) {
            ResearchContext context = {view, height};
            update((void *)ContainerInsets, &context, (void *)KeyboardHeight, &context, (__bridge void *)base);
            ((void (*)(id, SEL))objc_msgSend)(view, NSSelectorFromString(@"setNeedsLayout"));
            ((void (*)(id, SEL))objc_msgSend)(view, NSSelectorFromString(@"layoutIfNeeded"));
        }
    }
    for (id child in ((id (*)(id, SEL))objc_msgSend)(view, NSSelectorFromString(@"subviews"))) HostingBase(child, height, rows);
}

static id Object(id target, NSString *name) {
    SEL selector = NSSelectorFromString(name);
    return [target respondsToSelector:selector] ? ((id (*)(id, SEL))objc_msgSend)(target, selector) : nil;
}
static CGRect KeyboardRect(id target, NSString *name) {
    return ((CGRect (*)(id, SEL))objc_msgSend)(target, NSSelectorFromString(name));
}
static id First(id view) {
    if (((BOOL (*)(id, SEL))objc_msgSend)(view, NSSelectorFromString(@"isFirstResponder"))) return view;
    for (id child in Object(view, @"subviews")) { id match = First(child); if (match) return match; }
    return nil;
}
static void Require(id object, NSString *name, NSString *type) {
    Method method = class_getInstanceMethod([object class], NSSelectorFromString(name));
    if (!method || ![type isEqual:@(method_getTypeEncoding(method))])
        @throw [NSException exceptionWithName:@"KeyboardResearchInterface" reason:name userInfo:nil];
}
static void HostingNotification(id view, NSNotification *notification, NSMutableArray *called) {
    NSString *name = [notification.name isEqual:@"UIKeyboardWillShowNotification"] ? @"legacyKeyboardWillShowWithNotification:" : @"legacyKeyboardFrameWillChangeWithNotification:";
    if ([view respondsToSelector:NSSelectorFromString(name)]) {
        Require(view, name, @"v24@0:8@16");
        ((void (*)(id, SEL, id))objc_msgSend)(view, NSSelectorFromString(name), notification);
        [called addObject:NSStringFromClass([view class])];
    }
    for (id child in Object(view, @"subviews")) HostingNotification(child, notification, called);
}
NSDictionary *KeyboardResearchCommand(NSDictionary *command) {
    NSMutableArray *rows = [NSMutableArray array];
    id app = Object(NSClassFromString(@"UIApplication"), @"sharedApplication");
    for (id scene in Object(app, @"connectedScenes")) for (id window in Object(scene, @"windows")) {
        id field = First(window);
        if (!field) continue;
        id controller = Object(field, @"_rootInputWindowController");
        id guide = Object(window, @"_primaryKeyboardTrackingGuide");
        NSMutableDictionary *row = [@{@"window": NSStringFromClass([window class]),
            @"controller": controller ? NSStringFromClass([controller class]) : @"nil",
            @"guide": guide ? NSStringFromClass([guide class]) : @"nil",
            @"guideFrameBefore": guide ? NSStringFromRect(KeyboardRect(guide, @"layoutFrame")) : @"nil"} mutableCopy];
        if ([command[@"keyboardAction"] isEqual:@"controller-frame"]) {
            NSString *name = @"updateKeyboardLayoutGuideWithFrame:layoutViews:";
            Require(controller, name, @"v52@0:8{CGRect={CGPoint=dd}{CGSize=dd}}16B48");
            CGRect bounds = KeyboardRect(window, @"bounds");
            CGFloat height = [command[@"height"] doubleValue];
            ((void (*)(id, SEL, CGRect, BOOL))objc_msgSend)(controller, NSSelectorFromString(name),
                CGRectMake(0, bounds.size.height - height, bounds.size.width, height), YES);
        }
        if ([command[@"keyboardAction"] isEqual:@"window-guide"]) {
            CGRect bounds = KeyboardRect(window, @"bounds");
            Require(guide, @"_changeSizingConstants:force:", @"B36@0:8{CGSize=dd}16B32");
            Require(guide, @"_changeOffsetConstants:force:", @"B36@0:8{UIOffset=dd}16B32");
            row[@"sized"] = @(((BOOL (*)(id, SEL, CGSize, BOOL))objc_msgSend)(guide, NSSelectorFromString(@"_changeSizingConstants:force:"), CGSizeMake(bounds.size.width, [command[@"height"] doubleValue]), YES));
            ((BOOL (*)(id, SEL, CGSize, BOOL))objc_msgSend)(guide, NSSelectorFromString(@"_changeOffsetConstants:force:"), CGSizeZero, YES);
            ((void (*)(id, SEL))objc_msgSend)(window, NSSelectorFromString(@"layoutIfNeeded"));
        }
        if ([command[@"keyboardAction"] isEqual:@"guide-constraints"]) {
            CGRect bounds = KeyboardRect(window, @"bounds");
            for (id constraint in Object(guide, @"_systemConstraints")) {
                NSString *identifier = Object(constraint, @"identifier");
                if ([identifier isEqual:@"UIKeyboardLayoutGuide-height"] || [identifier isEqual:@"UIKeyboardLayoutGuide-width"])
                    ((void (*)(id, SEL, CGFloat))objc_msgSend)(constraint, NSSelectorFromString(@"setConstant:"),
                        [identifier hasSuffix:@"height"] ? [command[@"height"] doubleValue] : bounds.size.width);
            }
            ((void (*)(id, SEL))objc_msgSend)(window, NSSelectorFromString(@"layoutIfNeeded"));
        }
        if ([command[@"keyboardAction"] isEqual:@"hosting-notification"]) {
            CGRect bounds = KeyboardRect(window, @"bounds");
            CGFloat height = [command[@"height"] doubleValue];
            CGRect frame = CGRectMake(0, bounds.size.height-height, bounds.size.width, height);
            NSDictionary *info = @{@"UIKeyboardFrameEndUserInfoKey": [NSValue valueWithRect:frame],
                @"UIKeyboardFrameBeginUserInfoKey": [NSValue valueWithRect:CGRectMake(0,bounds.size.height,bounds.size.width,0)],
                @"UIKeyboardAnimationDurationUserInfoKey": @0, @"UIKeyboardAnimationCurveUserInfoKey": @0,
                @"UIKeyboardIsLocalUserInfoKey": @YES};
            NSMutableArray *called = [NSMutableArray array];
            HostingNotification(window, [NSNotification notificationWithName:[command[@"show"] boolValue] ? @"UIKeyboardWillShowNotification" : @"UIKeyboardWillChangeFrameNotification" object:nil userInfo:info], called);
            row[@"hostingCalls"] = called;
        }
        if ([command[@"keyboardAction"] isEqual:@"hosting-base"]) {
            NSMutableArray *calls = [NSMutableArray array];
            HostingBase(window, [command[@"height"] doubleValue], calls);
            row[@"hostingCalls"] = calls;
        }
        row[@"guideFrameAfter"] = guide ? NSStringFromRect(KeyboardRect(guide, @"layoutFrame")) : @"nil";
        if (guide) {
            row[@"constraints"] = [Object(guide, @"_systemConstraints") description] ?: @"nil";
            row[@"windowConstraints"] = [Object(window, @"constraints") description] ?: @"nil";
        }
        [rows addObject:row];
    }
    return @{@"windows": rows};
}
