// Asks a build of UIKit about its own classes: which methods a class implements, and what the getters of a
// bare instance answer. One process, no app, no window and no Simulator.
//
// For the iPhone's UIKit, the one in the Simulator runtime (ask_uikit.py sets the environment it needs):
//   /usr/bin/xcrun --sdk iphonesimulator clang -target arm64-apple-ios17.0-simulator -fobjc-arc -framework Foundation uikitask.m -o uikitask-ios
// For the Mac's UIKit, the one a preview runs on:
//   /usr/bin/xcrun clang -target arm64-apple-ios17.0-macabi -fobjc-arc -framework Foundation uikitask.m -o uikitask-mac
//
//   uikitask methods CLASS …          one line of JSON per class: superclass, own methods with their types
//   uikitask values CLASS [SKIP …]    one line per getter of [[CLASS alloc] init], up the class chain
//   uikitask alert [SKIP …]           the same for the style object of a real alert with a title, a message and
//                                     two actions, then the size the alert wants and its views
//   uikitask wait CLASS …             prints where each class's methods are, then sleeps (for a debugger)
//   uikitask classes [IMAGE …]        every class of UIKitCore, or of the images named (SystemStatusUI), with its
//                                     own methods, one line each
// UIKITASK_PROFILE=FILE applies a profile first (StyleAnswers.h), to check that the Mac's UIKit then answers alike.
// UIKITASK_LOAD=NAME,NAME loads more frameworks first, for classes that UIKit does not bring along: a name among
// the private or the public frameworks, or a path.
#import <Foundation/Foundation.h>
#import <objc/runtime.h>
#import <objc/message.h>
#import <dlfcn.h>
#include "StyleAnswers.h"

typedef struct { double a, b; } Two;
typedef struct { double a, b, c, d; } Four;

static void Line(NSDictionary *record) {
    NSData *data = [NSJSONSerialization dataWithJSONObject:record options:NSJSONWritingSortedKeys error:nil];
    fwrite(data.bytes, 1, data.length, stdout);
    fputc('\n', stdout);
    fflush(stdout);
}

static NSDictionary *OwnMethods(Class cls) {
    NSMutableDictionary *found = [NSMutableDictionary dictionary];
    unsigned int count = 0;
    Method *list = class_copyMethodList(cls, &count);
    for (unsigned int i = 0; i < count; i++)
        found[NSStringFromSelector(method_getName(list[i]))] = @(method_getTypeEncoding(list[i]) ?: "");
    free(list);
    return found;
}

static NSString *Implementor(Class cls, SEL selector) {
    // The most derived class in the chain whose own method list has the selector.
    for (Class at = cls; at; at = class_getSuperclass(at)) {
        unsigned int count = 0;
        Method *list = class_copyMethodList(at, &count);
        BOOL here = NO;
        for (unsigned int i = 0; i < count && !here; i++) here = method_getName(list[i]) == selector;
        free(list);
        if (here) return NSStringFromClass(at);
    }
    return @"-";
}

static id PhoneTraits(void) {
    // Phone idiom, scale 3, light, compact by regular, the default text size.
    Class traits = NSClassFromString(@"UITraitCollection");
    NSMutableArray *parts = [NSMutableArray array];
    id (*integer)(id, SEL, NSInteger) = (void *)objc_msgSend;
    [parts addObject:integer(traits, NSSelectorFromString(@"traitCollectionWithUserInterfaceIdiom:"), 0)];
    [parts addObject:integer(traits, NSSelectorFromString(@"traitCollectionWithUserInterfaceStyle:"), 1)];
    [parts addObject:integer(traits, NSSelectorFromString(@"traitCollectionWithHorizontalSizeClass:"), 1)];
    [parts addObject:integer(traits, NSSelectorFromString(@"traitCollectionWithVerticalSizeClass:"), 2)];
    [parts addObject:((id (*)(id, SEL, double))objc_msgSend)(traits, NSSelectorFromString(@"traitCollectionWithDisplayScale:"), 3)];
    [parts addObject:((id (*)(id, SEL, id))objc_msgSend)(traits, NSSelectorFromString(@"traitCollectionWithPreferredContentSizeCategory:"), @"UICTContentSizeCategoryL")];
    return ((id (*)(id, SEL, id))objc_msgSend)(traits, NSSelectorFromString(@"traitCollectionWithTraitsFromCollections:"), parts);
}

static id Font(id font) {
    // A font as something that can be made again elsewhere: its text style, and the traits it has beyond that style's own.
    id descriptor = ((id (*)(id, SEL))objc_msgSend)(font, NSSelectorFromString(@"fontDescriptor"));
    NSDictionary *attributes = ((id (*)(id, SEL))objc_msgSend)(descriptor, NSSelectorFromString(@"fontAttributes"));
    NSString *usage = attributes[@"NSCTFontUIUsageAttribute"];
    uint32_t traits = ((uint32_t (*)(id, SEL))objc_msgSend)(descriptor, NSSelectorFromString(@"symbolicTraits"));
    NSDictionary *traitValues = ((id (*)(id, SEL, id))objc_msgSend)(descriptor, NSSelectorFromString(@"objectForKey:"), @"NSCTFontTraitsAttribute");
    NSMutableDictionary *record = [@{@"name": ((id (*)(id, SEL))objc_msgSend)(font, NSSelectorFromString(@"fontName")) ?: @"?",
                                     @"weight": @(round([traitValues[@"NSCTFontWeightTrait"] doubleValue] * 100) / 100),
                                     @"size": @(((double (*)(id, SEL))objc_msgSend)(font, NSSelectorFromString(@"pointSize"))),
                                     @"traits": @(traits & 0xffff)} mutableCopy];
    if ([usage hasPrefix:@"UICTFontTextStyle"]) {
        id plain = ((id (*)(id, SEL, id, id))objc_msgSend)(NSClassFromString(@"UIFont"), NSSelectorFromString(@"preferredFontForTextStyle:compatibleWithTraitCollection:"), usage, PhoneTraits());
        id plainDescriptor = ((id (*)(id, SEL))objc_msgSend)(plain, NSSelectorFromString(@"fontDescriptor"));
        uint32_t own = ((uint32_t (*)(id, SEL))objc_msgSend)(plainDescriptor, NSSelectorFromString(@"symbolicTraits"));
        record[@"style"] = usage;
        record[@"extraTraits"] = @((traits & ~own) & 0xffff);
    } else if (usage) record[@"usage"] = usage;
    return @{@"font": record};
}

static id Value(id object, SEL selector, const char *type) {
    while (strchr("rnNoORV", type[0]) && type[0]) type++;
    switch (type[0]) {
        case 'B': case 'c': return ((BOOL (*)(id, SEL))objc_msgSend)(object, selector) ? @YES : @NO;
        case 'q': case 'l': return @(((long long (*)(id, SEL))objc_msgSend)(object, selector));
        case 'Q': case 'L': return @(((unsigned long long (*)(id, SEL))objc_msgSend)(object, selector));
        case 'i': case 's': return @(((int (*)(id, SEL))objc_msgSend)(object, selector));
        case 'I': case 'S': return @(((unsigned int (*)(id, SEL))objc_msgSend)(object, selector));
        case 'd': { double v = ((double (*)(id, SEL))objc_msgSend)(object, selector); return isfinite(v) ? @(v) : [NSString stringWithFormat:@"%f", v]; }
        case 'f': { float v = ((float (*)(id, SEL))objc_msgSend)(object, selector); return isfinite(v) ? @(v) : [NSString stringWithFormat:@"%f", v]; }
        case '#': { Class v = ((Class (*)(id, SEL))objc_msgSend)(object, selector); return v ? NSStringFromClass(v) : @"Nil"; }
        case '@': {
            id v = ((id (*)(id, SEL))objc_msgSend)(object, selector);
            if (!v) return NSNull.null;
            if ([v isKindOfClass:NSClassFromString(@"UIFont")]) return Font(v);
            return [NSString stringWithFormat:@"%@ %@", NSStringFromClass([v class]), [v description]];
        }
        case '{': {
            if (!strncmp(type, "{CGSize=", 8) || !strncmp(type, "{CGPoint=", 9) || !strncmp(type, "{UIOffset=", 10)) {
                Two v = ((Two (*)(id, SEL))objc_msgSend)(object, selector);
                return @[@(v.a), @(v.b)];
            }
            if (!strncmp(type, "{UIEdgeInsets=", 14) || !strncmp(type, "{NSDirectionalEdgeInsets=", 25) || !strncmp(type, "{CGRect=", 8)) {
                Four v = ((Four (*)(id, SEL))objc_msgSend)(object, selector);
                return @[@(v.a), @(v.b), @(v.c), @(v.d)];
            }
        }
    }
    return nil;
}

static void Ask(id object, NSSet *skip) {
    // Plain values first, objects after them, and whatever makes a view last: a view may want a screen.
    Class cls = [object class];
    NSMutableArray<NSArray *> *getters = [NSMutableArray array];
    NSMutableSet *seen = [NSMutableSet set];
    for (Class at = cls; at && at != NSObject.class; at = class_getSuperclass(at)) {
        unsigned int count = 0;
        Method *list = class_copyMethodList(at, &count);
        for (unsigned int i = 0; i < count; i++) {
            NSString *name = NSStringFromSelector(method_getName(list[i]));
            const char *type = method_getTypeEncoding(list[i]);
            if ([seen containsObject:name] || [skip containsObject:name] || method_getNumberOfArguments(list[i]) != 2 || !type || type[0] == 'v') continue;
            if ([name hasPrefix:@"new"] || [name hasPrefix:@"_new"] || [name hasPrefix:@"set"] || [name hasPrefix:@"_set"]) continue;
            [seen addObject:name];
            NSInteger rank = type[0] != '@' ? 0 : [name.lowercaseString containsString:@"view"] ? 2 : 1;
            [getters addObject:@[@(rank), name, @(type)]];
        }
        free(list);
    }
    [getters sortUsingComparator:^NSComparisonResult(NSArray *a, NSArray *b) {
        NSComparisonResult order = [a[0] compare:b[0]];
        return order ?: [a[1] compare:b[1]];
    }];
    for (NSArray *getter in getters) {
        SEL selector = NSSelectorFromString(getter[1]);
        Line(@{@"calling": getter[1]});
        id value = nil;
        @try { value = Value(object, selector, [getter[2] UTF8String]); }
        @catch (NSException *exception) { value = [@"raised " stringByAppendingString:exception.reason ?: exception.name]; }
        Line(@{@"selector": getter[1], @"from": Implementor(cls, selector), @"type": getter[2], @"value": value ?: @"not read"});
    }
}

static void Views(id view, int depth) {
    Four frame = ((Four (*)(id, SEL))objc_msgSend)(view, NSSelectorFromString(@"frame"));
    id layer = ((id (*)(id, SEL))objc_msgSend)(view, NSSelectorFromString(@"layer"));
    double radius = ((double (*)(id, SEL))objc_msgSend)(layer, NSSelectorFromString(@"cornerRadius"));
    NSMutableDictionary *record = [@{@"view": NSStringFromClass([view class]), @"depth": @(depth), @"frame": @[@(frame.a), @(frame.b), @(frame.c), @(frame.d)], @"radius": @(radius)} mutableCopy];
    if ([view respondsToSelector:NSSelectorFromString(@"font")]) record[@"font"] = [((id (*)(id, SEL))objc_msgSend)(view, NSSelectorFromString(@"font")) description] ?: @"nil";
    for (NSString *name in @[@"textColor", @"currentTextColor", @"backgroundColor"]) {
        // A colour as set, and as it comes out under the view's own traits.
        if (![view respondsToSelector:NSSelectorFromString(name)]) continue;
        id color = ((id (*)(id, SEL))objc_msgSend)(view, NSSelectorFromString(name));
        if (!color) continue;
        id traits = ((id (*)(id, SEL))objc_msgSend)(view, NSSelectorFromString(@"traitCollection"));
        id resolved = ((id (*)(id, SEL, id))objc_msgSend)(color, NSSelectorFromString(@"resolvedColorWithTraitCollection:"), traits);
        record[name] = [NSString stringWithFormat:@"%@ -> %@", [color description], [resolved description]];
    }
    if ([view respondsToSelector:NSSelectorFromString(@"text")]) record[@"text"] = ((id (*)(id, SEL))objc_msgSend)(view, NSSelectorFromString(@"text")) ?: @"";
    Line(record);
    for (id child in ((NSArray *(*)(id, SEL))objc_msgSend)(view, NSSelectorFromString(@"subviews"))) Views(child, depth + 1);
}

static void LoadMore(void) {
    const char *more = getenv("UIKITASK_LOAD");
    for (NSString *name in more ? [@(more) componentsSeparatedByString:@","] : @[]) {
        if (!name.length) continue;
        NSArray *paths = [name hasPrefix:@"/"] ? @[name] : @[[NSString stringWithFormat:@"/System/Library/PrivateFrameworks/%@.framework/%@", name, name],
                                                             [NSString stringWithFormat:@"/System/Library/Frameworks/%@.framework/%@", name, name]];
        void *handle = NULL;
        for (NSString *path in paths) if ((handle = dlopen(path.fileSystemRepresentation, RTLD_NOW))) break;
        if (!handle) Line(@{@"notLoaded": name, @"why": @(dlerror() ?: "?")});
    }
}

static NSMutableSet *Skipped(int argc, char **argv, int from) {
    NSMutableSet *skip = [NSMutableSet setWithArray:@[@"init", @"copy", @"mutableCopy", @"dealloc", @"retain", @"release", @"autorelease",
                                                       @"self", @"class", @"superclass", @"hash", @"description", @"debugDescription",
                                                       @".cxx_destruct", @"zone", @"retainCount"]];
    for (int i = from; i < argc; i++) [skip addObject:@(argv[i])];
    return skip;
}

int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc < 2 || (argc < 3 && strcmp(argv[1], "alert") && strcmp(argv[1], "classes"))) { fprintf(stderr, "usage: uikitask methods|values|wait CLASS … | alert\n"); return 2; }
        // The same path works for both: the Simulator runtime's root, or the Mac's /System/iOSSupport.
        void *uikit = dlopen("/System/Library/PrivateFrameworks/UIKitCore.framework/UIKitCore", RTLD_NOW);
        if (!uikit) uikit = dlopen("/System/iOSSupport/System/Library/PrivateFrameworks/UIKitCore.framework/UIKitCore", RTLD_NOW);
        if (!uikit) { fprintf(stderr, "UIKitCore did not load: %s\n", dlerror()); return 1; }
        NSBundle *bundle = [NSBundle bundleForClass:NSClassFromString(@"UIView")];
        Line(@{@"uikit": bundle.infoDictionary[@"CFBundleVersion"] ?: @"?", @"path": bundle.bundlePath ?: @"?",
               @"system": NSProcessInfo.processInfo.operatingSystemVersionString});
        LoadMore();
        const char *profilePath = getenv("UIKITASK_PROFILE");
        if (profilePath) {
            NSData *data = [NSData dataWithContentsOfFile:@(profilePath)];
            NSDictionary *profile = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
            Line(@{@"profile": profile ? StyleProfileApply(profile) : @[@"not readable"]});
        }
        NSString *mode = @(argv[1]);
        if ([mode isEqual:@"classes"]) {
            // Every class of UIKitCore, or of the images named: its superclass, the methods it implements itself
            // ("k": its class methods), and which of those override one.
            NSMutableSet *images = [NSMutableSet setWithObject:@"UIKitCore"];
            if (argc > 2) [images removeAllObjects];
            for (int i = 2; i < argc; i++) [images addObject:@(argv[i])];
            unsigned int count = 0;
            Class *all = objc_copyClassList(&count);
            for (unsigned int i = 0; i < count; i++) {
                const char *image = class_getImageName(all[i]);
                if (!image || ![images containsObject:[@(image) lastPathComponent]]) continue;
                NSDictionary *own = OwnMethods(all[i]);
                NSMutableArray *overrides = [NSMutableArray array];
                for (NSString *name in own) if (class_getInstanceMethod(class_getSuperclass(all[i]), NSSelectorFromString(name))) [overrides addObject:name];
                Line(@{@"c": @(class_getName(all[i])), @"s": @(class_getName(class_getSuperclass(all[i])) ?: "-"),
                       @"m": [own.allKeys componentsJoinedByString:@" "], @"o": [overrides componentsJoinedByString:@" "],
                       @"k": [OwnMethods(object_getClass(all[i])).allKeys componentsJoinedByString:@" "]});
            }
            free(all);
            Line(@{@"done": @YES});
            return 0;
        }
        if ([mode isEqual:@"methods"] || [mode isEqual:@"wait"]) {
            for (int i = 2; i < argc; i++) {
                Class cls = NSClassFromString(@(argv[i]));
                if (!cls) { Line(@{@"class": @(argv[i]), @"missing": @YES}); continue; }
                if ([mode isEqual:@"methods"]) {
                    // "overrides": the own methods that a superclass has as well.
                    NSDictionary *own = OwnMethods(cls);
                    NSMutableArray *overrides = [NSMutableArray array];
                    for (NSString *name in own) if (class_getInstanceMethod(class_getSuperclass(cls), NSSelectorFromString(name))) [overrides addObject:name];
                    Line(@{@"class": @(argv[i]), @"super": NSStringFromClass(class_getSuperclass(cls)) ?: @"-",
                           @"instance": own, @"classMethods": OwnMethods(object_getClass(cls)), @"overrides": overrides});
                    continue;
                }
                // For a debugger: the address of each method, so that it can be disassembled without symbols.
                NSMutableDictionary *where = [NSMutableDictionary dictionary];
                for (int meta = 0; meta < 2; meta++) {
                    unsigned int count = 0;
                    Method *list = class_copyMethodList(meta ? object_getClass(cls) : cls, &count);
                    for (unsigned int j = 0; j < count; j++)
                        where[[NSString stringWithFormat:@"%c%@", meta ? '+' : '-', NSStringFromSelector(method_getName(list[j]))]] =
                            [NSString stringWithFormat:@"%p", (void *)method_getImplementation(list[j])];
                    free(list);
                }
                Line(@{@"class": @(argv[i]), @"where": where});
            }
            if ([mode isEqual:@"wait"]) { Line(@{@"waiting": @(getpid())}); sleep(900); }
            return 0;
        }
        if ([mode isEqual:@"alert"]) {
            // A real alert, as far as it gets without an app: UIKit makes the controller, its view and the style object.
            id (*make)(id, SEL, id, id, NSInteger) = (void *)objc_msgSend;
            id alert = make(NSClassFromString(@"UIAlertController"), NSSelectorFromString(@"alertControllerWithTitle:message:preferredStyle:"),
                            @"Standard alert", @"A system message with two actions.", 1);
            id (*action)(id, SEL, id, NSInteger, id) = (void *)objc_msgSend;
            SEL actionWith = NSSelectorFromString(@"actionWithTitle:style:handler:"), add = NSSelectorFromString(@"addAction:");
            ((void (*)(id, SEL, id))objc_msgSend)(alert, add, action(NSClassFromString(@"UIAlertAction"), actionWith, @"Cancel", 1, nil));
            ((void (*)(id, SEL, id))objc_msgSend)(alert, add, action(NSClassFromString(@"UIAlertAction"), actionWith, @"Delete", 2, nil));
            Line(@{@"step": @"controller made"});
            ((void (*)(id, SEL, NSInteger))objc_msgSend)(alert, NSSelectorFromString(@"setOverrideUserInterfaceStyle:"), 1);
            id view = ((id (*)(id, SEL))objc_msgSend)(alert, NSSelectorFromString(@"view"));
            Line(@{@"step": @"view loaded", @"view": NSStringFromClass([view class])});
            id style = ((id (*)(id, SEL))objc_msgSend)(alert, NSSelectorFromString(@"_visualStyle"));
            Line(@{@"step": @"style", @"style": style ? NSStringFromClass([style class]) : @"nil"});
            if (style) Ask(style, Skipped(argc, argv, 2));
            Line(@{@"step": @"asked"});
            Two size = ((Two (*)(id, SEL, Two))objc_msgSend)(view, NSSelectorFromString(@"systemLayoutSizeFittingSize:"), (Two){0, 0});
            Line(@{@"step": @"fitting size", @"size": @[@(size.a), @(size.b)]});
            ((void (*)(id, SEL, Four))objc_msgSend)(view, NSSelectorFromString(@"setFrame:"), (Four){0, 0, size.a, size.b});
            ((void (*)(id, SEL))objc_msgSend)(view, NSSelectorFromString(@"layoutIfNeeded"));
            Views(view, 0);
            Line(@{@"done": @YES});
            return 0;
        }
        Class cls = NSClassFromString(@(argv[2]));
        if (!cls) { Line(@{@"class": @(argv[2]), @"missing": @YES}); return 1; }
        NSMutableSet *skip = Skipped(argc, argv, 3);
        id object = [[cls alloc] init];
        SEL setTraits = NSSelectorFromString(@"setTraitCollection:");
        if ([object respondsToSelector:setTraits]) ((void (*)(id, SEL, id))objc_msgSend)(object, setTraits, PhoneTraits());
        Ask(object, skip);
        Line(@{@"done": @YES});
    }
    return 0;
}
