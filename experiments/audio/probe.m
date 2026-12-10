// A tool that listens to the microphone as an app does, for experiments/audio_device.py `probe` (TODO T49). Built for
// the iOS Simulator and run against the runtime as one ordinary process with no device, or in a device with
// `simctl spawn`, with attrapp's audio library in it.
//
//     probe engine SECONDS            AVAudioEngine with a tap on its input node: the level and the strongest frequency
//     probe recorder SECONDS FILE     AVAudioRecorder into FILE (linear PCM), read back with AVAudioFile and measured
//     probe queue SECONDS             an AudioQueue input queue, the C API under AVAudioRecorder
//     probe play SECONDS HZ           a one-second tone of HZ at -6 dB written to a file and played with AVAudioPlayer
//     probe playback SECONDS [CATEGORY]
//                                     the session's category Playback, as a music app has it, or Ambient or
//                                     SoloAmbient (`ambient`, `soloambient`), and a tone played with AVAudioPlayer
//                                     (523.25 Hz) and one with AVAudioEngine (784 Hz) at once; the session's output
//                                     volume each time it changes, as the app reads it and as key-value observing
//                                     tells it
//     probe all SECONDS FILE          the engine, the recorder and the queue in turn, then one line of stdin at a time:
//                                     `engine`, `recorder`, `queue`, `play HZ`, `interruption`, `route` or `bluetooth`,
//                                     each answered with one line, `interruption` with four: an AVAudioPlayer, an
//                                     AVAudioEngine, an AVAudioRecorder and an AVPlayer started, then what they say and
//                                     what the app was told once an interruption began (and what it was answered when
//                                     it asked for its session to be active again), once it ended, and once they
//                                     were started again; `route` and `bluetooth` with three: the route as the app
//                                     reads it, then once it was told of a change (with the route read in other
//                                     categories too), then once it was told of the next, each with what an AVPlayer
//                                     and an AVAudioPlayer that play throughout did
//     probe opened                    the route as a process opened with headphones in reads it at once and a second
//                                     later, and what it was told meanwhile
//     probe refused                   what a process is answered when it asks for its session to be active in
//                                     Playback, by both of AVAudioSession's ways, then in Playback mixed with others
//                                     and in Ambient
//     probe lookups                   only says whether the Mac's audio server can be reached from here
//
// It never listens without the library: a process in a device reaches the Mac's audio server, and a recording there is
// the Mac's own microphone, with the Mac's question on the Mac's screen where nobody has answered it. So the first thing
// it does is look for the library, and it stops if the library is not in it.
#import <AVFAudio/AVFAudio.h>
#import <AVFoundation/AVFoundation.h>
#import <AudioToolbox/AudioToolbox.h>
#import <Foundation/Foundation.h>
#include <dlfcn.h>
#include <mach/mach.h>

// The iOS SDK has no servers/bootstrap.h.
extern mach_port_t bootstrap_port;
extern kern_return_t bootstrap_look_up(mach_port_t bootstrap, const char *service, mach_port_t *port);

static void Say(NSDictionary *what) {
    NSData *data = [NSJSONSerialization dataWithJSONObject:what options:NSJSONWritingSortedKeys error:nil];
    printf("%s\n", [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding].UTF8String);
    fflush(stdout);
}

// The strongest frequency of a stretch of samples and its level. Goertzel's sum for every bin of the stretch, with a
// Hann window, and a parabola through the strongest bin and its neighbours.
// The first quarter second of a longer stretch is left out: what was heard before a change can be in it, since the
// library reads a change within 43 ms, and so can the start of the input.
static NSDictionary *Measure(const float *samples, NSUInteger count, double rate) {
    NSUInteger skipped = count >= 2 * (NSUInteger)(rate / 4) ? (NSUInteger)(rate / 4) : 0;
    samples += skipped, count -= skipped;
    if (count < 2048) return @{@"frames": @(count)};
    double sum = 0, peak = 0;
    for (NSUInteger i = 0; i < count; i++) {
        sum += (double)samples[i] * samples[i];
        peak = MAX(peak, fabs(samples[i]));
    }
    double rms = sqrt(sum / count);
    NSUInteger size = 8192;
    while (size > count) size /= 2;
    const float *from = samples + (count - size) / 2;
    double *power = calloc(size / 2, sizeof(double));
    NSUInteger best = 1;
    for (NSUInteger bin = 1; bin < size / 2; bin++) {
        double coefficient = 2 * cos(2 * M_PI * bin / size), earlier = 0, earliest = 0;
        for (NSUInteger i = 0; i < size; i++) {
            double window = 0.5 - 0.5 * cos(2 * M_PI * i / (size - 1));
            double now = from[i] * window + coefficient * earlier - earliest;
            earliest = earlier;
            earlier = now;
        }
        power[bin] = earlier * earlier + earliest * earliest - coefficient * earlier * earliest;
        if (power[bin] > power[best]) best = bin;
    }
    double frequency = 0;
    if (best > 1 && best < size / 2 - 1 && power[best] > 0) {
        double left = log(power[best - 1] + 1e-30), middle = log(power[best] + 1e-30), right = log(power[best + 1] + 1e-30);
        double shift = 0.5 * (left - right) / (left - 2 * middle + right);
        frequency = (best + shift) * rate / size;
    }
    // How much of the stretch's power is in the strongest bin and its two neighbours: near 1 for a tone, small for noise.
    double all = 0, near = 0;
    for (NSUInteger bin = 1; bin < size / 2; bin++) {
        all += power[bin];
        if (bin + 2 >= best && bin <= best + 2) near += power[bin];
    }
    free(power);
    return @{@"frames": @(count), @"rate": @(rate), @"rms": @(rms), @"peak": @(peak),
             @"level": @(rms > 0 ? round(200 * log10(rms)) / 10 : -200), @"frequency": @(rms > 1e-5 ? round(frequency * 10) / 10 : 0),
             @"tonal": @(all > 0 ? round(100 * near / all) / 100 : 0)};
}

static BOOL Reaches(const char *service) {
    mach_port_t port = MACH_PORT_NULL;
    kern_return_t result = bootstrap_look_up(bootstrap_port, service, &port);
    if (result == KERN_SUCCESS && port != MACH_PORT_NULL) mach_port_deallocate(mach_task_self(), port);
    return result == KERN_SUCCESS;
}

static NSDictionary *Session(NSString *wanted) {
    NSError *error = nil;
    AVAudioSession *session = AVAudioSession.sharedInstance;
    BOOL category = [session setCategory:wanted error:&error];
    NSString *said = error.localizedDescription ?: @"";
    BOOL active = [session setActive:YES error:&error];
    return @{@"category": @(category), @"active": @(active), @"error": error.localizedDescription ?: said,
             @"inputAvailable": @(session.isInputAvailable), @"sampleRate": @(session.sampleRate),
             @"inputChannels": @(session.inputNumberOfChannels), @"permission": @(AVAudioApplication.sharedInstance.recordPermission),
             @"inputs": [session.currentRoute.inputs valueForKey:@"portName"] ?: @[],
             @"outputs": [session.currentRoute.outputs valueForKey:@"portName"] ?: @[]};
}

static NSDictionary *Engine(double seconds) {
    AVAudioEngine *engine = [AVAudioEngine new];
    AVAudioInputNode *input = engine.inputNode;
    AVAudioFormat *format = [input inputFormatForBus:0];
    if (format.channelCount == 0 || format.sampleRate == 0)
        return @{@"error": @"the input node has no format", @"format": format.description ?: @""};
    NSMutableData *heard = [NSMutableData data];
    __block NSUInteger buffers = 0;
    [input installTapOnBus:0 bufferSize:4096 format:format block:^(AVAudioPCMBuffer *buffer, AVAudioTime *when) {
        @synchronized (heard) {
            buffers++;
            if (buffer.floatChannelData) [heard appendBytes:buffer.floatChannelData[0] length:buffer.frameLength * sizeof(float)];
        }
    }];
    NSError *error = nil;
    if (![engine startAndReturnError:&error]) return @{@"error": error.description ?: @"the engine did not start", @"format": format.description};
    [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:seconds]];
    [engine stop];
    [input removeTapOnBus:0];
    @synchronized (heard) {
        NSMutableDictionary *said = [Measure(heard.bytes, heard.length / sizeof(float), format.sampleRate) mutableCopy];
        said[@"buffers"] = @(buffers);
        said[@"format"] = format.description;
        return said;
    }
}

static NSDictionary *Recorder(double seconds, NSString *path) {
    NSURL *file = [NSURL fileURLWithPath:path];
    NSError *error = nil;
    NSDictionary *settings = @{AVFormatIDKey: @(kAudioFormatLinearPCM), AVSampleRateKey: @44100, AVNumberOfChannelsKey: @1,
                               AVLinearPCMBitDepthKey: @16, AVLinearPCMIsFloatKey: @NO, AVLinearPCMIsBigEndianKey: @NO};
    AVAudioRecorder *recorder = [[AVAudioRecorder alloc] initWithURL:file settings:settings error:&error];
    if (!recorder) return @{@"error": error.description ?: @"no recorder"};
    if (![recorder record]) return @{@"error": @"the recorder did not start"};
    [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:seconds]];
    NSTimeInterval recorded = recorder.currentTime;
    [recorder stop];
    AVAudioFile *written = [[AVAudioFile alloc] initForReading:file error:&error];
    if (!written) return @{@"error": error.description ?: @"the file cannot be read", @"recorded": @(recorded)};
    AVAudioPCMBuffer *buffer = [[AVAudioPCMBuffer alloc] initWithPCMFormat:written.processingFormat frameCapacity:(AVAudioFrameCount)written.length];
    if (![written readIntoBuffer:buffer error:&error]) return @{@"error": error.description ?: @"the file cannot be read"};
    NSMutableDictionary *said = [Measure(buffer.floatChannelData[0], buffer.frameLength, written.processingFormat.sampleRate) mutableCopy];
    said[@"recorded"] = @(recorded);
    said[@"file"] = @{@"frames": @(written.length), @"format": written.fileFormat.description};
    return said;
}

static NSMutableData *Queued;

static void QueueHeard(void *user, AudioQueueRef queue, AudioQueueBufferRef buffer, const AudioTimeStamp *when, UInt32 packets,
                       const AudioStreamPacketDescription *descriptions) {
    @synchronized (Queued) {
        [Queued appendBytes:buffer->mAudioData length:buffer->mAudioDataByteSize];
    }
    AudioQueueEnqueueBuffer(queue, buffer, 0, NULL);
}

static NSDictionary *Queue(double seconds) {
    AudioStreamBasicDescription format = {.mSampleRate = 44100, .mFormatID = kAudioFormatLinearPCM,
                                          .mFormatFlags = kAudioFormatFlagIsFloat | kAudioFormatFlagIsPacked, .mBytesPerPacket = 4,
                                          .mFramesPerPacket = 1, .mBytesPerFrame = 4, .mChannelsPerFrame = 1, .mBitsPerChannel = 32};
    Queued = [NSMutableData data];
    AudioQueueRef queue = NULL;
    OSStatus status = AudioQueueNewInput(&format, QueueHeard, NULL, NULL, NULL, 0, &queue);
    if (status) return @{@"error": [NSString stringWithFormat:@"AudioQueueNewInput %d", (int)status]};
    for (int i = 0; i < 3; i++) {
        AudioQueueBufferRef buffer = NULL;
        AudioQueueAllocateBuffer(queue, 4096 * 4, &buffer);
        AudioQueueEnqueueBuffer(queue, buffer, 0, NULL);
    }
    status = AudioQueueStart(queue, NULL);
    if (status) return @{@"error": [NSString stringWithFormat:@"AudioQueueStart %d", (int)status]};
    [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:seconds]];
    AudioQueueStop(queue, true);
    AudioQueueDispose(queue, true);
    @synchronized (Queued) {
        return Measure(Queued.bytes, Queued.length / sizeof(float), format.mSampleRate);
    }
}

// A second of a tone at -6 dB written as a WAV file and played with AVAudioPlayer, as an app plays a sound.
static NSDictionary *Play(double seconds, double frequency) {
    NSString *path = [NSTemporaryDirectory() stringByAppendingPathComponent:[NSString stringWithFormat:@"probe-tone-%d.wav", getpid()]];
    AVAudioFormat *format = [[AVAudioFormat alloc] initWithCommonFormat:AVAudioPCMFormatFloat32 sampleRate:44100 channels:1 interleaved:NO];
    AVAudioPCMBuffer *buffer = [[AVAudioPCMBuffer alloc] initWithPCMFormat:format frameCapacity:44100];
    buffer.frameLength = 44100;
    for (AVAudioFrameCount i = 0; i < 44100; i++) buffer.floatChannelData[0][i] = (float)(0.5 * sin(2 * M_PI * frequency * i / 44100));
    NSError *error = nil;
    NSDictionary *settings = @{AVFormatIDKey: @(kAudioFormatLinearPCM), AVSampleRateKey: @44100, AVNumberOfChannelsKey: @1,
                               AVLinearPCMBitDepthKey: @16, AVLinearPCMIsFloatKey: @NO, AVLinearPCMIsBigEndianKey: @NO};
    AVAudioFile *file = [[AVAudioFile alloc] initForWriting:[NSURL fileURLWithPath:path] settings:settings error:&error];
    if (!file || ![file writeFromBuffer:buffer error:&error]) return @{@"error": error.description ?: @"the tone was not written"};
    file = nil;                         // closed
    AVAudioPlayer *player = [[AVAudioPlayer alloc] initWithContentsOfURL:[NSURL fileURLWithPath:path] error:&error];
    if (!player) return @{@"error": error.description ?: @"no player"};
    BOOL playing = [player play];
    [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:seconds]];
    NSDictionary *said = @{@"playing": @(playing), @"duration": @(player.duration), @"stillPlaying": @(player.isPlaying), @"frequency": @(frequency)};
    [player stop];
    [NSFileManager.defaultManager removeItemAtPath:path error:nil];
    return said;
}

// A tone of a second, written as a file that loops, for the players below.
static NSURL *ToneFile(double frequency) {
    NSString *path = [NSTemporaryDirectory() stringByAppendingPathComponent:[NSString stringWithFormat:@"probe-loop-%g-%d.caf", frequency, getpid()]];
    AVAudioFormat *format = [[AVAudioFormat alloc] initStandardFormatWithSampleRate:48000 channels:1];
    AVAudioPCMBuffer *buffer = [[AVAudioPCMBuffer alloc] initWithPCMFormat:format frameCapacity:48000];
    buffer.frameLength = 48000;
    for (AVAudioFrameCount i = 0; i < 48000; i++) buffer.floatChannelData[0][i] = (float)(0.25 * sin(2 * M_PI * frequency * i / 48000));
    NSError *error = nil;
    AVAudioFile *file = [[AVAudioFile alloc] initForWriting:[NSURL fileURLWithPath:path] settings:format.settings error:&error];
    if (![file writeFromBuffer:buffer error:&error]) return nil;
    return [NSURL fileURLWithPath:path];
}

static AVAudioPlayerNode *EngineTone(AVAudioEngine *engine, double frequency) {
    AVAudioFormat *format = [[AVAudioFormat alloc] initStandardFormatWithSampleRate:48000 channels:1];
    AVAudioPCMBuffer *buffer = [[AVAudioPCMBuffer alloc] initWithPCMFormat:format frameCapacity:48000];
    buffer.frameLength = 48000;
    for (AVAudioFrameCount i = 0; i < 48000; i++) buffer.floatChannelData[0][i] = (float)(0.25 * sin(2 * M_PI * frequency * i / 48000));
    AVAudioPlayerNode *node = [AVAudioPlayerNode new];
    [engine attachNode:node];
    [engine connect:node to:engine.mainMixerNode format:format];
    [node scheduleBuffer:buffer atTime:nil options:AVAudioPlayerNodeBufferLoops completionHandler:nil];
    return node;
}

// The session's category Playback, and two tones at once: an app that only plays.
// What key-value observing of the session's outputVolume tells, as an app that shows the volume observes it.
@interface VolumeWatcher : NSObject
@property NSMutableArray *told;
@property NSDate *began;
@end

@implementation VolumeWatcher
- (void)observeValueForKeyPath:(NSString *)keyPath ofObject:(id)object change:(NSDictionary *)change context:(void *)context {
    @synchronized (self) {
        [self.told addObject:@[@(round(-self.began.timeIntervalSinceNow * 100) / 100), @(round([change[NSKeyValueChangeOldKey] floatValue] * 100) / 100),
                               @(round([change[NSKeyValueChangeNewKey] floatValue] * 100) / 100), @(NSThread.isMainThread)]];
    }
}
@end

static NSDictionary *Playback(double seconds) {
    NSError *error = nil;
    AVAudioPlayer *player = [[AVAudioPlayer alloc] initWithContentsOfURL:ToneFile(523.25) error:&error];
    player.numberOfLoops = -1;
    BOOL playing = [player play];
    AVAudioEngine *engine = [AVAudioEngine new];
    AVAudioPlayerNode *node = EngineTone(engine, 784);
    BOOL started = [engine startAndReturnError:&error];
    [node play];
    // The volume as the app reads it: the runtime's session tells nothing when it changes (measured), so it is read.
    NSMutableArray *volumes = [NSMutableArray array];
    float last = -1;
    NSDate *began = [NSDate date], *end = [NSDate dateWithTimeIntervalSinceNow:seconds];
    VolumeWatcher *watcher = [VolumeWatcher new];
    watcher.told = [NSMutableArray array];
    watcher.began = began;
    [AVAudioSession.sharedInstance addObserver:watcher forKeyPath:@"outputVolume" options:NSKeyValueObservingOptionOld | NSKeyValueObservingOptionNew
                                       context:NULL];
    while (end.timeIntervalSinceNow > 0) {
        float now = AVAudioSession.sharedInstance.outputVolume;
        if (now != last) [volumes addObject:@[@(round(-began.timeIntervalSinceNow * 100) / 100), @(round(now * 100) / 100)]];
        last = now;
        [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.05]];
    }
    [AVAudioSession.sharedInstance removeObserver:watcher forKeyPath:@"outputVolume"];
    NSArray *told;
    @synchronized (watcher) {
        told = [watcher.told copy];
    }
    NSDictionary *said = @{@"playerPlays": @(playing && player.isPlaying), @"engineRuns": @(started && engine.isRunning), @"error": error.description ?: @"",
                           @"volumes": volumes, @"volumeTold": told};
    [player stop];
    [engine stop];
    return said;
}

// An interruption: what an AVAudioPlayer, an AVAudioEngine, an AVAudioRecorder and an AVPlayer say, and what the app is
// told. The delegates' interruption methods are deprecated, and still called. The AVPlayer plays a tone of 1046.5 Hz
// round and round, as AVPlayerLooper plays a file.
@interface Told : NSObject <AVAudioPlayerDelegate, AVAudioRecorderDelegate>
@property NSMutableArray *lines;
@end

@implementation Told
- (void)note:(NSString *)line {
    @synchronized (self) {
        [self.lines addObject:line];
    }
}
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-implementations"
- (void)audioPlayerBeginInterruption:(AVAudioPlayer *)player { [self note:@"player's delegate: began"]; }
- (void)audioPlayerEndInterruption:(AVAudioPlayer *)player withOptions:(NSUInteger)flags {
    [self note:[NSString stringWithFormat:@"player's delegate: ended, options %lu", (unsigned long)flags]];
}
- (void)audioRecorderBeginInterruption:(AVAudioRecorder *)recorder { [self note:@"recorder's delegate: began"]; }
- (void)audioRecorderEndInterruption:(AVAudioRecorder *)recorder withOptions:(NSUInteger)flags {
    [self note:[NSString stringWithFormat:@"recorder's delegate: ended, options %lu", (unsigned long)flags]];
}
#pragma clang diagnostic pop
@end

// What a process was answered when it asked for its session to be active.
static NSDictionary *Answered(BOOL activated, NSError *error, AVAudioSession *session) {
    return @{@"activated": @(activated), @"domain": error.domain ?: @"", @"code": @(error.code), @"description": error.localizedDescription ?: @"",
             @"active": @([[session valueForKey:@"active"] boolValue])};
}

static NSDictionary *Interruption(NSString *recording) {
    AVAudioSession *session = AVAudioSession.sharedInstance;
    Told *told = [Told new];
    told.lines = [NSMutableArray array];
    __block int begun = 0, ended = 0;
    NSMutableArray *observers = [NSMutableArray array];
    [observers addObject:[NSNotificationCenter.defaultCenter addObserverForName:AVAudioSessionInterruptionNotification object:nil queue:nil
                                                                     usingBlock:^(NSNotification *note) {
        NSUInteger type = [note.userInfo[AVAudioSessionInterruptionTypeKey] unsignedIntegerValue];
        [told note:[NSString stringWithFormat:@"interruption %@, reason %@, options %@, on the main thread %d, from the session %d, the session active %d",
                    type == AVAudioSessionInterruptionTypeBegan ? @"began" : @"ended", note.userInfo[AVAudioSessionInterruptionReasonKey] ?: @"none",
                    note.userInfo[AVAudioSessionInterruptionOptionKey] ?: @"none", NSThread.isMainThread, note.object == session,
                    [[session valueForKey:@"active"] boolValue]]];
        if (type == AVAudioSessionInterruptionTypeBegan) begun++;
        else ended++;
    }]];
    if (@available(iOS 27.0, *)) {
        [observers addObject:[NSNotificationCenter.defaultCenter addObserverForName:AVAudioSessionDidBecomeInactiveNotification object:nil queue:nil
                                                                         usingBlock:^(NSNotification *note) {
            AVAudioSessionDeactivationContext *context = note.userInfo[AVAudioSessionDeactivationContextKey];
            [told note:[NSString stringWithFormat:@"became inactive, source %ld, reason %@", (long)context.source,
                        context.interruptionContext ? @(context.interruptionContext.reason) : @"none"]];
        }]];
        [observers addObject:[NSNotificationCenter.defaultCenter addObserverForName:AVAudioSessionResumptionRecommendationNotification object:nil queue:nil
                                                                         usingBlock:^(NSNotification *note) {
            AVAudioSessionResumptionContext *context = note.userInfo[AVAudioSessionResumptionContextKey];
            [told note:[NSString stringWithFormat:@"resumption recommended %ld", (long)context.recommendation]];
        }]];
    }
    NSError *error = nil;
    AVAudioPlayer *player = [[AVAudioPlayer alloc] initWithContentsOfURL:ToneFile(523.25) error:&error];
    player.delegate = told;
    player.numberOfLoops = -1;
    AVAudioEngine *engine = [AVAudioEngine new];
    AVAudioPlayerNode *node = EngineTone(engine, 784);
    NSDictionary *settings = @{AVFormatIDKey: @(kAudioFormatLinearPCM), AVSampleRateKey: @44100, AVNumberOfChannelsKey: @1};
    AVAudioRecorder *recorder = [[AVAudioRecorder alloc] initWithURL:[NSURL fileURLWithPath:recording] settings:settings error:&error];
    recorder.delegate = told;
    AVQueuePlayer *movie = [AVQueuePlayer new];
    AVPlayerLooper *looper = [AVPlayerLooper playerLooperWithPlayer:movie templateItem:[AVPlayerItem playerItemWithURL:ToneFile(1046.5)]];
    [observers addObject:[NSNotificationCenter.defaultCenter addObserverForName:AVPlayerRateDidChangeNotification object:movie queue:nil
                                                                     usingBlock:^(NSNotification *note) {
        NSString *why = [note.userInfo[AVPlayerRateDidChangeReasonKey] stringByReplacingOccurrencesOfString:@"AVPlayerRateDidChangeReason" withString:@""];
        [told note:[NSString stringWithFormat:@"AVPlayer's rate %.1f, reason %@", movie.rate, why ?: @"none"]];
    }]];
    NSDictionary *(^state)(void) = ^NSDictionary * {
        NSArray *lines;
        @synchronized (told) {
            lines = [told.lines copy];
            [told.lines removeAllObjects];
        }
        return @{@"playerPlays": @(player.isPlaying), @"engineRuns": @(engine.isRunning), @"recorderRecords": @(recorder.isRecording),
                 @"sessionActive": @([[session valueForKey:@"active"] boolValue]), @"told": lines, @"avPlayerRate": @(movie.rate),
                 @"avPlayerStatus": @(movie.timeControlStatus)};
    };
    void (^start)(void) = ^{
        NSError *failed = nil;
        [session setActive:YES error:&failed];
        [player play];
        if (!engine.isRunning) [engine startAndReturnError:&failed];
        [node play];
        [recorder record];
        [movie play];
    };
    void (^until)(int *, double) = ^(int *count, double limit) {
        NSDate *end = [NSDate dateWithTimeIntervalSinceNow:limit];
        while (!*count && end.timeIntervalSinceNow > 0) [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.05]];
        [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.5]];
    };
    start();
    [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.5]];
    NSDate *playing = [NSDate dateWithTimeIntervalSinceNow:15];
    while (movie.timeControlStatus != AVPlayerTimeControlStatusPlaying && playing.timeIntervalSinceNow > 0)
        [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.05]];
    Say(@{@"interruption": @{@"ready": state()}});
    until(&begun, 15);
    NSDictionary *began = state();
    NSError *refused = nil;
    BOOL again = [session setActive:YES error:&refused];
    Say(@{@"interruption": @{@"began": began, @"askedAgain": Answered(again, refused, session)}});
    until(&ended, 15);
    Say(@{@"interruption": @{@"ended": state()}});
    start();
    [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:1.0]];
    NSDictionary *resumed = state();
    [player stop];
    [engine stop];
    [recorder stop];
    [looper disableLooping];
    [movie pause];
    for (id observer in observers) [NSNotificationCenter.defaultCenter removeObserver:observer];
    return @{@"resumed": resumed};
}

// The route: what the app reads of it, and what it is told when it changes, as headphones go in and out: wired ones in
// the app's own category, Bluetooth ones in Playback, then read in the categories, modes and options that decide on a
// phone whether they are used, and how. Meanwhile an AVPlayer plays a tone of 659.25 Hz round and round and an
// AVAudioPlayer one of 392 Hz, and each line says whether they still play, and the AVPlayer's rate changes with their
// reasons: a phone's server pauses an AVPlayer when the headphones go, not an AVAudioPlayer.
static NSArray *Described(NSArray *ports) {
    NSMutableArray *described = [NSMutableArray array];
    for (AVAudioSessionPortDescription *port in ports) [described addObject:@[port.portType, port.portName, port.UID]];
    return described;
}

static NSDictionary *Ports(AVAudioSessionRouteDescription *route) {
    return @{@"outputs": Described(route.outputs), @"inputs": Described(route.inputs)};
}

static NSDictionary *Routes(BOOL bluetooth) {
    AVAudioSession *session = AVAudioSession.sharedInstance;
    NSString *category = session.category, *mode = session.mode;
    AVAudioSessionCategoryOptions options = session.categoryOptions;
    if (bluetooth) [session setCategory:AVAudioSessionCategoryPlayback error:nil];
    AVQueuePlayer *movie = [AVQueuePlayer new];
    AVPlayerLooper *looper = [AVPlayerLooper playerLooperWithPlayer:movie templateItem:[AVPlayerItem playerItemWithURL:ToneFile(659.25)]];
    AVAudioPlayer *player = [[AVAudioPlayer alloc] initWithContentsOfURL:ToneFile(392) error:nil];
    player.numberOfLoops = -1;
    NSMutableArray *rates = [NSMutableArray array];
    id rated = [NSNotificationCenter.defaultCenter addObserverForName:AVPlayerRateDidChangeNotification object:movie queue:nil
                                                           usingBlock:^(NSNotification *note) {
        NSString *why = [note.userInfo[AVPlayerRateDidChangeReasonKey] stringByReplacingOccurrencesOfString:@"AVPlayerRateDidChangeReason" withString:@""];
        @synchronized (rates) {
            [rates addObject:@{@"rate": @(movie.rate), @"reason": why ?: @"none"}];
        }
    }];
    [session setActive:YES error:nil];
    [player play];
    [movie play];
    NSDate *playing = [NSDate dateWithTimeIntervalSinceNow:15];
    while (movie.timeControlStatus != AVPlayerTimeControlStatusPlaying && playing.timeIntervalSinceNow > 0)
        [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.05]];
    @synchronized (rates) {
        [rates removeAllObjects];                    // the start's own
    }
    NSMutableArray *told = [NSMutableArray array];
    __block int changes = 0;
    id observer = [NSNotificationCenter.defaultCenter addObserverForName:AVAudioSessionRouteChangeNotification object:nil queue:nil
                                                              usingBlock:^(NSNotification *note) {
        NSDictionary *line = @{@"reason": note.userInfo[AVAudioSessionRouteChangeReasonKey] ?: @(-1), @"onTheMainThread": @(NSThread.isMainThread),
                               @"fromTheSession": @(note.object == session), @"before": Ports(note.userInfo[AVAudioSessionRouteChangePreviousRouteKey])};
        @synchronized (told) {
            [told addObject:line];
            changes++;
        }
    }];
    NSDictionary *(^state)(void) = ^NSDictionary * {
        NSArray *lines, *changed;
        @synchronized (told) {
            lines = [told copy];
            [told removeAllObjects];
        }
        @synchronized (rates) {
            changed = [rates copy];
            [rates removeAllObjects];
        }
        return @{@"route": Ports(session.currentRoute), @"available": Described(session.availableInputs), @"told": lines,
                 @"avPlayer": @{@"rate": @(movie.rate), @"status": @(movie.timeControlStatus), @"told": changed},
                 @"audioPlayerPlays": @(player.isPlaying)};
    };
    void (^until)(int) = ^(int count) {
        NSDate *end = [NSDate dateWithTimeIntervalSinceNow:15];
        int seen = 0;
        while (end.timeIntervalSinceNow > 0) {
            @synchronized (told) {
                seen = changes;
            }
            if (seen >= count) break;
            [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.05]];
        }
        [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.3]];
    };
    NSString *round = bluetooth ? @"bluetooth" : @"route";
    Say(@{round: @{@"ready": state()}});
    until(1);
    NSDictionary *plugged = state();
    NSString *PlayAndRecord = AVAudioSessionCategoryPlayAndRecord, *Default = AVAudioSessionModeDefault;
    NSArray *cases = @[@[@"Playback", AVAudioSessionCategoryPlayback, Default, @0]];
    if (bluetooth)
        cases = [cases arrayByAddingObjectsFromArray:@[
            @[@"Ambient", AVAudioSessionCategoryAmbient, Default, @0], @[@"PlayAndRecord", PlayAndRecord, Default, @0],
            @[@"PlayAndRecord A2DP", PlayAndRecord, Default, @(AVAudioSessionCategoryOptionAllowBluetoothA2DP)],
            @[@"PlayAndRecord HFP", PlayAndRecord, Default, @(AVAudioSessionCategoryOptionAllowBluetoothHFP)],
            @[@"PlayAndRecord HFP A2DP", PlayAndRecord, Default,
              @(AVAudioSessionCategoryOptionAllowBluetoothHFP | AVAudioSessionCategoryOptionAllowBluetoothA2DP)],
            @[@"PlayAndRecord VoiceChat", PlayAndRecord, AVAudioSessionModeVoiceChat, @0],
            @[@"Record HFP", AVAudioSessionCategoryRecord, Default, @(AVAudioSessionCategoryOptionAllowBluetoothHFP)],
            @[@"Record", AVAudioSessionCategoryRecord, Default, @0]]];
    NSMutableDictionary *read = [NSMutableDictionary dictionary];
    for (NSArray *each in cases) {
        [session setCategory:each[1] mode:each[2] options:[each[3] unsignedIntegerValue] error:nil];
        read[each[0]] = @{@"route": Ports(session.currentRoute), @"available": Described(session.availableInputs)};
    }
    if (bluetooth) [session setCategory:AVAudioSessionCategoryPlayback mode:Default options:0 error:nil];
    else [session setCategory:category mode:mode options:options error:nil];
    Say(@{round: @{@"in": plugged, @"read": read, @"toldMeanwhile": state()[@"told"]}});
    until(2);
    NSDictionary *unplugged = state();
    [player stop];
    [looper disableLooping];
    [movie pause];
    [NSNotificationCenter.defaultCenter removeObserver:rated];
    [session setCategory:category mode:mode options:options error:nil];
    [NSNotificationCenter.defaultCenter removeObserver:observer];
    return @{@"out": unplugged};
}

// A process opened with headphones already in: its route as it asks at once, with its session active, and a second
// later, and what it was told meanwhile, which on a phone is nothing.
static NSDictionary *Opened(void) {
    AVAudioSession *session = AVAudioSession.sharedInstance;
    NSMutableArray *told = [NSMutableArray array];
    id observer = [NSNotificationCenter.defaultCenter addObserverForName:AVAudioSessionRouteChangeNotification object:nil queue:nil
                                                              usingBlock:^(NSNotification *note) {
        @synchronized (told) {
            [told addObject:@{@"reason": note.userInfo[AVAudioSessionRouteChangeReasonKey] ?: @(-1),
                              @"before": Ports(note.userInfo[AVAudioSessionRouteChangePreviousRouteKey])}];
        }
    }];
    [session setCategory:AVAudioSessionCategoryPlayback error:nil];
    [session setActive:YES error:nil];
    NSDictionary *atOnce = Ports(session.currentRoute);
    [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:1.0]];
    NSDictionary *later = Ports(session.currentRoute);
    [NSNotificationCenter.defaultCenter removeObserver:observer];
    NSArray *lines;
    @synchronized (told) {
        lines = [told copy];
    }
    return @{@"atOnce": atOnce, @"later": later, @"told": lines};
}

// A process asks for its session to be active, as an app opened during a call does: in Playback, which does not mix
// with others, with -setActive:error: and with -setActive:withOptions:error:, then in Playback mixed with others and in
// Ambient, which mix, each made inactive again after.
static NSDictionary *Refusal(void) {
    AVAudioSession *session = AVAudioSession.sharedInstance;
    NSMutableDictionary *asked = [NSMutableDictionary dictionary];
    NSError *error = nil;
    [session setCategory:AVAudioSessionCategoryPlayback error:nil];
    BOOL activated = [session setActive:YES error:&error];
    asked[@"playback"] = Answered(activated, error, session);
    [session setActive:NO error:nil];
    error = nil;
    activated = [session setActive:YES withOptions:0 error:&error];
    asked[@"playbackWithOptions"] = Answered(activated, error, session);
    [session setActive:NO error:nil];
    error = nil;
    [session setCategory:AVAudioSessionCategoryPlayback withOptions:AVAudioSessionCategoryOptionMixWithOthers error:nil];
    activated = [session setActive:YES error:&error];
    asked[@"playbackMixed"] = Answered(activated, error, session);
    [session setActive:NO error:nil];
    error = nil;
    [session setCategory:AVAudioSessionCategoryAmbient error:nil];
    activated = [session setActive:YES error:&error];
    asked[@"ambient"] = Answered(activated, error, session);
    [session setActive:NO error:nil];
    return asked;
}

int main(int argc, char **argv) {
    @autoreleasepool {
        NSString *action = argc > 1 ? @(argv[1]) : @"";
        double seconds = argc > 2 ? atof(argv[2]) : 1.5;
        BOOL library = dlsym(RTLD_DEFAULT, "AttrappAudioMicrophone") != NULL;
        NSDictionary *reached = @{@"com.apple.audio.audiohald": @(Reaches("com.apple.audio.audiohald")),
                                  @"com.apple.audio.coreaudiod": @(Reaches("com.apple.audio.coreaudiod")),
                                  @"com.apple.tccd": @(Reaches("com.apple.tccd"))};
        Say(@{@"library": @(library), @"reaches": reached});
        if ([action isEqualToString:@"lookups"]) return 0;
        if ([action isEqualToString:@"opened"]) {
            Say(@{@"opened": Opened()});
            return 0;
        }
        if ([action isEqualToString:@"refused"]) {
            Say(@{@"refused": Refusal()});
            return 0;
        }
        if (!library) {
            Say(@{@"stopped": @"attrapp's audio library is not in this process: listening would be the Mac's own microphone"});
            return 2;
        }
        if ([action isEqualToString:@"playback"]) {
            NSString *category = @{@"ambient": AVAudioSessionCategoryAmbient,
                                   @"soloambient": AVAudioSessionCategorySoloAmbient}[argc > 3 ? @(argv[3]) : @""] ?: AVAudioSessionCategoryPlayback;
            Say(@{@"session": Session(category)});
            Say(@{@"playback": Playback(seconds)});
            return 0;
        }
        Say(@{@"session": Session(AVAudioSessionCategoryPlayAndRecord)});
        if ([action isEqualToString:@"engine"]) {
            Say(@{@"engine": Engine(seconds)});
        } else if ([action isEqualToString:@"recorder"] && argc > 3) {
            Say(@{@"recorder": Recorder(seconds, @(argv[3]))});
        } else if ([action isEqualToString:@"queue"]) {
            Say(@{@"queue": Queue(seconds)});
        } else if ([action isEqualToString:@"play"] && argc > 3) {
            Say(@{@"play": Play(seconds, atof(argv[3]))});
        } else if ([action isEqualToString:@"all"] && argc > 3) {
            // One process for all three, then whatever stdin asks for: what the microphone hears may be changed
            // between the lines, and while one listens.
            Say(@{@"engine": Engine(seconds)});
            Say(@{@"recorder": Recorder(seconds, @(argv[3]))});
            Say(@{@"queue": Queue(seconds)});
            char line[128];
            while (fgets(line, sizeof line, stdin)) {
                NSArray<NSString *> *words = [[@(line) stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet]
                    componentsSeparatedByString:@" "];
                double asked = words.count > 1 && ![words[0] isEqualToString:@"play"] ? words[1].doubleValue : seconds;
                if ([words[0] isEqualToString:@"recorder"]) Say(@{@"recorder": Recorder(asked, @(argv[3]))});
                else if ([words[0] isEqualToString:@"queue"]) Say(@{@"queue": Queue(asked)});
                else if ([words[0] isEqualToString:@"play"]) Say(@{@"play": Play(2.0, words.count > 1 ? words[1].doubleValue : 660)});
                else if ([words[0] isEqualToString:@"interruption"]) Say(@{@"interruption": Interruption(@(argv[3]))});
                else if ([words[0] isEqualToString:@"route"]) Say(@{@"route": Routes(NO)});
                else if ([words[0] isEqualToString:@"bluetooth"]) Say(@{@"bluetooth": Routes(YES)});
                else Say(@{@"engine": Engine(asked)});
            }
        } else {
            fprintf(stderr, "probe engine SECONDS | recorder SECONDS FILE | queue SECONDS | play SECONDS HZ | playback SECONDS [CATEGORY] | "
                            "all SECONDS FILE | opened | lookups\n");
            return 64;
        }
    }
    return 0;
}
