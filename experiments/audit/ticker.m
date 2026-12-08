// A test app that shows which of its frames it is on, for measuring pictures that are taken of it
// (empty_device.py stream builds it as Ticker.app and reads the pictures).
//
// It counts the ticks of its display link and shows the count three ways. As a number. As 24 squares in a
// row, white for a 1 and black for a 0, the lowest bit on the left. And in a second row as the opposite of
// each square, so that a picture torn between two frames, or one that is not this app's, can be told from a
// whole one. A bar moves across the screen with the count, for the eye.
//
// The squares are 14 points wide and 16 apart, the first at x 9; the rows are at y 120 and y 140. On a
// screen at three pixels a point the middle of square i is at pixel (48 + 48 i, 381) and (48 + 48 i, 441).
//
// Its window is made by a scene delegate: UIKit of iOS 27 stops an app that has not taken up scenes
// (the first ticker made its window in the app delegate and was ended with a trap in
// _UIApplicationEvaluateRuntimeIssueForNoSceneLifecycleAdoption as its scene arrived).
#import <UIKit/UIKit.h>

enum { Bits = 24 };

@interface TickerScene : UIResponder <UIWindowSceneDelegate>
@property (nonatomic) UIWindow *window;
@end

@implementation TickerScene {
    UIView *_bits[Bits], *_opposites[Bits], *_bar;
    UILabel *_number;
    NSUInteger _tick;
}

- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session options:(UISceneConnectionOptions *)options {
    self.window = [[UIWindow alloc] initWithWindowScene:(UIWindowScene *)scene];
    UIViewController *controller = [UIViewController new];
    UIView *view = controller.view;
    view.backgroundColor = [UIColor colorWithWhite:0.5 alpha:1];         // grey, so that a square of either colour stands out
    for (int i = 0; i < Bits; i++) {
        _bits[i] = [[UIView alloc] initWithFrame:CGRectMake(9 + 16 * i, 120, 14, 14)];
        _opposites[i] = [[UIView alloc] initWithFrame:CGRectMake(9 + 16 * i, 140, 14, 14)];
        [view addSubview:_bits[i]];
        [view addSubview:_opposites[i]];
    }
    _bar = [[UIView alloc] initWithFrame:CGRectMake(0, 190, 20, 60)];
    _bar.backgroundColor = UIColor.systemBlueColor;
    [view addSubview:_bar];
    _number = [[UILabel alloc] initWithFrame:CGRectMake(0, 290, view.bounds.size.width, 80)];
    _number.autoresizingMask = UIViewAutoresizingFlexibleWidth;
    _number.textAlignment = NSTextAlignmentCenter;
    _number.font = [UIFont monospacedDigitSystemFontOfSize:64 weight:UIFontWeightSemibold];
    [view addSubview:_number];
    self.window.rootViewController = controller;
    [self.window makeKeyAndVisible];
    [[CADisplayLink displayLinkWithTarget:self selector:@selector(tick:)] addToRunLoop:NSRunLoop.mainRunLoop forMode:NSRunLoopCommonModes];
}

- (void)tick:(CADisplayLink *)link {
    _tick++;
    for (int i = 0; i < Bits; i++) {
        BOOL one = (_tick >> i) & 1;
        _bits[i].backgroundColor = one ? UIColor.whiteColor : UIColor.blackColor;
        _opposites[i].backgroundColor = one ? UIColor.blackColor : UIColor.whiteColor;
    }
    _bar.frame = CGRectMake(_tick % 382, 190, 20, 60);
    _number.text = @(_tick).stringValue;
}
@end

@interface Ticker : UIResponder <UIApplicationDelegate>
@end

@implementation Ticker
- (UISceneConfiguration *)application:(UIApplication *)application configurationForConnectingSceneSession:(UISceneSession *)session options:(UISceneConnectionOptions *)options {
    UISceneConfiguration *configuration = [[UISceneConfiguration alloc] initWithName:@"Ticker" sessionRole:session.role];
    configuration.delegateClass = TickerScene.class;
    return configuration;
}
@end

int main(int argc, char **argv) {
    @autoreleasepool {
        return UIApplicationMain(argc, argv, nil, @"Ticker");
    }
}
