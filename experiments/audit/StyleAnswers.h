// Gives the Mac's UIKit the iPhone's answers from a profile that ask_uikit.py wrote. Used by the research
// driver (AuditResearch.m, AUDIT_FIX=styleprofile) and by uikitask.m, which checks a profile with it.
//
// A profile has three parts, each optional:
//   answers  {"Class": {"getter": value}}   the getter answers the value: a number, null, two or four numbers
//                                           for a size or insets, or {"font": {"style": …}}
//   removed  {"Class": ["selector"]}        an override that only the Mac's build has; the superclass's method runs
//   classes  {"MacOnlyClass": "Class"}      where the action style factory hands out the first, it hands out the second
#import <Foundation/Foundation.h>
#import <objc/runtime.h>
#import <objc/message.h>

typedef struct { double a, b; } StyleTwo;
typedef struct { double a, b, c, d; } StyleFour;

static id StyleFont(NSDictionary *font, id traits) {
    Class fonts = NSClassFromString(@"UIFont");
    id made = ((id (*)(id, SEL, id, id))objc_msgSend)(fonts, NSSelectorFromString(@"preferredFontForTextStyle:compatibleWithTraitCollection:"), font[@"style"], traits);
    uint32_t extra = [font[@"extraTraits"] unsignedIntValue];
    if (!extra || !made) return made;
    id descriptor = ((id (*)(id, SEL))objc_msgSend)(made, NSSelectorFromString(@"fontDescriptor"));
    uint32_t own = ((uint32_t (*)(id, SEL))objc_msgSend)(descriptor, NSSelectorFromString(@"symbolicTraits"));
    id changed = ((id (*)(id, SEL, uint32_t))objc_msgSend)(descriptor, NSSelectorFromString(@"fontDescriptorWithSymbolicTraits:"), own | extra);
    return changed ? ((id (*)(id, SEL, id, double))objc_msgSend)(fonts, NSSelectorFromString(@"fontWithDescriptor:size:"), changed, 0.0) : made;
}

// One getter of a class answers the profile's value. The class gets the method even if only a superclass had it.
static NSString *StyleAnswer(Class cls, NSString *name, id value) {
    SEL selector = NSSelectorFromString(name);
    Method method = cls ? class_getInstanceMethod(cls, selector) : NULL;
    NSString *what = [NSString stringWithFormat:@"%@ %@", cls ? NSStringFromClass(cls) : @"(no class)", name];
    if (!method || method_getNumberOfArguments(method) != 2) return [what stringByAppendingString:@": no such getter"];
    const char *types = method_getTypeEncoding(method);
    BOOL number = [value isKindOfClass:NSNumber.class];
    IMP imp = NULL;
    if (types[0] == 'd' && number) { double v = [value doubleValue]; imp = imp_implementationWithBlock(^double(id style) { return v; }); }
    else if (strchr("qQ", types[0]) && number) { NSInteger v = [value integerValue]; imp = imp_implementationWithBlock(^NSInteger(id style) { return v; }); }
    else if (strchr("Bc", types[0]) && number) { BOOL v = [value boolValue]; imp = imp_implementationWithBlock(^BOOL(id style) { return v; }); }
    else if (types[0] == '@' && value == NSNull.null) imp = imp_implementationWithBlock(^id(id style) { return nil; });
    else if (types[0] == '@' && [value isKindOfClass:NSDictionary.class] && [value[@"font"][@"style"] isKindOfClass:NSString.class]) {
        NSDictionary *font = value[@"font"];
        SEL traitCollection = NSSelectorFromString(@"traitCollection");
        imp = imp_implementationWithBlock(^id(id style) {
            return StyleFont(font, [style respondsToSelector:traitCollection] ? ((id (*)(id, SEL))objc_msgSend)(style, traitCollection) : nil);
        });
    }
    else if (types[0] == '{' && [value isKindOfClass:NSArray.class]) {
        // Four doubles (insets, a rectangle) or two (a size, a point, an offset).
        NSArray<NSNumber *> *parts = value;
        BOOL four = !strncmp(types, "{UIEdgeInsets=", 14) || !strncmp(types, "{NSDirectionalEdgeInsets=", 25) || !strncmp(types, "{CGRect=", 8);
        BOOL two = !strncmp(types, "{CGSize=", 8) || !strncmp(types, "{CGPoint=", 9) || !strncmp(types, "{UIOffset=", 10);
        if (four && parts.count == 4) {
            StyleFour v = {parts[0].doubleValue, parts[1].doubleValue, parts[2].doubleValue, parts[3].doubleValue};
            imp = imp_implementationWithBlock(^StyleFour(id style) { return v; });
        } else if (two && parts.count == 2) {
            StyleTwo v = {parts[0].doubleValue, parts[1].doubleValue};
            imp = imp_implementationWithBlock(^StyleTwo(id style) { return v; });
        }
    }
    if (!imp) return [what stringByAppendingFormat:@": a %s from %@ is not handled", types, [value class]];
    class_replaceMethod(cls, selector, imp, types);
    return [what stringByAppendingString:@": the profile's answer"];
}

// An override that only the Mac's build of a class has: the superclass's method, which both builds share, runs instead.
static NSString *StyleRemoveOverride(Class cls, NSString *name) {
    SEL selector = NSSelectorFromString(name);
    Method own = NULL;
    unsigned int count = 0;
    Method *list = cls ? class_copyMethodList(cls, &count) : NULL;
    for (unsigned int i = 0; i < count; i++) if (method_getName(list[i]) == selector) own = list[i];
    free(list);
    Method inherited = cls ? class_getInstanceMethod(class_getSuperclass(cls), selector) : NULL;
    if (own && inherited) method_setImplementation(own, method_getImplementation(inherited));
    return [NSString stringWithFormat:@"%@ %@: %@", cls ? NSStringFromClass(cls) : @"(no class)", name, own && inherited ? @"the superclass's method runs" : @"not removed"];
}

// Applies a whole profile and returns one line per thing done or not done.
static NSArray<NSString *> *StyleProfileApply(NSDictionary *profile) {
    NSMutableArray *notes = [NSMutableArray array];
    for (NSString *className in profile[@"removed"])
        for (NSString *name in profile[@"removed"][className]) [notes addObject:StyleRemoveOverride(NSClassFromString(className), name)];
    for (NSString *className in profile[@"answers"]) {
        NSDictionary *answers = profile[@"answers"][className];
        for (NSString *name in answers) [notes addObject:StyleAnswer(NSClassFromString(className), name, answers[name])];
    }
    NSDictionary *classes = profile[@"classes"];
    Class factory = object_getClass(NSClassFromString(@"UIInterfaceActionConcreteVisualStyleFactory_iOS"));
    SEL selector = NSSelectorFromString(@"styleForTraitCollection:presentationStyle:");
    Method method = factory ? class_getInstanceMethod(factory, selector) : NULL;
    if (classes.count && method && !strcmp(method_getTypeEncoding(method), "@32@0:8@16q24")) {
        IMP original = method_getImplementation(method);
        method_setImplementation(method, imp_implementationWithBlock(^id(id cls, id traits, NSInteger style) {
            id host = ((id (*)(id, SEL, id, NSInteger))original)(cls, selector, traits, style);
            Class phone = NSClassFromString(classes[NSStringFromClass([host class])] ?: @"");
            return phone ? [[phone alloc] init] : host;
        }));
        [notes addObject:[NSString stringWithFormat:@"action style factory: %@", [classes.description stringByReplacingOccurrencesOfString:@"\n" withString:@" "]]];
    } else if (classes.count) [notes addObject:@"action style factory: not available"];
    return notes;
}
