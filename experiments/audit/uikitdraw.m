// Draws a screen of UIKit views with the iPhone's UIKit, the one in the Simulator runtime, in a plain
// process: no app, no window, no Simulator booted (draw_uikit.py builds it and sets its environment).
//
//   uikitdraw cpu OUT.png [alert] [window]   -[CALayer renderInContext:]: CoreGraphics draws the tree. Layout, text
//                                   and shapes; no blur and no glass, which only CoreAnimation's renderer makes
//   uikitdraw gpu OUT.png [alert]   CARenderer on a Metal texture: CoreAnimation's own renderer, run in this
//                                   process in place of the Simulator's display server
//
// With `window` the process gets a screen first: a description of an iPhone's display of the kind FrontBoard
// sends an app, handed to UIKit through the entry it has for that. UIKit then makes its own UIScreen and
// UIWindow, the content sits in a view controller, and the alert is presented, not placed.
//
// The same program runs inside a booted device (experiments/empty_device.py spawn). There the mock display is
// given only if CoreAnimation reports no display, and `stay` or `stay:SECONDS` keeps the process after drawing.
//
// In a device that runs the compositor and no SpringBoard it can be the home-screen process, and then its
// window is on the device's screen (experiments/empty_device.py home builds it with the identity that takes):
//   app       start through UIApplicationMain with UIKit's application class for a home-screen process
//   root      make the window a UIRootSceneWindow, the kind that goes straight onto a display
//   checkin   check in with the compositor as the home-screen process and report that it has launched
//   unveil    dismiss the compositor's boot screen, as a home-screen process does when its own is ready
//
// One line of JSON per step goes to stdout, so that a run that dies says how far it came.
#import <UIKit/UIKit.h>
#import <QuartzCore/QuartzCore.h>
#import <Metal/Metal.h>
#import <IOSurface/IOSurfaceRef.h>
#import <ImageIO/ImageIO.h>
#import <objc/runtime.h>
#import <objc/message.h>
#import <mach/mach.h>

static const CGFloat kWidth = 402, kHeight = 874, kScale = 3;      // an iPhone 18 Pro's screen in points

static void Say(NSString *step, id detail) {
    NSData *data = [NSJSONSerialization dataWithJSONObject:@{@"step": step, @"detail": detail ?: @""} options:0 error:nil];
    fwrite(data.bytes, 1, data.length, stdout);
    fputc('\n', stdout);
    fflush(stdout);
}

@interface Rows : NSObject <UITableViewDataSource>
@end

@implementation Rows
- (NSInteger)tableView:(UITableView *)tableView numberOfRowsInSection:(NSInteger)section { return 4; }
- (UITableViewCell *)tableView:(UITableView *)tableView cellForRowAtIndexPath:(NSIndexPath *)indexPath {
    UITableViewCell *cell = [[UITableViewCell alloc] initWithStyle:UITableViewCellStyleDefault reuseIdentifier:nil];
    UIListContentConfiguration *content = [cell defaultContentConfiguration];
    content.text = @[@"Standard system presentations", @"Open sheet", @"Show alert", @"Underlying content"][indexPath.row];
    if (indexPath.row == 1 || indexPath.row == 2) content.textProperties.color = UIColor.tintColor;
    if (indexPath.row == 3) content.image = [UIImage systemImageNamed:@"doc.text"];
    cell.contentConfiguration = content;
    return cell;
}
@end

static Rows *rows;
static UIAlertController *alert;

static UIView *Screen(BOOL withAlert, BOOL inWindow) {
    UIView *screen = [[UIView alloc] initWithFrame:CGRectMake(0, 0, kWidth, kHeight)];
    if (!inWindow) {
        // What a window on an iPhone would give its views, for the runs that have no window.
        id<UITraitOverrides> traits = screen.traitOverrides;
        traits.userInterfaceIdiom = UIUserInterfaceIdiomPhone;
        traits.userInterfaceStyle = UIUserInterfaceStyleLight;
        traits.displayScale = kScale;
        traits.horizontalSizeClass = UIUserInterfaceSizeClassCompact;
        traits.verticalSizeClass = UIUserInterfaceSizeClassRegular;
    }
    screen.backgroundColor = UIColor.systemGroupedBackgroundColor;

    UILabel *title = [[UILabel alloc] initWithFrame:CGRectMake(16, 104, kWidth - 32, 41)];
    title.text = @"Presentations";
    title.font = [UIFont systemFontOfSize:34 weight:UIFontWeightBold];
    [screen addSubview:title];

    rows = [Rows new];
    UITableView *table = [[UITableView alloc] initWithFrame:CGRectMake(0, 150, kWidth, 250) style:UITableViewStyleInsetGrouped];
    table.dataSource = rows;
    table.scrollEnabled = NO;
    [screen addSubview:table];

    UISegmentedControl *segments = [[UISegmentedControl alloc] initWithItems:@[@"One", @"Two", @"Three"]];
    segments.selectedSegmentIndex = 0;
    segments.frame = CGRectMake(16, 560, kWidth - 32, 32);
    [screen addSubview:segments];

    UISlider *slider = [[UISlider alloc] initWithFrame:CGRectMake(16, 612, kWidth - 32 - 70, 30)];
    slider.value = 0.4;
    [screen addSubview:slider];
    UISwitch *toggle = [[UISwitch alloc] init];
    toggle.on = YES;
    toggle.center = CGPointMake(kWidth - 16 - toggle.bounds.size.width / 2, 627);
    [screen addSubview:toggle];

    UIButtonConfiguration *filled = [UIButtonConfiguration filledButtonConfiguration];
    filled.title = @"Continue";
    UIButton *button = [UIButton buttonWithConfiguration:filled primaryAction:nil];
    button.frame = CGRectMake(16, 668, (kWidth - 44) / 2, 50);
    [screen addSubview:button];
    // The glass button of iOS 26 and later, when this UIKit has it.
    SEL glassSelector = NSSelectorFromString(@"glassButtonConfiguration");
    if ([UIButtonConfiguration respondsToSelector:glassSelector]) {
        UIButtonConfiguration *glass = ((id (*)(id, SEL))objc_msgSend)(UIButtonConfiguration.class, glassSelector);
        glass.title = @"Glass";
        UIButton *glassButton = [UIButton buttonWithConfiguration:glass primaryAction:nil];
        glassButton.frame = CGRectMake(16 + (kWidth - 44) / 2 + 12, 668, (kWidth - 44) / 2, 50);
        [screen addSubview:glassButton];
    }

    if (withAlert) {
        UIView *dimming = [[UIView alloc] initWithFrame:screen.bounds];
        dimming.backgroundColor = [UIColor colorWithWhite:0 alpha:0.2];     // the value UIKit's own dimming view resolves to
        [screen addSubview:dimming];
        alert = [UIAlertController alertControllerWithTitle:@"Standard alert" message:@"A system message with two actions."
                                             preferredStyle:UIAlertControllerStyleAlert];
        [alert addAction:[UIAlertAction actionWithTitle:@"Cancel" style:UIAlertActionStyleCancel handler:nil]];
        [alert addAction:[UIAlertAction actionWithTitle:@"Delete" style:UIAlertActionStyleDestructive handler:nil]];
        UIView *card = alert.view;
        // A presentation controller tells the alert how much room there is; nothing presents this one.
        SEL layoutSize = NSSelectorFromString(@"_setLayoutSize:");
        if ([card respondsToSelector:layoutSize]) ((void (*)(id, SEL, CGSize))objc_msgSend)(card, layoutSize, screen.bounds.size);
        card.translatesAutoresizingMaskIntoConstraints = NO;
        [screen addSubview:card];
        [NSLayoutConstraint activateConstraints:@[[card.centerXAnchor constraintEqualToAnchor:screen.centerXAnchor],
                                                  [card.centerYAnchor constraintEqualToAnchor:screen.centerYAnchor constant:14],
                                                  [card.widthAnchor constraintEqualToConstant:320]]];
    }
    return screen;
}

// A display as FrontBoard describes one to an app: an iPhone 18 Pro's, 1206 x 2622 pixels at three to the point.
// Nothing stands behind it. The initialisers are FrontBoardServices' own; their argument types were read from the runtime.
static id PhoneDisplay(void) {
    id mode = ((id (*)(id, SEL, NSUInteger, NSUInteger, NSUInteger, double, NSInteger, NSInteger))objc_msgSend)(
        [NSClassFromString(@"FBSDisplayMode") alloc], NSSelectorFromString(@"_initWithWidth:height:scale:refreshRate:gamut:hdr:"),
        (NSUInteger)(kWidth * kScale), (NSUInteger)(kHeight * kScale), (NSUInteger)kScale, 60.0, 1, 0);
    Say(@"display mode", [mode description] ?: @"none");
    id identity = ((id (*)(id, SEL, NSInteger, BOOL, unsigned int, NSInteger, unsigned int, int, BOOL, id, BOOL, BOOL, id))objc_msgSend)(
        [NSClassFromString(@"FBSDisplayIdentity") alloc],
        NSSelectorFromString(@"_initWithType:UIKitMainLike:displayID:connectionType:connectionSeed:pid:external:uniqueIdentifier:secure:alwaysConnected:root:"),
        0, YES, 1, 0, 1, 0, NO, nil, NO, YES, nil);
    Say(@"display identity", [identity description] ?: @"none");
    CGRect pixels = CGRectMake(0, 0, kWidth * kScale, kHeight * kScale);
    id display = ((id (*)(id, SEL, id, id, id, id, unsigned int, BOOL, NSInteger, id, id, id, BOOL, BOOL, NSInteger, CGSize, CGSize, CGRect, CGRect, id, double, id, NSInteger))objc_msgSend)(
        [NSClassFromString(@"FBSDisplayConfiguration") alloc],
        NSSelectorFromString(@"_initWithIdentity:hardwareIdentifier:name:deviceName:seed:comparable:tags:currentMode:preferredMode:otherModes:cloningSupported:overscanned:overscanCompensation:safeOverscanRatio:pixelSize:nativeBounds:bounds:pixelDensity:latency:originatingConfiguration:validityCheck:"),
        identity, nil, @"LCD", @"primary", 1, YES, 0, mode, mode, @[], NO, NO, 0, CGSizeMake(1, 1), pixels.size, pixels, CGRectMake(0, 0, kWidth, kHeight), nil, 0.0, nil, 0);
    Say(@"display", [display description] ?: @"none");
    return display;
}

// UIKit asks one loader for the display the system gave the app at launch, and only looks further when
// CoreAnimation reports displays, which needs a display server. That one answer is given here: the display
// above with an iPhone 18 Pro's safe areas, in the classes UIKitServices sends an app. UIKit makes its main
// UIScreen from it by itself.
static id displayContext;

static void GivePhoneDisplay(void) {
    id display = PhoneDisplay();
    id edges = [[NSClassFromString(@"UISApplicationSupportDisplayEdgeInfo") alloc] init];      // the class's default instance refuses changes
    void (*set)(id, SEL, id) = (void *)objc_msgSend;
    id (^insets)(double, double, double, double) = ^id(double top, double left, double bottom, double right) {
        return ((id (*)(id, SEL, double, double, double, double))objc_msgSend)([NSClassFromString(@"UISApplicationSupportDisplayEdgeInsetsWrapper") alloc],
                                                                              NSSelectorFromString(@"initWithTop:left:bottom:right:"), top, left, bottom, right);
    };
    set(edges, NSSelectorFromString(@"setSafeAreaInsetsPortrait:"), insets(62, 0, 34, 0));
    set(edges, NSSelectorFromString(@"setSafeAreaInsetsPortraitUpsideDown:"), insets(62, 0, 34, 0));
    set(edges, NSSelectorFromString(@"setSafeAreaInsetsLandscapeLeft:"), insets(0, 62, 21, 62));
    set(edges, NSSelectorFromString(@"setSafeAreaInsetsLandscapeRight:"), insets(0, 62, 21, 62));
    displayContext = ((id (*)(id, SEL, id, id, id))objc_msgSend)([NSClassFromString(@"UISDisplayContext") alloc],
                                                                   NSSelectorFromString(@"initWithDisplayConfiguration:displayEdgeInfo:exclusionArea:"), display, edges, nil);
    Say(@"display context", [displayContext description] ?: @"none");
    Method method = class_getInstanceMethod(NSClassFromString(@"_UIScreenInitialDisplayConfigurationLoader"), NSSelectorFromString(@"initialDisplayContext"));
    if (method) method_setImplementation(method, imp_implementationWithBlock(^id(id loader) { return displayContext; }));
    Say(@"initial display", method ? @"answered with the display context" : @"loader not found");
    // With a screen but no application object UIKit takes the process for a headless app and starts a monitor
    // that follows CoreAnimation's displays. There are none without a display server, and the monitor insists.
    Method monitor = class_getClassMethod(UIScreen.class, NSSelectorFromString(@"configureDisplayMonitorForHeadlessAppIfNecessary"));
    if (monitor) method_setImplementation(monitor, imp_implementationWithBlock(^(id cls) {}));
    Say(@"display monitor", monitor ? @"not started" : @"method not found");
}

// Who asks CoreAnimation for frame ticks, and whether any arrive without a display server.
@interface Ticks : NSObject
@property (nonatomic) NSInteger count;
@end

@implementation Ticks
- (void)tick:(CADisplayLink *)link { self.count++; }
@end

static NSMutableArray *linkRequests;

static NSInteger TicksInHalfASecond(void) {
    Ticks *ticks = [Ticks new];
    CADisplayLink *link = [CADisplayLink displayLinkWithTarget:ticks selector:@selector(tick:)];
    [link addToRunLoop:NSRunLoop.mainRunLoop forMode:NSRunLoopCommonModes];
    [[NSRunLoop currentRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.5]];
    [link invalidate];
    return ticks.count;
}

static void WatchDisplayLinks(void) {
    linkRequests = [NSMutableArray array];
    Class meta = object_getClass(CADisplayLink.class);
    for (NSString *name in @[@"displayLinkWithTarget:selector:", @"displayLinkWithDisplay:target:selector:"]) {
        SEL selector = NSSelectorFromString(name);
        Method method = class_getInstanceMethod(meta, selector);
        if (!method) continue;
        IMP original = method_getImplementation(method);
        BOOL withDisplay = [name hasPrefix:@"displayLinkWithDisplay"];
        if (withDisplay) method_setImplementation(method, imp_implementationWithBlock(^id(id cls, id display, id target, SEL action) {
            [linkRequests addObject:[NSString stringWithFormat:@"%@ %@ (display %@)", NSStringFromClass([target class]), NSStringFromSelector(action), display ? @"given" : @"nil"]];
            return ((id (*)(id, SEL, id, id, SEL))original)(cls, selector, display, target, action);
        }));
        else method_setImplementation(method, imp_implementationWithBlock(^id(id cls, id target, SEL action) {
            [linkRequests addObject:[NSString stringWithFormat:@"%@ %@", NSStringFromClass([target class]), NSStringFromSelector(action)]];
            return ((id (*)(id, SEL, id, SEL))original)(cls, selector, target, action);
        }));
    }
}

@interface Content : UIViewController
@end

@implementation Content
- (void)loadView { self.view = Screen(NO, YES); }
@end

static UIWindow *window;
static BOOL rootWindow;

// Every drawing context this process has with the render server: the compositor orders the ones marked
// displayable onto a display by level, and knows each by its identifier.
static void SayContexts(void) {
    for (id context in ((NSArray *(*)(id, SEL))objc_msgSend)(NSClassFromString(@"CAContext"), NSSelectorFromString(@"allContexts"))) {
        CALayer *layer = [context valueForKey:@"layer"];
        Say(@"context", @{@"id": [context valueForKey:@"contextId"] ?: @0, @"level": [context valueForKey:@"level"] ?: @0, @"valid": [context valueForKey:@"valid"] ?: @0,
                           @"options": [[[context valueForKey:@"options"] description] stringByReplacingOccurrencesOfString:@"\n" withString:@" "] ?: @"none",
                           @"layer": layer ? [NSString stringWithFormat:@"%@ %@ hidden %d opacity %.1f delegate %@", NSStringFromClass(layer.class), NSStringFromCGRect(layer.frame),
                                              layer.hidden, layer.opacity, layer.delegate ? NSStringFromClass([layer.delegate class]) : @"none"] : @"none",
                           @"description": [context debugDescription] ?: @"?"});
    }
}

static UIWindow *Window(BOOL withAlert) {
    UIScreen *screen = UIScreen.mainScreen;
    id display = ((id (*)(id, SEL))objc_msgSend)(screen, NSSelectorFromString(@"displayConfiguration"));
    Say(@"screen", @{@"bounds": NSStringFromCGRect(screen.bounds), @"nativeBounds": NSStringFromCGRect(screen.nativeBounds), @"scale": @(screen.scale),
                     @"screens": @([[UIScreen valueForKey:@"screens"] count]), @"traits": screen.traitCollection.description ?: @"none",
                     @"configuration": display ? @"a display description" : @"none",
                     @"cornerRadius": @(((double (*)(id, SEL))objc_msgSend)(screen, NSSelectorFromString(@"_displayCornerRadius")))});
    if (!display) return nil;
    if (rootWindow) {
        // The window a home-screen process puts straight onto a display; UIKit's own class for it.
        window = ((id (*)(id, SEL, id))objc_msgSend)([NSClassFromString(@"UIRootSceneWindow") alloc], NSSelectorFromString(@"initWithDisplayConfiguration:"), display);
    } else {
        window = ((id (*)(id, SEL, CGRect, id, id))objc_msgSend)([UIWindow alloc], NSSelectorFromString(@"_initWithFrame:debugName:displayConfiguration:"),
                                                                  CGRectMake(0, 0, kWidth, kHeight), @"attrapp", display);
    }
    Say(@"window made", @{@"class": NSStringFromClass(window.class), @"screen": window.screen == screen ? @"the main screen" : (window.screen ? @"another" : @"none"),
                          @"scene": window.windowScene ? NSStringFromClass(window.windowScene.class) : @"none"});
    Content *content = [Content new];
    window.rootViewController = content;
    window.hidden = NO;
    id context = [window.layer valueForKey:@"context"];
    Say(@"window shown", @{@"contextId": @(((unsigned int (*)(id, SEL))objc_msgSend)(window, NSSelectorFromString(@"_contextId"))),
                           @"traits": window.traitCollection.description ?: @"none", @"safeArea": NSStringFromUIEdgeInsets(window.safeAreaInsets),
                           @"context": context ? [NSString stringWithFormat:@"%@ options %@", NSStringFromClass([context class]), [[context valueForKey:@"options"] description]] : @"none"});
    [window layoutIfNeeded];
    SayContexts();
    if (withAlert) {
        alert = [UIAlertController alertControllerWithTitle:@"Standard alert" message:@"A system message with two actions."
                                             preferredStyle:UIAlertControllerStyleAlert];
        [alert addAction:[UIAlertAction actionWithTitle:@"Cancel" style:UIAlertActionStyleCancel handler:nil]];
        [alert addAction:[UIAlertAction actionWithTitle:@"Delete" style:UIAlertActionStyleDestructive handler:nil]];
        __block BOOL presented = NO;
        [content presentViewController:alert animated:NO completion:^{ presented = YES; }];
        [[NSRunLoop currentRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.6]];
        Say(@"alert", @{@"presentation finished": @(presented), @"presented": content.presentedViewController ? @YES : @NO,
                        @"presenter": alert.presentationController ? NSStringFromClass(alert.presentationController.class) : @"none"});
    }
    Say(@"frame ticks", @{@"in half a second": @(TicksInHalfASecond()), @"asked for by": linkRequests ?: @[]});
    return window;
}

static void Describe(UIView *view, int depth, NSMutableDictionary *counts) {
    NSString *name = NSStringFromClass(view.class);
    for (CALayer *layer in @[view.layer]) {
        NSMutableArray *queue = [NSMutableArray arrayWithObject:layer];
        while (queue.count) {
            CALayer *next = queue.firstObject;
            [queue removeObjectAtIndex:0];
            NSString *layerName = NSStringFromClass(next.class);
            if (![layerName isEqual:@"CALayer"] && next.delegate == nil) counts[layerName] = @([counts[layerName] integerValue] + 1);
            if (next.delegate == nil || next == layer) for (CALayer *sub in next.sublayers) if (sub.delegate == nil) [queue addObject:sub];
        }
    }
    BOOL telling = [name containsString:@"Alert"] || [view isKindOfClass:UILabel.class] || depth < 2;
    if (telling) {
        CGRect frame = [view convertRect:view.bounds toView:nil];
        NSMutableDictionary *record = [@{@"view": name, @"frame": @[@(round(frame.origin.x * 10) / 10), @(round(frame.origin.y * 10) / 10),
                                                                    @(round(frame.size.width * 10) / 10), @(round(frame.size.height * 10) / 10)],
                                         @"scale": @(view.layer.contentsScale)} mutableCopy];
        if ([view isKindOfClass:UILabel.class]) {
            record[@"text"] = [(UILabel *)view text] ?: @"";
            record[@"font"] = [NSString stringWithFormat:@"%@ %.0f", [(UILabel *)view font].fontName, [(UILabel *)view font].pointSize];
        }
        Say(@"view", record);
    }
    for (UIView *sub in view.subviews) Describe(sub, depth + 1, counts);
}

static BOOL WritePNG(CGImageRef image, NSString *path) {
    CGImageDestinationRef destination = CGImageDestinationCreateWithURL((__bridge CFURLRef)[NSURL fileURLWithPath:path], CFSTR("public.png"), 1, NULL);
    if (!destination) return NO;
    CGImageDestinationAddImage(destination, image, NULL);
    BOOL written = CGImageDestinationFinalize(destination);
    CFRelease(destination);
    return written;
}

static CGImageRef DrawCPU(UIView *screen) {
    size_t width = kWidth * kScale, height = kHeight * kScale;
    CGColorSpaceRef space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGContextRef context = CGBitmapContextCreate(NULL, width, height, 8, width * 4, space, (CGBitmapInfo)kCGImageAlphaPremultipliedFirst | kCGBitmapByteOrder32Little);
    CGContextTranslateCTM(context, 0, height);
    CGContextScaleCTM(context, kScale, -kScale);
    [screen.layer renderInContext:context];
    CGImageRef image = CGBitmapContextCreateImage(context);
    CGContextRelease(context);
    CGColorSpaceRelease(space);
    return image;
}

static CGImageRef DrawGPU(UIView *screen) {
    // In a booted device both of these come from CoreSimulator's services on the Mac. Without one, the Metal
    // device is there only when something serves com.apple.metal.simulator.PROGRAM (metalhost.m), and
    // nothing serves surfaces: then the texture is a plain one and its pixels are read back through Metal.
    size_t width = kWidth * kScale, height = kHeight * kScale;
    size_t rowBytes = (width * 4 + 15) & ~(size_t)15;       // Metal wants a surface's rows aligned to 16 bytes
    NSDictionary *properties = @{(id)kIOSurfaceWidth: @(width), (id)kIOSurfaceHeight: @(height), (id)kIOSurfaceBytesPerElement: @4,
                                 (id)kIOSurfaceBytesPerRow: @(rowBytes), (id)kIOSurfacePixelFormat: @((uint32_t)'BGRA')};
    IOSurfaceRef surface = IOSurfaceCreate((__bridge CFDictionaryRef)properties);
    Say(@"surface", surface ? @(IOSurfaceGetID(surface)) : @"none");
    id<MTLDevice> device = MTLCreateSystemDefaultDevice();
    Say(@"metal device", device ? device.name : @"none");
    Say(@"renderer classes", @{@"CARenderer": NSClassFromString(@"CARenderer") ? @YES : @NO, @"CAWindowServer": NSClassFromString(@"CAWindowServer") ? @YES : @NO});
    if (!device) return NULL;
    MTLTextureDescriptor *descriptor = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatBGRA8Unorm width:width height:height mipmapped:NO];
    descriptor.usage = MTLTextureUsageRenderTarget | MTLTextureUsageShaderRead;
    id<MTLTexture> texture = surface ? [device newTextureWithDescriptor:descriptor iosurface:surface plane:0] : [device newTextureWithDescriptor:descriptor];
    Say(@"texture", texture ? (surface ? @"on a surface" : @"plain") : @"none");
    if (!texture) return NULL;

    // The screen is laid out in points; the stage holds it three pixels to the point.
    CALayer *stage = [CALayer layer];
    stage.frame = CGRectMake(0, 0, width, height);
    stage.backgroundColor = UIColor.blackColor.CGColor;
    stage.geometryFlipped = YES;         // the renderer counts from the bottom left; UIKit's layers count from the top
    screen.layer.anchorPoint = CGPointZero;
    screen.layer.position = CGPointZero;
    screen.layer.affineTransform = CGAffineTransformMakeScale(kScale, kScale);
    [stage addSublayer:screen.layer];

    Class rendererClass = NSClassFromString(@"CARenderer");
    id renderer = ((id (*)(id, SEL, id, id))objc_msgSend)(rendererClass, NSSelectorFromString(@"rendererWithMTLTexture:options:"), texture, nil);
    Say(@"renderer", renderer ? NSStringFromClass([renderer class]) : @"none");
    if (!renderer) return NULL;
    ((void (*)(id, SEL, id))objc_msgSend)(renderer, NSSelectorFromString(@"setLayer:"), stage);
    ((void (*)(id, SEL, CGRect))objc_msgSend)(renderer, NSSelectorFromString(@"setBounds:"), stage.bounds);
    [CATransaction flush];
    // Twice: effects that sample what is behind them have that only after a first frame exists.
    for (int frame = 0; frame < 2; frame++) {
        ((void (*)(id, SEL, CFTimeInterval, void *))objc_msgSend)(renderer, NSSelectorFromString(@"beginFrameAtTime:timeStamp:"), CACurrentMediaTime(), NULL);
        ((void (*)(id, SEL, CGRect))objc_msgSend)(renderer, NSSelectorFromString(@"addUpdateRect:"), stage.bounds);
        ((void (*)(id, SEL))objc_msgSend)(renderer, NSSelectorFromString(@"render"));
        ((void (*)(id, SEL))objc_msgSend)(renderer, NSSelectorFromString(@"endFrame"));
        [[NSRunLoop currentRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.4]];
    }
    Say(@"rendered", @2);

    // Let the graphics card finish before the pixels are read.
    id<MTLCommandBuffer> last = [[device newCommandQueue] commandBuffer];
    [last commit];
    [last waitUntilCompleted];
    NSMutableData *pixels = [NSMutableData dataWithLength:width * height * 4];
    if (surface) {
        IOSurfaceLock(surface, kIOSurfaceLockReadOnly, NULL);
        for (size_t row = 0; row < height; row++)
            memcpy((uint8_t *)pixels.mutableBytes + row * width * 4, (uint8_t *)IOSurfaceGetBaseAddress(surface) + row * IOSurfaceGetBytesPerRow(surface), width * 4);
        IOSurfaceUnlock(surface, kIOSurfaceLockReadOnly, NULL);
    } else {
        [texture getBytes:pixels.mutableBytes bytesPerRow:width * 4 fromRegion:MTLRegionMake2D(0, 0, width, height) mipmapLevel:0];
    }
    CGColorSpaceRef space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGContextRef context = CGBitmapContextCreate(pixels.mutableBytes, width, height, 8, width * 4, space,
                                                 (CGBitmapInfo)kCGImageAlphaPremultipliedFirst | kCGBitmapByteOrder32Little);
    CGImageRef image = context ? CGBitmapContextCreateImage(context) : NULL;
    if (context) CGContextRelease(context);
    CGColorSpaceRelease(space);
    return image;
}

// A booted device's compositor keeps a waiting screen over everything, at level 2999, until the home-screen
// process has launched or takes it away itself. The second is done here, with what BackBoardServices has for it.
static void DismissBootLogo(void) {
    id display = [NSClassFromString(@"CADisplay") valueForKey:@"mainDisplay"];
    id overlay = display ? ((id (*)(id, SEL, id))objc_msgSend)(NSClassFromString(@"BKSDisplayRenderOverlay"), NSSelectorFromString(@"existingOverlayForDisplay:"), display) : nil;
    Say(@"boot logo", overlay ? [NSString stringWithFormat:@"found (%@); dismissed", [overlay valueForKey:@"name"]] : @"no overlay found");
    if (overlay) ((void (*)(id, SEL))objc_msgSend)(overlay, NSSelectorFromString(@"dismiss"));
    // The boot screen and the spinner after a home-screen process died are "interstitial" overlays; the
    // compositor hands out an action for each, and whoever dismisses it takes the screen over.
    NSArray *actions = ((id (*)(id, SEL))objc_msgSend)(NSClassFromString(@"BKSDisplayRenderOverlay"), NSSelectorFromString(@"dismissActions"));
    NSMutableArray *names = [NSMutableArray array];
    for (id action in actions) {
        [names addObject:[action description] ?: @"?"];
        ((void (*)(id, SEL))objc_msgSend)(action, NSSelectorFromString(@"dismiss"));
    }
    Say(@"interstitial overlays dismissed", names);
}

// A home-screen process checks in with the compositor as the system's shell and reports that it has finished
// launching (BKSSystemShellService, service com.apple.backboard.system-app-server). The compositor refuses it
// (the process then exits with status 0, from the reply block) unless the binary has a bundle identifier and
// the entitlement com.apple.backboard.client; both are built in with -sectcreate (empty_device.py home).
static void CheckInAsShell(void) {
    static id shell;
    @try {
        shell = ((id (*)(id, SEL, id))objc_msgSend)([NSClassFromString(@"BKSSystemShellService") alloc], NSSelectorFromString(@"initWithConfigurator:"), ^(id service) {
            ((void (*)(id, SEL, BOOL))objc_msgSend)(service, NSSelectorFromString(@"setWaitForDataMigration:"), NO);
        });
        Say(@"shell check-in", shell ? @"connected" : @"no service object");
        ((void (*)(id, SEL))objc_msgSend)(shell, NSSelectorFromString(@"start"));
        Say(@"shell check-in", @"started");
        ((void (*)(id, SEL))objc_msgSend)(shell, NSSelectorFromString(@"didFinishLaunching"));
        Say(@"shell check-in", @"reported finished launching");
    } @catch (NSException *exception) {
        Say(@"shell check-in", [@"raised: " stringByAppendingString:exception.reason ?: exception.name]);
    }
}

// With a home-screen process's entitlements (com.apple.assertiond.system-shell or
// com.apple.private.xpc.launchd.app-server) UIKit takes the process for FrontBoard itself and leaves the
// screen to it: +[UIScreen mainScreen] then raises until a display has been connected. FrontBoard does that
// from CoreAnimation's display; so does this. Returns whether UIKit takes the process for one.
static BOOL ConnectDisplayIfShell(void) {
    id loader = ((id (*)(id, SEL))objc_msgSend)(NSClassFromString(@"_UIApplicationConfigurationLoader"), NSSelectorFromString(@"sharedLoader"));
    BOOL shell = ((BOOL (*)(id, SEL))objc_msgSend)(loader, NSSelectorFromString(@"isFrontBoard"));
    Say(@"UIKit takes the process for the home-screen process", shell ? @YES : @NO);
    if (!shell) return NO;
    id display = [NSClassFromString(@"CADisplay") valueForKey:@"mainDisplay"];
    id configuration = ((id (*)(id, SEL, id))objc_msgSend)([NSClassFromString(@"FBSDisplayConfiguration") alloc], NSSelectorFromString(@"initWithCADisplay:"), display);
    ((void (*)(id, SEL, id, BOOL, BOOL))objc_msgSend)(UIScreen.class, NSSelectorFromString(@"_FBSDisplayConfigurationConnected:andNotify:forceMain:"), configuration, NO, YES);
    Say(@"display connected", [configuration description] ?: @"none");
    return YES;
}

static NSString *mode, *path;
static BOOL withAlert, inWindow, stay, unveil, checkIn, above, asApplication;
static NSTimeInterval staySeconds = 40;

// Everything after the process has its screen: build the content, draw the picture, and with the arguments
// for it check in as the home-screen process and take the compositor's boot screen away.
static int Body(void) {
    UIScreen *main = UIScreen.mainScreen;
    Say(@"what the process has", @{@"screenBounds": NSStringFromCGRect(main.bounds), @"screenScale": @(main.scale),
                                   @"application": UIApplication.sharedApplication ? NSStringFromClass(UIApplication.sharedApplication.class) : @"none",
                                   @"frame ticks in half a second": @(asApplication ? -1 : TicksInHalfASecond())});
    UIView *screen = inWindow ? Window(withAlert) : Screen(withAlert, NO);
    if (!screen) { Say(@"no screen", @""); return 1; }
    Say(@"built", @(screen.subviews.count));
    [screen setNeedsLayout];
    [screen layoutIfNeeded];
    if (!asApplication) [[NSRunLoop currentRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.3]];
    [screen layoutIfNeeded];
    NSMutableDictionary *counts = [NSMutableDictionary dictionary];
    Describe(screen, 0, counts);
    Say(@"layers UIKit made beside its views", counts);
    CGImageRef image = [mode isEqual:@"gpu"] ? DrawGPU(screen) : DrawCPU(screen);
    if (!image) { Say(@"no picture", mode); return 1; }
    Say(@"written", WritePNG(image, path) ? path : @"failed");
    CGImageRelease(image);
    // What this process weighs with UIKit loaded and one screen drawn, as Activity Monitor would count it.
    task_vm_info_data_t info;
    mach_msg_type_number_t count = TASK_VM_INFO_COUNT;
    if (task_info(mach_task_self(), TASK_VM_INFO, (task_info_t)&info, &count) == KERN_SUCCESS)
        Say(@"footprint", @{@"megabytes": @(round(info.phys_footprint / 1e5) / 10)});
    if (above && window) {
        // Is the window on the display at all, under the boot logo? Put it above everything and look.
        window.windowLevel = 100000000;
        [CATransaction flush];
        Say(@"window level", @(window.windowLevel));
    }
    if (checkIn) CheckInAsShell();
    if (unveil) DismissBootLogo();
    return 0;
}

// With `app` the process is a UIKit application, started by UIApplicationMain as SpringBoard is. UIKit makes a
// window's drawing context with the render server only when there is an application object; without one the
// context stays inside the process and the compositor never hears of it.
@interface HomeScreen : NSObject <UIApplicationDelegate>
@end

@implementation HomeScreen
- (BOOL)application:(UIApplication *)application didFinishLaunchingWithOptions:(NSDictionary *)options {
    Say(@"application launched", NSStringFromClass(application.class));
    int status = Body();
    if (status) exit(status);
    Say(@"staying", @(staySeconds));
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(staySeconds * NSEC_PER_SEC)), dispatch_get_main_queue(), ^{ exit(0); });
    return YES;
}
@end

int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc < 3) { fprintf(stderr, "usage: uikitdraw cpu|gpu OUT.png [alert] [window] [root] [app] [stay] [unveil] [checkin] [above]\n"); return 2; }
        mode = @(argv[1]);
        path = @(argv[2]);
        NSBundle *uikit = [NSBundle bundleForClass:UIView.class];
        Say(@"uikit", @{@"version": uikit.infoDictionary[@"CFBundleVersion"] ?: @"?", @"system": NSProcessInfo.processInfo.operatingSystemVersionString,
                        @"path": uikit.bundlePath ?: @"?"});
        for (int i = 3; i < argc; i++) {
            withAlert = withAlert || !strcmp(argv[i], "alert");
            inWindow = inWindow || !strcmp(argv[i], "window");
            if (!strncmp(argv[i], "stay", 4)) {                       // stay, or stay:SECONDS
                stay = YES;
                if (argv[i][4] == ':') staySeconds = atof(argv[i] + 5);
            }
            unveil = unveil || !strcmp(argv[i], "unveil");
            checkIn = checkIn || !strcmp(argv[i], "checkin");
            rootWindow = rootWindow || !strcmp(argv[i], "root");
            above = above || !strcmp(argv[i], "above");
            asApplication = asApplication || !strcmp(argv[i], "app");
        }
        // CoreAnimation has displays only where a display server runs: in a booted device with backboardd.
        NSArray *displays = [NSClassFromString(@"CADisplay") valueForKey:@"displays"];
        NSMutableArray *displayNames = [NSMutableArray array];
        for (id display in displays) [displayNames addObject:[NSString stringWithFormat:@"%@ %@", [display valueForKey:@"name"], NSStringFromCGRect([[display valueForKey:@"bounds"] CGRectValue])]];
        Say(@"displays", displayNames);
        if (inWindow) {
            if (!displays.count) GivePhoneDisplay();
            else Say(@"initial display", @"left to UIKit: CoreAnimation has displays");
            WatchDisplayLinks();
        }
        BOOL shell = displays.count && ConnectDisplayIfShell();
        // UIKit has an application class of its own for a home-screen process: it does not wait for anyone
        // to send it a scene, and its windows' contexts go to the render server.
        if (asApplication) return UIApplicationMain(argc, argv, shell ? @"UISystemShellApplication" : nil, @"HomeScreen");
        int status = Body();
        if (status) return status;
        if (stay) {
            // Stays for a while, so that whoever shows the device's screen can look at it.
            Say(@"staying", @(staySeconds));
            [[NSRunLoop currentRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:staySeconds]];
        }
    }
    return 0;
}
