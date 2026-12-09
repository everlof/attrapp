// What the Swift half of attrapp's NFC library needs in C (TODO T52): the poll configuration CoreNFC makes for a tag
// session, and the app's calls of CoreNFC's two Swift initializers of NFCTagReaderSession pointed at the library's
// (attrapp-nfc-swift.swift), which take the same parameters and so have the same calling convention.
//
// An app calls a Swift initializer of another module through a pointer that dyld fills in at launch, one for each
// symbol the app's image binds (in __got, or __la_symbol_ptr in an older build), and the image's indirect symbol
// table names each. Those pointers that name CoreNFC's two are set to the library's, in the images loaded now and in
// those loaded later. CoreNFC itself is not touched, and the runtime's own libraries, which do not call these, are
// left alone.
#import <Foundation/Foundation.h>
#import <objc/runtime.h>
#include <dlfcn.h>
#include <mach-o/dyld.h>
#include <mach-o/loader.h>
#include <mach-o/nlist.h>
#include <mach/mach.h>
#include <string.h>
#import "attrapp-nfc-swift.h"

// What CoreNFC has and does not declare.
@interface NSObject (AttrappCoreNFCSwift)
+ (id)configWithNFCPollingOption:(NFCPollingOption)option sessionType:(NSUInteger)sessionType;
- (id)encodeToPollConfig;
@end

id AttrappPollConfig(NFCPollingOption option, NSArray<NSString *> *identifiers, NSArray<NSString *> *systemCodes) {
    if (identifiers) {
        if (@available(iOS 26.4, *)) {
            NFCTagReaderSessionConfiguration *configuration = [[NFCTagReaderSessionConfiguration alloc] initWithPollingOption:option
                iso7816SelectIdentifiers:identifiers felicaSystemCodes:systemCodes ?: @[]];
            id pollConfig = [(id)configuration encodeToPollConfig];
            if (pollConfig) return pollConfig;
        }
    }
    return [objc_getClass("NFCoreNFCPollConfig") configWithNFCPollingOption:option sessionType:3];
}

// The library's two, by their Swift names (module AttrappNFC), and CoreNFC's two that they stand in for.
extern void AttrappPollingOptionInit(void) __asm__(
    "_$sSo19NFCTagReaderSessionC10AttrappNFCE20attrappPollingOption8delegate5queueABSgSo010NFCPollingH0V_04CoreE00abC8Delegate_pSo012OS_dispatch_J0CSgtcfC");
extern void AttrappConfigurationInit(void) __asm__(
    "_$sSo19NFCTagReaderSessionC10AttrappNFCE20attrappConfiguration8delegate5queueA2B04CoreE0E0G0V_AG0abC8Delegate_pSo012OS_dispatch_I0CSgtcfC");

static const struct {
    const char *name;
    void (*to)(void);
} Rebindings[] = {
    // init?(pollingOption:delegate:queue:)
    {"_$sSo19NFCTagReaderSessionC7CoreNFCE13pollingOption8delegate5queueABSgSo010NFCPollingG0V_AC0abC8Delegate_pSo012OS_dispatch_I0CSgtcfC",
     AttrappPollingOptionInit},
    // init(configuration:delegate:queue:)
    {"_$sSo19NFCTagReaderSessionC7CoreNFCE13configuration8delegate5queueA2bCE13ConfigurationV_AC0abC8Delegate_pSo012OS_dispatch_H0CSgtcfC",
     AttrappConfigurationInit},
};

static BOOL Set(void **pointer, void (*to)(void), BOOL constant) {
    if (*pointer == (void *)to) return NO;
    if (constant) {                                  // dyld makes __DATA_CONST read-only once it has bound it
        vm_address_t page = (vm_address_t)pointer & ~(vm_address_t)(vm_page_size - 1);
        if (vm_protect(mach_task_self(), page, vm_page_size, false, VM_PROT_READ | VM_PROT_WRITE | VM_PROT_COPY) != KERN_SUCCESS) return NO;
        *pointer = (void *)to;
        vm_protect(mach_task_self(), page, vm_page_size, false, VM_PROT_READ);
    } else {
        *pointer = (void *)to;
    }
    return YES;
}

static void Rebind(const struct mach_header *header, intptr_t slide) {
    if (header->magic != MH_MAGIC_64 || (header->flags & MH_DYLIB_IN_CACHE)) return;
    const struct mach_header_64 *image = (const struct mach_header_64 *)header;
    const struct symtab_command *symbols = NULL;
    const struct dysymtab_command *dynamic = NULL;
    const struct segment_command_64 *linkedit = NULL;
    const struct load_command *command = (const void *)(image + 1);
    for (uint32_t index = 0; index < image->ncmds; index++, command = (const void *)((const char *)command + command->cmdsize)) {
        if (command->cmd == LC_SYMTAB) symbols = (const void *)command;
        else if (command->cmd == LC_DYSYMTAB) dynamic = (const void *)command;
        else if (command->cmd == LC_SEGMENT_64 && !strcmp(((const struct segment_command_64 *)command)->segname, SEG_LINKEDIT))
            linkedit = (const void *)command;
    }
    if (!symbols || !dynamic || !linkedit || !dynamic->nindirectsyms) return;
    uintptr_t base = (uintptr_t)slide + linkedit->vmaddr - linkedit->fileoff;
    const struct nlist_64 *table = (const void *)(base + symbols->symoff);
    const char *strings = (const char *)(base + symbols->stroff);
    const uint32_t *indirect = (const uint32_t *)(base + dynamic->indirectsymoff);
    int set = 0;
    command = (const void *)(image + 1);
    for (uint32_t index = 0; index < image->ncmds; index++, command = (const void *)((const char *)command + command->cmdsize)) {
        if (command->cmd != LC_SEGMENT_64) continue;
        const struct segment_command_64 *segment = (const void *)command;
        BOOL constant = !strcmp(segment->segname, "__DATA_CONST") || !strcmp(segment->segname, "__AUTH_CONST");
        const struct section_64 *section = (const void *)(segment + 1);
        for (uint32_t number = 0; number < segment->nsects; number++, section++) {
            uint32_t type = section->flags & SECTION_TYPE;
            if (type != S_LAZY_SYMBOL_POINTERS && type != S_NON_LAZY_SYMBOL_POINTERS) continue;
            void **pointers = (void **)((uintptr_t)slide + section->addr);
            for (uint64_t at = 0; at < section->size / sizeof(void *); at++) {
                uint32_t symbol = indirect[section->reserved1 + at];
                if (symbol & (INDIRECT_SYMBOL_LOCAL | INDIRECT_SYMBOL_ABS) || symbol >= symbols->nsyms) continue;
                const char *name = strings + table[symbol].n_un.n_strx;
                if (strncmp(name, "_$sSo19NFCTagReaderSessionC7CoreNFCE", 36)) continue;
                for (size_t each = 0; each < sizeof Rebindings / sizeof *Rebindings; each++)
                    if (!strcmp(name, Rebindings[each].name) && Set(&pointers[at], Rebindings[each].to, constant)) set++;
            }
        }
    }
    if (set) {
        Dl_info info;
        NSLog(@"attrapp-nfc: Swift's NFCTagReaderSession initializers answered in %s (%d of the image's pointers)",
              dladdr(header, &info) && info.dli_fname ? info.dli_fname : "an image", set);
    }
}

__attribute__((constructor)) static void Begin(void) {
    _dyld_register_func_for_add_image(Rebind);
}
