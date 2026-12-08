#include <dlfcn.h>
#include <stdio.h>
int main(void) {
    dlopen("/System/Library/Frameworks/SwiftUI.framework/SwiftUI", RTLD_NOW);
    const char *names[] = {"$s7SwiftUI7StepperVMa", "$s7SwiftUI7StepperVMn", "$s7SwiftUI4ListVMa", "$s7SwiftUI4ListVMn", "$s7SwiftUI4FormVMn", "$s7SwiftUI6ToggleVMn", "$s7SwiftUI6PickerVMn", "$s7SwiftUI3AppMp", "$s7SwiftUI15NavigationStackVMn"};
    for (int i = 0; i < 9; i++) { void *p = dlsym(RTLD_DEFAULT, names[i]); Dl_info info = {0}; if (p) dladdr(p, &info); printf("%s -> %p %s\n", names[i], p, info.dli_fname ? info.dli_fname : "-"); }
    return 0;
}
