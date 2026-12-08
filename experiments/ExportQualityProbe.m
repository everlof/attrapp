#import "../src/DeviceSkin.h"
#import "../src/DeviceProfiles.h"

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        if (argc != 7) return 2;
        BOOL exported = ExportDevicePreview([NSString stringWithUTF8String:argv[1]],
            [NSString stringWithUTF8String:argv[2]], NSMakeSize(atof(argv[3]), atof(argv[4])), atoi(argv[5]), DeviceProfileNamed([NSString stringWithUTF8String:argv[6]]));
        return exported ? 0 : 1;
    }
}
