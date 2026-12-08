#import <AppKit/AppKit.h>
static NSRect Tight(void (^draw)(void), CGFloat scale) {
    NSInteger w = 400 * scale, h = 120 * scale;
    NSBitmapImageRep *bitmap = [[NSBitmapImageRep alloc] initWithBitmapDataPlanes:NULL pixelsWide:w pixelsHigh:h bitsPerSample:8 samplesPerPixel:4 hasAlpha:YES isPlanar:NO colorSpaceName:NSDeviceRGBColorSpace bytesPerRow:0 bitsPerPixel:0];
    NSGraphicsContext *context = [NSGraphicsContext graphicsContextWithBitmapImageRep:bitmap];
    [NSGraphicsContext saveGraphicsState]; NSGraphicsContext.currentContext = context;
    CGContextScaleCTM(context.CGContext, scale, scale);
    draw();
    [context flushGraphics]; [NSGraphicsContext restoreGraphicsState];
    NSInteger minX = w, maxX = -1, minY = h, maxY = -1;
    unsigned char *data = bitmap.bitmapData; NSInteger rowBytes = bitmap.bytesPerRow;
    for (NSInteger y = 0; y < h; y++) for (NSInteger x = 0; x < w; x++) if (data[y * rowBytes + x * 4 + 3] > 100) { minX = MIN(minX, x); maxX = MAX(maxX, x); minY = MIN(minY, y); maxY = MAX(maxY, y); }
    return NSMakeRect(minX / scale, minY / scale, (maxX + 1 - minX) / scale, (maxY + 1 - minY) / scale);
}
int main(void) { @autoreleasepool {
    printf("target time 23:51: width 42.00 height 12.67 (digits 23: w 24.00, :51 w 15.67 gap 2.33)\n");
    for (NSNumber *weight in @[@(NSFontWeightMedium), @(NSFontWeightSemibold), @(NSFontWeightBold)]) for (NSNumber *size in @[@16, @16.5, @17, @17.5, @18]) {
        NSFont *font = [NSFont systemFontOfSize:size.doubleValue weight:weight.doubleValue];
        NSRect r = Tight(^{ [@"23:51" drawAtPoint:NSMakePoint(20, 40) withAttributes:@{NSFontAttributeName: font, NSForegroundColorAttributeName: NSColor.blackColor}]; }, 3);
        NSRect d = Tight(^{ [@"23" drawAtPoint:NSMakePoint(20, 40) withAttributes:@{NSFontAttributeName: font, NSForegroundColorAttributeName: NSColor.blackColor}]; }, 3);
        printf("weight %.2f size %.1f -> %.2f x %.2f ('23' %.2f) cap %.2f\n", weight.doubleValue, size.doubleValue, r.size.width, r.size.height, d.size.width, font.capHeight);
    }
    printf("target wifi 18.33 x 13.33; battery 27.67 x 13.00; dot 3.33\n");
    for (NSString *name in @[@"wifi", @"battery.100percent", @"battery.100", @"cellularbars", @"battery.0percent"]) for (NSNumber *size in @[@15, @16, @17, @18]) for (NSNumber *weight in @[@(NSFontWeightRegular), @(NSFontWeightMedium), @(NSFontWeightSemibold)]) {
        NSImageSymbolConfiguration *configuration = [NSImageSymbolConfiguration configurationWithPointSize:size.doubleValue weight:weight.doubleValue];
        NSImage *image = [[NSImage imageWithSystemSymbolName:name accessibilityDescription:nil] imageWithSymbolConfiguration:configuration];
        if (!image) { if (size.intValue == 15 && weight.doubleValue == NSFontWeightRegular) printf("%s: missing\n", name.UTF8String); continue; }
        NSRect r = Tight(^{ [image drawAtPoint:NSMakePoint(20, 40) fromRect:NSZeroRect operation:NSCompositingOperationSourceOver fraction:1]; }, 3);
        printf("%s size %.0f weight %.2f -> %.2f x %.2f (image %.1fx%.1f)\n", name.UTF8String, size.doubleValue, weight.doubleValue, r.size.width, r.size.height, image.size.width, image.size.height);
    }
    return 0; } }
