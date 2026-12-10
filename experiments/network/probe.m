// A tool that asks the network for things the ways an app does, run against the Simulator runtime with no device
// (experiments/network_device.py `probe`, TODO T48). Each line on its standard input is a round: every request is
// made, and what each came to is printed as one line of JSON. It is how attrapp's network library is tried without a
// boot.
//
//   probe BASE TLS PIN [WS [WSS]]
//                           http://127.0.0.1:PORT, https://127.0.0.1:PORT+1 and the SHA-256 of the https server's
//                           certificate, which one of the sessions pins; with WS, an echo server's ws:// URL, a web
//                           socket in each of URLSession's loaders in each round as well; with WSS, the same over TLS
//                           with the pinned certificate, in sessions that pin it
//
// A line `talk URL` is a web socket alone, to a server that talks by itself: each message the tool is given and when, one
// message sent once the first has come, and how the server closed it.
#import <Foundation/Foundation.h>
#import <objc/runtime.h>
#include <CommonCrypto/CommonDigest.h>
#include <arpa/inet.h>
#include <netinet/in.h>
#include <sys/socket.h>

// A session's delegate that trusts one certificate and no other, as an app that pins does.
@interface Pinner : NSObject <NSURLSessionDelegate>
@property (nonatomic) NSString *pin;
@property (nonatomic) NSInteger asked;
@end

@implementation Pinner

- (void)URLSession:(NSURLSession *)session didReceiveChallenge:(NSURLAuthenticationChallenge *)challenge
 completionHandler:(void (^)(NSURLSessionAuthChallengeDisposition, NSURLCredential *))completionHandler {
    SecTrustRef trust = challenge.protectionSpace.serverTrust;
    NSArray *chain = trust ? CFBridgingRelease(SecTrustCopyCertificateChain(trust)) : nil;
    if (![challenge.protectionSpace.authenticationMethod isEqual:NSURLAuthenticationMethodServerTrust] || !chain.count) {
        completionHandler(NSURLSessionAuthChallengePerformDefaultHandling, nil);
        return;
    }
    self.asked++;
    NSData *leaf = CFBridgingRelease(SecCertificateCopyData((__bridge SecCertificateRef)chain.firstObject));
    unsigned char digest[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256(leaf.bytes, (CC_LONG)leaf.length, digest);
    NSMutableString *hex = [NSMutableString string];
    for (int index = 0; index < CC_SHA256_DIGEST_LENGTH; index++) [hex appendFormat:@"%02x", digest[index]];
    if ([hex isEqual:self.pin.lowercaseString]) completionHandler(NSURLSessionAuthChallengeUseCredential, [NSURLCredential credentialForTrust:trust]);
    else completionHandler(NSURLSessionAuthChallengeCancelAuthenticationChallenge, nil);
}

@end

static NSDictionary *Came(NSDate *began, NSData *data, NSURLResponse *response, NSError *error) {
    NSMutableDictionary *came = [NSMutableDictionary dictionary];
    came[@"seconds"] = @(round(-began.timeIntervalSinceNow * 100) / 100);
    if ([response isKindOfClass:NSHTTPURLResponse.class]) {
        came[@"status"] = @(((NSHTTPURLResponse *)response).statusCode);
        came[@"type"] = ((NSHTTPURLResponse *)response).allHeaderFields[@"Content-Type"] ?: @"";
        came[@"url"] = response.URL.absoluteString ?: @"";
    }
    if (data) {
        // A long or binary body is said by its length and digest, which is enough to tell whether it came whole.
        NSString *text = data.length <= 4096 ? [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding] : nil;
        unsigned char digest[CC_SHA256_DIGEST_LENGTH];
        CC_SHA256(data.bytes, (CC_LONG)data.length, digest);
        NSMutableString *hex = [NSMutableString string];
        for (int index = 0; index < CC_SHA256_DIGEST_LENGTH; index++) [hex appendFormat:@"%02x", digest[index]];
        came[@"body"] = text ?: [NSString stringWithFormat:@"%lu bytes", (unsigned long)data.length];
        came[@"bytes"] = @(data.length);
        came[@"sha256"] = hex;
    }
    if (error) {
        came[@"error"] = @(error.code);
        came[@"domain"] = error.domain;
        came[@"words"] = error.localizedDescription ?: @"";
    }
    return came;
}

// A connection made with a socket of the tool's own, as some apps and libraries make theirs.
static NSDictionary *Connected(NSURL *base) {
    struct sockaddr_in to = {.sin_len = sizeof to, .sin_family = AF_INET, .sin_port = htons(base.port.unsignedShortValue)};
    inet_pton(AF_INET, base.host.UTF8String, &to.sin_addr);
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    int status = connect(fd, (struct sockaddr *)&to, sizeof to), failed = errno;
    close(fd);
    return status == 0 ? @{@"connected": @YES} : @{@"connected": @NO, @"errno": @(failed)};
}

@interface NSURLSessionTask (ProbeReads)
- (NSUUID *)_uniqueIdentifier;                              // what CFNetwork's archive calls a task
@end

@interface NSURLSessionConfiguration (ProbeLoader)
- (void)set_usesNWLoader:(BOOL)uses;                        // Network.framework's loader in place of CFNetwork's
@end

// A web socket as URLSession opens one, from its URL or from a request: a text and a binary message, each sent and its
// echo read, a ping, and the app's close. Which loader's task it was, and its name: CFNetwork's archive's for a task of
// CFNetwork's, what it says of itself for one of Network.framework's, which has no such name.
static NSDictionary *Socket(NSURLSession *session, NSURL *url, BOOL fromARequest) {
    NSURLSessionWebSocketTask *task = fromARequest ? [session webSocketTaskWithRequest:[NSURLRequest requestWithURL:url]] : [session webSocketTaskWithURL:url];
    [task resume];
    NSMutableDictionary *came = [NSMutableDictionary dictionaryWithObject:@(object_getClassName(task)) forKey:@"class"];
    if ([task respondsToSelector:@selector(_uniqueIdentifier)]) came[@"task"] = [task _uniqueIdentifier].UUIDString ?: @"";
    else came[@"object"] = task.description;
    NSMutableArray *got = [NSMutableArray array];
    unsigned char bytes[] = {0, 1, 2, 255};
    NSArray *messages = @[[[NSURLSessionWebSocketMessage alloc] initWithString:@"hello over a web socket"],
                          [[NSURLSessionWebSocketMessage alloc] initWithData:[NSData dataWithBytes:bytes length:sizeof bytes]]];
    __block NSError *failed;
    BOOL (^waited)(void (^)(dispatch_semaphore_t)) = ^BOOL(void (^asked)(dispatch_semaphore_t)) {
        dispatch_semaphore_t done = dispatch_semaphore_create(0);
        asked(done);
        return dispatch_semaphore_wait(done, dispatch_time(DISPATCH_TIME_NOW, 20 * NSEC_PER_SEC)) == 0 && !failed;
    };
    for (NSURLSessionWebSocketMessage *message in messages) {
        BOOL echoed = waited(^(dispatch_semaphore_t done) {
            [task sendMessage:message completionHandler:^(NSError *error) {
                failed = error;
                dispatch_semaphore_signal(done);
            }];
        }) && waited(^(dispatch_semaphore_t done) {
            [task receiveMessageWithCompletionHandler:^(NSURLSessionWebSocketMessage *answer, NSError *error) {
                if (answer.type == NSURLSessionWebSocketMessageTypeString) [got addObject:answer.string ?: @""];
                else if (answer) [got addObject:[answer.data base64EncodedStringWithOptions:0]];
                failed = error;
                dispatch_semaphore_signal(done);
            }];
        });
        if (!echoed) break;
    }
    NSDate *pinged = [NSDate date];
    if (!failed) came[@"pong"] = @(waited(^(dispatch_semaphore_t done) {
        [task sendPingWithPongReceiveHandler:^(NSError *error) {
            failed = error;
            dispatch_semaphore_signal(done);
        }];
    }));
    if (came[@"pong"]) came[@"pongSeconds"] = @(round(-pinged.timeIntervalSinceNow * 100) / 100);
    [task cancelWithCloseCode:NSURLSessionWebSocketCloseCodeNormalClosure reason:[@"bye" dataUsingEncoding:NSUTF8StringEncoding]];
    came[@"got"] = got;
    if (failed) came[@"error"] = @(failed.code);
    return came;
}

// A web socket to a server that talks by itself: each message the tool is given and how long after the task was resumed,
// one message of the tool's sent as soon as the first has come, and the code and the reason the task has once the server
// has closed it. A plain cancel at the end, which writes nothing down.
static NSDictionary *Talk(NSURLSession *session, NSURL *url) {
    NSURLSessionWebSocketTask *task = [session webSocketTaskWithURL:url];
    NSDate *began = [NSDate date];
    [task resume];
    NSMutableDictionary *came = [NSMutableDictionary dictionaryWithObject:@(began.timeIntervalSince1970) forKey:@"began"];
    if ([task respondsToSelector:@selector(_uniqueIdentifier)]) came[@"task"] = [task _uniqueIdentifier].UUIDString ?: @"";
    NSMutableArray *got = [NSMutableArray array];
    __block NSError *failed;
    while (!failed && got.count < 10) {
        dispatch_semaphore_t done = dispatch_semaphore_create(0);
        [task receiveMessageWithCompletionHandler:^(NSURLSessionWebSocketMessage *answer, NSError *error) {
            if (answer)
                [got addObject:@{@"data": answer.type == NSURLSessionWebSocketMessageTypeString ? answer.string ?: @"" : [answer.data base64EncodedStringWithOptions:0],
                                 @"at": @(round(-began.timeIntervalSinceNow * 1000) / 1000)}];
            failed = error;
            dispatch_semaphore_signal(done);
        }];
        if (dispatch_semaphore_wait(done, dispatch_time(DISPATCH_TIME_NOW, 20 * NSEC_PER_SEC))) {
            came[@"stopped"] = @"no message and no close in 20 s";
            break;
        }
        if (got.count == 1 && !came[@"sentAt"] && !failed) {
            came[@"sentAt"] = @(round(-began.timeIntervalSinceNow * 1000) / 1000);
            [task sendMessage:[[NSURLSessionWebSocketMessage alloc] initWithString:@"hello, talker"] completionHandler:^(NSError *error) {}];
        }
    }
    came[@"got"] = got;
    came[@"closeCode"] = @(task.closeCode);
    came[@"closeReason"] = task.closeReason ? [[NSString alloc] initWithData:task.closeReason encoding:NSUTF8StringEncoding] ?: @"" : @"";
    if (failed) came[@"error"] = @(failed.code);
    [task cancel];
    return came;
}

int main(int count, char **arguments) {
    @autoreleasepool {
        if (count < 4 || count > 6) {
            fprintf(stderr, "probe BASE TLS PIN [WS [WSS]]\n");
            return 2;
        }
        NSURL *base = [NSURL URLWithString:@(arguments[1])], *tls = [NSURL URLWithString:@(arguments[2])];
        NSURL *ws = count >= 5 ? [NSURL URLWithString:@(arguments[4])] : nil, *wss = count == 6 ? [NSURL URLWithString:@(arguments[5])] : nil;
        Pinner *pinner = [Pinner new];
        pinner.pin = @(arguments[3]);
        NSURLSession *shared = NSURLSession.sharedSession;
        NSURLSession *ephemeral = [NSURLSession sessionWithConfiguration:NSURLSessionConfiguration.ephemeralSessionConfiguration];
        NSURLSession *pinned = [NSURLSession sessionWithConfiguration:NSURLSessionConfiguration.ephemeralSessionConfiguration delegate:pinner delegateQueue:nil];
        NSURLSessionConfiguration *loader = NSURLSessionConfiguration.ephemeralSessionConfiguration;
        if ([loader respondsToSelector:@selector(set_usesNWLoader:)]) [loader set_usesNWLoader:YES];
        NSURLSession *network = [NSURLSession sessionWithConfiguration:loader];
        // The web sockets over TLS trust the certificate by a delegate of their own, so that the requests' count of the
        // questions to the pin stays theirs.
        Pinner *socketPinner = [Pinner new];
        socketPinner.pin = pinner.pin;
        NSURLSession *pinnedSockets = [NSURLSession sessionWithConfiguration:NSURLSessionConfiguration.ephemeralSessionConfiguration delegate:socketPinner
                                                               delegateQueue:nil];
        NSURLSession *networkPinned = [NSURLSession sessionWithConfiguration:loader delegate:socketPinner delegateQueue:nil];
        char line[256];
        printf("{\"ready\": %d}\n", getpid());
        fflush(stdout);
        while (fgets(line, sizeof line, stdin)) {
            if (!strncmp(line, "talk ", 5)) {
                NSString *asked = [@(line + 5) stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
                NSData *said = [NSJSONSerialization dataWithJSONObject:@{@"talk": Talk(ephemeral, [NSURL URLWithString:asked])} options:NSJSONWritingSortedKeys
                                                                 error:NULL];
                fwrite(said.bytes, 1, said.length, stdout);
                printf("\n");
                fflush(stdout);
                continue;
            }
            NSMutableDictionary *round = [NSMutableDictionary dictionary];
            dispatch_group_t group = dispatch_group_create();
            NSDate *began = [NSDate date];
            void (^ask)(NSString *, NSURLSession *, NSURLRequest *) = ^(NSString *name, NSURLSession *session, NSURLRequest *request) {
                dispatch_group_enter(group);
                [[session dataTaskWithRequest:request completionHandler:^(NSData *data, NSURLResponse *response, NSError *error) {
                    @synchronized (round) {
                        round[name] = Came(began, data, response, error);
                    }
                    dispatch_group_leave(group);
                }] resume];
            };
            // The shared session, a completion handler.
            ask(@"plain", shared, [NSURLRequest requestWithURL:[base URLByAppendingPathComponent:@"hello.json"]]);
            // A session of the app's own, a body.
            NSMutableURLRequest *post = [NSMutableURLRequest requestWithURL:[base URLByAppendingPathComponent:@"basket"]];
            post.HTTPMethod = @"POST";
            [post setValue:@"application/json" forHTTPHeaderField:@"Content-Type"];
            post.HTTPBody = [@"{\"count\":3,\"item\":\"apples\"}" dataUsingEncoding:NSUTF8StringEncoding];
            ask(@"post", ephemeral, post);
            // https from a server whose certificate the session's delegate pins, and from the same server with no pin.
            ask(@"pinned", pinned, [NSURLRequest requestWithURL:[tls URLByAppendingPathComponent:@"pinned.json"]]);
            ask(@"untrusted", ephemeral, [NSURLRequest requestWithURL:[tls URLByAppendingPathComponent:@"pinned.json"]]);
            // A redirection, which the session follows.
            ask(@"moved", shared, [NSURLRequest requestWithURL:[base URLByAppendingPathComponent:@"moved"]]);
            // A body that travels compressed, a picture, and a body of two megabytes.
            ask(@"zipped", shared, [NSURLRequest requestWithURL:[base URLByAppendingPathComponent:@"zipped.json"]]);
            ask(@"picture", ephemeral, [NSURLRequest requestWithURL:[base URLByAppendingPathComponent:@"pixel.png"]]);
            ask(@"large", ephemeral, [NSURLRequest requestWithURL:[base URLByAppendingPathComponent:@"large.bin"]]);
            // An upload task, whose body the session keeps apart from the request.
            NSMutableURLRequest *upload = [NSMutableURLRequest requestWithURL:[base URLByAppendingPathComponent:@"basket"]];
            upload.HTTPMethod = @"POST";
            [upload setValue:@"application/json" forHTTPHeaderField:@"Content-Type"];
            dispatch_group_enter(group);
            [[ephemeral uploadTaskWithRequest:upload fromData:[@"{\"count\":7,\"item\":\"pears\"}" dataUsingEncoding:NSUTF8StringEncoding]
                            completionHandler:^(NSData *data, NSURLResponse *response, NSError *error) {
                @synchronized (round) {
                    round[@"upload"] = Came(began, data, response, error);
                }
                dispatch_group_leave(group);
            }] resume];
            // A download to a file.
            dispatch_group_enter(group);
            [[ephemeral downloadTaskWithURL:[base URLByAppendingPathComponent:@"hello.json"] completionHandler:^(NSURL *file, NSURLResponse *response, NSError *error) {
                NSData *data = file ? [NSData dataWithContentsOfURL:file] : nil;
                @synchronized (round) {
                    round[@"download"] = Came(began, data, response, error);
                }
                dispatch_group_leave(group);
            }] resume];
            if (dispatch_group_wait(group, dispatch_time(DISPATCH_TIME_NOW, 90 * NSEC_PER_SEC))) round[@"stopped"] = @"not every request ended in 90 s";
            round[@"pinAsked"] = @(pinner.asked);
            round[@"socket"] = Connected(base);
            // CFNetwork hands the protocols the opening of a task made from a URL as http, of one made from a request
            // with its own ws or wss URL: one of each.
            if (ws) round[@"webSocket"] = Socket(ephemeral, ws, NO);
            if (ws) round[@"webSocketNW"] = Socket(network, ws, NO);
            if (wss) round[@"webSocketTLS"] = Socket(pinnedSockets, wss, YES);
            if (wss) round[@"webSocketTLSNW"] = Socket(networkPinned, wss, YES);
            NSData *said;
            @synchronized (round) {
                said = [NSJSONSerialization dataWithJSONObject:round options:NSJSONWritingSortedKeys error:NULL];
            }
            fwrite(said.bytes, 1, said.length, stdout);
            printf("\n");
            fflush(stdout);
        }
    }
    return 0;
}
