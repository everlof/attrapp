// A tool that listens to the microphone as an app does, for experiments/audio_device.py `probe` (TODO T49). Built for
// the iOS Simulator and run against the runtime as one ordinary process with no device, or in a device with
// `simctl spawn`, with attrapp's audio library in it.
//
//     probe engine SECONDS            AVAudioEngine with a tap on its input node: the level and the strongest frequency
//     probe recorder SECONDS FILE     AVAudioRecorder into FILE (linear PCM), read back with AVAudioFile and measured
//     probe queue SECONDS             an AudioQueue input queue, the C API under AVAudioRecorder
//     probe play SECONDS HZ           a one-second tone of HZ at -6 dB written to a file and played with AVAudioPlayer
//     probe all SECONDS FILE          the engine, the recorder and the queue in turn, then one line of stdin at a time:
//                                     `engine`, `recorder`, `queue` or `play HZ`, each answered with one line
//     probe lookups                   only says whether the Mac's audio server can be reached from here
//
// It never listens without the library: a process in a device reaches the Mac's audio server, and a recording there is
// the Mac's own microphone, with the Mac's question on the Mac's screen where nobody has answered it. So the first thing
// it does is look for the library, and it stops if the library is not in it.
#import <AVFAudio/AVFAudio.h>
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

static NSDictionary *Session(void) {
    NSError *error = nil;
    AVAudioSession *session = AVAudioSession.sharedInstance;
    BOOL category = [session setCategory:AVAudioSessionCategoryPlayAndRecord error:&error];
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
        if (!library) {
            Say(@{@"stopped": @"attrapp's audio library is not in this process: listening would be the Mac's own microphone"});
            return 2;
        }
        Say(@{@"session": Session()});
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
                else Say(@{@"engine": Engine(asked)});
            }
        } else {
            fprintf(stderr, "probe engine SECONDS | recorder SECONDS FILE | queue SECONDS | play SECONDS HZ | all SECONDS FILE | lookups\n");
            return 64;
        }
    }
    return 0;
}
