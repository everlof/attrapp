#import "../src/DeviceMask.h"
#import "../src/DeviceProfiles.h"

static void Render(NSString *path, BOOL reference, BOOL landscape, NSDictionary *profile) {
    NSSize size = DeviceProfileSize(profile);
    CGFloat scale = [profile[@"scale"] doubleValue];
    NSInteger width = (landscape ? size.height : size.width) * scale;
    NSInteger height = (landscape ? size.width : size.height) * scale;
    NSBitmapImageRep *bitmap = [[NSBitmapImageRep alloc] initWithBitmapDataPlanes:NULL
        pixelsWide:width pixelsHigh:height bitsPerSample:8 samplesPerPixel:4 hasAlpha:YES
        isPlanar:NO colorSpaceName:NSDeviceRGBColorSpace bytesPerRow:0 bitsPerPixel:0];
    [NSGraphicsContext saveGraphicsState];
    NSGraphicsContext.currentContext = [NSGraphicsContext graphicsContextWithBitmapImageRep:bitmap];
    CGContextRef context = NSGraphicsContext.currentContext.CGContext;
    if (reference) {
        NSString *source = DeviceMaskState(DeviceProfileSize(profile), profile)[@"source"];
        CGPDFDocumentRef pdf = CGPDFDocumentCreateWithURL((__bridge CFURLRef)[NSURL fileURLWithPath:source]);
        // Clockwise, as DeviceMask.m turns the device for interface orientation landscapeLeft.
        if (landscape) { CGContextTranslateCTM(context, 0, height); CGContextRotateCTM(context, -M_PI_2); }
        CGContextDrawPDFPage(context, CGPDFDocumentGetPage(pdf, 1));
        CGPDFDocumentRelease(pdf);
    } else {
        CGContextScaleCTM(context, scale, scale);
        [NSColor.blackColor setFill];
        [DeviceDisplayPath(NSMakeRect(0, 0, width / scale, height / scale), landscape, profile) fill];
    }
    [NSGraphicsContext restoreGraphicsState];
    [[bitmap representationUsingType:NSBitmapImageFileTypePNG properties:@{}] writeToFile:path atomically:YES];
}
int main(int argc, const char *argv[]) {
    @autoreleasepool {
        if (argc != 3) return 2;
        NSString *folder = [NSString stringWithUTF8String:argv[1]];
        NSDictionary *profile = DeviceProfileNamed([NSString stringWithUTF8String:argv[2]]);
        if (!profile) return 2;
        NSDictionary *state = DeviceMaskState(DeviceProfileSize(profile), profile);
        if (![state[@"referenceMask"] boolValue]) return 1;
        [[NSJSONSerialization dataWithJSONObject:state options:NSJSONWritingPrettyPrinted error:nil]
            writeToFile:[folder stringByAppendingPathComponent:@"mask-state.json"] atomically:YES];
        for (NSNumber *orientation in @[@NO, @YES]) {
            BOOL landscape = orientation.boolValue;
            NSString *name = landscape ? @"landscape" : @"portrait";
            Render([folder stringByAppendingPathComponent:[name stringByAppendingString:@"-reference.png"]], YES, landscape, profile);
            Render([folder stringByAppendingPathComponent:[name stringByAppendingString:@"-mask.png"]], NO, landscape, profile);
        }
        return 0;
    }
}
