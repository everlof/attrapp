// A tool that asks the network for things the ways an app does, run against the Simulator runtime with no device
// (experiments/network_device.py `probe`, TODO T48). Each line on its standard input is a round: every request is
// made, and what each came to is printed as one line of JSON. It is how attrapp's network library is tried without a
// boot.
//
//   probe BASE TLS PIN      http://127.0.0.1:PORT, https://127.0.0.1:PORT+1 and the SHA-256 of the https server's
//                           certificate, which one of the sessions pins
#import <Foundation/Foundation.h>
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

int main(int count, char **arguments) {
    @autoreleasepool {
        if (count != 4) {
            fprintf(stderr, "probe BASE TLS PIN\n");
            return 2;
        }
        NSURL *base = [NSURL URLWithString:@(arguments[1])], *tls = [NSURL URLWithString:@(arguments[2])];
        Pinner *pinner = [Pinner new];
        pinner.pin = @(arguments[3]);
        NSURLSession *shared = NSURLSession.sharedSession;
        NSURLSession *ephemeral = [NSURLSession sessionWithConfiguration:NSURLSessionConfiguration.ephemeralSessionConfiguration];
        NSURLSession *pinned = [NSURLSession sessionWithConfiguration:NSURLSessionConfiguration.ephemeralSessionConfiguration delegate:pinner delegateQueue:nil];
        char line[256];
        printf("{\"ready\": %d}\n", getpid());
        fflush(stdout);
        while (fgets(line, sizeof line, stdin)) {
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
