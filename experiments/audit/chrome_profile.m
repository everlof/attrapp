#import <AppKit/AppKit.h>
static NSBitmapImageRep *Render(NSString *path, CGFloat scale, CGSize *size) {
    CGPDFDocumentRef pdf = CGPDFDocumentCreateWithURL((__bridge CFURLRef)[NSURL fileURLWithPath:path]);
    CGPDFPageRef page = CGPDFDocumentGetPage(pdf, 1);
    CGRect box = CGPDFPageGetBoxRect(page, kCGPDFMediaBox);
    *size = box.size;
    NSBitmapImageRep *bitmap = [[NSBitmapImageRep alloc] initWithBitmapDataPlanes:NULL pixelsWide:ceil(box.size.width * scale) pixelsHigh:ceil(box.size.height * scale)
        bitsPerSample:8 samplesPerPixel:4 hasAlpha:YES isPlanar:NO colorSpaceName:NSDeviceRGBColorSpace bytesPerRow:0 bitsPerPixel:0];
    NSGraphicsContext *context = [NSGraphicsContext graphicsContextWithBitmapImageRep:bitmap];
    CGContextScaleCTM(context.CGContext, scale, scale);
    CGContextDrawPDFPage(context.CGContext, page);
    [context flushGraphics];
    CGPDFDocumentRelease(pdf);
    return bitmap;
}
int main(int argc, const char **argv) { @autoreleasepool {
    NSString *folder = @(argv[1]);
    CGFloat scale = 8;
    for (NSString *name in @[@"Phone Left", @"Phone Right", @"Phone Top", @"Phone Base"]) {
        CGSize size; NSBitmapImageRep *bitmap = Render([folder stringByAppendingFormat:@"/%@.pdf", name], scale, &size);
        BOOL horizontal = size.width > size.height;
        NSInteger count = horizontal ? bitmap.pixelsWide : bitmap.pixelsHigh;
        printf("%s (%.0fx%.0f): ", name.UTF8String, size.width, size.height);
        NSUInteger last[4] = {999,999,999,999}; 
        for (NSInteger i = 0; i < count; i++) {
            NSUInteger p[4]; [bitmap getPixel:p atX:horizontal ? i : bitmap.pixelsWide / 2 y:horizontal ? bitmap.pixelsHigh / 2 : i];
            if (labs((long)p[0] - (long)last[0]) > 6 || labs((long)p[3] - (long)last[3]) > 6) {
                printf("[%.2fpt rgba %lu,%lu,%lu,%lu] ", i / scale, p[0], p[1], p[2], p[3]);
                memcpy(last, p, sizeof p);
            }
        }
        printf("\n");
    }
    CGSize size; NSBitmapImageRep *tl = Render([folder stringByAppendingString:@"/Phone TL.pdf"], scale, &size);
    printf("TL diagonal (distance from top-left corner along 45deg, in pt of x): ");
    NSUInteger last[4] = {999,999,999,999};
    for (NSInteger i = 0; i < tl.pixelsWide; i++) {
        NSUInteger p[4]; [tl getPixel:p atX:i y:i];
        if (labs((long)p[0] - (long)last[0]) > 6 || labs((long)p[3] - (long)last[3]) > 6) { printf("[%.2f rgba %lu,%lu,%lu,%lu] ", i / scale, p[0], p[1], p[2], p[3]); memcpy(last, p, sizeof p); }
    }
    printf("\nTL top row (y=0.5pt from top) alpha start x: ");
    for (NSInteger row = 0; row < 24; row += 4) { for (NSInteger i = 0; i < tl.pixelsWide; i++) { NSUInteger p[4]; [tl getPixel:p atX:i y:row]; if (p[3] > 127) { printf("row %.2fpt -> x %.2fpt; ", row / scale, i / scale); break; } } }
    printf("\n");
    for (NSString *name in @[@"Mute BTN", @"Vol BTN", @"X_Power BTN"]) {
        CGSize s; NSBitmapImageRep *b = Render([folder stringByAppendingFormat:@"/%@.pdf", name], scale, &s);
        NSInteger minX = 9999, maxX = -1, minY = 9999, maxY = -1;
        for (NSInteger y = 0; y < b.pixelsHigh; y++) for (NSInteger x = 0; x < b.pixelsWide; x++) { NSUInteger p[4]; [b getPixel:p atX:x y:y]; if (p[3] > 127) { minX = MIN(minX, x); maxX = MAX(maxX, x); minY = MIN(minY, y); maxY = MAX(maxY, y); } }
        NSUInteger mid[4]; [b getPixel:mid atX:(minX + maxX) / 2 y:(minY + maxY) / 2];
        printf("%s (%.0fx%.0f): opaque x %.2f..%.2f y %.2f..%.2f center rgba %lu,%lu,%lu,%lu\n", name.UTF8String, s.width, s.height, minX / scale, (maxX + 1) / scale, minY / scale, (maxY + 1) / scale, mid[0], mid[1], mid[2], mid[3]);
    }
    return 0; } }
