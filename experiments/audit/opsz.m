#import <Foundation/Foundation.h>
#import <CoreText/CoreText.h>

static double Width(CTFontRef font, NSString *text) {
    NSAttributedString *s = [[NSAttributedString alloc] initWithString:text attributes:@{(id)kCTFontAttributeName: (__bridge id)font}];
    CTLineRef line = CTLineCreateWithAttributedString((__bridge CFAttributedStringRef)s);
    double w = CTLineGetTypographicBounds(line, NULL, NULL, NULL);
    CFRelease(line);
    return w;
}
int main(void) { @autoreleasepool {
    NSArray *texts = @[@"Review the remote access work, fix", @"Pair your own Mac, or open a link someone", @"Add a connection", @" "];
    CTFontRef base = CTFontCreateUIFontForLanguage(kCTFontUIFontSystem, 17, NULL);
    NSArray *axes = CFBridgingRelease(CTFontCopyVariationAxes(base));
    for (NSDictionary *axis in axes) {
        NSNumber *ident = axis[(id)kCTFontVariationAxisIdentifierKey];
        uint32_t tag = ident.unsignedIntValue;
        printf("axis %c%c%c%c (%s) min %.2f def %.2f max %.2f\n", tag >> 24, (tag >> 16) & 255, (tag >> 8) & 255, tag & 255,
            [axis[(id)kCTFontVariationAxisNameKey] UTF8String], [axis[(id)kCTFontVariationAxisMinimumValueKey] doubleValue],
            [axis[(id)kCTFontVariationAxisDefaultValueKey] doubleValue], [axis[(id)kCTFontVariationAxisMaximumValueKey] doubleValue]);
    }
    NSDictionary *variation = CFBridgingRelease(CTFontCopyVariation(base));
    printf("base variation: %s\n", variation.description.UTF8String);
    printf("base 17pt:");
    for (NSString *t in texts) printf(" %.2f", Width(base, t));
    printf("\n");
    for (NSNumber *opsz in @[@13.09, @13, @17, @20, @28]) {
        NSDictionary *attrs = @{(id)kCTFontVariationAttribute: @{@(0x6F70737A): opsz}};
        CTFontDescriptorRef d = CTFontDescriptorCreateWithAttributes((__bridge CFDictionaryRef)attrs);
        CTFontRef f = CTFontCreateCopyWithAttributes(base, 17, NULL, d);
        printf("17pt opsz %.2f:", opsz.doubleValue);
        for (NSString *t in texts) printf(" %.2f", Width(f, t));
        printf("   asc %.3f desc %.3f\n", CTFontGetAscent(f), CTFontGetDescent(f));
        CFRelease(f); CFRelease(d);
    }
    // What a 13.09pt font scaled to 17 would measure:
    CTFontRef small = CTFontCreateUIFontForLanguage(kCTFontUIFontSystem, 17 * .77, NULL);
    printf("13.09pt x (1/.77):");
    for (NSString *t in texts) printf(" %.2f", Width(small, t) / .77);
    printf("\n");
    for (NSNumber *size in @[@12, @13, @15, @17, @18]) {
        CTFontRef f = CTFontCreateUIFontForLanguage(kCTFontUIFontSystem, size.doubleValue, NULL);
        CTFontRef g = CTFontCreateUIFontForLanguage(kCTFontUIFontSystem, size.doubleValue * .77, NULL);
        printf("space advance at %.0fpt: plain %.3f, 0.77-optical %.3f\n", size.doubleValue, Width(f, @" "), Width(g, @" ") / .77);
    }
    return 0; } }
