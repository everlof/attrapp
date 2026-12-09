// attrapp's network kind for an app in a Simulator (TODO T47, T48). Built into attrapp-network.dylib and put into an
// app with DYLD_INSERT_LIBRARIES, it lets the app be offline, on Wi-Fi, on a cellular network, on an expensive one or
// in Low Data Mode, as NWPathMonitor, nw_path_monitor, SCNetworkReachability and URLSession tell it.
//
// On a phone the kernel answers what a path is. Network.framework in the Simulator runtime (iOS 27.2, 24B8117) is
// built without that: nw_path_evaluator_evaluate there calls nw_path_simulator_get_path_result in place of NECP
// (read; and measured, no necp call in a process with three monitors and ten requests). It asks the Mac's kernel
// two smaller things, through the Mac's own libsystem_kernel:
//   1. which interface the route to the destination leaves by: nw_route_get_ifindex writes a routing message
//      (version 5, type 0x11, a silent RTM_GET) to a PF_ROUTE socket and reads the interface's index out of the
//      answer. A monitor asks for the default route, a connection for its endpoint's address. A write that fails,
//      as the kernel's does with ESRCH when it has no route, is no interface, and the path is unsatisfied (read);
//   2. what that interface is: nw_interface_ioctl_get_functional_type (SIOCGIFFUNCTIONALTYPE), _get_expensive
//      (SIOCGIFEXPENSIVE) and _get_constrained (SIOCGIFCONSTRAINED), among eight ioctls on a datagram socket (read).
// It asks again, for every monitor and connection of the process, when the notify name
// com.apple.system.SystemConfiguration.nwi is posted in the device (read; measured). Nothing in a device changes what
// the Mac's kernel answers, and Network.framework has no preference, environment variable or override for it: its
// symbols and strings were searched, the overrides it has belong to one connection's flow, and com.apple.networkd's
// settings concern other things.
//
// So the library answers those two questions, and Network.framework does the rest by itself: the status, the
// interface's type, isExpensive, isConstrained, why a path is unsatisfied, and what a URLSession does with
// allowsCellularAccess, allowsConstrainedNetworkAccess and waitsForConnectivity. The Swift API and the C API are one
// binary, which interposing cannot get between; both sit on top of these calls into libsystem, which it can.
//
// The kind is a notify state in the device, as the battery is (attrapp-battery.m): the name below for every app with
// the library, and the name with ".BUNDLE-ID" after it for one app, which wins. Set it and say that the network
// changed, with the device's own notifyutil:
//     notifyutil -s dev.scratch.attrapp.network.kind VALUE -p dev.scratch.attrapp.network.kind \
//                -p com.apple.system.SystemConfiguration.nwi
// VALUE is bits: 1 the value counts (0 is "nothing set here"), 2 offline, 4 expensive, 8 constrained, 16 offline
// reaches 127.0.0.1 and ::1 too (a phone reaches itself when it is offline, but in a Simulator that address is the
// Mac, where a test's server often is), and in bits 8 to 11 the interface's type in nw_interface_type_t's numbers:
// 0 as the Mac's, 1 Wi-Fi, 2 cellular, 3 wired. Cellular is expensive, as on a phone. With a type given, expensive
// and constrained are exactly what the bits say; with none, the bits only add to what the Mac's interface is.
// The device forgets a notify state when no process is registered for its name (measured). The library is, while the
// app runs; a kind set before the app is opened needs something else in the device that is (`attrapp network DEVICE
// kind` leaves a `notifyutil -w NAME` there). A process outside a device has no notifyd: ATTRAPP_NETWORK_KIND in its
// environment is the kind it starts with.
//
// A network that goes away takes its connections with it: on a phone the kernel ends the sockets that went by an
// interface that is gone. Here the Mac's interface is still there, and a request on a connection that a session had
// kept from before went out and was answered though the app was offline (measured, netagent-2). So when the kind
// becomes offline, or the interface's type changes, the library ends this process's connected internet sockets
// itself, as the kernel would (shutdown), and a connect is answered as with no route. Sockets to the loopback are
// left alone unless the kind says the loopback too.
//
// What it does not give, each read in the runtime and measured:
//   - a request that forbids expensive networks (allowsExpensiveNetworkAccess false) still goes out. Network.framework
//     in the Simulator asks whether the path is expensive before it has given the path a status, and until then the
//     answer is no, so it never applies that wish, with this library or on a Mac whose own network is expensive.
//     isExpensive itself is right;
//   - SCNetworkReachability is reachable or not by the same path, but its Simulator build never sets the WWAN flag;
//   - CTTelephonyNetworkInfo has no radio technology: the runtime has no CommCenter to ask.
// And what it does not reach: name lookups, which the Mac answers, the interface's name (a cellular en0, where a phone
// has pdp_ip0), a process of the app's that it is not in (WebKit's network process, nsurlsessiond for a background
// session), and a Mac that has no network: a kind takes a network away or changes what it is, it does not give one.
#import <Foundation/Foundation.h>
#include <errno.h>
#include <net/if.h>
#include <netinet/in.h>
#include <notify.h>
#include <os/lock.h>
#include <stdarg.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <sys/sockio.h>
#include <unistd.h>

static const char *Key = "dev.scratch.attrapp.network.kind";
enum { Set = 1 << 0, Offline = 1 << 1, Expensive = 1 << 2, Constrained = 1 << 3, LoopbackToo = 1 << 4, TypeShift = 8 };
enum { AsTheMac = 0, WiFi = 1, Cellular = 2, Wired = 3 };

// The two ioctls that the SDK does not name, and the head of a routing message (struct rt_msghdr, 92 bytes), which
// the iOS SDK leaves out altogether.
#define GetExpensive _IOWR('i', 160, struct ifreq)
#define GetConstrained _IOWR('i', 204, struct ifreq)
struct RouteMessage {
    uint16_t length;
    uint8_t version, type;
    uint8_t rest[88];
};
enum { RouteVersion = 5, RouteGet = 0x4, RouteGetSilent = 0x11 };

static os_unfair_lock Lock = OS_UNFAIR_LOCK_INIT;
static int Tokens[2] = {NOTIFY_TOKEN_INVALID, NOTIFY_TOKEN_INVALID};        // the app's own name, then the device's
static uint64_t Values[2];
static uint64_t AtTheStart;
static uint64_t Before;                                                     // the kind at the last change, to tell what went away

// The kind now. notify_check reads shared memory, so asking costs nothing until somebody has posted the name.
static uint64_t Kind(void) {
    os_unfair_lock_lock(&Lock);
    for (int which = 0; which < 2; which++) {
        int changed = 0;
        if (Tokens[which] != NOTIFY_TOKEN_INVALID && notify_check(Tokens[which], &changed) == NOTIFY_STATUS_OK && changed)
            notify_get_state(Tokens[which], &Values[which]);
    }
    uint64_t kind = Values[0] & Set ? Values[0] : Values[1] & Set ? Values[1] : AtTheStart;
    os_unfair_lock_unlock(&Lock);
    return kind & Set ? kind : 0;
}

// Whether the Mac's interface of that name carries a network: wired, Wi-Fi or cellular. The loopback, a tunnel and
// the rest are left as they are.
static BOOL CarriesANetwork(int fd, const char *name) {
    struct ifreq asked = {0};
    strlcpy(asked.ifr_name, name, sizeof asked.ifr_name);
    if (ioctl(fd, SIOCGIFFUNCTIONALTYPE, &asked) < 0) return NO;
    uint32_t type = asked.ifr_ifru.ifru_functional_type;
    return type == IFRTYPE_FUNCTIONAL_WIRED || type == IFRTYPE_FUNCTIONAL_WIFI_INFRA || type == IFRTYPE_FUNCTIONAL_CELLULAR;
}

// What an interface is. Every asker in the app is answered alike.
static int Ioctl(int fd, unsigned long request, ...) {
    va_list arguments;
    va_start(arguments, request);
    void *argument = va_arg(arguments, void *);
    va_end(arguments);
    int result = ioctl(fd, request, argument);
    if (result < 0 || !argument || (request != SIOCGIFFUNCTIONALTYPE && request != GetExpensive && request != GetConstrained))
        return result;
    uint64_t kind = Kind();
    struct ifreq *asked = argument;
    if (!kind || !CarriesANetwork(fd, asked->ifr_name)) return result;
    static const uint32_t Functional[] = {[WiFi] = IFRTYPE_FUNCTIONAL_WIFI_INFRA, [Cellular] = IFRTYPE_FUNCTIONAL_CELLULAR,
                                          [Wired] = IFRTYPE_FUNCTIONAL_WIRED};
    unsigned type = (kind >> TypeShift) & 0xf;
    if (type > Wired) type = AsTheMac;
    if (request == SIOCGIFFUNCTIONALTYPE) {
        if (type != AsTheMac) asked->ifr_ifru.ifru_functional_type = Functional[type];
    } else {
        BOOL said = request == GetExpensive ? (kind & Expensive) || type == Cellular : (kind & Constrained) != 0;
        if (said || type != AsTheMac) asked->ifr_ifru.ifru_intval = said;
    }
    return result;
}

// A raw socket that is written a routing message is a routing socket: a raw socket of another kind takes root.
static BOOL IsRoutingSocket(int fd) {
    int type = 0;
    socklen_t size = sizeof type;
    return getsockopt(fd, SOL_SOCKET, SO_TYPE, &type, &size) == 0 && type == SOCK_RAW;
}

// A routing message's destination follows its head.
static BOOL ToLoopback(const struct sockaddr *to, size_t size) {
    if (size >= sizeof(struct sockaddr_in) && to->sa_family == AF_INET)
        return (ntohl(((const struct sockaddr_in *)to)->sin_addr.s_addr) >> 24) == IN_LOOPBACKNET;
    if (size >= sizeof(struct sockaddr_in6) && to->sa_family == AF_INET6) {
        const struct in6_addr *address = &((const struct sockaddr_in6 *)to)->sin6_addr;
        return IN6_IS_ADDR_LOOPBACK(address) || (IN6_IS_ADDR_V4MAPPED(address) && address->s6_addr[12] == IN_LOOPBACKNET);
    }
    return NO;
}

// Whether the kind leaves no way to an address: offline, and the address is not the loopback's unless that is cut too.
static BOOL NoWayTo(uint64_t kind, const struct sockaddr *to, size_t size) {
    return (kind & Offline) && to && (to->sa_family == AF_INET || to->sa_family == AF_INET6) && ((kind & LoopbackToo) || !ToLoopback(to, size));
}

// The connections that a network takes with it when it goes: every connected internet socket of the process is shut
// down, which its owner meets as the other end closing.
static void EndConnections(BOOL loopbackToo) {
    int ended = 0;
    for (int fd = 0, limit = getdtablesize(); fd < limit; fd++) {
        struct sockaddr_storage peer;
        socklen_t size = sizeof peer;
        if (getpeername(fd, (struct sockaddr *)&peer, &size) != 0) continue;       // no socket, or not connected
        if (peer.ss_family != AF_INET && peer.ss_family != AF_INET6) continue;
        if (!loopbackToo && ToLoopback((const struct sockaddr *)&peer, size)) continue;
        if (shutdown(fd, SHUT_RDWR) == 0) ended++;
    }
    if (ended) NSLog(@"attrapp-path: the network went away, and %d connections with it", ended);
}

// The kind changed while the app runs.
static void Changed(void) {
    uint64_t now = Kind(), before;
    os_unfair_lock_lock(&Lock);
    before = Before;
    Before = now;
    os_unfair_lock_unlock(&Lock);
    int cut = now & Offline ? (now & LoopbackToo ? 2 : 1) : 0, was = before & Offline ? (before & LoopbackToo ? 2 : 1) : 0;
    if (cut > was) EndConnections(cut == 2);
    else if (!cut && !was && ((now >> TypeShift) & 0xf) != ((before >> TypeShift) & 0xf)) EndConnections(NO);
}

// A connection that the app makes with sockets of its own: with no way there, as the kernel answers with no route.
static int Connect(int fd, const struct sockaddr *to, socklen_t size) {
    if (NoWayTo(Kind(), to, size)) {
        errno = ENETUNREACH;
        return -1;
    }
    return connect(fd, to, size);
}

static int ConnectX(int fd, const sa_endpoints_t *ends, sae_associd_t association, unsigned int flags, const struct iovec *data, unsigned int count,
                    size_t *sent, sae_connid_t *connection) {
    if (ends && NoWayTo(Kind(), ends->sae_dstaddr, ends->sae_dstaddrlen)) {
        errno = ENETUNREACH;
        return -1;
    }
    return connectx(fd, ends, association, flags, data, count, sent, connection);
}

// Which interface a route leaves by. Offline, the question is answered as the kernel answers when it has no route,
// for every asker in the app; any other write goes to the kernel. (Who asks is not looked at: with a second
// interposing library in the app the caller is that library, not Network.framework. Measured.)
static ssize_t Write(int fd, const void *buffer, size_t size) {
    const struct RouteMessage *message = buffer;
    if (buffer && size >= sizeof *message && message->length == size && message->version == RouteVersion &&
        (message->type == RouteGet || message->type == RouteGetSilent)) {
        uint64_t kind = Kind();
        const struct sockaddr *to = (const struct sockaddr *)(message + 1);
        // A monitor asks for the default route, with no address of a family after the head: offline has none.
        BOOL anywhere = size - sizeof *message < sizeof(struct sockaddr_in) || (to->sa_family != AF_INET && to->sa_family != AF_INET6);
        if ((kind & Offline) && IsRoutingSocket(fd) && (anywhere || NoWayTo(kind, to, size - sizeof *message))) {
            errno = ESRCH;
            return -1;
        }
    }
    return write(fd, buffer, size);
}

__attribute__((used, section("__DATA,__interpose"))) static const struct {
    const void *replacement;
    const void *original;
} Interposed[] = {{(const void *)Ioctl, (const void *)ioctl}, {(const void *)Write, (const void *)write},
                  {(const void *)Connect, (const void *)connect}, {(const void *)ConnectX, (const void *)connectx}};

__attribute__((constructor)) static void TakeTheNetworkKind(void) {
    const char *given = getenv("ATTRAPP_NETWORK_KIND");
    AtTheStart = given ? strtoull(given, NULL, 0) : 0;
    NSString *bundle = NSBundle.mainBundle.bundleIdentifier;
    uint32_t own = bundle ? notify_register_check([NSString stringWithFormat:@"%s.%@", Key, bundle].UTF8String, &Tokens[0]) : NOTIFY_STATUS_INVALID_NAME;
    uint32_t device = notify_register_check(Key, &Tokens[1]);
    if (own != NOTIFY_STATUS_OK) Tokens[0] = NOTIFY_TOKEN_INVALID;
    if (device != NOTIFY_STATUS_OK) Tokens[1] = NOTIFY_TOKEN_INVALID;
    Before = Kind();
    // Told of each change as well, for the connections that a network takes with it.
    dispatch_queue_t changes = dispatch_queue_create("attrapp.network.kind", DISPATCH_QUEUE_SERIAL);
    int told;
    if (bundle) notify_register_dispatch([NSString stringWithFormat:@"%s.%@", Key, bundle].UTF8String, &told, changes, ^(int token) { Changed(); });
    notify_register_dispatch(Key, &told, changes, ^(int token) { Changed(); });
    NSLog(@"attrapp-path: in %@: the network's kind is 0x%llx; notify %u and %u", bundle ?: @"a process without a bundle", Kind(), own, device);
}
