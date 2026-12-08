// attrapp's battery for an app in a Simulator, whose UIKit has none (TODO T47). Put into an app with
// DYLD_INSERT_LIBRARIES, it lets UIDevice answer from the battery that is set in the device.
//
// The Simulator's UIKit is built without the battery: `batteryLevel` and `batteryState` read fields that nothing
// sets, and `setBatteryMonitoringEnabled:` and `_setBatteryLevel:` are empty, so every app is told -1 and
// UIDeviceBatteryStateUnknown. The battery itself is kept where iOS keeps it, in the device's notify state
// `com.apple.system.powersources.percent`, packed as IOKit's IOPSGetPercentRemaining reads it: the percentage in the
// low byte, charging in bit 17, valid in bit 19, fully charged in bit 21. `attrapp state DEVICE battery …` sets it
// (experiments/state_device.py); with nothing set the app is told what a Simulator tells it.
//
// As on a phone, an app that has not turned monitoring on is told -1 and unknown, and the two notifications are
// posted only while it is on.
#import <UIKit/UIKit.h>
#import <objc/runtime.h>
#include <notify.h>

static const char *Key = "com.apple.system.powersources.percent";
enum { Charging = 1 << 17, Valid = 1 << 19, Full = 1 << 21 };

static uint64_t Packed;
static BOOL Monitoring;

static void Say(NSString *format, ...) NS_FORMAT_FUNCTION(1, 2);
static void Say(NSString *format, ...) {
    va_list arguments;
    va_start(arguments, format);
    NSString *text = [[NSString alloc] initWithFormat:format arguments:arguments];
    va_end(arguments);
    NSLog(@"attrapp-battery: %@", text);
}

static UIDeviceBatteryState StateOf(uint64_t packed) {
    if (!(packed & Valid)) return UIDeviceBatteryStateUnknown;
    if (packed & Full) return UIDeviceBatteryStateFull;
    return packed & Charging ? UIDeviceBatteryStateCharging : UIDeviceBatteryStateUnplugged;
}

static float LevelOf(uint64_t packed) {
    return packed & Valid ? MIN(packed & 0xff, 100) / 100.0f : -1.0f;
}

static float BatteryLevel(id self, SEL _cmd) {
    return Monitoring ? LevelOf(Packed) : -1.0f;
}

static UIDeviceBatteryState BatteryState(id self, SEL _cmd) {
    return Monitoring ? StateOf(Packed) : UIDeviceBatteryStateUnknown;
}

static BOOL IsMonitoring(id self, SEL _cmd) {
    return Monitoring;
}

static void SetMonitoring(id self, SEL _cmd, BOOL on) {
    Monitoring = on;
}

static void Changed(uint64_t packed) {
    uint64_t before = Packed;
    Packed = packed;
    Say(@"the battery is %.2f, state %ld (0x%llx); monitoring %@", LevelOf(packed), (long)StateOf(packed), packed, Monitoring ? @"on" : @"off");
    if (!Monitoring) return;
    NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
    if (StateOf(before) != StateOf(packed))
        [center postNotificationName:UIDeviceBatteryStateDidChangeNotification object:UIDevice.currentDevice];
    if (LevelOf(before) != LevelOf(packed))
        [center postNotificationName:UIDeviceBatteryLevelDidChangeNotification object:UIDevice.currentDevice];
}

static void Replace(SEL selector, IMP replacement) {
    Method method = class_getInstanceMethod(UIDevice.class, selector);
    if (method) method_setImplementation(method, replacement);
    else Say(@"UIDevice has no %@", NSStringFromSelector(selector));
}

__attribute__((constructor)) static void TakeTheBattery(void) {
    Replace(@selector(batteryLevel), (IMP)BatteryLevel);
    Replace(@selector(batteryState), (IMP)BatteryState);
    Replace(@selector(isBatteryMonitoringEnabled), (IMP)IsMonitoring);
    Replace(@selector(setBatteryMonitoringEnabled:), (IMP)SetMonitoring);
    int token;
    if (notify_register_check(Key, &token) == NOTIFY_STATUS_OK) {
        notify_get_state(token, &Packed);
        notify_cancel(token);
    }
    uint32_t status = notify_register_dispatch(Key, &token, dispatch_get_main_queue(), ^(int which) {
        uint64_t packed = 0;
        notify_get_state(which, &packed);
        Changed(packed);
    });
    Say(@"in %@: the battery is %.2f, state %ld (0x%llx); notify %u", NSBundle.mainBundle.bundleIdentifier, LevelOf(Packed),
        (long)StateOf(Packed), Packed, status);
}
