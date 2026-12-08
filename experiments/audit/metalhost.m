// The Mac's side of the Simulator runtime's Metal, for one plain process that has no booted device.
//
// A booted device gets this from CoreSimulator: its SimMetalHost listens, and hands the listener to the
// Mac's own MTLSimImplementation (`init_with_xpc_connection`, the framework's one export). The Mac's
// MTLSimDriverHost does the same. This does the same under a service name that launchd owns for it;
// draw_uikit.py loads the launchd job for one run and removes it again.
//
// Never yet used by a client: a Simulator-built process outside a device has a NULL bootstrap port and
// finds no service (3 December 2026). Whether the listener of a Mach service is accepted is untested.
//
//   metalhost SERVICE-NAME      the runtime's Metal asks for com.apple.metal.simulator.PROGRAM first
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#import <xpc/xpc.h>
#import <dlfcn.h>

int main(int argc, char **argv) {
    if (argc < 2) { fprintf(stderr, "usage: metalhost SERVICE-NAME\n"); return 2; }
    void *implementation = dlopen("/System/Library/PrivateFrameworks/MTLSimImplementation.framework/Versions/A/MTLSimImplementation", RTLD_NOW);
    void (*serve)(xpc_connection_t, uint64_t, void *) = implementation ? dlsym(implementation, "init_with_xpc_connection") : NULL;
    if (!serve) { fprintf(stderr, "metalhost: no init_with_xpc_connection in MTLSimImplementation: %s\n", dlerror()); return 1; }
    xpc_connection_t listener = xpc_connection_create_mach_service(argv[1], dispatch_get_main_queue(), XPC_CONNECTION_MACH_SERVICE_LISTENER);
    dispatch_async(dispatch_get_main_queue(), ^{
        id<MTLDevice> device = MTLCreateSystemDefaultDevice();
        fprintf(stderr, "metalhost: serving %s with %s\n", argv[1], device.name.UTF8String ?: "no device");
        serve(listener, device.registryID, NULL);
    });
    dispatch_main();
}
