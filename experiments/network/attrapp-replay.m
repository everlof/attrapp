// attrapp's playback of a recorded web socket, for an app in a Simulator (TODO T48). Built into attrapp-network.dylib
// with the other parts, and put into an app with DYLD_INSERT_LIBRARIES.
//
// A recording played back (`attrapp network DEVICE play ARCHIVE`) answers each request that it holds, but a web
// socket's opening is not answered by a URL protocol, since what follows it is not HTTP (attrapp-answers.m). When the
// archive holds the socket's messages (`_webSocketMessages`, which attrapp-sockets.m wrote down and `har` put into it),
// the app's socket is opened against a server in the app's own process instead, on the Mac's loopback, which plays the
// server's side of the recording: when the socket opens, what the server sent before the app's first message, and after
// each message the app sends, what the server sent after the recorded one in its place. The app's session, its task and
// its handlers are its own and the messages come over a real connection; only the address the task was given is the
// replay's (its originalRequest says 127.0.0.1). Several sockets to one URL are played in the order recorded, and the
// last one again after that, as requests are.
//
// The server's messages come when they came (since 10 December): each as long after the app's message before it as in
// the recording, and those before the app's first as long after the socket opened, which the archive's entry of the
// upgrade says (its start and when its answer came, attrapp-answers.m's Opened()); one more than five minutes after
// that, or before it, is taken for a clock that moved between the two (T51) and comes at once, the later ones keeping
// their gaps. They come in the recorded order,
// whatever the app does meanwhile. The server's close, when the recording holds it (attrapp-sockets.m), comes as a close
// frame with its code and reason, after which the server sends nothing.
//
// A task comes from one of three methods of NSURLSession itself, which every session of CFNetwork's loader takes (read
// on 9 December 2026): webSocketTaskWithURL:, webSocketTaskWithURL:protocols: and webSocketTaskWithRequest:. A
// session of Network.framework's loader has its own, and is not played.
//
// Not played: a ping from the server, which the recording does not hold, and a message that the recording cut at its
// limit, which comes as cut. The server answers the app's pings itself.
#import <Foundation/Foundation.h>
#import <Network/Network.h>
#import <objc/runtime.h>
#include <os/lock.h>
#include <time.h>

extern NSArray *AttrappNetworkRecordedSocket(NSURLRequest *request, NSDictionary **played);
extern void AttrappNetworkWritePlayedSocket(NSURLRequest *request, NSDictionary *rule, NSURLSessionTask *task);

static os_unfair_lock Lock = OS_UNFAIR_LOCK_INIT;
static NSMutableSet<NSNumber *> *Ports;                     // the ports of the replays on the loopback, until their socket ends
static const void *Original = &Original;                    // the URL that a played task was given by the app

static dispatch_queue_t Queue(void) {
    static dispatch_queue_t queue;
    static dispatch_once_t once;
    dispatch_once(&once, ^{ queue = dispatch_queue_create("attrapp.network.replay", DISPATCH_QUEUE_SERIAL); });
    return queue;
}

// For attrapp-answers.m: whether a URL is a replay's, which no rule is for.
BOOL AttrappNetworkReplays(NSURL *url) {
    if (![url.host isEqual:@"127.0.0.1"] || !url.port) return NO;
    os_unfair_lock_lock(&Lock);
    BOOL replays = [Ports containsObject:url.port];
    os_unfair_lock_unlock(&Lock);
    return replays;
}

// For attrapp-sockets.m: the URL that the app gave a played task, which its messages are written down under.
NSURL *AttrappNetworkSocketURL(id task) {
    return task ? objc_getAssociatedObject(task, Original) : nil;
}

// One socket's recording, how far the app has come in it, and what the server is yet to send. Used on Queue() alone.
@interface AttrappReplay : NSObject
@property (nonatomic) NSArray<NSDictionary *> *messages;
@property (nonatomic) NSUInteger next;
@property (nonatomic) NSMutableArray<NSArray *> *due;      // [message, when on the uptime clock], in the order to send
@property (nonatomic) BOOL waiting;                        // for the first of them to be due
@property (nonatomic) BOOL closed;                         // the server's close has gone
@end

@implementation AttrappReplay

static BOOL IsMessage(NSDictionary *line, NSString *type) {
    NSInteger opcode = [line isKindOfClass:NSDictionary.class] ? [line[@"opcode"] integerValue] : 0;
    return [line[@"type"] isEqual:type] && (opcode == 1 || opcode == 2);
}

static BOOL IsServers(NSDictionary *line) {
    return IsMessage(line, @"receive") || ([line isKindOfClass:NSDictionary.class] && [line[@"type"] isEqual:@"receive"] && [line[@"opcode"] integerValue] == 8);
}

static double TimeOf(NSDictionary *line) {
    return [line isKindOfClass:NSDictionary.class] && [line[@"time"] isKindOfClass:NSNumber.class] ? [line[@"time"] doubleValue] : 0;
}

// What the server sent from here on, up to the app's next message.
- (NSArray<NSDictionary *> *)serverSays {
    NSMutableArray *said = [NSMutableArray array];
    for (; self.next < self.messages.count && !IsMessage(self.messages[self.next], @"send"); self.next++)
        if (IsServers(self.messages[self.next])) [said addObject:self.messages[self.next]];
    return said;
}

// The app sent a message: the recorded one in its place is passed, whatever it held, and what the server sent after it
// follows. `sent` is when the recorded one was sent.
- (NSArray<NSDictionary *> *)appSaid:(double *)sent {
    *sent = 0;
    while (self.next < self.messages.count) {
        NSDictionary *line = self.messages[self.next++];
        if (IsMessage(line, @"send")) {
            *sent = TimeOf(line);
            break;
        }
    }
    return [self serverSays];
}

// When the recorded socket opened: the line that the archive put first (attrapp-answers.m), or 0.
- (double)opened {
    NSDictionary *first = self.messages.firstObject;
    return [first[@"type"] isEqual:@"open"] ? TimeOf(first) : 0;
}

@end

static double Uptime(void) {
    return clock_gettime_nsec_np(CLOCK_UPTIME_RAW) / 1e9;    // not the wall clock, which T51's library may move
}

static void Send(nw_connection_t connection, NSDictionary *message, AttrappReplay *replay) {
    NSInteger opcode = [message[@"opcode"] integerValue];
    NSString *text = [message[@"data"] isKindOfClass:NSString.class] ? message[@"data"] : @"";
    NSData *data = (opcode == 2 ? [[NSData alloc] initWithBase64EncodedString:text options:0] : [text dataUsingEncoding:NSUTF8StringEncoding]) ?: [NSData data];
    nw_protocol_metadata_t metadata = nw_ws_create_metadata(opcode == 8 ? nw_ws_opcode_close : opcode == 2 ? nw_ws_opcode_binary : nw_ws_opcode_text);
    if (opcode == 8) {
        NSInteger code = [message[@"_closeCode"] isKindOfClass:NSNumber.class] ? [message[@"_closeCode"] integerValue] : 0;
        nw_ws_metadata_set_close_code(metadata, code > 0 ? (nw_ws_close_code_t)code : nw_ws_close_code_normal_closure);
        replay.closed = YES;
        // The app answers with a close of its own, which ends the connection (Listen); if it does not, this does.
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 5 * NSEC_PER_SEC), Queue(), ^{ nw_connection_cancel(connection); });
    }
    nw_content_context_t context = nw_content_context_create("attrapp.network.replay");
    nw_content_context_set_metadata_for_protocol(context, metadata);
    dispatch_data_t content = dispatch_data_create(data.bytes, data.length, Queue(), DISPATCH_DATA_DESTRUCTOR_DEFAULT);
    nw_connection_send(connection, content, context, true, ^(nw_error_t error) {});
}

// The server's messages that are due, in order, and a wait for the next one.
static void Pump(nw_connection_t connection, AttrappReplay *replay) {
    while (replay.due.count && !replay.waiting) {
        NSArray *first = replay.due.firstObject;
        double wait = [first[1] doubleValue] - Uptime();
        if (wait > 0.001) {
            replay.waiting = YES;
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(wait * NSEC_PER_SEC)), Queue(), ^{
                replay.waiting = NO;
                Pump(connection, replay);
            });
            return;
        }
        [replay.due removeObjectAtIndex:0];
        if (!replay.closed) Send(connection, first[0], replay);
    }
}

// Messages the server sent after a moment of the recording, `then`, due as long after now. With no moment, or one that
// a moved clock makes more than five minutes from the first of them or after it, they are timed from the first.
static void Schedule(nw_connection_t connection, AttrappReplay *replay, NSArray<NSDictionary *> *messages, double then) {
    if (!messages.count) return;
    double first = TimeOf(messages.firstObject);
    if (then <= 0 || first < then || first - then > 300) then = first;
    double now = Uptime();
    for (NSDictionary *message in messages) [replay.due addObject:@[message, @(now + MAX(0, TimeOf(message) - then))]];
    Pump(connection, replay);
}

static void Listen(nw_connection_t connection, AttrappReplay *replay) {
    nw_connection_receive_message(connection, ^(dispatch_data_t content, nw_content_context_t context, bool complete, nw_error_t error) {
        nw_protocol_definition_t ws = nw_protocol_copy_ws_definition();
        nw_protocol_metadata_t metadata = context ? nw_content_context_copy_protocol_metadata(context, ws) : nil;
        nw_ws_opcode_t opcode = metadata ? nw_ws_metadata_get_opcode(metadata) : nw_ws_opcode_invalid;
        if (error || opcode == nw_ws_opcode_close || (!content && context && nw_content_context_get_is_final(context))) {
            nw_connection_cancel(connection);
            return;
        }
        if (opcode == nw_ws_opcode_text || opcode == nw_ws_opcode_binary) {
            double sent;
            NSArray *said = [replay appSaid:&sent];
            Schedule(connection, replay, said, sent);
        }
        Listen(connection, replay);
    });
}

// A server on the loopback for one socket's recording, for one connection: its port, or 0 when it did not start.
static uint16_t Serve(AttrappReplay *replay) {
    nw_parameters_t parameters = nw_parameters_create_secure_tcp(NW_PARAMETERS_DISABLE_PROTOCOL, NW_PARAMETERS_DEFAULT_CONFIGURATION);
    nw_protocol_options_t ws = nw_ws_create_options(nw_ws_version_13);
    nw_ws_options_set_auto_reply_ping(ws, true);
    nw_protocol_stack_prepend_application_protocol(nw_parameters_copy_default_protocol_stack(parameters), ws);
    nw_parameters_set_local_endpoint(parameters, nw_endpoint_create_host("127.0.0.1", "0"));
    nw_listener_t listener = nw_listener_create(parameters);
    if (!listener) return 0;
    dispatch_semaphore_t ready = dispatch_semaphore_create(0);
    __block uint16_t port = 0;
    nw_listener_set_queue(listener, Queue());
    nw_listener_set_state_changed_handler(listener, ^(nw_listener_state_t state, nw_error_t error) {
        if (state == nw_listener_state_ready) port = nw_listener_get_port(listener);
        if (state == nw_listener_state_ready || state == nw_listener_state_failed) dispatch_semaphore_signal(ready);
    });
    nw_listener_set_new_connection_handler(listener, ^(nw_connection_t connection) {
        nw_listener_cancel(listener);                       // the socket's one connection
        nw_connection_set_queue(connection, Queue());
        nw_connection_set_state_changed_handler(connection, ^(nw_connection_state_t state, nw_error_t error) {
            if (state == nw_connection_state_cancelled || state == nw_connection_state_failed) {
                os_unfair_lock_lock(&Lock);
                [Ports removeObject:@(port)];
                os_unfair_lock_unlock(&Lock);
                return;
            }
            if (state != nw_connection_state_ready) return;
            Schedule(connection, replay, [replay serverSays], [replay opened]);
            Listen(connection, replay);
        });
        nw_connection_start(connection);
    });
    nw_listener_start(listener);
    if (dispatch_semaphore_wait(ready, dispatch_time(DISPATCH_TIME_NOW, 5 * NSEC_PER_SEC)) || !port) {
        nw_listener_cancel(listener);
        return 0;
    }
    os_unfair_lock_lock(&Lock);
    if (!Ports) Ports = [NSMutableSet set];
    [Ports addObject:@(port)];
    os_unfair_lock_unlock(&Lock);
    return port;
}

// The task a session makes for a socket that a recording plays, opened against its replay; nil when nothing plays it.
static NSURLSessionWebSocketTask *Played(NSURLRequest *request, NSURLSessionWebSocketTask * (^open)(NSURL *replay)) {
    NSDictionary *rule;
    NSArray *messages = request.URL ? AttrappNetworkRecordedSocket(request, &rule) : nil;
    if (!messages) return nil;
    AttrappReplay *replay = [AttrappReplay new];
    replay.messages = messages;
    replay.due = [NSMutableArray array];
    uint16_t port = Serve(replay);
    if (!port) {
        NSLog(@"attrapp-network: the recorded web socket to %@ could not be played: no server on the loopback", request.URL.absoluteString);
        return nil;
    }
    NSURLComponents *at = [NSURLComponents componentsWithURL:request.URL resolvingAgainstBaseURL:NO];
    at.scheme = @"ws";
    at.host = @"127.0.0.1";
    at.port = @(port);
    at.user = at.password = nil;
    NSURLSessionWebSocketTask *task = open(at.URL);
    objc_setAssociatedObject(task, Original, request.URL, OBJC_ASSOCIATION_RETAIN);
    AttrappNetworkWritePlayedSocket(request, rule, task);
    return task;
}

static IMP WithURL, WithProtocols, WithRequest;

static NSURLSessionWebSocketTask *MadeWithURL(NSURLSession *self, SEL _cmd, NSURL *url) {
    NSURLSessionWebSocketTask *(*made)(id, SEL, NSURL *) = (void *)WithURL;
    return (url ? Played([NSURLRequest requestWithURL:url], ^(NSURL *replay) { return made(self, _cmd, replay); }) : nil) ?: made(self, _cmd, url);
}

static NSURLSessionWebSocketTask *MadeWithProtocols(NSURLSession *self, SEL _cmd, NSURL *url, NSArray<NSString *> *protocols) {
    NSURLSessionWebSocketTask *(*made)(id, SEL, NSURL *, NSArray *) = (void *)WithProtocols;
    return (url ? Played([NSURLRequest requestWithURL:url], ^(NSURL *replay) { return made(self, _cmd, replay, protocols); }) : nil)
               ?: made(self, _cmd, url, protocols);
}

static NSURLSessionWebSocketTask *MadeWithRequest(NSURLSession *self, SEL _cmd, NSURLRequest *request) {
    NSURLSessionWebSocketTask *(*made)(id, SEL, NSURLRequest *) = (void *)WithRequest;
    return (request ? Played(request, ^(NSURL *replay) {
               NSMutableURLRequest *there = [request mutableCopy];
               there.URL = replay;
               return made(self, _cmd, there);
           }) : nil) ?: made(self, _cmd, request);
}

__attribute__((constructor)) static void TakeTheFactories(void) {
    struct {
        SEL selector;
        IMP replacement, *original;
    } taken[] = {{@selector(webSocketTaskWithURL:), (IMP)MadeWithURL, &WithURL},
                 {@selector(webSocketTaskWithURL:protocols:), (IMP)MadeWithProtocols, &WithProtocols},
                 {@selector(webSocketTaskWithRequest:), (IMP)MadeWithRequest, &WithRequest}};
    for (size_t index = 0; index < sizeof taken / sizeof *taken; index++) {
        Method method = class_getInstanceMethod(NSURLSession.class, taken[index].selector);
        if (method) *taken[index].original = method_setImplementation(method, taken[index].replacement);
        else NSLog(@"attrapp-network: NSURLSession has no %@, so a recorded web socket made with it is not played", NSStringFromSelector(taken[index].selector));
    }
}
