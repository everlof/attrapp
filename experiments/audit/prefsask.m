// Asks the preferences daemon of the device it runs in about one key of this program's own domain
// (empty_device.py preferences builds it, with a bundle identifier, and starts it there).
//
//   prefsask KEY [VALUE]
//
// It reads KEY through NSUserDefaults, as an app reads its own preferences. With VALUE it then sets the key,
// synchronizes, and reads again. Which home it has is up to whoever starts it: `simctl spawn` gives a
// program the device's home, and HOME and CFFIXED_USER_HOME in its environment give it another, as an
// installed app has its data container.
//
// One line of JSON goes to stdout.
#import <Foundation/Foundation.h>

int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc < 2) {
            fprintf(stderr, "prefsask KEY [VALUE]\n");
            return 2;
        }
        NSString *key = @(argv[1]), *value = argc > 2 ? @(argv[2]) : nil;
        NSUserDefaults *defaults = NSUserDefaults.standardUserDefaults;
        id before = [defaults objectForKey:key];
        BOOL synchronized = NO;
        if (value) {
            [defaults setObject:value forKey:key];
            synchronized = CFPreferencesAppSynchronize(kCFPreferencesCurrentApplication);
        }
        NSDictionary *said = @{@"identifier": NSBundle.mainBundle.bundleIdentifier ?: @"none", @"home": NSHomeDirectory(), @"key": key,
                               @"before": before ?: NSNull.null, @"set": value ?: NSNull.null, @"synchronized": @(synchronized),
                               @"after": [defaults objectForKey:key] ?: NSNull.null};
        NSData *data = [NSJSONSerialization dataWithJSONObject:said options:NSJSONWritingSortedKeys error:nil];
        fwrite(data.bytes, 1, data.length, stdout);
        fputc('\n', stdout);
    }
    return 0;
}
