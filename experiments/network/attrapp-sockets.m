// attrapp's record of a web socket's messages, for an app in a Simulator (TODO T48). Built into attrapp-network.dylib
// with attrapp-network.m, which lets CFNetwork record, and put into an app with DYLD_INSERT_LIBRARIES.
//
// CFNetwork's archive is of HTTP transactions: of a web socket that URLSession opens it holds the upgrade, an entry with
// status 101, and nothing of the messages after it (measured, web-run-1). Those pass through the task's own methods in
// the app: sendMessage:completionHandler:, receiveMessageWithCompletionHandler:, sendPingWithPongReceiveHandler: and
// cancelWithCloseCode:reason:, which Swift's send, receive and cancel(with:reason:) call. URLSession has two loaders in
// the runtime, and each has its own task class with those four methods (read on 9 December 2026, in a process run
// against the runtime): CFNetwork's __NSURLSessionWebSocketTask, and Network.framework's NWURLSessionWebSocketTask for a
// session whose configuration uses that loader (_usesNWLoader). Both are taken.
//
// While CFNetwork records, which is while its preference har-capture-global (domain com.apple.CFNetwork) is a date to
// come, read as CFNetwork reads it, the library writes each message down: one line in sockets.ndjson beside the rules,
// with the task as CFNetwork's archive names it (_taskUUID), where the task has that name. Network.framework's has none
// that the library can read, so the line has what the task says of itself, and `har` gives its messages an entry of
// their own: CFNetwork's archive has no upgrade of that loader's (measured, netsockets-1). A message is written when the task says it was sent, or when it is given to the app; a ping when its pong
// comes; the app's close when the app asks for it, if the socket had opened. `attrapp network DEVICE har` puts the
// lines into the upgrade's entry as Chrome's archives have them, `_webSocketMessages`: type send or receive, time,
// opcode (1 text, 2 binary, 8 close, 9 ping, 10 pong) and data, a binary message's in base64, cut at har-body-size-limit
// as CFNetwork cuts a body. The app is given what it would have been given, when it would have. A process outside a
// device reads no device's preferences: ATTRAPP_NETWORK_RECORDING=1 in its environment says that CFNetwork records.
// The server's close is written down when a receive of the app's fails because of it, with the code and the reason the
// task then has (`_closeCode`), unless the app had closed first; a server that closes while the app waits for no
// message is not.
//
// Not here: a ping from the server, which the task answers by itself, a plain cancel, a web socket that is not
// URLSession's (Network.framework's WebSocket protocol, or an app's own over sockets), and rules,
// which are attrapp-answers.m's: they reach a web socket of CFNetwork's loader, which asks the URL protocols for its
// opening request, and not one of Network.framework's, which does not; the network's kind reaches both (attrapp-path.m).
#import <Foundation/Foundation.h>
#import <objc/runtime.h>
#include <notify.h>
#include <os/lock.h>
#include <unistd.h>

extern void AttrappNetworkWriteLine(NSString *name, NSDictionary *object);
extern NSURL *AttrappNetworkSocketURL(id task);             // attrapp-replay.m: the URL the app gave a played socket
extern NSTimeInterval AttrappNetworkMacTime(void);          // attrapp-answers.m: the Mac's clock, which a moved one is not

@interface NSURLSessionTask (AttrappSockets)                // CFNetwork's own
- (NSUUID *)_uniqueIdentifier;                              // what CFNetwork's archive calls a task, `_taskUUID`
@end

static os_unfair_lock Lock = OS_UNFAIR_LOCK_INIT;
static NSDate *Until;                                       // CFNetwork records until then
static NSUInteger Limit = 1 << 20;                          // and keeps that much of a body

// CFNetwork's preferences for its archive, read as CFNetwork reads them: once, and again when told that they changed.
static void ReadThePreferences(void) {
    CFStringRef domain = CFSTR("com.apple.CFNetwork");
    CFPreferencesAppSynchronize(domain);
    id until = CFBridgingRelease(CFPreferencesCopyAppValue(CFSTR("har-capture-global"), domain));
    id limit = CFBridgingRelease(CFPreferencesCopyAppValue(CFSTR("har-body-size-limit"), domain));
    os_unfair_lock_lock(&Lock);
    Until = [until isKindOfClass:NSDate.class] ? until : nil;
    Limit = [limit isKindOfClass:NSNumber.class] && [limit longLongValue] > 0 ? (NSUInteger)[limit longLongValue] : 1 << 20;
    os_unfair_lock_unlock(&Lock);
}

// Whether CFNetwork records now, and how much of a message it would keep. Read when a web socket first asks.
static BOOL Recording(NSUInteger *limit) {
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        ReadThePreferences();
        int token;
        notify_register_dispatch("com.apple.CFNetwork.har-capture-update", &token, dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^(int told) {
            ReadThePreferences();
        });
    });
    static BOOL given;
    static dispatch_once_t environment;
    dispatch_once(&environment, ^{
        const char *recording = getenv("ATTRAPP_NETWORK_RECORDING");
        given = recording && *recording && strcmp(recording, "0");
    });
    os_unfair_lock_lock(&Lock);
    BOOL on = given || (Until && Until.timeIntervalSinceNow > 0);
    *limit = Limit;
    os_unfair_lock_unlock(&Lock);
    return on;
}

// The first `limit` bytes of a text, ending where a character ends.
static NSString *Cut(NSString *text, NSUInteger limit) {
    NSData *bytes = [text dataUsingEncoding:NSUTF8StringEncoding];
    for (NSUInteger length = MIN(limit, bytes.length); length + 4 > MIN(limit, bytes.length) && length > 0; length--) {
        NSString *cut = [[NSString alloc] initWithData:[bytes subdataWithRange:NSMakeRange(0, length)] encoding:NSUTF8StringEncoding];
        if (cut) return cut;
    }
    return @"";
}

// One frame, as one line: text as it is, anything else in base64.
static void WriteDown(NSURLSessionTask *task, NSString *type, NSInteger opcode, NSString *text, NSData *data, NSDate *at, NSUInteger limit,
                      NSDictionary *more) {
    NSMutableDictionary *line = [@{@"time": @(at.timeIntervalSince1970), @"macTime": @(AttrappNetworkMacTime() + at.timeIntervalSinceNow),
                                   @"type": type, @"opcode": @(opcode),
                                   @"url": (AttrappNetworkSocketURL(task) ?: task.originalRequest.URL).absoluteString ?: @"", @"pid": @(getpid()),
                                   @"process": NSProcessInfo.processInfo.processName ?: @"",
                                   @"_bundle": NSBundle.mainBundle.bundleIdentifier ?: @""} mutableCopy];
    NSUUID *name = [task respondsToSelector:@selector(_uniqueIdentifier)] ? [task _uniqueIdentifier] : nil;
    // Network.framework's task says of itself "Task <its session>.<its number>", which no later task of the process
    // shares, as its address might.
    if ([name isKindOfClass:NSUUID.class]) line[@"task"] = name.UUIDString;
    else line[@"object"] = task.description ?: [NSString stringWithFormat:@"%p", task];
    static NSMutableSet *said;                              // which loaders' web sockets have been written down, once each in the log
    @synchronized (NSURLSessionWebSocketMessage.class) {
        if (!said) said = [NSMutableSet set];
        if (![said containsObject:NSStringFromClass(task.class)]) {
            [said addObject:NSStringFromClass(task.class)];
            NSLog(@"attrapp-network: writing down the messages of web sockets of %@, the first %@", task.class, task.description);
        }
    }
    NSUInteger size = text ? [text lengthOfBytesUsingEncoding:NSUTF8StringEncoding] : data.length;
    if (size > limit) {
        line[@"_size"] = @(size);                           // what it was before it was cut
        if (text) text = Cut(text, limit);
        else data = [data subdataWithRange:NSMakeRange(0, limit)];
    }
    line[@"data"] = text ?: [data base64EncodedStringWithOptions:0] ?: @"";
    [line addEntriesFromDictionary:more];
    AttrappNetworkWriteLine(@"sockets.ndjson", line);
}

static void WriteMessage(NSURLSessionTask *task, NSString *type, NSURLSessionWebSocketMessage *message, NSDate *at, NSUInteger limit) {
    BOOL text = message.type == NSURLSessionWebSocketMessageTypeString;
    WriteDown(task, type, text ? 1 : 2, text ? (message.string ?: @"") : nil, text ? nil : message.data, at, limit, nil);
}

// The two loaders' classes, CFNetwork's first, and each one's own four methods.
static Class Loaders[2];
static IMP Send[2], Receive[2], Ping[2], Close[2];

static int LoaderOf(id task) {
    for (Class each = object_getClass(task); each; each = class_getSuperclass(each))
        if (each == Loaders[1]) return 1;
    return 0;
}

static void Sent(NSURLSessionTask *self, SEL _cmd, NSURLSessionWebSocketMessage *message, void (^completion)(NSError *)) {
    void (*send)(id, SEL, id, id) = (void (*)(id, SEL, id, id))Send[LoaderOf(self)];
    NSUInteger limit;
    if (!message || !Recording(&limit)) return send(self, _cmd, message, completion);
    NSDate *at = [NSDate date];
    send(self, _cmd, message, ^(NSError *error) {
        if (!error) WriteMessage(self, @"send", message, at, limit);
        if (completion) completion(error);
    });
}

static const void *AppClosed = &AppClosed, *ServerClosed = &ServerClosed;   // on a task: who closed it, written down

// The server's close, once, when it ended a receive of the app's: the code and the reason the task has from it.
static void WriteServersClose(NSURLSessionTask *task, NSUInteger limit) {
    NSInteger code = [task isKindOfClass:NSURLSessionWebSocketTask.class] ? ((NSURLSessionWebSocketTask *)task).closeCode : 0;
    if (code == NSURLSessionWebSocketCloseCodeInvalid) return;
    @synchronized (task) {
        if (objc_getAssociatedObject(task, AppClosed) || objc_getAssociatedObject(task, ServerClosed)) return;
        objc_setAssociatedObject(task, ServerClosed, @YES, OBJC_ASSOCIATION_RETAIN);
    }
    NSData *reason = ((NSURLSessionWebSocketTask *)task).closeReason;
    NSString *text = reason.length ? [[NSString alloc] initWithData:reason encoding:NSUTF8StringEncoding] : @"";
    WriteDown(task, @"receive", 8, text, text ? nil : reason, [NSDate date], limit, @{@"_closeCode": @(code)});
}

static void Received(NSURLSessionTask *self, SEL _cmd, void (^completion)(NSURLSessionWebSocketMessage *, NSError *)) {
    void (*receive)(id, SEL, id) = (void (*)(id, SEL, id))Receive[LoaderOf(self)];
    NSUInteger limit;
    if (!completion || !Recording(&limit)) return receive(self, _cmd, completion);
    receive(self, _cmd, ^(NSURLSessionWebSocketMessage *message, NSError *error) {
        if (message && !error) WriteMessage(self, @"receive", message, [NSDate date], limit);
        else if (error) WriteServersClose(self, limit);
        completion(message, error);
    });
}

static void Pinged(NSURLSessionTask *self, SEL _cmd, void (^pong)(NSError *)) {
    void (*ping)(id, SEL, id) = (void (*)(id, SEL, id))Ping[LoaderOf(self)];
    NSUInteger limit;
    if (!Recording(&limit)) return ping(self, _cmd, pong);
    NSDate *at = [NSDate date];
    ping(self, _cmd, ^(NSError *error) {
        if (!error) {
            WriteDown(self, @"send", 9, @"", nil, at, limit, nil);
            WriteDown(self, @"receive", 10, @"", nil, [NSDate date], limit, nil);
        }
        if (pong) pong(error);
    });
}

static void Closed(NSURLSessionTask *self, SEL _cmd, NSInteger code, NSData *reason) {
    @synchronized (self) {
        objc_setAssociatedObject(self, AppClosed, @YES, OBJC_ASSOCIATION_RETAIN);
    }
    NSUInteger limit;
    // A web socket that never opened has nothing to close.
    BOOL opened = [self.response isKindOfClass:NSHTTPURLResponse.class] && ((NSHTTPURLResponse *)self.response).statusCode == 101;
    if (opened && Recording(&limit)) {
        NSString *text = reason.length ? [[NSString alloc] initWithData:reason encoding:NSUTF8StringEncoding] : @"";
        WriteDown(self, @"send", 8, text, text ? nil : reason, [NSDate date], limit, @{@"_closeCode": @(code)});
    }
    ((void (*)(id, SEL, NSInteger, id))Close[LoaderOf(self)])(self, _cmd, code, reason);
}

__attribute__((constructor)) static void TakeTheSockets(void) {
    for (int loader = 0; loader < 2; loader++) {
        const char *name = loader ? "NWURLSessionWebSocketTask" : "__NSURLSessionWebSocketTask";
        Class task = Loaders[loader] = objc_getClass(name);
        struct {
            SEL selector;
            IMP replacement, *original;
        } taken[] = {{@selector(sendMessage:completionHandler:), (IMP)Sent, &Send[loader]},
                     {@selector(receiveMessageWithCompletionHandler:), (IMP)Received, &Receive[loader]},
                     {@selector(sendPingWithPongReceiveHandler:), (IMP)Pinged, &Ping[loader]},
                     {@selector(cancelWithCloseCode:reason:), (IMP)Closed, &Close[loader]}};
        NSMutableArray *missing = [NSMutableArray array];
        for (size_t index = 0; index < sizeof taken / sizeof *taken; index++) {
            Method method = task ? class_getInstanceMethod(task, taken[index].selector) : NULL;
            if (method) *taken[index].original = method_setImplementation(method, taken[index].replacement);
            else [missing addObject:NSStringFromSelector(taken[index].selector)];
        }
        if (missing.count)
            NSLog(@"attrapp-network: %s %s, so its web sockets' %@ are not written down", name, task ? "lacks some methods" : "is not there",
                  [missing componentsJoinedByString:@", "]);
    }
}
