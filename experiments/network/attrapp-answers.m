// attrapp's answers for an app's network in a Simulator (TODO T48). Built into attrapp-network.dylib with
// attrapp-network.m, which lets CFNetwork record, and put into an app with DYLD_INSERT_LIBRARIES.
//
// The rules are a file in the device, Library/attrapp/network/rules.json under its data folder (or in the folder that
// ATTRAPP_NETWORK names), which `attrapp network DEVICE answer|bad|play|clear` writes (experiments/network_device.py).
// It is read again whenever it has changed, so an answer can be changed while the app shows the old one. A request
// that no rule is for never comes here: it goes out through CFNetwork as it always did, with the app's own
// certificate checks, and is recorded as CFNetwork records it.
//
// A rule's request is answered through the URL loading system's own way in, a URLProtocol, which every session of the
// process asks first: the shared session asks the classes that are registered, and every other session its
// configuration's (-[__NSURLSessionLocal _protocolClassesForTask:], read on 8 December 2026). What a rule can do:
//   answer  a status, headers and a body that the rule gives, with no server
//   play    the answer that an HTTP archive holds for the same method and URL, as `attrapp network DEVICE har` wrote
//           it; several answers to one request are given in the order recorded, and the last one again after that,
//           counted in each process of the app from its first, or, where the rule names a file for its `turns` (play
//           --continued), counted there for every process of the app, so that an app opened again goes on from where
//           the last left off. With `others` set to offline, a request that the archive does not hold fails as with no
//           connection
//   fail    the error that URLSession reports with no connection, at a timeout, for an unknown host, or for a lost or
//           refused connection
//   slow    the real request and the real answer, through a session with the app's own configuration and with the
//           app's own answer to each authentication challenge, begun later and handed over at a rate
//   pass    nothing: the request goes out as with no rule; for an exception before a wider rule
// Each takes `after`, seconds to wait first; answer, play and slow take `rate`, bytes a second for the body. What was
// answered here is written to answered.ndjson beside the rules, one HAR entry a line, since CFNetwork records only
// what it loads itself.
//
// A web socket's opening is a request too, in CFNetwork's own loader: a rule can fail it, or answer it in place of the
// server, which the app sees as a server that would not open the socket. It is not slowed, and not answered here when
// a recording is played: what follows it is not HTTP. attrapp-sockets.m writes the messages after it down, and
// attrapp-replay.m plays a recorded socket's from a server in the app.
//
// Not here: background sessions (they load in nsurlsessiond, not through a protocol of the app's), a web socket of
// Network.framework's loader, WKWebView (it loads in another process), and for an answered or played https request the
// TLS handshake, so the app's certificate check is not asked for it.
#import <Foundation/Foundation.h>
#import <objc/runtime.h>
#include <dlfcn.h>
#include <fcntl.h>
#include <os/lock.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

static NSString *const Own = @"attrapp.network.own";        // marks the library's own load of a request it only slows
extern BOOL AttrappNetworkReplays(NSURL *url);              // attrapp-replay.m: a recorded web socket's server in the app
static const NSUInteger KeptBody = 8 << 20;                 // how much of a request's body is read to match and write down

static void Say(NSString *format, ...) NS_FORMAT_FUNCTION(1, 2);
static void Say(NSString *format, ...) {
    va_list arguments;
    va_start(arguments, format);
    NSString *text = [[NSString alloc] initWithFormat:format arguments:arguments];
    va_end(arguments);
    NSLog(@"attrapp-network: %@", text);
}

static NSString *Text(id value) {
    return [value isKindOfClass:NSString.class] && [value length] ? value : nil;
}

static double Number(id value) {
    return [value isKindOfClass:NSNumber.class] ? MAX([value doubleValue], 0) : 0;
}

static NSString *Folder(void) {
    static NSString *folder;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        const char *named = getenv("ATTRAPP_NETWORK"), *device = getenv("SIMULATOR_SHARED_RESOURCES_DIRECTORY");
        if (named && *named) folder = @(named);
        else if (device && *device) folder = [@(device) stringByAppendingPathComponent:@"Library/attrapp/network"];
    });
    return folder;
}

// A file's identity, to tell when it has been written again.
static BOOL Stamp(NSString *path, struct stat *stamp) {
    memset(stamp, 0, sizeof *stamp);
    return path && stat(path.fileSystemRepresentation, stamp) == 0;
}

static BOOL Same(const struct stat *one, const struct stat *other) {
    return one->st_ino == other->st_ino && one->st_size == other->st_size && one->st_mtimespec.tv_sec == other->st_mtimespec.tv_sec &&
           one->st_mtimespec.tv_nsec == other->st_mtimespec.tv_nsec;
}

// The rules, read again when the file has changed. With no file there are none.
static NSArray<NSDictionary *> *Rules(void) {
    static os_unfair_lock lock = OS_UNFAIR_LOCK_INIT;
    static NSArray<NSDictionary *> *rules;
    static struct stat read;
    NSString *path = [Folder() stringByAppendingPathComponent:@"rules.json"];
    struct stat now;
    BOOL there = Stamp(path, &now);
    os_unfair_lock_lock(&lock);
    if (!there) {
        rules = nil;
        memset(&read, 0, sizeof read);
    } else if (!Same(&now, &read)) {
        NSData *data = [NSData dataWithContentsOfFile:path];
        id parsed = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:NULL] : nil;
        NSArray *listed = [parsed isKindOfClass:NSDictionary.class] ? parsed[@"rules"] : nil;
        NSMutableArray *kept = [NSMutableArray array];
        for (id rule in [listed isKindOfClass:NSArray.class] ? listed : @[])
            if ([rule isKindOfClass:NSDictionary.class] && Text(rule[@"kind"])) [kept addObject:rule];
        rules = kept;
        read = now;
        Say(@"%lu rules from %@%@", (unsigned long)kept.count, path, listed ? @"" : @", which could not be read");
    }
    NSArray *current = rules;
    os_unfair_lock_unlock(&lock);
    return current;
}

// A rule's URL: the request's whole URL, where * stands for any run of characters. None, or *, is every URL.
static BOOL Fits(NSString *pattern, NSString *url) {
    if (!pattern || [pattern isEqual:@"*"]) return YES;
    static NSCache<NSString *, NSRegularExpression *> *made;
    static dispatch_once_t once;
    dispatch_once(&once, ^{ made = [NSCache new]; });
    NSRegularExpression *expression = [made objectForKey:pattern];
    if (!expression) {
        NSString *escaped = [[NSRegularExpression escapedPatternForString:pattern] stringByReplacingOccurrencesOfString:@"\\*" withString:@".*"];
        expression = [NSRegularExpression regularExpressionWithPattern:[NSString stringWithFormat:@"^%@$", escaped]
                                                               options:NSRegularExpressionDotMatchesLineSeparators error:NULL];
        if (!expression) return NO;
        [made setObject:expression forKey:pattern];
    }
    return [expression firstMatchInString:url options:0 range:NSMakeRange(0, url.length)] != nil;
}

// Whether an archive's entry holds the whole body it says the answer had. CFNetwork records a body up to its limit
// (`har-body-size-limit`) and cuts a longer one there with nothing to say so but the size (network-bodies-1).
static BOOL Whole(NSDictionary *response) {
    NSDictionary *content = [response[@"content"] isKindOfClass:NSDictionary.class] ? response[@"content"] : nil;
    NSString *text = [content[@"text"] isKindOfClass:NSString.class] ? content[@"text"] : @"";
    if (![content[@"size"] isKindOfClass:NSNumber.class]) return YES;
    NSUInteger kept = [text lengthOfBytesUsingEncoding:NSUTF8StringEncoding];
    if ([content[@"encoding"] isEqual:@"base64"]) kept = kept / 4 * 3 - ([text hasSuffix:@"=="] ? 2 : [text hasSuffix:@"="] ? 1 : 0);
    return kept >= [content[@"size"] unsignedIntegerValue];
}

// An HTTP archive that is played back: its entries by method and URL, in the order recorded, and how many of each
// have been given. An entry whose body was cut is not played: the request goes on as if the archive did not hold it.
// Its web sockets' messages are kept apart, by URL, for attrapp-replay.m.
@interface AttrappArchive : NSObject
@property (nonatomic) NSDictionary<NSString *, NSArray<NSDictionary *> *> *entries;
@property (nonatomic) NSDictionary<NSString *, NSArray<NSArray *> *> *sockets;
@property (nonatomic) NSMutableDictionary<NSString *, NSNumber *> *given;
@end

// A web socket's URL as the archive keeps it: CFNetwork names an opening http or https when the app made the task from a
// URL, and ws or wss when it made it from a request (Opens, below).
static NSString *SocketKey(NSString *url) {
    NSURLComponents *components = [NSURLComponents componentsWithString:url];
    NSString *scheme = @{@"http": @"ws", @"https": @"wss"}[components.scheme.lowercaseString];
    if (!scheme) return url;
    components.scheme = scheme;
    return components.string ?: url;
}

// When an archive's entry was answered, in seconds since 1970: its start, as CFNetwork's archive writes it, and when its
// answer had come in after that: by CFNetwork's precise timings (`_precisionPreservingTimings`, the end of receive, in
// seconds), else by the sum of its timings in milliseconds. Not by its time, which for a web socket's upgrade is the
// socket's whole life (web-sockets-7). 0 when it does not say.
static double Opened(NSDictionary *entry) {
    static NSISO8601DateFormatter *dates, *whole;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        dates = [NSISO8601DateFormatter new];
        dates.formatOptions = NSISO8601DateFormatWithInternetDateTime | NSISO8601DateFormatWithFractionalSeconds;
        whole = [NSISO8601DateFormatter new];
    });
    NSString *started = [entry[@"startedDateTime"] isKindOfClass:NSString.class] ? entry[@"startedDateTime"] : nil;
    NSDate *date = started ? [dates dateFromString:started] ?: [whole dateFromString:started] : nil;
    if (!date) return 0;
    NSDictionary *precise = [entry[@"_precisionPreservingTimings"] isKindOfClass:NSDictionary.class] ? entry[@"_precisionPreservingTimings"] : nil;
    NSDictionary *received = [precise[@"receive"] isKindOfClass:NSDictionary.class] ? precise[@"receive"] : nil;
    if ([received[@"end"] isKindOfClass:NSNumber.class]) return date.timeIntervalSince1970 + [received[@"end"] doubleValue];
    NSDictionary *timings = [entry[@"timings"] isKindOfClass:NSDictionary.class] ? entry[@"timings"] : nil;
    double taken = 0;
    for (NSString *part in @[@"blocked", @"dns", @"connect", @"send", @"wait", @"receive"])
        if ([timings[part] isKindOfClass:NSNumber.class] && [timings[part] doubleValue] > 0) taken += [timings[part] doubleValue] / 1000;
    return date.timeIntervalSince1970 + taken;
}

@implementation AttrappArchive

+ (instancetype)at:(NSString *)path {
    static NSMutableDictionary<NSString *, AttrappArchive *> *archives;
    static NSMutableDictionary<NSString *, NSData *> *stamps;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        archives = [NSMutableDictionary dictionary];
        stamps = [NSMutableDictionary dictionary];
    });
    struct stat now;
    if (!Stamp(path, &now)) return nil;
    @synchronized (archives) {
        NSData *read = stamps[path];
        if (read && Same(&now, read.bytes)) return archives[path];
        NSData *data = [NSData dataWithContentsOfFile:path];
        id parsed = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:NULL] : nil;
        NSArray *listed = [parsed isKindOfClass:NSDictionary.class] && [parsed[@"log"] isKindOfClass:NSDictionary.class] ? parsed[@"log"][@"entries"] : nil;
        NSMutableDictionary<NSString *, NSMutableArray *> *entries = [NSMutableDictionary dictionary], *sockets = [NSMutableDictionary dictionary];
        NSUInteger count = 0, played = 0;
        for (NSDictionary *entry in [listed isKindOfClass:NSArray.class] ? listed : @[]) {
            if (![entry isKindOfClass:NSDictionary.class]) continue;
            NSDictionary *request = entry[@"request"], *response = entry[@"response"];
            if (![request isKindOfClass:NSDictionary.class] || ![response isKindOfClass:NSDictionary.class]) continue;
            NSString *method = Text(request[@"method"]), *url = Text(request[@"url"]);
            NSArray *messages = entry[@"_webSocketMessages"];
            if (url && [messages isKindOfClass:NSArray.class] && messages.count) {
                if (!sockets[SocketKey(url)]) sockets[SocketKey(url)] = [NSMutableArray array];
                // With when the socket opened in front, which its upgrade's start and time say, for the replay's timing.
                double opened = Opened(entry);
                [sockets[SocketKey(url)] addObject:opened > 0 ? [@[@{@"type": @"open", @"time": @(opened)}] arrayByAddingObjectsFromArray:messages] : messages];
                played++;
            }
            if ([response[@"status"] isKindOfClass:NSNumber.class] && [response[@"status"] integerValue] == 101) continue;   // an upgrade is no answer
            if (!method || !url || ![response[@"status"] isKindOfClass:NSNumber.class] || [response[@"status"] integerValue] < 100) continue;
            if (!Whole(response)) continue;
            NSString *key = [NSString stringWithFormat:@"%@ %@", method.uppercaseString, url];
            if (!entries[key]) entries[key] = [NSMutableArray array];
            [entries[key] addObject:entry];
            count++;
        }
        AttrappArchive *archive = [AttrappArchive new];
        archive.entries = entries;
        archive.sockets = sockets;
        archive.given = [NSMutableDictionary dictionary];
        archives[path] = archive;
        stamps[path] = [NSData dataWithBytes:&now length:sizeof now];
        Say(@"%lu answers to %lu requests and %lu web sockets in %@%@", (unsigned long)count, (unsigned long)entries.count, (unsigned long)played,
            path, listed ? @"" : @", which could not be read");
        return archive;
    }
}

- (BOOL)has:(NSString *)key {
    return self.entries[key].count > 0;
}

// Which of COUNT answers is the next, the last again after that: counted in the process, or, with TURNS, in that file
// of the device's, read and written under its lock, so that every process of the app counts on from the same place.
- (NSUInteger)take:(NSString *)counted of:(NSUInteger)count turns:(NSString *)turns {
    @synchronized (self) {
        int file = turns ? open(turns.fileSystemRepresentation, O_RDWR | O_CREAT, 0644) : -1;
        if (file < 0) {
            NSUInteger index = MIN(self.given[counted].unsignedIntegerValue, count - 1);
            self.given[counted] = @(index + 1);
            return index;
        }
        flock(file, LOCK_EX);
        NSMutableData *data = [NSMutableData data];
        char buffer[4096];
        ssize_t got;
        while ((got = read(file, buffer, sizeof buffer)) > 0) [data appendBytes:buffer length:(NSUInteger)got];
        id read = data.length ? [NSJSONSerialization JSONObjectWithData:data options:0 error:NULL] : nil;
        NSMutableDictionary *held = [read isKindOfClass:NSDictionary.class] ? [read mutableCopy] : [NSMutableDictionary dictionary];
        NSUInteger index = MIN([held[counted] isKindOfClass:NSNumber.class] ? [held[counted] unsignedIntegerValue] : 0, count - 1);
        held[counted] = @(index + 1);
        NSData *written = [NSJSONSerialization dataWithJSONObject:held options:NSJSONWritingSortedKeys error:NULL];
        if (written && ftruncate(file, 0) == 0) pwrite(file, written.bytes, written.length, 0);
        flock(file, LOCK_UN);
        close(file);
        return index;
    }
}

// The next answer to a request. Where the archive has answers to this very body, it is one of those.
- (NSDictionary *)next:(NSString *)key body:(NSData *)body turns:(NSString *)turns {
    NSArray<NSDictionary *> *all = self.entries[key];
    NSString *sent = body.length ? [[NSString alloc] initWithData:body encoding:NSUTF8StringEncoding] : nil;
    NSMutableArray<NSDictionary *> *alike = [NSMutableArray array];
    for (NSDictionary *entry in sent ? all : @[]) {
        NSDictionary *posted = entry[@"request"][@"postData"];
        if ([posted isKindOfClass:NSDictionary.class] && [posted[@"text"] isEqual:sent]) [alike addObject:entry];
    }
    NSArray<NSDictionary *> *from = alike.count ? alike : all;
    NSString *counted = alike.count ? [NSString stringWithFormat:@"%@ %lu", key, (unsigned long)sent.hash] : key;
    if (!from.count) return nil;
    return from[[self take:counted of:from.count turns:turns]];
}

// The messages of the next web socket recorded to a URL: the sockets in the order recorded, the last again after that.
- (NSArray *)nextSocket:(NSString *)url turns:(NSString *)turns {
    NSString *key = SocketKey(url);
    NSArray<NSArray *> *all = self.sockets[key];
    if (!all.count) return nil;
    return all[[self take:[@"socket " stringByAppendingString:key] of:all.count turns:turns]];
}

@end

static NSString *KeyOf(NSURLRequest *request) {
    return [NSString stringWithFormat:@"%@ %@", (request.HTTPMethod ?: @"GET").uppercaseString, request.URL.absoluteString];
}

// Whether a request opens a web socket. CFNetwork's own loader asks the protocols for that one too: as an http request
// with `Upgrade: websocket` for a task made from a URL, and with the web socket's own ws or wss URL for one made from a
// request, as an app's often is (measured, netprobe-8, web-sockets-2 and a tool of each kind). Network.framework's
// loader asks none.
static BOOL Opens(NSURLRequest *request) {
    NSString *scheme = request.URL.scheme.lowercaseString, *upgrade = [request valueForHTTPHeaderField:@"Upgrade"];
    return [scheme isEqual:@"ws"] || [scheme isEqual:@"wss"] || (upgrade && [upgrade caseInsensitiveCompare:@"websocket"] == NSOrderedSame);
}

// The first rule that is for a request, or none.
static NSDictionary *RuleFor(NSURLRequest *request) {
    NSString *url = request.URL.absoluteString, *method = request.HTTPMethod ?: @"GET", *app = NSBundle.mainBundle.bundleIdentifier;
    if (!url) return nil;
    for (NSDictionary *rule in Rules()) {
        NSString *only = Text(rule[@"app"]), *verb = Text(rule[@"method"]);
        if (only && ![only isEqual:app]) continue;
        if (verb && [verb caseInsensitiveCompare:method] != NSOrderedSame) continue;
        if (!Fits(Text(rule[@"url"]), url)) continue;
        // An archive answers what it holds, and with `others` set to offline it is the whole network. A web socket's
        // opening is not answered from one, since the library cannot play what came after it: it goes out, or with
        // `others` set to offline fails as the rest does.
        if ([rule[@"kind"] isEqual:@"play"] && ![rule[@"others"] isEqual:@"offline"] &&
            (Opens(request) || ![[AttrappArchive at:Text(rule[@"archive"])] has:KeyOf(request)])) continue;
        return rule;
    }
    return nil;
}

// The errors that URLSession reports for a network that is not there or goes away.
static NSError *Failure(id named, NSURL *url) {
    NSDictionary<NSString *, NSNumber *> *codes = @{@"offline": @(NSURLErrorNotConnectedToInternet), @"timeout": @(NSURLErrorTimedOut),
                                                    @"dns": @(NSURLErrorCannotFindHost), @"lost": @(NSURLErrorNetworkConnectionLost),
                                                    @"refused": @(NSURLErrorCannotConnectToHost), @"tls": @(NSURLErrorSecureConnectionFailed)};
    NSNumber *code = [named isKindOfClass:NSNumber.class] ? named : codes[Text(named) ?: @""] ?: @(NSURLErrorUnknown);
    NSMutableDictionary *about = [NSMutableDictionary dictionary];
    if (url) {
        about[NSURLErrorFailingURLErrorKey] = url;
        about[NSURLErrorFailingURLStringErrorKey] = url.absoluteString;
    }
    // The words are CFNetwork's own, from the table it takes the descriptions of the errors it makes itself from.
    NSString *key = [NSString stringWithFormat:@"Err%ld", (long)code.integerValue];
    NSString *words = [[NSBundle bundleWithIdentifier:@"com.apple.CFNetwork"] localizedStringForKey:key value:@"" table:nil];
    if (words.length && ![words isEqual:key]) about[NSLocalizedDescriptionKey] = words;
    return [NSError errorWithDomain:NSURLErrorDomain code:code.integerValue userInfo:about];
}

static NSArray<NSDictionary *> *Headers(NSDictionary *fields) {
    NSMutableArray *headers = [NSMutableArray array];
    for (NSString *name in [fields.allKeys sortedArrayUsingSelector:@selector(caseInsensitiveCompare:)])
        [headers addObject:@{@"name": name, @"value": [fields[name] description]}];
    return headers;
}

// A body as a HAR entry holds it: text, or base64 when it is not text.
static NSDictionary *Content(NSData *body, NSString *type) {
    NSMutableDictionary *content = [NSMutableDictionary dictionaryWithObject:@(body.length) forKey:@"size"];
    if (type) content[@"mimeType"] = type;
    NSString *text = body.length ? [[NSString alloc] initWithData:body encoding:NSUTF8StringEncoding] : nil;
    if (text) content[@"text"] = text;
    else if (body.length) {
        content[@"text"] = [body base64EncodedStringWithOptions:0];
        content[@"encoding"] = @"base64";
    }
    return content;
}

// One line of JSON at the end of a file beside the rules; also what attrapp-sockets.m writes with. The folder is made
// when it is not there yet: `on` alone makes none.
void AttrappNetworkWriteLine(NSString *name, NSDictionary *object) {
    NSData *line = [NSJSONSerialization dataWithJSONObject:object options:0 error:NULL];
    NSString *path = [Folder() stringByAppendingPathComponent:name];
    if (!line || !path) return;
    NSMutableData *whole = [line mutableCopy];
    [whole appendBytes:"\n" length:1];
    int file = open(path.fileSystemRepresentation, O_WRONLY | O_APPEND | O_CREAT, 0644);
    if (file < 0 && errno == ENOENT && [NSFileManager.defaultManager createDirectoryAtPath:Folder() withIntermediateDirectories:YES attributes:nil error:NULL])
        file = open(path.fileSystemRepresentation, O_WRONLY | O_APPEND | O_CREAT, 0644);
    if (file < 0) return;
    (void)write(file, whole.bytes, whole.length);           // one write, so that two processes' lines do not mix
    close(file);
}

static void WriteDown(NSDictionary *entry) {
    AttrappNetworkWriteLine(@"answered.ndjson", entry);
}

@class AttrappAnswers;

@interface NSURLSessionTask (AttrappReads)                  // CFNetwork's own
- (NSURLSession *)session;                                  // the session a task is in
- (NSUUID *)_uniqueIdentifier;                              // what CFNetwork's archive calls a task, `_taskUUID`
@end

static NSString *NameOf(NSURLSessionTask *task) {
    NSUUID *name = [task respondsToSelector:@selector(_uniqueIdentifier)] ? [task _uniqueIdentifier] : nil;
    return [name isKindOfClass:NSUUID.class] ? name.UUIDString : nil;
}

// The Mac's own clock now, in seconds since 1970. An app whose clock attrapp-clock.m moves sees another, and stamps
// what it writes down with that, CFNetwork's archive and this library's entries alike; the library writes the Mac's
// beside it (`_macTime`), so that what began after a moment can be told whatever the app's clock says. Without the
// clock's library the app's clock is the Mac's.
NSTimeInterval AttrappNetworkMacTime(void) {
    static int64_t (*mac)(void);
    static dispatch_once_t once;
    dispatch_once(&once, ^{ mac = (int64_t (*)(void))dlsym(RTLD_DEFAULT, "AttrappClockMacNow"); });
    return mac ? mac() / 1e9 : NSDate.date.timeIntervalSince1970;
}

// A time as CFNetwork's archive writes one, in the Mac's zone.
static NSString *DateOf(NSDate *date) {
    static NSISO8601DateFormatter *dates;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        dates = [NSISO8601DateFormatter new];
        dates.formatOptions = NSISO8601DateFormatWithInternetDateTime | NSISO8601DateFormatWithFractionalSeconds;
        dates.timeZone = NSTimeZone.localTimeZone;
    });
    return [dates stringFromDate:date];
}

// For attrapp-replay.m: the recorded messages of the web socket that a request opens, when the first rule for it plays
// an archive that holds that socket, and the rule. A rule of another kind first, or a recording played as the whole
// network that does not hold it, plays nothing; one that does not hold it otherwise lets the next rule have it.
NSArray *AttrappNetworkRecordedSocket(NSURLRequest *request, NSDictionary **played) {
    NSString *url = request.URL.absoluteString, *method = request.HTTPMethod ?: @"GET", *app = NSBundle.mainBundle.bundleIdentifier;
    if (!url) return nil;
    for (NSDictionary *rule in Rules()) {
        NSString *only = Text(rule[@"app"]), *verb = Text(rule[@"method"]);
        if (only && ![only isEqual:app]) continue;
        if (verb && [verb caseInsensitiveCompare:method] != NSOrderedSame) continue;
        if (!Fits(Text(rule[@"url"]), url)) continue;
        if (![rule[@"kind"] isEqual:@"play"]) return nil;
        NSArray *messages = [[AttrappArchive at:Text(rule[@"archive"])] nextSocket:url turns:Text(rule[@"turns"])];
        if (messages) {
            if (played) *played = rule;
            return messages;
        }
        if ([rule[@"others"] isEqual:@"offline"]) return nil;
    }
    return nil;
}

// For attrapp-replay.m: the entry of a web socket's opening that a recording played, written down as the library's
// other answers are, under the task's name, so that `har` shows it in place of CFNetwork's entry of the replay's.
void AttrappNetworkWritePlayedSocket(NSURLRequest *request, NSDictionary *rule, NSURLSessionTask *task) {
    NSMutableDictionary *how = [NSMutableDictionary dictionaryWithObject:@"played by a server in the app" forKey:@"socket"];
    for (NSString *key in @[@"id", @"kind", @"archive", @"others"])
        if (rule[key]) how[key] = rule[key];
    NSMutableDictionary *entry = [@{@"startedDateTime": DateOf([NSDate date]), @"time": @0,
                                    @"request": @{@"method": request.HTTPMethod ?: @"GET", @"url": request.URL.absoluteString ?: @"",
                                                  @"headers": Headers(request.allHTTPHeaderFields), @"bodySize": @0},
                                    @"response": @{@"status": @101, @"headers": @[], @"bodySize": @0}, @"cache": @{}, @"_fetchType": @"attrapp",
                                    @"_macTime": @(AttrappNetworkMacTime()),
                                    @"_attrapp": how, @"_process": @{@"name": NSProcessInfo.processInfo.processName, @"pid": @(getpid())},
                                    @"_bundle": NSBundle.mainBundle.bundleIdentifier ?: @""} mutableCopy];
    if (NameOf(task)) entry[@"_taskUUID"] = NameOf(task);
    WriteDown(entry);
}

// What the app's own session answers to a challenge of the real load, handed back to that load.
@interface AttrappChallenge : NSObject <NSURLAuthenticationChallengeSender>
@property (nonatomic, copy) void (^answer)(NSURLSessionAuthChallengeDisposition, NSURLCredential *);
@end

@implementation AttrappChallenge

- (void)answer:(NSURLSessionAuthChallengeDisposition)disposition with:(NSURLCredential *)credential {
    void (^answer)(NSURLSessionAuthChallengeDisposition, NSURLCredential *);
    @synchronized (self) {
        answer = self.answer;
        self.answer = nil;
    }
    if (answer) answer(disposition, credential);
}

- (void)useCredential:(NSURLCredential *)credential forAuthenticationChallenge:(NSURLAuthenticationChallenge *)challenge {
    [self answer:NSURLSessionAuthChallengeUseCredential with:credential];
}

- (void)continueWithoutCredentialForAuthenticationChallenge:(NSURLAuthenticationChallenge *)challenge {
    [self answer:NSURLSessionAuthChallengeUseCredential with:nil];
}

- (void)cancelAuthenticationChallenge:(NSURLAuthenticationChallenge *)challenge {
    [self answer:NSURLSessionAuthChallengeCancelAuthenticationChallenge with:nil];
}

- (void)performDefaultHandlingForAuthenticationChallenge:(NSURLAuthenticationChallenge *)challenge {
    [self answer:NSURLSessionAuthChallengePerformDefaultHandling with:nil];
}

- (void)rejectProtectionSpaceAndContinueWithChallenge:(NSURLAuthenticationChallenge *)challenge {
    [self answer:NSURLSessionAuthChallengeRejectProtectionSpace with:nil];
}

@end

@interface AttrappAnswers : NSURLProtocol
@property (nonatomic) NSThread *thread;                     // the client is told everything on the thread that began the load
@property (nonatomic) NSArray<NSRunLoopMode> *modes;
@property (nonatomic) NSDictionary *rule;
@property (nonatomic) NSDate *began;
@property (nonatomic) NSTimeInterval macBegan;              // the same by the Mac's clock (AttrappNetworkMacTime)
@property (nonatomic) NSData *sent;
@property (nonatomic) NSURLSessionDataTask *real;           // slow: the request as it goes out
@property (nonatomic) NSHTTPURLResponse *response;
@property (nonatomic) NSUInteger received;
@property (nonatomic) CFAbsoluteTime due;                   // when the next piece of the answer may be handed over
@property (atomic) BOOL stopped;
- (void)redirected:(NSHTTPURLResponse *)response to:(NSURLRequest *)request;
- (void)challenged:(NSURLAuthenticationChallenge *)challenge answer:(void (^)(NSURLSessionAuthChallengeDisposition, NSURLCredential *))answer;
- (void)answered:(NSHTTPURLResponse *)response;
- (void)got:(NSData *)data;
- (void)ended:(NSError *)error;
@end

// The real loads of slowed requests: a session like each of the app's, and which load is whose.
@interface AttrappCarrier : NSObject <NSURLSessionDataDelegate>
@property (nonatomic) NSMapTable<NSURLSessionTask *, AttrappAnswers *> *loads;
@end

// Ends the library's session with the app's session that it was made like.
@interface AttrappSessionEnd : NSObject
@property (nonatomic) NSURLSession *session;
@end

@implementation AttrappSessionEnd

- (void)dealloc {
    [_session finishTasksAndInvalidate];
}

@end

@implementation AttrappCarrier

+ (instancetype)shared {
    static AttrappCarrier *carrier;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        carrier = [AttrappCarrier new];
        carrier.loads = [NSMapTable strongToStrongObjectsMapTable];
    });
    return carrier;
}

// A session with the configuration of the one a task is in: its cookies, cache, credentials, headers and timeouts.
- (NSURLSession *)sessionLike:(NSURLSessionTask *)task {
    static char key;
    NSURLSession *theirs = [task respondsToSelector:@selector(session)] ? [task session] : nil;
    if (![theirs isKindOfClass:NSURLSession.class]) {
        static NSURLSession *plain;
        static dispatch_once_t once;
        dispatch_once(&once, ^{
            plain = [NSURLSession sessionWithConfiguration:NSURLSessionConfiguration.defaultSessionConfiguration delegate:self delegateQueue:nil];
        });
        return plain;
    }
    @synchronized (theirs) {
        AttrappSessionEnd *end = objc_getAssociatedObject(theirs, &key);
        if (!end) {
            end = [AttrappSessionEnd new];
            end.session = [NSURLSession sessionWithConfiguration:theirs.configuration delegate:self delegateQueue:nil];
            objc_setAssociatedObject(theirs, &key, end, OBJC_ASSOCIATION_RETAIN);
        }
        return end.session;
    }
}

- (NSURLSessionDataTask *)carry:(NSURLRequest *)request for:(AttrappAnswers *)load {
    NSMutableURLRequest *own = [request mutableCopy];
    [NSURLProtocol setProperty:@YES forKey:Own inRequest:own];
    NSURLSessionDataTask *task = [[self sessionLike:load.task] dataTaskWithRequest:own];
    @synchronized (self) {
        [self.loads setObject:load forKey:task];
    }
    return task;
}

- (AttrappAnswers *)loadOf:(NSURLSessionTask *)task {
    @synchronized (self) {
        return [self.loads objectForKey:task];
    }
}

- (void)drop:(NSURLSessionTask *)task {
    @synchronized (self) {
        [self.loads removeObjectForKey:task];
    }
}

- (void)URLSession:(NSURLSession *)session task:(NSURLSessionTask *)task willPerformHTTPRedirection:(NSHTTPURLResponse *)response
        newRequest:(NSURLRequest *)request completionHandler:(void (^)(NSURLRequest *))completionHandler {
    // The app's session follows the redirection, or its delegate refuses to: it begins a load of its own for it.
    AttrappAnswers *load = [self loadOf:task];
    completionHandler(nil);
    [task cancel];
    [self drop:task];
    [load redirected:response to:request];
}

- (void)URLSession:(NSURLSession *)session task:(NSURLSessionTask *)task didReceiveChallenge:(NSURLAuthenticationChallenge *)challenge
 completionHandler:(void (^)(NSURLSessionAuthChallengeDisposition, NSURLCredential *))completionHandler {
    AttrappAnswers *load = [self loadOf:task];
    if (load) [load challenged:challenge answer:completionHandler];
    else completionHandler(NSURLSessionAuthChallengePerformDefaultHandling, nil);
}

- (void)URLSession:(NSURLSession *)session dataTask:(NSURLSessionDataTask *)task didReceiveResponse:(NSURLResponse *)response
 completionHandler:(void (^)(NSURLSessionResponseDisposition))completionHandler {
    [[self loadOf:task] answered:(NSHTTPURLResponse *)response];
    completionHandler(NSURLSessionResponseAllow);
}

- (void)URLSession:(NSURLSession *)session dataTask:(NSURLSessionDataTask *)task didReceiveData:(NSData *)data {
    [[self loadOf:task] got:data];
}

- (void)URLSession:(NSURLSession *)session task:(NSURLSessionTask *)task didCompleteWithError:(NSError *)error {
    AttrappAnswers *load = [self loadOf:task];
    [self drop:task];
    [load ended:error];
}

@end

@implementation AttrappAnswers

+ (BOOL)canInitWithRequest:(NSURLRequest *)request {
    if ([NSURLProtocol propertyForKey:Own inRequest:request] || AttrappNetworkReplays(request.URL)) return NO;
    NSString *scheme = request.URL.scheme.lowercaseString;
    BOOL opens = Opens(request);
    if (opens) {                                            // that it comes here, and as what, is said once
        static dispatch_once_t once;
        dispatch_once(&once, ^{ Say(@"a web socket's opening request comes to the library, as %@", request.URL.absoluteString); });
    }
    if (!opens && ![scheme isEqual:@"http"] && ![scheme isEqual:@"https"]) return NO;
    NSDictionary *rule = RuleFor(request);
    if (!rule || [rule[@"kind"] isEqual:@"pass"]) return NO;
    // A rule can fail a web socket's opening or answer it in place of the server, but not slow it: what follows its
    // answer is not HTTP. It goes out as it is.
    return !(opens && [rule[@"kind"] isEqual:@"slow"]);
}

+ (NSURLRequest *)canonicalRequestForRequest:(NSURLRequest *)request {
    return request;
}

// Runs a block on the client's thread once the answer has come that far: after everything handed over before it,
// and `cost` seconds later than that.
- (void)later:(NSTimeInterval)cost run:(dispatch_block_t)block {
    static dispatch_queue_t clock;
    static dispatch_once_t once;
    dispatch_once(&once, ^{ clock = dispatch_queue_create("attrapp.network.clock", DISPATCH_QUEUE_SERIAL); });
    CFAbsoluteTime now = CFAbsoluteTimeGetCurrent(), due;
    @synchronized (self) {
        due = self.due = MAX(now, self.due + 0.000001) + MAX(cost, 0);
    }
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)((due - now) * NSEC_PER_SEC)), clock, ^{
        if (self.stopped) return;
        [self performSelector:@selector(run:) onThread:self.thread withObject:block waitUntilDone:NO modes:self.modes];
    });
}

- (void)run:(dispatch_block_t)block {
    if (!self.stopped) block();
}

// The body's bytes, at the rule's rate if it has one, a tenth of a second's worth at a time.
- (void)hand:(NSData *)body {
    double rate = Number(self.rule[@"rate"]);
    NSUInteger piece = rate > 0 ? MAX((NSUInteger)(rate / 10), 1) : MAX(body.length, 1);
    for (NSUInteger from = 0; from < body.length; from += piece) {
        NSData *part = [body subdataWithRange:NSMakeRange(from, MIN(piece, body.length - from))];
        [self later:rate > 0 ? part.length / rate : 0 run:^{
            self.received += part.length;
            [self.client URLProtocol:self didLoadData:part];
        }];
    }
}

- (NSMutableDictionary *)entry {
    NSURLRequest *request = self.request;
    NSMutableDictionary *asked = [@{@"method": request.HTTPMethod ?: @"GET", @"url": request.URL.absoluteString ?: @"",
                                    @"headers": Headers(request.allHTTPHeaderFields), @"bodySize": @(self.sent.length)} mutableCopy];
    if (self.sent.length) asked[@"postData"] = Content(self.sent, [request valueForHTTPHeaderField:@"Content-Type"]);
    NSMutableDictionary *how = [NSMutableDictionary dictionary];
    for (NSString *key in @[@"id", @"kind", @"after", @"rate", @"error", @"archive", @"others"])
        if (self.rule[key]) how[key] = self.rule[key];
    // CFNetwork writes an entry of its own for a task that a protocol answers, with no server in it and the cache's
    // copy of an answer if it has one. The task's name tells which that is, and which the real load of a slowed one.
    if (NameOf(self.real)) how[@"real"] = NameOf(self.real);
    NSMutableDictionary *entry = [@{@"startedDateTime": DateOf(self.began), @"time": @((NSInteger)(-self.began.timeIntervalSinceNow * 1000)),
                                    @"request": asked, @"cache": @{}, @"_fetchType": @"attrapp", @"_attrapp": how, @"_macTime": @(self.macBegan),
                                    @"_process": @{@"name": NSProcessInfo.processInfo.processName, @"pid": @(getpid())},
                                    @"_bundle": NSBundle.mainBundle.bundleIdentifier ?: @""} mutableCopy];
    if (NameOf(self.task)) entry[@"_taskUUID"] = NameOf(self.task);
    return entry;
}

- (void)writeDown:(NSHTTPURLResponse *)response body:(NSData *)body error:(NSError *)error {
    NSMutableDictionary *entry = [self entry];
    if (response) {
        NSMutableDictionary *answered = [@{@"status": @(response.statusCode), @"headers": Headers(response.allHeaderFields),
                                           @"bodySize": @(body ? body.length : self.received)} mutableCopy];
        if (body) answered[@"content"] = Content(body, response.MIMEType);
        entry[@"response"] = answered;
    }
    if (error) entry[@"_error"] = @{@"domain": error.domain, @"code": @(error.code)};
    WriteDown(entry);
}

// A request's body, which a session hands a protocol as a stream.
- (NSData *)bodyOf:(NSURLRequest *)request {
    if (request.HTTPBody) return request.HTTPBody;
    NSInputStream *stream = request.HTTPBodyStream;
    if (!stream) return nil;
    NSMutableData *body = [NSMutableData data];
    uint8_t buffer[16384];
    [stream open];
    while (body.length < KeptBody) {
        NSInteger count = [stream read:buffer maxLength:sizeof buffer];
        if (count <= 0) break;
        [body appendBytes:buffer length:count];
    }
    [stream close];
    return body;
}

- (void)startLoading {
    self.thread = NSThread.currentThread;
    NSRunLoopMode mode = NSRunLoop.currentRunLoop.currentMode;
    self.modes = mode && ![mode isEqual:NSDefaultRunLoopMode] ? @[NSDefaultRunLoopMode, mode] : @[NSDefaultRunLoopMode];
    self.began = [NSDate date];
    self.macBegan = AttrappNetworkMacTime();
    // The rules may have changed since the session asked whether this request is the library's. Then it goes out.
    self.rule = RuleFor(self.request) ?: @{@"kind": @"slow"};
    NSString *kind = self.rule[@"kind"];
    double after = Number(self.rule[@"after"]);
    if ([kind isEqual:@"fail"]) {
        NSError *error = Failure(self.rule[@"error"], self.request.URL);
        // A timeout with no time of its own takes as long as the request allows, as a real one does.
        if (error.code == NSURLErrorTimedOut && !self.rule[@"after"]) after = self.request.timeoutInterval;
        [self later:after run:^{
            [self writeDown:nil body:nil error:error];
            [self.client URLProtocol:self didFailWithError:error];
        }];
    } else if ([kind isEqual:@"answer"] || [kind isEqual:@"play"]) {
        self.sent = [self bodyOf:self.request];
        [self later:after run:^{ [self give]; }];
    } else {
        [self later:after run:^{
            self.real = [AttrappCarrier.shared carry:self.request for:self];
            [self.real resume];
        }];
    }
}

- (void)stopLoading {
    self.stopped = YES;
    if (self.real) {
        [self.real cancel];
        [AttrappCarrier.shared drop:self.real];
    }
}

// An answer from the rule itself, or from its archive.
- (void)give {
    NSInteger status = 200;
    NSMutableDictionary<NSString *, NSString *> *fields = [NSMutableDictionary dictionary];
    NSData *body = nil;
    if ([self.rule[@"kind"] isEqual:@"play"]) {
        NSDictionary *entry = Opens(self.request) ? nil : [[AttrappArchive at:Text(self.rule[@"archive"])] next:KeyOf(self.request) body:self.sent
                                                                                                           turns:Text(self.rule[@"turns"])];
        NSDictionary *recorded = entry[@"response"];
        if (![recorded isKindOfClass:NSDictionary.class]) {     // not in the archive, or the archive is gone
            NSError *error = Failure([self.rule[@"others"] isEqual:@"offline"] ? @"offline" : @"lost", self.request.URL);
            [self writeDown:nil body:nil error:error];
            [self.client URLProtocol:self didFailWithError:error];
            return;
        }
        status = [recorded[@"status"] integerValue];
        for (NSDictionary *header in [recorded[@"headers"] isKindOfClass:NSArray.class] ? recorded[@"headers"] : @[])
            if ([header isKindOfClass:NSDictionary.class] && Text(header[@"name"]) && header[@"value"]) fields[header[@"name"]] = [header[@"value"] description];
        NSDictionary *content = [recorded[@"content"] isKindOfClass:NSDictionary.class] ? recorded[@"content"] : nil;
        NSString *text = [content[@"text"] isKindOfClass:NSString.class] ? content[@"text"] : nil;
        if (text) body = [content[@"encoding"] isEqual:@"base64"] ? [[NSData alloc] initWithBase64EncodedString:text options:0]
                                                                   : [text dataUsingEncoding:NSUTF8StringEncoding];
    } else {
        if ([self.rule[@"status"] isKindOfClass:NSNumber.class]) status = [self.rule[@"status"] integerValue];
        NSDictionary *given = [self.rule[@"headers"] isKindOfClass:NSDictionary.class] ? self.rule[@"headers"] : nil;
        for (NSString *name in given) fields[name] = [given[name] description];
        if (Text(self.rule[@"bodyFile"])) body = [NSData dataWithContentsOfFile:self.rule[@"bodyFile"]];
        else if (Text(self.rule[@"bodyBase64"])) body = [[NSData alloc] initWithBase64EncodedString:self.rule[@"bodyBase64"] options:0];
        else if ([self.rule[@"body"] isKindOfClass:NSString.class]) body = [self.rule[@"body"] dataUsingEncoding:NSUTF8StringEncoding];
    }
    body = body ?: [NSData data];
    // The body is handed over as the app reads it, decoded and whole, so what said how it travelled no longer holds.
    for (NSString *name in fields.allKeys)
        for (NSString *gone in @[@"content-encoding", @"transfer-encoding", @"content-length"])
            if ([name caseInsensitiveCompare:gone] == NSOrderedSame) [fields removeObjectForKey:name];
    fields[@"Content-Length"] = [NSString stringWithFormat:@"%lu", (unsigned long)body.length];
    NSHTTPURLResponse *response = [[NSHTTPURLResponse alloc] initWithURL:self.request.URL statusCode:status HTTPVersion:@"HTTP/1.1" headerFields:fields];
    NSString *location = nil;
    for (NSString *name in fields) if ([name caseInsensitiveCompare:@"Location"] == NSOrderedSame) location = fields[name];
    NSURL *target = location ? [NSURL URLWithString:location relativeToURL:self.request.URL].absoluteURL : nil;
    if (target && (status == 301 || status == 302 || status == 303 || status == 307 || status == 308)) {
        NSMutableURLRequest *next = [self.request mutableCopy];
        next.URL = target;
        BOOL posted = ![next.HTTPMethod isEqual:@"GET"] && ![next.HTTPMethod isEqual:@"HEAD"];
        if (posted && status != 307 && status != 308) {      // as a browser and URLSession do: the next request is a GET
            next.HTTPMethod = @"GET";
            next.HTTPBody = nil;
            next.HTTPBodyStream = nil;
        }
        [self writeDown:response body:body error:nil];
        [self redirected:response to:next];
        return;
    }
    [self.client URLProtocol:self didReceiveResponse:response cacheStoragePolicy:NSURLCacheStorageNotAllowed];
    [self hand:body];
    [self later:0 run:^{
        [self writeDown:response body:body error:nil];
        [self.client URLProtocolDidFinishLoading:self];
    }];
}

// What the real load of a slowed request comes to, in the order it comes.

- (void)redirected:(NSHTTPURLResponse *)response to:(NSURLRequest *)request {
    NSMutableURLRequest *next = [request mutableCopy];
    [NSURLProtocol removePropertyForKey:Own inRequest:next];
    [self later:0 run:^{
        [self.client URLProtocol:self wasRedirectedToRequest:next redirectResponse:response];
        // This load is over; the session begins another for where it was sent, as it does for its own protocols.
        [self.client URLProtocol:self didFailWithError:[NSError errorWithDomain:NSCocoaErrorDomain code:NSUserCancelledError userInfo:nil]];
    }];
}

- (void)challenged:(NSURLAuthenticationChallenge *)challenge answer:(void (^)(NSURLSessionAuthChallengeDisposition, NSURLCredential *))answer {
    AttrappChallenge *sender = [AttrappChallenge new];
    sender.answer = answer;
    NSURLAuthenticationChallenge *theirs = [[NSURLAuthenticationChallenge alloc] initWithAuthenticationChallenge:challenge sender:sender];
    dispatch_block_t ask = ^{
        [self.client URLProtocol:self didReceiveAuthenticationChallenge:theirs];
    };
    [self performSelector:@selector(run:) onThread:self.thread withObject:[ask copy] waitUntilDone:NO modes:self.modes];
}

- (void)answered:(NSHTTPURLResponse *)response {
    [self later:0 run:^{
        self.response = response;
        [self.client URLProtocol:self didReceiveResponse:response cacheStoragePolicy:NSURLCacheStorageNotAllowed];
    }];
}

- (void)got:(NSData *)data {
    [self hand:data];
}

- (void)ended:(NSError *)error {
    [self later:0 run:^{
        [self writeDown:self.response body:nil error:error];
        if (error) [self.client URLProtocol:self didFailWithError:error];
        else [self.client URLProtocolDidFinishLoading:self];
    }];
}

@end

static IMP ClassesOfAConfiguration;

// A session configuration's protocol classes, with the library's first while there are rules. A session asks its
// configuration for them for each task, and adds CFNetwork's own after them.
static NSArray *ProtocolClasses(id self, SEL _cmd) {
    NSArray *classes = ((NSArray *(*)(id, SEL))ClassesOfAConfiguration)(self, _cmd);
    if (!Rules().count) return classes;
    NSMutableArray *with = [NSMutableArray arrayWithObject:AttrappAnswers.class];
    for (id each in classes) if (each != AttrappAnswers.class) [with addObject:each];
    return with;
}

__attribute__((constructor)) static void TakeTheAnswers(void) {
    // The shared session and NSURLConnection ask the classes that are registered; every other session asks its
    // configuration (-[__NSURLSessionLocal _protocolClassesForTask:], which is called directly and cannot be replaced).
    [NSURLProtocol registerClass:AttrappAnswers.class];
    Method method = class_getInstanceMethod(NSURLSessionConfiguration.class, @selector(protocolClasses));
    if (method) {
        ClassesOfAConfiguration = method_getImplementation(method);
        method_setImplementation(method, (IMP)ProtocolClasses);
    }
    Say(@"in %@: rules in %@, %lu now%@", NSBundle.mainBundle.bundleIdentifier ?: NSProcessInfo.processInfo.processName, Folder(),
        (unsigned long)Rules().count, method ? @"" : @"; NSURLSessionConfiguration has no protocolClasses, so only the shared session asks the library");
}
