// attrapp's network library for an app in a Simulator (TODO T48). Put into an app with DYLD_INSERT_LIBRARIES.
//
// CFNetwork keeps an HTTP archive of every request a process makes when its preference `har-capture-global` (domain
// com.apple.CFNetwork) is a date to come, and writes each entry to the unified log (subsystem com.apple.CFNetwork,
// category HAR). It does so only in a development environment, which it takes from the process's get-task-allow. A
// Debug build that Xcode installs on a phone has it; an app in a Simulator has not, so CFNetwork records nothing for
// it. When CFNetwork asks, and only then, the library answers that the app may be debugged, as a phone's Debug build
// may. CFNetwork's own recording does the rest; nothing else in the app is answered differently.
#import <Foundation/Foundation.h>
#include <dlfcn.h>

typedef struct __SecTask *SecTaskRef;
extern CFTypeRef SecTaskCopyValueForEntitlement(SecTaskRef task, CFStringRef entitlement, CFErrorRef *error);

static BOOL FromCFNetwork(const void *caller) {
    Dl_info info;
    return dladdr(caller, &info) && info.dli_fname && strstr(info.dli_fname, "/CFNetwork.framework/");
}

static CFTypeRef Entitlement(SecTaskRef task, CFStringRef entitlement, CFErrorRef *error) {
    if (entitlement && FromCFNetwork(__builtin_return_address(0)) &&
        (CFEqual(entitlement, CFSTR("get-task-allow")) || CFEqual(entitlement, CFSTR("com.apple.security.get-task-allow")))) {
        return CFRetain(kCFBooleanTrue);
    }
    return SecTaskCopyValueForEntitlement(task, entitlement, error);
}

__attribute__((used, section("__DATA,__interpose"))) static const struct {
    const void *replacement;
    const void *original;
} Interposed[] = {{(const void *)Entitlement, (const void *)SecTaskCopyValueForEntitlement}};
