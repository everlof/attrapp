#include <stdio.h>
#include <stdlib.h>
#include <dlfcn.h>
#include <stdint.h>
#include <ptrauth.h>
#include <CoreText/CoreText.h>
int main(int argc, char **argv) {
    // argv[1] = unslid address of CTFontGetTrackingFloor, argv[2..] = unslid addresses of C strings
    void *actual = dlsym(RTLD_DEFAULT, "CTFontGetTrackingFloor");
    if (!actual) { printf("no symbol\n"); return 1; }
    uintptr_t real = (uintptr_t)ptrauth_strip(actual, ptrauth_key_function_pointer);
    uintptr_t unslid = strtoull(argv[1], NULL, 16);
    intptr_t slide = real - unslid;
    printf("slide 0x%lx\n", (long)slide);
    for (int i = 2; i < argc; i++) {
        uintptr_t address = strtoull(argv[i], NULL, 16) + slide;
        printf("%s -> \"%s\"\n", argv[i], (const char *)address);
    }
    return 0;
}
