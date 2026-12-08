#import <Foundation/Foundation.h>
#import <CoreText/CoreText.h>
#import <CoreGraphics/CoreGraphics.h>

static double Width(CTFontRef font, NSString *text) {
    NSDictionary *attrs = @{(id)kCTFontAttributeName: (__bridge id)font};
    NSAttributedString *s = [[NSAttributedString alloc] initWithString:text attributes:attrs];
    CTLineRef line = CTLineCreateWithAttributedString((__bridge CFAttributedStringRef)s);
    double w = CTLineGetTypographicBounds(line, NULL, NULL, NULL);
    CFRelease(line);
    return w;
}
static void Describe(NSString *label, CTFontRef font, NSArray<NSString *> *texts) {
    NSString *ps = CFBridgingRelease(CTFontCopyPostScriptName(font));
    printf("%-34s %-22s size %.1f asc %.3f desc %.3f lead %.3f", label.UTF8String, ps.UTF8String, CTFontGetSize(font),
        CTFontGetAscent(font), CTFontGetDescent(font), CTFontGetLeading(font));
    for (NSString *t in texts) printf(" | %.2f", Width(font, t));
    printf("\n");
}
int main(int argc, char **argv) { @autoreleasepool {
    NSArray *texts = @[@"Review the remote access work, fix", @"Pair your own Mac, or open a link someone", @"Add a connection", @"Follow the same session, request input,"];
    printf("columns: "); for (NSString *t in texts) printf("| %s ", t.UTF8String); printf("\n");
    for (NSNumber *size in @[@12, @13, @15, @16, @17, @20, @22, @28, @34]) {
        CGFloat s = size.doubleValue;
        CTFontRef sys = CTFontCreateUIFontForLanguage(kCTFontUIFontSystem, s, NULL);
        Describe(@"host UI font", sys, texts);
        for (int i = 1; i < argc; i++) {
            NSURL *url = [NSURL fileURLWithPath:@(argv[i])];
            NSArray *descriptors = CFBridgingRelease(CTFontManagerCreateFontDescriptorsFromURL((__bridge CFURLRef)url));
            CTFontDescriptorRef chosen = NULL;
            for (id d in descriptors) {
                NSString *name = CFBridgingRelease(CTFontDescriptorCopyAttribute((__bridge CTFontDescriptorRef)d, kCTFontNameAttribute));
                if ([name hasSuffix:@"-Regular"] || descriptors.count == 1) { chosen = (__bridge CTFontDescriptorRef)d; break; }
            }
            if (!chosen && descriptors.count) chosen = (__bridge CTFontDescriptorRef)descriptors[0];
            if (!chosen) { printf("no descriptor in %s\n", argv[i]); continue; }
            CTFontRef f = CTFontCreateWithFontDescriptor(chosen, s, NULL);
            Describe([@"file " stringByAppendingString:url.lastPathComponent], f, texts);
            // Variation with explicit optical size = point size, in case the default instance differs.
            CFRelease(f);
        }
        CFRelease(sys);
    }
    return 0; } }
