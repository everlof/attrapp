// attrapp's microphone and speaker for an app in a Simulator (TODO T49). Put into an app with DYLD_INSERT_LIBRARIES, it
// gives the app a microphone that hears what is set in the device (a tone of a given pitch and level, noise, silence, a
// sound file, a sentence spoken by the Mac's speech synthesis) and a speaker whose sound is kept as a file in the device.
// The app never reaches the Mac's audio server, so neither the Mac's microphone nor the Mac's question about it.
//
// How a device's audio reaches the Mac, in the iOS 27.2 runtime and in CoreSimulator ("read" is the files' own strings
// and symbols, "measured" a run):
//   - No mediaserverd, audiomxd or coreaudiod runs in a device (read: the runtime has no such job). What those do on a
//     phone runs inside the app: AudioToolbox there carries the audio queue's mix engine (AQMEIO_HAL, AQMixEngine), and
//     AudioSession keeps the session's state in the process (avas::client::SimulatorState; read). The runtime's one
//     audio job is systemsoundserver-simd, AudioToolbox's server for system sounds (com.apple.audio.SystemSoundServer-Sim;
//     read): AudioServicesPlaySystemSound plays there, in a process of its own that this library is not in. The lab's
//     almost-empty devices leave that job off (inferred: none of their lists of jobs names it).
//   - The runtime's CoreAudio.framework is the Mac's audio HAL client, with its whole C API (AudioObjectGetPropertyData,
//     AudioDeviceCreateIOProcID, AudioDeviceStart, AudioHardwareCreateAggregateDevice). The runtime's profile.plist lists
//     com.apple.audio.audiohald and com.apple.audio.coreaudiod under requiredHostServices (read), so each process of a
//     device talks to the Mac's own coreaudiod, as a Mac app does, and a recording there is the Mac's microphone.
//   - AudioToolbox makes a private aggregate device of the Mac's input and output device ("iOSSimulatorAudioDevice-PID-N";
//     measured, with this library answering), registers one I/O procedure on it (AQMEIO_HAL::SelectDevice calls
//     AudioDeviceCreateIOProcID with AQMEIO_HAL::_IOProc) and starts it (StartIO_Primitive calls AudioDeviceStart).
//     Which Mac devices: the plist that SIMULATOR_AUDIO_SETTINGS_PATH names (sim_input_device_uid,
//     sim_output_device_uid; read in the runtime's shared cache and in the device's CoreSimulatorBridge), which
//     CoreSimulator's SimAudioProcessorService plug-in writes on the Mac as audiosettings.plist
//     (routeGuestDeviceScope:toHostDeviceUID:; read). That service routes; it carries no sound.
//   - Every one of those calls leaves AudioToolbox and AudioSession through a stub into CoreAudio (measured: dladdr of
//     each caller, with ATTRAPP_AUDIO_LOG). That is the one place all recording and playing of an app passes:
//     AVAudioEngine and the RemoteIO unit, AVAudioRecorder, AVAudioPlayer and audio queues all end in that one I/O
//     procedure (measured for those four in the lab's almost-empty device, evidence audio-4).
//
// So the library takes CoreAudio's place for those calls, for every caller in the app: it is the audio hardware. It
// has a microphone (one channel) and a speaker (two channels), both 48 kHz 32-bit float, and it makes the aggregates of
// them that AudioToolbox asks for, each with the directions of the devices it is made of: AudioToolbox keeps more than
// one at a time, and makes one of the speaker alone for a session that only plays (measured). A thread of the library's
// is the hardware's clock: every 512 frames it calls the I/O procedures with what the microphone hears and a buffer for
// what is played. Nothing is handed on to the real CoreAudio, so the process opens no connection to the Mac's coreaudiod.
//
// What the microphone hears is a file in the device, as the network's rules and the clock are: hear.json in
// Library/attrapp/audio of the device's data folder (the folder SIMULATOR_SHARED_RESOURCES_DIRECTORY names), or in the
// folder ATTRAPP_AUDIO names. experiments/audio_device.py writes it in one move; the library reads it when the clock
// starts and again within 43 ms of a change, so the sound changes while the app listens:
//     {"hear": {"kind": "tone", "frequency": 440, "level": -12}}      a sine; level is its peak in dB below full scale
//     {"hear": {"kind": "noise", "level": -20}}                       white noise; level is its RMS
//     {"hear": {"kind": "file", "file": "heard-1.aiff", "level": 0, "loop": true, "gap": 1}}
//                                                                     any file ExtAudioFile reads, converted to the
//                                                                     microphone's format; a name is in the same folder;
//                                                                     level is a gain; it plays from its start when it
//                                                                     is read, and again after `gap` seconds of silence
//     {"hear": {"kind": "live", "port": 5890, "level": 0}}            what a real phone's microphone hears as it hears it,
//                                                                     which attrapp's phone host passes on (TODO T54)
//     {"hear": {"kind": "silence"}}                                   and what is heard with no file
// A sentence spoken is a file: audio_device.py has the Mac's `say` write it (say writes a file and plays nothing).
//
// What the app plays is kept: once the speaker's buffer has sound, it is written as it comes, 16-bit stereo WAV at
// 48 kHz, to played-PROCESS-TIME-PID-N.wav in the same folder, until a second of silence or the clock's stop closes the
// file; at most five minutes a file. The header is brought up to date every 16 buffers, so a file read while it grows
// is whole to within a fifth of a second.
//
// An interruption, as a phone call makes one, is session.json in the same folder (see Interrupt below), and headphones,
// wired or Bluetooth, are route.json there (see WatchRoute). The device's
// volume and silent switch are the runtime's own: each process is played at the volume its audio session sets (see
// ProcessVolume below), and its observers of outputVolume are told when it changes (see TellVolume). MPVolumeView's
// slider sets the device's volume, as a phone's server lets it (see WatchVolumeControl).
//
// Not here: sample rates other than 48 kHz, an app's own mute (setOutputMuted:) and the route's changes,
// AudioServicesPlaySystemSound (see above). The microphone question is the device's own: tccd in the device asks it,
// and nothing here answers it.
#import <AudioToolbox/AudioToolbox.h>
#import <AudioToolbox/ExtendedAudioFile.h>
#import <CoreAudio/AudioHardwareBase.h>
#import <CoreAudio/CoreAudioTypes.h>
#import <Foundation/Foundation.h>
#include <dlfcn.h>
#include <fcntl.h>
#include <mach/mach_time.h>
#include <notify.h>
#include <objc/message.h>
#include <objc/runtime.h>
#include <os/lock.h>
#include <netinet/in.h>
#include <pthread.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <unistd.h>

// The HAL's C API, which the iOS SDK's CoreAudio exports and has no header for.
typedef OSStatus (*AudioDeviceIOProc)(AudioObjectID device, const AudioTimeStamp *now, const AudioBufferList *input, const AudioTimeStamp *inputTime,
                                      AudioBufferList *output, const AudioTimeStamp *outputTime, void *client);
typedef void (^AudioDeviceIOBlock)(const AudioTimeStamp *now, const AudioBufferList *input, const AudioTimeStamp *inputTime, AudioBufferList *output,
                                   const AudioTimeStamp *outputTime);
typedef AudioDeviceIOProc AudioDeviceIOProcID;
typedef OSStatus (*AudioObjectPropertyListenerProc)(AudioObjectID object, UInt32 count, const AudioObjectPropertyAddress *addresses, void *client);
typedef void (^AudioObjectPropertyListenerBlock)(UInt32 count, const AudioObjectPropertyAddress *addresses);
typedef OSStatus (*AudioDevicePropertyListenerProc)(AudioObjectID device, UInt32 channel, Boolean isInput, UInt32 property, void *client);
typedef OSStatus (*AudioHardwarePropertyListenerProc)(UInt32 property, void *client);

extern Boolean AudioObjectExists(AudioObjectID);
extern Boolean AudioObjectHasProperty(AudioObjectID, const AudioObjectPropertyAddress *);
extern OSStatus AudioObjectIsPropertySettable(AudioObjectID, const AudioObjectPropertyAddress *, Boolean *);
extern OSStatus AudioObjectGetPropertyDataSize(AudioObjectID, const AudioObjectPropertyAddress *, UInt32, const void *, UInt32 *);
extern OSStatus AudioObjectGetPropertyData(AudioObjectID, const AudioObjectPropertyAddress *, UInt32, const void *, UInt32 *, void *);
extern OSStatus AudioObjectSetPropertyData(AudioObjectID, const AudioObjectPropertyAddress *, UInt32, const void *, UInt32, const void *);
extern OSStatus AudioObjectAddPropertyListener(AudioObjectID, const AudioObjectPropertyAddress *, AudioObjectPropertyListenerProc, void *);
extern OSStatus AudioObjectRemovePropertyListener(AudioObjectID, const AudioObjectPropertyAddress *, AudioObjectPropertyListenerProc, void *);
extern OSStatus AudioObjectAddPropertyListenerBlock(AudioObjectID, const AudioObjectPropertyAddress *, dispatch_queue_t, AudioObjectPropertyListenerBlock);
extern OSStatus AudioObjectRemovePropertyListenerBlock(AudioObjectID, const AudioObjectPropertyAddress *, dispatch_queue_t, AudioObjectPropertyListenerBlock);
extern OSStatus AudioDeviceCreateIOProcID(AudioObjectID, AudioDeviceIOProc, void *, AudioDeviceIOProcID *);
extern OSStatus AudioDeviceCreateIOProcIDWithBlock(AudioDeviceIOProcID *, AudioObjectID, dispatch_queue_t, AudioDeviceIOBlock);
extern OSStatus AudioDeviceDestroyIOProcID(AudioObjectID, AudioDeviceIOProcID);
extern OSStatus AudioDeviceStart(AudioObjectID, AudioDeviceIOProcID);
extern OSStatus AudioDeviceStartAtTime(AudioObjectID, AudioDeviceIOProcID, AudioTimeStamp *, UInt32);
extern OSStatus AudioDeviceStop(AudioObjectID, AudioDeviceIOProcID);
extern OSStatus AudioDeviceGetCurrentTime(AudioObjectID, AudioTimeStamp *);
extern OSStatus AudioDeviceTranslateTime(AudioObjectID, const AudioTimeStamp *, AudioTimeStamp *);
extern OSStatus AudioDeviceGetNearestStartTime(AudioObjectID, AudioTimeStamp *, UInt32);
extern OSStatus AudioHardwareCreateAggregateDevice(CFDictionaryRef, AudioObjectID *);
extern OSStatus AudioHardwareDestroyAggregateDevice(AudioObjectID);
extern OSStatus AudioHardwareUnload(void);
// The API before AudioObject. Nothing in the runtime was seen to call it; it is answered so that nothing can reach
// the Mac's audio server through it.
extern OSStatus AudioHardwareGetProperty(UInt32, UInt32 *, void *);
extern OSStatus AudioHardwareGetPropertyInfo(UInt32, UInt32 *, Boolean *);
extern OSStatus AudioHardwareSetProperty(UInt32, UInt32, const void *);
extern OSStatus AudioHardwareAddPropertyListener(UInt32, AudioHardwarePropertyListenerProc, void *);
extern OSStatus AudioHardwareRemovePropertyListener(UInt32, AudioHardwarePropertyListenerProc);
extern OSStatus AudioDeviceGetProperty(AudioObjectID, UInt32, Boolean, UInt32, UInt32 *, void *);
extern OSStatus AudioDeviceGetPropertyInfo(AudioObjectID, UInt32, Boolean, UInt32, UInt32 *, Boolean *);
extern OSStatus AudioDeviceSetProperty(AudioObjectID, const AudioTimeStamp *, UInt32, Boolean, UInt32, UInt32, const void *);
extern OSStatus AudioDeviceAddPropertyListener(AudioObjectID, UInt32, Boolean, UInt32, AudioDevicePropertyListenerProc, void *);
extern OSStatus AudioDeviceRemovePropertyListener(AudioObjectID, UInt32, Boolean, UInt32, AudioDevicePropertyListenerProc);
extern OSStatus AudioDeviceAddIOProc(AudioObjectID, AudioDeviceIOProc, void *);
extern OSStatus AudioDeviceRemoveIOProc(AudioObjectID, AudioDeviceIOProc);

// The hardware: a microphone and a speaker, the aggregates of them that AudioToolbox makes, and a stream for each
// direction of each. AudioToolbox keeps more than one aggregate at a time: for a session that plays and records it
// made one of the speaker and then, while that one was there, one of both (measured). The numbers are the objects'
// identifiers. Each aggregate gets one that was never used before, as the Mac's audio server hands them out:
// AudioToolbox stops an aggregate after it destroyed it, and a new one of the same identifier is what it stops then (up
// to build/audio-5 the library used a destroyed aggregate's identifier again; measured). The first aggregate is
// FirstAggregate and each next one is 4 higher; an aggregate's streams are its identifier + 1 for the input and + 2
// for the output.
enum { System = 1, Microphone = 0x61, Speaker = 0x62, MicrophoneStream = 0x71, SpeakerStream = 0x72, FirstAggregate = 0x100, MostAggregates = 8 };
enum { InputChannels = 1, OutputChannels = 2, MostFrames = 4096, FewestFrames = 64 };
static const Float64 Rate = 48000;

// Selectors of the Mac's AudioHardware.h that the iOS SDK's AudioHardwareBase.h leaves out.
enum {
    Devices = 'dev#', DefaultInput = 'dIn ', DefaultOutput = 'dOut', DefaultSystemOutput = 'sOut', TranslateUID = 'uidd', DeviceForUID = 'duid',
    BufferFrameSize = 'fsiz', BufferFrameSizeRange = 'fsz#', StreamConfiguration = 'slay', RunningSomewhere = 'gone', HogMode = 'oink',
    StreamUsage = 'suse', ActualSampleRate = 'asrt', ClockDevice = 'apcd', FullSubDevices = 'grup', ActiveSubDevices = 'agrp',
    MainSubDevice = 'amst', Composition = 'acom', AggregateClass = 'aagg', SystemClass = 'asys', IsInitingOrExiting = 'inot',
    ProcessIsMain = 'main', DataSource = 'ssrc', DataSources = 'ssc#',
};

// The process's volume on the speaker, a Float32 from 0 to 1, which no header names: the runtime's AudioSession sets it
// on the output device whenever the device's volume or silent switch changes, and when its own session is activated
// (measured). It works out the phone's rules itself: the device's volume, or 0 when the silent switch is on and the
// session's category is Ambient or SoloAmbient. The Mac's audio server would play the process at that volume
// (inferred: the iOS runtime sends it to the Mac's HAL, whose own public sibling is ProcessMute, 'appm'), and so does
// the library: what the speaker plays, and what is kept, is at that volume.
enum { ProcessVolume = 'appv' };
static volatile Float32 Loudness = 1;

static BOOL Talks;                      // ATTRAPP_AUDIO_LOG: every call written to stderr, with who made it
static os_unfair_lock Lock = OS_UNFAIR_LOCK_INIT;
static UInt32 Frames = 512;             // the hardware's buffer
static NSString *SetInput, *SetOutput;  // the Mac devices that the device's audio settings name
// An aggregate: its identifier, what it was made from, while it exists, and whether the microphone and the speaker are
// in it.
static struct { AudioObjectID identifier; CFDictionaryRef described; BOOL hears, speaks; } Aggregates[MostAggregates];
static AudioObjectID NextAggregate = FirstAggregate;
static BOOL Asked;                      // the process has asked the hardware something, as its audio session does

// This symbol says to a tool that the library is in the process.
__attribute__((visibility("default"))) const int AttrappAudioMicrophone = 1;

static const char *Code(UInt32 code, char *text) {
    BOOL printable = YES;
    for (int shift = 24; shift >= 0; shift -= 8) printable = printable && isprint((code >> shift) & 0xff);
    if (printable) snprintf(text, 16, "%c%c%c%c", (code >> 24) & 0xff, (code >> 16) & 0xff, (code >> 8) & 0xff, code & 0xff);
    else snprintf(text, 16, "%u", (unsigned)code);
    return text;
}

static void Said(const void *caller, const char *what, AudioObjectID object, const AudioObjectPropertyAddress *address, OSStatus status, UInt32 size) {
    Asked = YES;
    if (!Talks) return;
    Dl_info info = {0};
    dladdr(caller, &info);
    const char *image = info.dli_fname ? strrchr(info.dli_fname, '/') : NULL;
    char selector[16] = "", scope[16] = "", result[16] = "";
    if (address) fprintf(stderr, "attrapp-audio %s 0x%x %s/%s/%u -> %s, %u bytes; %s\n", what, (unsigned)object, Code(address->mSelector, selector),
                         Code(address->mScope, scope), (unsigned)address->mElement, status ? Code(status, result) : "ok", (unsigned)size, image ? image + 1 : "?");
    else fprintf(stderr, "attrapp-audio %s 0x%x -> %s; %s\n", what, (unsigned)object, status ? Code(status, result) : "ok", image ? image + 1 : "?");
}

// What is heard. Read and played on the clock's thread only, so a sound file's samples need no lock.

enum { Silence, Tone, Noise, Sound, Live };
enum { MostHeardSeconds = 600 };
static struct { int kind; double frequency, amplitude; } Heard;
static NSString *HeardFile;
static struct timespec HeardWritten;
static float *SoundSamples;             // a sound file, converted to the microphone's format
static UInt64 SoundFrames, SoundAt;     // its length and where the microphone is in it
static UInt64 SoundGap;                 // silence between two times round
static BOOL SoundLoops;

// A sound file read whole into the microphone's format: ExtAudioFile converts the rate, the channels and the samples.
static float *Load(NSString *path, UInt64 *frames, NSString **why) {
    ExtAudioFileRef file = NULL;
    OSStatus status = ExtAudioFileOpenURL((__bridge CFURLRef)[NSURL fileURLWithPath:path], &file);
    if (status) {
        *why = [NSString stringWithFormat:@"ExtAudioFileOpenURL %d", (int)status];
        return NULL;
    }
    AudioStreamBasicDescription client = {.mSampleRate = Rate, .mFormatID = kAudioFormatLinearPCM,
                                          .mFormatFlags = kAudioFormatFlagIsFloat | kAudioFormatFlagIsPacked, .mBytesPerPacket = 4,
                                          .mFramesPerPacket = 1, .mBytesPerFrame = 4, .mChannelsPerFrame = InputChannels, .mBitsPerChannel = 32};
    status = ExtAudioFileSetProperty(file, kExtAudioFileProperty_ClientDataFormat, sizeof client, &client);
    if (status) {
        ExtAudioFileDispose(file);
        *why = [NSString stringWithFormat:@"the client format: %d", (int)status];
        return NULL;
    }
    UInt64 capacity = (UInt64)Rate * 4, used = 0;
    float *samples = malloc(capacity * sizeof(float));
    while (samples && used < (UInt64)Rate * MostHeardSeconds) {
        if (used + 4096 > capacity) {
            capacity *= 2;
            float *grown = realloc(samples, capacity * sizeof(float));
            if (!grown) break;
            samples = grown;
        }
        UInt32 count = 4096;
        AudioBufferList list = {.mNumberBuffers = 1, .mBuffers = {{InputChannels, count * sizeof(float), samples + used}}};
        status = ExtAudioFileRead(file, &count, &list);
        if (status || count == 0) break;
        used += count;
    }
    ExtAudioFileDispose(file);
    if (status) *why = [NSString stringWithFormat:@"ExtAudioFileRead %d", (int)status];
    if (!used || status) {
        free(samples);
        if (!*why) *why = @"the file has no sound";
        return NULL;
    }
    *frames = used;
    return samples;
}

// A phone's microphone, as it hears (TODO T54): with {"kind": "live", "port": N}, the samples that attrapp's phone host
// passes on (experiments/phone_device.py), read from 127.0.0.1:N after a first line that asks for the sound: 32-bit
// floats at the microphone's rate, one channel. They wait in a ring of two seconds. The microphone begins to hear them
// once a seventh of a second has come, so that the phone's pieces of a tenth of a second are there in time, waits so
// again when they run out, and lets go of what is more than half a second behind.
enum { RingFrames = 96000, LeadFrames = 7200, MostBehindFrames = 24000, KeptBehindFrames = 9600 };
static float Ring[RingFrames];
static UInt64 RingWritten, RingRead;
static BOOL RingPlaying;
static os_unfair_lock RingLock = OS_UNFAIR_LOCK_INIT;
static int RingPort;                    // the port hear.json names; 0 for none
static BOOL RingRunning;                // whether the thread that reads it runs

static int RingAsked(void) {
    os_unfair_lock_lock(&RingLock);
    int port = RingPort;
    if (!port) RingRunning = NO;
    os_unfair_lock_unlock(&RingLock);
    return port;
}

static void Fill(const char *bytes, size_t frames) {
    os_unfair_lock_lock(&RingLock);
    for (size_t frame = 0; frame < frames; frame++) {
        float sample;
        memcpy(&sample, bytes + frame * sizeof sample, sizeof sample);
        Ring[RingWritten++ % RingFrames] = isfinite(sample) ? sample : 0;
    }
    if (RingWritten - RingRead > RingFrames) RingRead = RingWritten - RingFrames;
    os_unfair_lock_unlock(&RingLock);
}

static void *ReadRing(void *unused) {
    int port;
    while ((port = RingAsked())) {
        @autoreleasepool {
            int link = socket(AF_INET, SOCK_STREAM, 0);
            struct sockaddr_in address = {.sin_len = sizeof address, .sin_family = AF_INET, .sin_port = htons((uint16_t)port),
                                          .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
            if (link >= 0 && connect(link, (struct sockaddr *)&address, sizeof address) == 0) {
                int on = 1;
                setsockopt(link, SOL_SOCKET, SO_NOSIGPIPE, &on, sizeof on);
                struct timeval wait = {1, 0};
                setsockopt(link, SOL_SOCKET, SO_RCVTIMEO, &wait, sizeof wait);
                NSMutableData *hello = [[NSJSONSerialization dataWithJSONObject:@{@"want": @"audio", @"pid": @(getpid()),
                                                                                 @"app": NSBundle.mainBundle.bundleIdentifier ?: @"?"}
                                                                       options:0 error:NULL] mutableCopy];
                [hello appendBytes:"\n" length:1];
                if (send(link, hello.bytes, hello.length, 0) == (ssize_t)hello.length) {
                    fprintf(stderr, "attrapp-audio hears a phone's microphone from 127.0.0.1:%d\n", port);
                    static char buffer[32768];
                    size_t carried = 0;  // the bytes of a sample that the last read cut in two, at the buffer's start
                    while (RingAsked() == port) {
                        ssize_t got = recv(link, buffer + carried, sizeof buffer - carried, 0);
                        if (got == 0 || (got < 0 && errno != EAGAIN && errno != EINTR)) break;
                        if (got < 0) continue;
                        size_t total = carried + (size_t)got, frames = total / sizeof(float);
                        Fill(buffer, frames);
                        carried = total % sizeof(float);
                        memmove(buffer, buffer + frames * sizeof(float), carried);
                    }
                    fprintf(stderr, "attrapp-audio: the phone's microphone ended\n");
                }
            }
            if (link >= 0) close(link);
        }
        if (RingAsked() == port) sleep(1);
    }
    return NULL;
}

// The port hear.json names, from the clock's thread; the thread that reads it is started when it is wanted.
static void WantRing(int port) {
    os_unfair_lock_lock(&RingLock);
    BOOL start = port && !RingRunning;
    if (start) RingRunning = YES;
    if (port != RingPort) RingRead = RingWritten, RingPlaying = NO;
    RingPort = port;
    os_unfair_lock_unlock(&RingLock);
    if (!start) return;
    pthread_t thread;
    if (pthread_create(&thread, NULL, ReadRing, NULL) == 0) {
        pthread_detach(thread);
    } else {
        os_unfair_lock_lock(&RingLock);
        RingRunning = NO;
        os_unfair_lock_unlock(&RingLock);
    }
}

static void ReadHeard(void) {
    struct stat status;
    if (!HeardFile || stat(HeardFile.fileSystemRepresentation, &status) != 0) {
        os_unfair_lock_lock(&Lock);
        Heard.kind = Silence;
        os_unfair_lock_unlock(&Lock);
        HeardWritten = (struct timespec){0};
        return;
    }
    if (status.st_mtimespec.tv_sec == HeardWritten.tv_sec && status.st_mtimespec.tv_nsec == HeardWritten.tv_nsec) return;
    HeardWritten = status.st_mtimespec;
    NSData *data = [NSData dataWithContentsOfFile:HeardFile];
    NSDictionary *file = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
    NSDictionary *hear = [file isKindOfClass:NSDictionary.class] ? file[@"hear"] : nil;
    if (![hear isKindOfClass:NSDictionary.class]) hear = @{};
    NSString *kind = [hear[@"kind"] isKindOfClass:NSString.class] ? hear[@"kind"] : @"silence";
    BOOL sound = [kind isEqualToString:@"file"], live = [kind isEqualToString:@"live"];
    double level = [hear[@"level"] isKindOfClass:NSNumber.class] ? [hear[@"level"] doubleValue] : sound || live ? 0 : -12;
    double frequency = [hear[@"frequency"] isKindOfClass:NSNumber.class] ? [hear[@"frequency"] doubleValue] : 440;
    float *samples = NULL;
    UInt64 frames = 0;
    NSString *why = nil, *named = [hear[@"file"] isKindOfClass:NSString.class] ? hear[@"file"] : nil;
    if (sound && named) {
        NSString *path = named.isAbsolutePath ? named : [HeardFile.stringByDeletingLastPathComponent stringByAppendingPathComponent:named];
        samples = Load(path, &frames, &why);
    }
    if (sound && !samples) {
        // Silence rather than whatever was heard before: a file that cannot be read is not heard.
        fprintf(stderr, "attrapp-audio cannot read %s: %s\n", named.UTF8String ?: "a file with no name", (why ?: @"no file named").UTF8String);
        sound = NO;
        kind = @"silence";
    }
    float *before = SoundSamples;
    os_unfair_lock_lock(&Lock);
    Heard.kind = sound ? Sound : live ? Live : [kind isEqualToString:@"tone"] ? Tone : [kind isEqualToString:@"noise"] ? Noise : Silence;
    Heard.frequency = MIN(MAX(frequency, 1), Rate / 2 - 1);
    Heard.amplitude = sound || live ? MIN(pow(10, MIN(level, 40) / 20), 100) : MIN(pow(10, MIN(level, 0) / 20), 1);
    os_unfair_lock_unlock(&Lock);
    WantRing(live && [hear[@"port"] isKindOfClass:NSNumber.class] ? [hear[@"port"] intValue] : 0);
    SoundSamples = samples, SoundFrames = frames, SoundAt = 0;
    SoundLoops = ![hear[@"loop"] isKindOfClass:NSNumber.class] || [hear[@"loop"] boolValue];
    SoundGap = [hear[@"gap"] isKindOfClass:NSNumber.class] ? (UInt64)(MIN(MAX([hear[@"gap"] doubleValue], 0), 60) * Rate) : 0;
    free(before);
    if (Talks) fprintf(stderr, "attrapp-audio hears %s %.1f Hz at %.1f dB%s%s, %llu frames\n", kind.UTF8String, frequency, level,
                       named ? " from " : "", named.UTF8String ?: "", (unsigned long long)frames);
}

// One buffer of the microphone. The tone's phase runs on from buffer to buffer, also when the pitch changes.
static void Listen(float *samples, UInt32 frames) {
    static double phase;
    static uint64_t seed = 0x9E3779B97F4A7C15ull;
    os_unfair_lock_lock(&Lock);
    int kind = Heard.kind;
    double frequency = Heard.frequency, amplitude = Heard.amplitude;
    os_unfair_lock_unlock(&Lock);
    if (kind == Sound && SoundSamples) {
        for (UInt32 frame = 0; frame < frames; frame++) {
            if (SoundAt >= SoundFrames + SoundGap && SoundLoops) SoundAt = 0;
            float sample = SoundAt < SoundFrames ? (float)(SoundSamples[SoundAt] * amplitude) : 0;
            SoundAt++;
            samples[frame] = MIN(MAX(sample, -1.0f), 1.0f);
        }
    } else if (kind == Live) {
        os_unfair_lock_lock(&RingLock);
        UInt64 waiting = RingWritten - RingRead;
        if (waiting > MostBehindFrames) RingRead = RingWritten - KeptBehindFrames, waiting = KeptBehindFrames;
        if (!RingPlaying && waiting >= LeadFrames) RingPlaying = YES;
        UInt32 frame = 0;
        if (RingPlaying) {
            for (; frame < frames && RingRead < RingWritten; frame++, RingRead++)
                samples[frame] = MIN(MAX((float)(Ring[RingRead % RingFrames] * amplitude), -1.0f), 1.0f);
            if (frame < frames) RingPlaying = NO;
        }
        os_unfair_lock_unlock(&RingLock);
        for (; frame < frames; frame++) samples[frame] = 0;
    } else if (kind == Tone) {
        double step = 2 * M_PI * frequency / Rate;
        for (UInt32 frame = 0; frame < frames; frame++, phase += step) samples[frame] = (float)(amplitude * sin(phase));
        phase = fmod(phase, 2 * M_PI);
    } else if (kind == Noise) {
        // Evenly spread between -1 and 1 has an RMS of 1/sqrt(3).
        double scale = MIN(amplitude * sqrt(3), 1);
        for (UInt32 frame = 0; frame < frames; frame++) {
            seed ^= seed << 13, seed ^= seed >> 7, seed ^= seed << 17;
            samples[frame] = (float)(scale * ((double)(seed >> 11) / (double)(1ull << 52) - 1));
        }
    } else {
        memset(samples, 0, frames * sizeof(float));
    }
}

// What is played, kept: 16-bit stereo WAV, written on the clock's thread as the buffers come.

enum { MostKeptSeconds = 300 };
static NSString *Folder;                // where hear.json is and recordings go
static int Kept = -1;                   // the file being written
static UInt64 KeptFrames, QuietFrames;
static unsigned KeptFiles, KeptWrites;
static char KeptPath[1024];

static void KeptHeader(void) {
    uint32_t data = (uint32_t)(KeptFrames * OutputChannels * sizeof(int16_t));
    struct __attribute__((packed)) {
        char riff[4];
        uint32_t size;
        char wave[4], format[4];
        uint32_t formatSize;
        uint16_t encoding, channels;
        uint32_t rate, bytesPerSecond;
        uint16_t bytesPerFrame, bits;
        char tag[4];
        uint32_t dataSize;
    } header = {{'R', 'I', 'F', 'F'}, 36 + data, {'W', 'A', 'V', 'E'}, {'f', 'm', 't', ' '}, 16, 1, OutputChannels, (uint32_t)Rate,
                (uint32_t)Rate * OutputChannels * sizeof(int16_t), OutputChannels * sizeof(int16_t), 16, {'d', 'a', 't', 'a'}, data};
    pwrite(Kept, &header, sizeof header, 0);
}

static void KeepClosed(void) {
    if (Kept < 0) return;
    KeptHeader();
    close(Kept);
    Kept = -1;
    if (Talks) fprintf(stderr, "attrapp-audio kept %.2f s played in %s\n", KeptFrames / Rate, KeptPath);
}

static void Keep(const float *played, UInt32 frames) {
    if (!Folder) return;
    BOOL sound = NO;
    for (UInt32 i = 0; i < frames * OutputChannels && !sound; i++) sound = played[i] != 0;
    if (Kept < 0) {
        if (!sound) return;
        char name[64], when[32];
        snprintf(name, sizeof name, "%s", getprogname());
        for (char *each = name; *each; each++)
            if (!isalnum((unsigned char)*each) && *each != '.' && *each != '_') *each = '-';
        time_t now = time(NULL);
        struct tm local;
        strftime(when, sizeof when, "%Y%m%d-%H%M%S", localtime_r(&now, &local));
        [NSFileManager.defaultManager createDirectoryAtPath:Folder withIntermediateDirectories:YES attributes:nil error:nil];
        snprintf(KeptPath, sizeof KeptPath, "%s/played-%s-%s-%d-%u.wav", Folder.fileSystemRepresentation, name, when, getpid(), ++KeptFiles);
        Kept = open(KeptPath, O_CREAT | O_WRONLY | O_TRUNC | O_CLOEXEC, 0644);
        if (Kept < 0) return;
        KeptFrames = QuietFrames = 0;
        KeptHeader();
        lseek(Kept, 44, SEEK_SET);
    }
    QuietFrames = sound ? 0 : QuietFrames + frames;
    if (KeptFrames + frames > (UInt64)Rate * MostKeptSeconds || QuietFrames >= Rate) {
        KeepClosed();
        return;
    }
    static int16_t samples[MostFrames * OutputChannels];
    for (UInt32 i = 0; i < frames * OutputChannels; i++) samples[i] = (int16_t)lrintf(MIN(MAX(played[i], -1.0f), 1.0f) * 32767);
    if (write(Kept, samples, frames * OutputChannels * sizeof(int16_t)) < 0) {
        KeepClosed();
        return;
    }
    KeptFrames += frames;
    if (++KeptWrites % 16 == 0) KeptHeader();
}

// The hardware's clock and its I/O procedures.

typedef struct {
    BOOL used, running;
    AudioObjectID device;
    AudioDeviceIOProc proc;
    void *client;
    void *block;                        // an AudioDeviceIOBlock, retained
} Procedure;
enum { MostProcedures = 16 };
static Procedure Procedures[MostProcedures];
static BOOL Running;                    // the clock's thread is up
static uint64_t StartedAt;              // mach time of sample 0
static Float64 SampleNow;               // the sample time of the cycle that is running
static mach_timebase_info_data_t Timebase;

static uint64_t Ticks(double seconds) { return (uint64_t)(seconds * 1e9 * Timebase.denom / Timebase.numer); }
static double Seconds(uint64_t ticks) { return (double)ticks * Timebase.numer / Timebase.denom / 1e9; }

// Property listeners, told on a queue of the library's as the Mac's HAL tells them on a thread of its own.
typedef struct {
    BOOL used;
    AudioObjectID object;
    AudioObjectPropertyAddress address;
    AudioObjectPropertyListenerProc proc;
    void *client;
    void *block, *queue;                // an AudioObjectPropertyListenerBlock and its queue, both retained
} Listener;
enum { MostListeners = 128 };
static Listener Listeners[MostListeners];

static dispatch_queue_t Telling(void) {
    static dispatch_queue_t queue;
    static dispatch_once_t once;
    dispatch_once(&once, ^{ queue = dispatch_queue_create("attrapp.audio.listeners", DISPATCH_QUEUE_SERIAL); });
    return queue;
}

static BOOL Matches(const AudioObjectPropertyAddress *wanted, const AudioObjectPropertyAddress *changed) {
    return (wanted->mSelector == kAudioObjectPropertySelectorWildcard || wanted->mSelector == changed->mSelector) &&
           (wanted->mScope == kAudioObjectPropertyScopeWildcard || wanted->mScope == changed->mScope) &&
           (wanted->mElement == kAudioObjectPropertyElementWildcard || wanted->mElement == changed->mElement);
}

static void Tell(AudioObjectID object, UInt32 selector) {
    AudioObjectPropertyAddress changed = {selector, kAudioObjectPropertyScopeGlobal, 0};
    dispatch_async(Telling(), ^{
        Listener told[MostListeners];
        int count = 0;
        os_unfair_lock_lock(&Lock);
        for (int i = 0; i < MostListeners; i++)
            if (Listeners[i].used && Listeners[i].object == object && Matches(&Listeners[i].address, &changed)) told[count++] = Listeners[i];
        os_unfair_lock_unlock(&Lock);
        for (int i = 0; i < count; i++) {
            AudioObjectPropertyAddress address = changed;
            if (told[i].proc) {
                told[i].proc(object, 1, &address, told[i].client);
            } else if (told[i].block) {
                AudioObjectPropertyListenerBlock block = (__bridge AudioObjectPropertyListenerBlock)told[i].block;
                dispatch_queue_t queue = told[i].queue ? (__bridge dispatch_queue_t)told[i].queue : dispatch_get_global_queue(QOS_CLASS_DEFAULT, 0);
                dispatch_async(queue, ^{ block(1, &changed); });
            }
        }
    });
}

// Which of the table's places holds an aggregate of that identifier, or -1.
static int Place(AudioObjectID object) {
    if (object < FirstAggregate || (object - FirstAggregate) % 4) return -1;
    for (int i = 0; i < MostAggregates; i++)
        if (Aggregates[i].described && Aggregates[i].identifier == object) return i;
    return -1;
}
static BOOL IsAggregate(AudioObjectID object) { return Place(object) >= 0; }
// The microphone, the speaker and the aggregates there are now, into `devices`, which has room for 2 + MostAggregates.
static int AllDevices(AudioObjectID *devices) {
    int count = 0;
    devices[count++] = Microphone, devices[count++] = Speaker;
    for (int i = 0; i < MostAggregates; i++)
        if (Aggregates[i].described) devices[count++] = Aggregates[i].identifier;
    return count;
}
static BOOL IsDevice(AudioObjectID object) { return object == Microphone || object == Speaker || IsAggregate(object); }
static BOOL HasInput(AudioObjectID device) { return device == Microphone || (Place(device) >= 0 && Aggregates[Place(device)].hears); }
static BOOL HasOutput(AudioObjectID device) { return device == Speaker || (Place(device) >= 0 && Aggregates[Place(device)].speaks); }
static AudioObjectID InputOf(AudioObjectID device) { return device == Microphone ? MicrophoneStream : device + 1; }
static AudioObjectID OutputOf(AudioObjectID device) { return device == Speaker ? SpeakerStream : device + 2; }
static BOOL IsInputStream(AudioObjectID stream) { return stream == MicrophoneStream || (stream >= FirstAggregate && (stream - FirstAggregate) % 4 == 1); }
// The device a stream is of, or kAudioObjectUnknown: an aggregate's streams are there while it is, one for each
// direction it has.
static AudioObjectID OwnerOf(AudioObjectID stream) {
    if (stream == MicrophoneStream) return Microphone;
    if (stream == SpeakerStream) return Speaker;
    if (stream < FirstAggregate || (stream - FirstAggregate) % 4 == 0 || (stream - FirstAggregate) % 4 == 3) return kAudioObjectUnknown;
    AudioObjectID device = stream - (stream - FirstAggregate) % 4;
    return (IsInputStream(stream) ? HasInput(device) : HasOutput(device)) ? device : kAudioObjectUnknown;
}
static BOOL IsStream(AudioObjectID object) { return OwnerOf(object) != kAudioObjectUnknown; }

// RunningBoard's assertions of the audio server's domain on the app's own process, MediaPlayback while it plays and
// AudioRecording while it records, as the runtime's CoreAudio holds them in the library's place (HALRBSAssertionGlue in
// the runtime's CoreAudio, read: its strings; measured: an app playing through it holds both, lifecycle-audio-empty-2)
// and a phone's audio server holds them for an app. They keep an app with the audio background mode running in the
// background; once they are gone RunningBoard suspends it, where the lab's home-screen process carries that out (TODO
// T76). The runtime's CoreAudio holds them while the Mac's audio hardware runs for the process, and AudioToolbox keeps
// that running once the app has played, after it has stopped (measured: 55 s and more, lifecycle-audio-empty-3 and -4),
// so the app never stops. A phone's server holds them while the app plays. The library holds them while one of its I/O
// units, AVAudioEngine's among them, or one of its audio queues is started, which it sees (Units, Queues, Hardware
// below), and for SoundSeconds after the last sound the app played that was not silence, whatever played it: that covers
// AVPlayer, whose queue it does not see. The clock's thread calls this under Lock; RunningBoard is asked on a queue of
// its own, in the same order.
@interface NSObject (AttrappRunningBoard)
+ (id)attributeWithDomain:(NSString *)domain name:(NSString *)name;
+ (id)targetWithPid:(int)pid;
- (instancetype)initWithExplanation:(NSString *)explanation target:(id)target attributes:(NSArray *)attributes;
- (BOOL)acquireWithError:(NSError **)error;
@end

enum { Plays = 1, Records = 2 };
static const double SoundSeconds = 3;
enum { MostUnits = 16, MostQueues = 32 };
static AudioUnit Units[MostUnits];      // the I/O units started and not stopped, as AudioOutputUnitStart was called
static AudioQueueRef Queues[MostQueues];  // the audio queues started and not paused, stopped or disposed of
static NSHashTable *Hardware;           // the AUAudioUnits whose hardware was started and not stopped, held weakly

static void HoldRunning(int running) {
    static int held;
    static dispatch_queue_t queue;
    if (running == held) return;
    held = running;
    if (!queue) queue = dispatch_queue_create("attrapp.audio.runningboard", DISPATCH_QUEUE_SERIAL);
    dispatch_async(queue, ^{
        static id assertions[2];
        NSString *names[2] = {@"MediaPlayback", @"AudioRecording"};
        for (int i = 0; i < 2; i++) {
            BOOL wanted = (running & (i == 0 ? Plays : Records)) != 0;
            if (!wanted && assertions[i]) {
                ((void (*)(id, SEL))objc_msgSend)(assertions[i], sel_registerName("invalidate"));
                assertions[i] = nil;
            } else if (wanted && !assertions[i]) {
                id attribute = [NSClassFromString(@"RBSDomainAttribute") attributeWithDomain:@"com.apple.mediaexperience" name:names[i]];
                id target = [NSClassFromString(@"RBSTarget") targetWithPid:getpid()];
                id assertion = [[NSClassFromString(@"RBSAssertion") alloc] initWithExplanation:[@"attrapp audio: " stringByAppendingString:names[i]]
                                                                                        target:target attributes:attribute ? @[attribute] : @[]];
                if ([assertion acquireWithError:NULL]) assertions[i] = assertion;
            }
        }
    });
}

static void *Clock(void *unused) {
    pthread_setname_np("attrapp audio hardware");
    static float input[MostFrames * InputChannels], output[MostFrames * OutputChannels], mixed[MostFrames * OutputChannels];
    uint64_t cycle = 0;
    static uint64_t sounded;                     // when the app last played something other than silence
    for (;;) {
        BOOL started = NO;                       // one of the app's I/O units or audio queues is started
        if (cycle % 4 == 0 && Hardware) @autoreleasepool { @synchronized(Hardware) { started = Hardware.allObjects.count > 0; } }
        os_unfair_lock_lock(&Lock);
        UInt32 frames = Frames;
        Procedure now[MostProcedures];
        int count = 0, running = 0;
        for (int i = 0; i < MostProcedures; i++)
            if (Procedures[i].used && Procedures[i].running) now[count++] = Procedures[i];
        for (int i = 0; i < count; i++) running |= (HasOutput(now[i].device) ? Plays : 0) | (HasInput(now[i].device) ? Records : 0);
        for (int i = 0; i < MostUnits; i++) started = started || Units[i];
        for (int i = 0; i < MostQueues; i++) started = started || Queues[i];
        if (!count) {
            Running = NO;
            HoldRunning(0);
            os_unfair_lock_unlock(&Lock);
            break;
        }
        if (cycle % 4 == 0) HoldRunning(started || mach_absolute_time() - sounded < Ticks(SoundSeconds) ? running : 0);
        Float64 sample = SampleNow;
        os_unfair_lock_unlock(&Lock);
        if (cycle++ % 4 == 0) ReadHeard();         // a stat every 43 ms: a change is heard that soon
        uint64_t host = StartedAt + Ticks(sample / Rate), buffer = Ticks(frames / Rate);
        mach_wait_until(host);
        Listen(input, frames);
        const UInt32 valid = kAudioTimeStampSampleTimeValid | kAudioTimeStampHostTimeValid | kAudioTimeStampRateScalarValid;
        AudioTimeStamp present = {.mSampleTime = sample, .mHostTime = host, .mRateScalar = 1, .mFlags = valid};
        AudioTimeStamp past = {.mSampleTime = sample - frames, .mHostTime = host - buffer, .mRateScalar = 1, .mFlags = valid};
        AudioTimeStamp coming = {.mSampleTime = sample + frames, .mHostTime = host + buffer, .mRateScalar = 1, .mFlags = valid};
        BOOL speaks = NO;
        memset(mixed, 0, frames * OutputChannels * sizeof(float));
        for (int i = 0; i < count; i++) {
            // Each procedure gets what its device has: the microphone's buffer, and a silent buffer to play into. What
            // they all play is mixed, as a speaker would.
            AudioBufferList heard = {.mNumberBuffers = HasInput(now[i].device) ? 1 : 0,
                                     .mBuffers = {{InputChannels, frames * InputChannels * sizeof(float), input}}};
            AudioBufferList played = {.mNumberBuffers = HasOutput(now[i].device) ? 1 : 0,
                                      .mBuffers = {{OutputChannels, frames * OutputChannels * sizeof(float), output}}};
            memset(output, 0, frames * OutputChannels * sizeof(float));
            if (now[i].proc) now[i].proc(now[i].device, &present, &heard, &past, &played, &coming, now[i].client);
            else if (now[i].block) ((__bridge AudioDeviceIOBlock)now[i].block)(&present, &heard, &past, &played, &coming);
            if (HasOutput(now[i].device)) {
                speaks = YES;
                for (UInt32 j = 0; j < frames * OutputChannels; j++) mixed[j] += output[j];
            }
        }
        for (UInt32 j = 0; j < frames * OutputChannels && speaks; j++)
            if (mixed[j] != 0) {
                sounded = host;
                break;
            }
        if (speaks) {
            const Float32 loudness = Loudness;
            if (loudness != 1)
                for (UInt32 j = 0; j < frames * OutputChannels; j++) mixed[j] *= loudness;
            Keep(mixed, frames);
        }
        os_unfair_lock_lock(&Lock);
        SampleNow = sample + frames;
        os_unfair_lock_unlock(&Lock);
    }
    KeepClosed();
    AudioObjectID devices[2 + MostAggregates];
    os_unfair_lock_lock(&Lock);
    int many = AllDevices(devices);
    os_unfair_lock_unlock(&Lock);
    for (int i = 0; i < many; i++) Tell(devices[i], kAudioDevicePropertyDeviceIsRunning);
    return NULL;
}

static Procedure *Find(AudioObjectID device, AudioDeviceIOProcID identifier) {
    for (int i = 0; i < MostProcedures; i++)
        if (Procedures[i].used && Procedures[i].device == device && ((void *)&Procedures[i] == (void *)identifier || Procedures[i].proc == identifier))
            return &Procedures[i];
    return NULL;
}

static OSStatus Create(AudioObjectID device, AudioDeviceIOProc proc, void *client, AudioDeviceIOBlock block, AudioDeviceIOProcID *identifier) {
    if (!IsDevice(device)) return kAudioHardwareBadDeviceError;
    os_unfair_lock_lock(&Lock);
    Procedure *made = NULL;
    for (int i = 0; i < MostProcedures && !made; i++)
        if (!Procedures[i].used) made = &Procedures[i];
    if (made) *made = (Procedure){.used = YES, .device = device, .proc = proc, .client = client, .block = block ? (void *)CFBridgingRetain([block copy]) : NULL};
    os_unfair_lock_unlock(&Lock);
    if (!made) return kAudioHardwareIllegalOperationError;
    if (identifier) *identifier = (AudioDeviceIOProcID)(void *)made;
    return 0;
}

static OSStatus Start(AudioObjectID device, AudioDeviceIOProcID identifier) {
    if (!IsDevice(device)) return kAudioHardwareBadDeviceError;
    BOOL start = NO;
    os_unfair_lock_lock(&Lock);
    Procedure *procedure = identifier ? Find(device, identifier) : NULL;
    if (procedure) procedure->running = YES;
    if (procedure && !Running) {
        Running = start = YES;
        StartedAt = mach_absolute_time() + Ticks(0.005);
        SampleNow = 0;
    }
    os_unfair_lock_unlock(&Lock);
    if (identifier && !procedure) return kAudioHardwareIllegalOperationError;
    if (start) {
        pthread_attr_t attributes;
        pthread_attr_init(&attributes);
        pthread_attr_setdetachstate(&attributes, PTHREAD_CREATE_DETACHED);
        pthread_attr_set_qos_class_np(&attributes, QOS_CLASS_USER_INTERACTIVE, 0);
        pthread_t thread;
        pthread_create(&thread, &attributes, Clock, NULL);
        pthread_attr_destroy(&attributes);
        AudioObjectID devices[2 + MostAggregates];
        os_unfair_lock_lock(&Lock);
        int many = AllDevices(devices);
        os_unfair_lock_unlock(&Lock);
        for (int i = 0; i < many; i++) Tell(devices[i], kAudioDevicePropertyDeviceIsRunning);
    }
    return 0;
}

static OSStatus Stop(AudioObjectID device, AudioDeviceIOProcID identifier) {
    if (!IsDevice(device)) return kAudioHardwareBadDeviceError;
    os_unfair_lock_lock(&Lock);
    Procedure *procedure = identifier ? Find(device, identifier) : NULL;
    if (procedure) procedure->running = NO;
    os_unfair_lock_unlock(&Lock);
    return 0;
}

static OSStatus Destroy(AudioObjectID device, AudioDeviceIOProcID identifier) {
    os_unfair_lock_lock(&Lock);
    Procedure *procedure = Find(device, identifier);
    void *block = procedure ? procedure->block : NULL;
    if (procedure) *procedure = (Procedure){0};
    os_unfair_lock_unlock(&Lock);
    if (block) CFRelease(block);
    return procedure ? 0 : kAudioHardwareIllegalOperationError;
}

// The hardware's properties.

static AudioStreamBasicDescription Format(BOOL input) {
    UInt32 channels = input ? InputChannels : OutputChannels;
    return (AudioStreamBasicDescription){.mSampleRate = Rate, .mFormatID = kAudioFormatLinearPCM,
                                         .mFormatFlags = kAudioFormatFlagIsFloat | kAudioFormatFlagIsPacked, .mBytesPerPacket = 4 * channels,
                                         .mFramesPerPacket = 1, .mBytesPerFrame = 4 * channels, .mChannelsPerFrame = channels, .mBitsPerChannel = 32};
}

static AudioObjectID DeviceNamed(CFStringRef name) {
    if (!name || CFGetTypeID(name) != CFStringGetTypeID()) return kAudioObjectUnknown;
    NSString *uid = (__bridge NSString *)name;
    if ([uid isEqualToString:@"attrapp-microphone"] || [uid isEqualToString:SetInput]) return Microphone;
    if ([uid isEqualToString:@"attrapp-speaker"] || [uid isEqualToString:SetOutput]) return Speaker;
    for (int i = 0; i < MostAggregates; i++)
        if (Aggregates[i].described && [uid isEqualToString:((__bridge NSDictionary *)Aggregates[i].described)[@"uid"]]) return Aggregates[i].identifier;
    return kAudioObjectUnknown;
}

#define NUMBER(type, value) [NSData dataWithBytes:&(type){value} length:sizeof(type)]
#define RANGE(low, high) [NSData dataWithBytes:&(AudioValueRange){low, high} length:sizeof(AudioValueRange)]
#define TEXT(string) (*object = YES, NUMBER(CFTypeRef, (__bridge CFTypeRef)(string)))

// The value of a property, or nil with the status why not. `object` says that the value is a reference, which the
// caller owns one count of when it is handed the value.
static NSData *Value(AudioObjectID asked, const AudioObjectPropertyAddress *address, UInt32 qualifierSize, const void *qualifier, BOOL *object,
                     OSStatus *status) {
    UInt32 selector = address->mSelector, scope = address->mScope;
    *object = NO;
    *status = 0;
    if (asked == System) {
        switch (selector) {
            case kAudioObjectPropertyBaseClass: return NUMBER(UInt32, kAudioObjectClassID);
            case kAudioObjectPropertyClass: return NUMBER(UInt32, SystemClass);
            case kAudioObjectPropertyOwner: return NUMBER(AudioObjectID, kAudioObjectUnknown);
            case Devices: {
                AudioObjectID devices[2 + MostAggregates];
                int count = AllDevices(devices);
                return [NSData dataWithBytes:devices length:count * sizeof(AudioObjectID)];
            }
            case DefaultInput: return NUMBER(AudioObjectID, Microphone);
            case DefaultOutput: case DefaultSystemOutput: return NUMBER(AudioObjectID, Speaker);
            case DeviceForUID: return NUMBER(AudioValueTranslation, 0);
            case TranslateUID:
                return NUMBER(AudioObjectID, qualifierSize == sizeof(CFStringRef) && qualifier ? DeviceNamed(*(CFStringRef *)qualifier) : kAudioObjectUnknown);
            case kAudioPlugInPropertyBoxList: case kAudioPlugInPropertyClockDeviceList: case 'plg#': case 'tap#': case 'prs#': return [NSData data];
            case IsInitingOrExiting: return NUMBER(UInt32, 0);
            case ProcessIsMain: return NUMBER(UInt32, 1);
        }
    } else if (IsDevice(asked)) {
        BOOL aggregate = IsAggregate(asked);
        NSDictionary *described = aggregate ? (__bridge NSDictionary *)Aggregates[Place(asked)].described : nil;
        BOOL input = scope == kAudioObjectPropertyScopeInput, output = scope == kAudioObjectPropertyScopeOutput;
        AudioObjectID heard = InputOf(asked), played = OutputOf(asked);
        switch (selector) {
            case kAudioObjectPropertyBaseClass: return NUMBER(UInt32, aggregate ? kAudioDeviceClassID : kAudioObjectClassID);
            case kAudioObjectPropertyClass: return NUMBER(UInt32, aggregate ? AggregateClass : kAudioDeviceClassID);
            case kAudioObjectPropertyOwner: return NUMBER(AudioObjectID, System);
            case kAudioObjectPropertyName:
                return TEXT(aggregate ? (described[@"name"] ?: @"attrapp") : asked == Microphone ? @"attrapp Microphone" : @"attrapp Speaker");
            case kAudioObjectPropertyManufacturer: case kAudioObjectPropertyModelName: return TEXT(@"attrapp");
            case kAudioDevicePropertyDeviceUID: case kAudioDevicePropertyModelUID:
                return TEXT(aggregate ? (described[@"uid"] ?: @"attrapp-aggregate") : asked == Microphone ? @"attrapp-microphone" : @"attrapp-speaker");
            case kAudioDevicePropertyTransportType: return NUMBER(UInt32, aggregate ? kAudioDeviceTransportTypeAggregate : kAudioDeviceTransportTypeBuiltIn);
            case kAudioDevicePropertyRelatedDevices: return NUMBER(AudioObjectID, asked);
            case kAudioDevicePropertyClockDomain: return NUMBER(UInt32, 0);
            case kAudioDevicePropertyDeviceIsAlive: return NUMBER(UInt32, 1);
            case kAudioDevicePropertyDeviceIsRunning: case RunningSomewhere: return NUMBER(UInt32, Running);
            case kAudioDevicePropertyDeviceCanBeDefaultDevice: case kAudioDevicePropertyDeviceCanBeDefaultSystemDevice:
                return NUMBER(UInt32, !aggregate && (input ? HasInput(asked) : HasOutput(asked)));
            case kAudioDevicePropertyLatency: case kAudioDevicePropertySafetyOffset: return NUMBER(UInt32, 0);
            case kAudioDevicePropertyIsHidden: return NUMBER(UInt32, 0);
            case HogMode: return NUMBER(pid_t, -1);
            case kAudioDevicePropertyNominalSampleRate: case ActualSampleRate: return NUMBER(Float64, Rate);
            case kAudioDevicePropertyAvailableNominalSampleRates: return RANGE(Rate, Rate);
            case BufferFrameSize: return NUMBER(UInt32, Frames);
            case BufferFrameSizeRange: return RANGE(FewestFrames, MostFrames);
            case kAudioDevicePropertyStreams: case kAudioObjectPropertyOwnedObjects: {
                AudioObjectID streams[2];
                int count = 0;
                if (HasInput(asked) && !output) streams[count++] = heard;
                if (HasOutput(asked) && !input) streams[count++] = played;
                return [NSData dataWithBytes:streams length:count * sizeof(AudioObjectID)];
            }
            case kAudioObjectPropertyControlList: return [NSData data];
            case StreamConfiguration: {
                BOOL has = input ? HasInput(asked) : output ? HasOutput(asked) : NO;
                AudioBufferList list = {.mNumberBuffers = has ? 1 : 0, .mBuffers = {{input ? InputChannels : OutputChannels, 0, NULL}}};
                return [NSData dataWithBytes:&list length:has ? sizeof list : offsetof(AudioBufferList, mBuffers)];
            }
            case kAudioDevicePropertyPreferredChannelLayout: {
                if (!(input ? HasInput(asked) : HasOutput(asked))) break;
                AudioChannelLayout layout = {.mChannelLayoutTag = input ? kAudioChannelLayoutTag_Mono : kAudioChannelLayoutTag_Stereo};
                return [NSData dataWithBytes:&layout length:offsetof(AudioChannelLayout, mChannelDescriptions)];
            }
            case kAudioDevicePropertyPreferredChannelsForStereo: {
                UInt32 pair[2] = {1, (input ? InputChannels : OutputChannels) > 1 ? 2 : 1};
                return [NSData dataWithBytes:pair length:sizeof pair];
            }
            case FullSubDevices: case ActiveSubDevices: {
                if (!aggregate) break;
                AudioObjectID devices[2];
                NSMutableArray *names = [NSMutableArray array];
                int count = 0;
                if (HasInput(asked)) devices[count++] = Microphone, [names addObject:@"attrapp-microphone"];
                if (HasOutput(asked)) devices[count++] = Speaker, [names addObject:@"attrapp-speaker"];
                return selector == FullSubDevices ? TEXT(names) : [NSData dataWithBytes:devices length:count * sizeof(AudioObjectID)];
            }
            case MainSubDevice: case ClockDevice: if (aggregate) return TEXT(HasOutput(asked) ? @"attrapp-speaker" : @"attrapp-microphone"); break;
            case ProcessVolume: if (HasOutput(asked) && !input) return NUMBER(Float32, Loudness); break;
            case Composition: if (aggregate) return TEXT(described); break;
        }
    } else if (IsStream(asked)) {
        BOOL input = IsInputStream(asked);
        AudioStreamBasicDescription format = Format(input);
        switch (selector) {
            case kAudioObjectPropertyBaseClass: return NUMBER(UInt32, kAudioObjectClassID);
            case kAudioObjectPropertyClass: return NUMBER(UInt32, kAudioStreamClassID);
            case kAudioObjectPropertyOwner: return NUMBER(AudioObjectID, OwnerOf(asked));
            case kAudioObjectPropertyName: return TEXT(input ? @"attrapp Microphone" : @"attrapp Speaker");
            case kAudioStreamPropertyIsActive: return NUMBER(UInt32, 1);
            case kAudioStreamPropertyDirection: return NUMBER(UInt32, input);
            case kAudioStreamPropertyTerminalType: return NUMBER(UInt32, input ? kAudioStreamTerminalTypeMicrophone : kAudioStreamTerminalTypeSpeaker);
            case kAudioStreamPropertyStartingChannel: return NUMBER(UInt32, 1);
            case kAudioStreamPropertyLatency: return NUMBER(UInt32, 0);
            case kAudioStreamPropertyVirtualFormat: case kAudioStreamPropertyPhysicalFormat: return [NSData dataWithBytes:&format length:sizeof format];
            case kAudioStreamPropertyAvailableVirtualFormats: case kAudioStreamPropertyAvailablePhysicalFormats: {
                AudioStreamRangedDescription ranged = {format, {Rate, Rate}};
                return [NSData dataWithBytes:&ranged length:sizeof ranged];
            }
        }
    } else {
        *status = kAudioHardwareBadObjectError;
        return nil;
    }
    *status = kAudioHardwareUnknownPropertyError;
    return nil;
}

static Boolean Exists(AudioObjectID object) {
    Boolean exists = object == System || IsDevice(object) || IsStream(object);
    Said(__builtin_return_address(0), "exists", object, NULL, exists ? 0 : kAudioHardwareBadObjectError, 0);
    return exists;
}

static Boolean HasProperty(AudioObjectID object, const AudioObjectPropertyAddress *address) {
    BOOL reference;
    OSStatus status;
    NSData *value = address ? Value(object, address, 0, NULL, &reference, &status) : nil;
    Said(__builtin_return_address(0), "has", object, address, value ? 0 : kAudioHardwareUnknownPropertyError, 0);
    return value != nil;
}

static BOOL Settable(AudioObjectID object, UInt32 selector) {
    return IsDevice(object) && (selector == BufferFrameSize || selector == StreamUsage || selector == kAudioDevicePropertyNominalSampleRate ||
                                selector == kAudioDevicePropertyPreferredChannelLayout || selector == kAudioDevicePropertyPreferredChannelsForStereo ||
                                (selector == ProcessVolume && HasOutput(object)));
}

static OSStatus IsSettable(AudioObjectID object, const AudioObjectPropertyAddress *address, Boolean *settable) {
    BOOL reference;
    OSStatus status;
    NSData *value = address ? Value(object, address, 0, NULL, &reference, &status) : nil;
    if (settable) *settable = address && Settable(object, address->mSelector);
    Said(__builtin_return_address(0), "settable", object, address, value || (settable && *settable) ? 0 : status, 0);
    return value || (settable && *settable) ? 0 : status;
}

static OSStatus GetSize(AudioObjectID object, const AudioObjectPropertyAddress *address, UInt32 qualifierSize, const void *qualifier, UInt32 *size) {
    BOOL reference;
    OSStatus status = kAudioHardwareIllegalOperationError;
    NSData *value = address ? Value(object, address, qualifierSize, qualifier, &reference, &status) : nil;
    if (value && size) *size = (UInt32)value.length;
    Said(__builtin_return_address(0), "size", object, address, status, (UInt32)value.length);
    return status;
}

static OSStatus Get(const void *caller, AudioObjectID object, const AudioObjectPropertyAddress *address, UInt32 qualifierSize, const void *qualifier,
                    UInt32 *size, void *data) {
    BOOL reference;
    OSStatus status = kAudioHardwareIllegalOperationError;
    if (object == System && address && address->mSelector == DeviceForUID && size && data) {
        // The older way to ask which device has a name, and the one AudioToolbox and AudioSession use: the name goes
        // in and the device comes out through one structure.
        AudioValueTranslation *asked = data;
        BOOL fits = *size >= sizeof *asked && asked->mInputData && asked->mInputDataSize == sizeof(CFStringRef) && asked->mOutputData &&
                    asked->mOutputDataSize >= sizeof(AudioObjectID);
        if (fits) *(AudioObjectID *)asked->mOutputData = DeviceNamed(*(CFStringRef *)asked->mInputData);
        Said(caller, "get", fits ? *(AudioObjectID *)asked->mOutputData : 0, address, fits ? 0 : kAudioHardwareBadPropertySizeError, *size);
        return fits ? 0 : kAudioHardwareBadPropertySizeError;
    }
    NSData *value = address && size && data ? Value(object, address, qualifierSize, qualifier, &reference, &status) : nil;
    if (value) {
        if (reference && *size < sizeof(CFTypeRef)) {
            status = kAudioHardwareBadPropertySizeError;
        } else {
            UInt32 length = MIN(*size, (UInt32)value.length);
            memcpy(data, value.bytes, length);
            *size = length;
            if (reference && *(CFTypeRef *)data) CFRetain(*(CFTypeRef *)data);
        }
    }
    Said(caller, "get", object, address, status, value ? *size : 0);
    return status;
}

static OSStatus GetData(AudioObjectID object, const AudioObjectPropertyAddress *address, UInt32 qualifierSize, const void *qualifier, UInt32 *size,
                        void *data) {
    return Get(__builtin_return_address(0), object, address, qualifierSize, qualifier, size, data);
}

static OSStatus Set(const void *caller, AudioObjectID object, const AudioObjectPropertyAddress *address, UInt32 size, const void *data) {
    OSStatus status = kAudioHardwareUnknownPropertyError;
    if (address && data && IsDevice(object)) {
        if (address->mSelector == BufferFrameSize && size == sizeof(UInt32)) {
            os_unfair_lock_lock(&Lock);
            Frames = MIN(MAX(*(const UInt32 *)data, FewestFrames), MostFrames);
            os_unfair_lock_unlock(&Lock);
            Tell(object, BufferFrameSize);
            status = 0;
        } else if (address->mSelector == StreamUsage || address->mSelector == kAudioDevicePropertyPreferredChannelLayout ||
                   address->mSelector == kAudioDevicePropertyPreferredChannelsForStereo) {
            // Which streams a procedure wants: every procedure is handed both. And the channels' layout, which
            // AudioToolbox sets on its aggregate: the hardware has one microphone and two speakers whatever is set.
            status = 0;
        } else if (address->mSelector == kAudioDevicePropertyNominalSampleRate && size == sizeof(Float64)) {
            status = *(const Float64 *)data == Rate ? 0 : kAudioDeviceUnsupportedFormatError;
        } else if (address->mSelector == ProcessVolume && size == sizeof(Float32) && HasOutput(object)) {
            const Float32 wanted = MIN(MAX(*(const Float32 *)data, 0), 1), was = Loudness;
            Loudness = wanted;
            if (wanted != was) {
                NSLog(@"attrapp-audio: this process plays at a volume of %.2f, as its audio session set it", wanted);
                Tell(object, ProcessVolume);
            }
            status = 0;
        }
    } else if (address && data && IsStream(object) &&
               (address->mSelector == kAudioStreamPropertyVirtualFormat || address->mSelector == kAudioStreamPropertyPhysicalFormat)) {
        AudioStreamBasicDescription format = Format(IsInputStream(object));
        const AudioStreamBasicDescription *wanted = data;
        status = size == sizeof format && wanted->mSampleRate == format.mSampleRate && wanted->mChannelsPerFrame == format.mChannelsPerFrame &&
                 wanted->mFormatID == format.mFormatID ? 0 : kAudioDeviceUnsupportedFormatError;
    }
    Said(caller, "set", object, address, status, size);
    return status;
}

static OSStatus SetData(AudioObjectID object, const AudioObjectPropertyAddress *address, UInt32 qualifierSize, const void *qualifier, UInt32 size,
                        const void *data) {
    return Set(__builtin_return_address(0), object, address, size, data);
}

static OSStatus Listen_(AudioObjectID object, const AudioObjectPropertyAddress *address, AudioObjectPropertyListenerProc proc, void *client,
                        dispatch_queue_t queue, AudioObjectPropertyListenerBlock block) {
    if (!address) return kAudioHardwareIllegalOperationError;
    OSStatus status = kAudioHardwareIllegalOperationError;
    os_unfair_lock_lock(&Lock);
    for (int i = 0; i < MostListeners; i++) {
        if (Listeners[i].used) continue;
        Listeners[i] = (Listener){.used = YES, .object = object, .address = *address, .proc = proc, .client = client,
                                  .block = block ? (void *)CFBridgingRetain([block copy]) : NULL, .queue = queue ? (void *)CFBridgingRetain(queue) : NULL};
        status = 0;
        break;
    }
    os_unfair_lock_unlock(&Lock);
    return status;
}

static OSStatus Forget(AudioObjectID object, const AudioObjectPropertyAddress *address, AudioObjectPropertyListenerProc proc, void *client,
                       AudioObjectPropertyListenerBlock block) {
    if (!address) return kAudioHardwareIllegalOperationError;
    void *freed[2] = {NULL, NULL};
    os_unfair_lock_lock(&Lock);
    for (int i = 0; i < MostListeners; i++) {
        Listener *each = &Listeners[i];
        if (!each->used || each->object != object || memcmp(&each->address, address, sizeof *address) != 0) continue;
        if (proc ? (each->proc != proc || each->client != client) : !each->block) continue;
        freed[0] = each->block, freed[1] = each->queue;
        *each = (Listener){0};
        break;
    }
    os_unfair_lock_unlock(&Lock);
    for (int i = 0; i < 2; i++)
        if (freed[i]) CFRelease(freed[i]);
    return 0;
}

static OSStatus AddListener(AudioObjectID object, const AudioObjectPropertyAddress *address, AudioObjectPropertyListenerProc proc, void *client) {
    OSStatus status = Listen_(object, address, proc, client, NULL, NULL);
    Said(__builtin_return_address(0), "listen", object, address, status, 0);
    return status;
}

static OSStatus RemoveListener(AudioObjectID object, const AudioObjectPropertyAddress *address, AudioObjectPropertyListenerProc proc, void *client) {
    Said(__builtin_return_address(0), "forget", object, address, 0, 0);
    return Forget(object, address, proc, client, NULL);
}

static OSStatus AddListenerBlock(AudioObjectID object, const AudioObjectPropertyAddress *address, dispatch_queue_t queue, AudioObjectPropertyListenerBlock block) {
    OSStatus status = Listen_(object, address, NULL, NULL, queue, block);
    Said(__builtin_return_address(0), "listen-block", object, address, status, 0);
    return status;
}

static OSStatus RemoveListenerBlock(AudioObjectID object, const AudioObjectPropertyAddress *address, dispatch_queue_t queue, AudioObjectPropertyListenerBlock block) {
    Said(__builtin_return_address(0), "forget-block", object, address, 0, 0);
    return Forget(object, address, NULL, NULL, block);
}

static OSStatus CreateProc(AudioObjectID device, AudioDeviceIOProc proc, void *client, AudioDeviceIOProcID *identifier) {
    OSStatus status = Create(device, proc, client, nil, identifier);
    Said(__builtin_return_address(0), "io-procedure", device, NULL, status, 0);
    return status;
}

static OSStatus CreateBlock(AudioDeviceIOProcID *identifier, AudioObjectID device, dispatch_queue_t queue, AudioDeviceIOBlock block) {
    OSStatus status = Create(device, NULL, NULL, block, identifier);
    Said(__builtin_return_address(0), "io-block", device, NULL, status, 0);
    return status;
}

static OSStatus DestroyProc(AudioObjectID device, AudioDeviceIOProcID identifier) {
    OSStatus status = Destroy(device, identifier);
    Said(__builtin_return_address(0), "io-procedure-gone", device, NULL, status, 0);
    return status;
}

static OSStatus StartDevice(AudioObjectID device, AudioDeviceIOProcID identifier) {
    OSStatus status = Start(device, identifier);
    Said(__builtin_return_address(0), "start", device, NULL, status, 0);
    return status;
}

static OSStatus StartAtTime(AudioObjectID device, AudioDeviceIOProcID identifier, AudioTimeStamp *requested, UInt32 flags) {
    OSStatus status = Start(device, identifier);
    Said(__builtin_return_address(0), "start-at", device, NULL, status, 0);
    return status;
}

static OSStatus StopDevice(AudioObjectID device, AudioDeviceIOProcID identifier) {
    OSStatus status = Stop(device, identifier);
    Said(__builtin_return_address(0), "stop", device, NULL, status, 0);
    return status;
}

// The hardware's time: sample 0 is when the clock started, and the samples run at the rate exactly.
static OSStatus CurrentTime(AudioObjectID device, AudioTimeStamp *time) {
    if (!IsDevice(device)) return kAudioHardwareBadDeviceError;
    if (!Running || !time) return kAudioHardwareNotRunningError;
    uint64_t host = mach_absolute_time();
    *time = (AudioTimeStamp){.mSampleTime = host > StartedAt ? Seconds(host - StartedAt) * Rate : 0, .mHostTime = host, .mRateScalar = 1,
                             .mFlags = kAudioTimeStampSampleTimeValid | kAudioTimeStampHostTimeValid | kAudioTimeStampRateScalarValid};
    return 0;
}

static OSStatus TranslateTime(AudioObjectID device, const AudioTimeStamp *from, AudioTimeStamp *to) {
    if (!IsDevice(device)) return kAudioHardwareBadDeviceError;
    if (!Running || !from || !to) return kAudioHardwareNotRunningError;
    UInt32 wanted = to->mFlags;
    Float64 sample = from->mFlags & kAudioTimeStampSampleTimeValid ? from->mSampleTime
                     : from->mHostTime > StartedAt ? Seconds(from->mHostTime - StartedAt) * Rate : -Seconds(StartedAt - from->mHostTime) * Rate;
    uint64_t host = from->mFlags & kAudioTimeStampHostTimeValid ? from->mHostTime
                    : sample >= 0 ? StartedAt + Ticks(sample / Rate) : StartedAt - Ticks(-sample / Rate);
    *to = (AudioTimeStamp){.mSampleTime = sample, .mHostTime = host, .mRateScalar = 1,
                           .mFlags = wanted ? wanted & (kAudioTimeStampSampleTimeValid | kAudioTimeStampHostTimeValid | kAudioTimeStampRateScalarValid)
                                            : kAudioTimeStampSampleTimeValid | kAudioTimeStampHostTimeValid | kAudioTimeStampRateScalarValid};
    return 0;
}

static OSStatus NearestStartTime(AudioObjectID device, AudioTimeStamp *requested, UInt32 flags) {
    return IsDevice(device) ? (Running ? 0 : kAudioHardwareNotRunningError) : kAudioHardwareBadDeviceError;
}

static OSStatus CreateAggregate(CFDictionaryRef description, AudioObjectID *device) {
    if (!description || !device) return kAudioHardwareIllegalOperationError;
    // It has the directions of the devices it is made of, as the Mac's aggregates do: AudioToolbox makes one of the
    // speaker alone for a session that only plays (measured, AVAudioSessionCategoryPlayback), and with an input there
    // it never started its output.
    NSArray *made = ((__bridge NSDictionary *)description)[@"subdevices"];
    BOOL hears = ![made isKindOfClass:NSArray.class], speaks = hears;
    for (NSDictionary *each in hears ? @[] : made) {
        AudioObjectID named = [each isKindOfClass:NSDictionary.class] ? DeviceNamed((__bridge CFStringRef)each[@"uid"]) : kAudioObjectUnknown;
        hears = hears || named == Microphone;
        speaks = speaks || named == Speaker;
    }
    int free = -1;
    os_unfair_lock_lock(&Lock);
    for (int i = 0; i < MostAggregates && free < 0; i++)
        if (!Aggregates[i].described) free = i;
    if (free >= 0) {
        Aggregates[free].hears = hears, Aggregates[free].speaks = speaks;
        Aggregates[free].described = CFDictionaryCreateCopy(NULL, description);
        Aggregates[free].identifier = NextAggregate;
        NextAggregate += 4;
        *device = Aggregates[free].identifier;
    }
    os_unfair_lock_unlock(&Lock);
    if (free < 0) {
        Said(__builtin_return_address(0), "aggregate", kAudioObjectUnknown, NULL, kAudioHardwareIllegalOperationError, 0);
        return kAudioHardwareIllegalOperationError;
    }
    if (Talks) fprintf(stderr, "attrapp-audio aggregate %s\n", ((__bridge NSDictionary *)description).description.UTF8String);
    Said(__builtin_return_address(0), "aggregate", *device, NULL, 0, 0);
    Tell(System, Devices);
    return 0;
}

static OSStatus DestroyAggregate(AudioObjectID device) {
    BOOL known = IsAggregate(device);
    Said(__builtin_return_address(0), "aggregate-gone", device, NULL, known ? 0 : kAudioHardwareBadDeviceError, 0);
    if (!known) return kAudioHardwareBadDeviceError;
    os_unfair_lock_lock(&Lock);
    for (int i = 0; i < MostProcedures; i++)
        if (Procedures[i].used && Procedures[i].device == device) Procedures[i].running = NO;
    const int place = Place(device);
    CFDictionaryRef before = place >= 0 ? Aggregates[place].described : NULL;
    if (place >= 0) Aggregates[place].described = NULL;
    os_unfair_lock_unlock(&Lock);
    if (before) CFRelease(before);
    Tell(System, Devices);
    return 0;
}

static OSStatus Unload(void) { return 0; }

// An interruption, as a phone's audio server makes one when a call comes in. session.json in the same folder says
// whether the device's audio is interrupted, and a timer of the library's reads it four times a second:
//     {"interrupted": true, "reason": 0}         from now on; reason is what AVAudioSessionInterruptionReasonKey says
//     {"interrupted": false, "resume": true}     no longer; resume is AVAudioSessionInterruptionOptionShouldResume
// When one begins, the app's audio stops, as a phone's server stops it: the audio queues that run are paused with
// AudioQueuePause, the I/O units started with AudioOutputUnitStart are stopped with AudioOutputUnitStop, and
// AUAudioUnits such as AVAudioEngine's output unit (AUHALOutputUnit, which AVAudioEngine starts with
// -startHardwareAndReturnError:) with -stopHardware. AVAudioEngine hears of it through its own listener of the unit's
// running state, and is no longer running (measured). AVAudioPlayer plays through an audio queue: told of the
// interruption, it says it is paused, but its queue went on sounding until something stopped it (measured), which on a
// phone is the server. The hardware itself does not stop under AudioToolbox: told that its I/O stopped abnormally
// (kAudioDevicePropertyIOStoppedAbnormally), AudioToolbox's mix engine locked itself up for good (measured). Then, if
// the app's audio session is active, the library tells the app as a phone does, with the session as the notifications'
// object, on a serial queue that is not the main one, as the session posts its own (AudioSession's is
// "com.apple.AVAudioSessionNotification"; read):
//   - AVAudioSessionInterruptionNotification, began with its reason. AVAudioPlayer and AVAudioRecorder pause themselves
//     on it and tell their delegates (measured).
//   - The session made inactive with -setActive:NO, which in a Simulator posts nothing (measured), so that isActive is
//     NO as on a phone, where the interruption is the session's deactivation.
//   - AVAudioSessionDidBecomeInactiveNotification with an AVAudioSessionDeactivationContext of source 2 (the system)
//     and an AVAudioSessionInterruptionContext of the reason: iOS 27's SDK names these two as what replaces the first,
//     and the runtime's session never posts them itself (measured). The contexts are made with their own initializers,
//     as the system makes them.
// AVPlayer is paused too, as a phone's player pauses itself (see WatchPlayers below).
// When it ends, a process that was told of the beginning is told AVAudioSessionInterruptionNotification, ended with
// ShouldResume or not, and AVAudioSessionResumptionRecommendationNotification with an AVAudioSessionResumptionContext
// that recommends the same. Nothing starts again by itself. A process that starts while the audio is interrupted is not
// told of it. Asked for its session to be active while the audio is interrupted, an app is refused, as a phone's server
// refuses one while a call has the audio (see Activated below).

@interface NSObject (AttrappAudioSession)
+ (id)sharedInstance;
- (BOOL)isActive;
- (BOOL)setActive:(BOOL)active error:(NSError **)error;
- (instancetype)initWithReason:(NSUInteger)reason wasSuspended:(BOOL)suspended;
- (instancetype)initWithSource:(NSInteger)source interruptionContext:(id)interruption;
- (instancetype)initWithRecommendation:(NSInteger)recommendation;
- (float)rate;
- (id)currentItem;
- (NSArray *)tracks;
- (id)assetTrack;
- (NSString *)mediaType;
- (NSArray *)inputs;
- (NSArray *)outputs;
- (id)currentRoute;
- (NSString *)portType;
- (NSString *)portName;
- (NSString *)UID;
- (NSString *)category;
- (NSString *)mode;
- (NSUInteger)categoryOptions;
- (instancetype)initWithRawDescription:(NSDictionary *)raw owningSession:(id)session;
@end

static NSString *SessionFile;
static struct timespec SessionWritten;
static BOOL Interrupted;                // told that an interruption began, and not yet that it ended
static BOOL (*StartHardware)(id, SEL, NSError **);
static void (*StopHardware)(id, SEL);

static BOOL HardwareStarted(id unit, SEL selector, NSError **error) {
    BOOL started = StartHardware(unit, selector, error);
    if (started) @synchronized(Hardware) { [Hardware addObject:unit]; }
    return started;
}

static void HardwareStopped(id unit, SEL selector) {
    @synchronized(Hardware) { [Hardware removeObject:unit]; }
    StopHardware(unit, selector);
}

// AUHALOutputUnit is AudioToolboxCore's, which AudioToolbox loads, so it is there when the library starts.
static void WatchHardware(void) {
    Class units = objc_getClass("AUHALOutputUnit");
    Method start = units ? class_getInstanceMethod(units, @selector(startHardwareAndReturnError:)) : NULL;
    Method stop = units ? class_getInstanceMethod(units, @selector(stopHardware)) : NULL;
    if (!start || !stop) {
        NSLog(@"attrapp-audio: no AUHALOutputUnit to watch; an interruption will not stop AVAudioEngine");
        return;
    }
    Hardware = [NSHashTable weakObjectsHashTable];
    StartHardware = (BOOL (*)(id, SEL, NSError **))method_setImplementation(start, (IMP)HardwareStarted);
    StopHardware = (void (*)(id, SEL))method_setImplementation(stop, (IMP)HardwareStopped);
}

// AVPlayer plays through an audio queue that MediaToolbox starts with AudioQueueStartWithFlags, which the library does
// not see, and the runtime's MediaToolbox has no link to the session's interruptions: an AVPlayer played on through
// one (measured). On a phone the player pauses, and AVPlayer says why: its rate changed for the reason
// AVPlayerRateDidChangeReasonAudioSessionInterrupted. AVPlayer has its own way to set a rate with one of FigPlayer's
// reasons, and turns reason 13 into that one (read: -_rateDidChangeNotificationPayloadForFigRateChangeReason:...). So
// the library keeps the players that were set to play, weakly, and pauses those that play that way. Nothing plays them
// again: on a phone the app does when the interruption ends saying it should resume.
typedef struct { int64_t value; int32_t timescale; uint32_t flags; int64_t epoch; } Time;    // CMTime
// FigPlaybackRateChangeReason, as the runtime's FigPlaybackRateChangeReasonGetDescription names them: 12
// StopForRouteChange, 13 StopForInterruption.
enum { StopForRouteChange = 12, AudioSessionInterrupted = 13 };
static NSHashTable *Players;            // the AVPlayers that were set to play, held weakly
static SEL SetRateSelector;
static void (*SetRate)(id, SEL, float, Time, BOOL, int, BOOL);

static void RateSet(id player, SEL selector, float rate, Time ramp, BOOL immediately, int reason, BOOL coordinated) {
    if (rate != 0) @synchronized(Players) { [Players addObject:player]; }
    SetRate(player, selector, rate, ramp, immediately, reason, coordinated);
}

// AVPlayer is AVFCore's, which AVFoundation loads, so it is there when the library starts in an app that links it.
static void WatchPlayers(void) {
    Class players = objc_getClass("AVPlayer");
    SetRateSelector = sel_registerName("_setRate:withVolumeRampDuration:playImmediately:rateChangeReason:affectsCoordinatedPlayback:");
    Method method = players ? class_getInstanceMethod(players, SetRateSelector) : NULL;
    if (!players) return;
    if (!method || strcmp(method_getTypeEncoding(method), "v56@0:8f16{?=qiIq}20B44i48B52") != 0) {
        NSLog(@"attrapp-audio: AVPlayer is not as the library knows it; an interruption will not pause it");
        return;
    }
    Players = [NSHashTable weakObjectsHashTable];
    SetRate = (void (*)(id, SEL, float, Time, BOOL, int, BOOL))method_setImplementation(method, (IMP)RateSet);
}

// When the route an AVPlayer plays to goes, as headphones unplugged, a phone's server pauses the player: MediaToolbox
// pauses a player on a route's removal unless it was told not to where its item has no sound
// (kFigPlayerProperty_DisableAutoPauseOnRouteRemovalIfNoAudio, AVPlayer's -_setDisallowsAutoPauseOnRouteRemovalIfNoAudio:).
// The library pauses the players that play, with the reason StopForRouteChange, of which AVPlayer tells the app no
// reason of its own (read: -_rateDidChangeNotificationPayloadForFigRateChangeReason:rateChangeIdentifier:...
// gives an empty payload for 12). AVAudioPlayer is not paused, as on a phone: the app pauses it itself.
// PauseForRoute() returns how many it paused.
static BOOL Pausable(id player) {
    SEL disallows = sel_registerName("_disallowsAutoPauseOnRouteRemovalIfNoAudio");
    if (![player respondsToSelector:disallows] || !((BOOL (*)(id, SEL))objc_msgSend)(player, disallows)) return YES;
    for (id track in [[player currentItem] tracks])
        if ([[[track assetTrack] mediaType] isEqual:@"soun"]) return YES;     // AVMediaTypeAudio
    return NO;
}

static int PauseForRoute(void) {
    NSArray *players = nil;
    if (Players) @synchronized(Players) { players = Players.allObjects; }
    int paused = 0;
    for (id player in players)
        if ([player rate] != 0 && Pausable(player)) SetRate(player, SetRateSelector, 0, (Time){0, 1, 1, 0}, NO, StopForRouteChange, NO), paused++;
    return paused;
}

static OSStatus UnitStart(AudioUnit unit) {
    OSStatus status = AudioOutputUnitStart(unit);
    if (status == 0) {
        os_unfair_lock_lock(&Lock);
        BOOL known = NO;
        for (int i = 0; i < MostUnits; i++) known = known || Units[i] == unit;
        for (int i = 0; i < MostUnits && !known; i++)
            if (!Units[i]) Units[i] = unit, known = YES;
        os_unfair_lock_unlock(&Lock);
    }
    return status;
}

static void Queued(AudioQueueRef queue, BOOL runs) {
    os_unfair_lock_lock(&Lock);
    BOOL known = NO;
    for (int i = 0; i < MostQueues; i++)
        if (Queues[i] == queue) {
            if (!runs) Queues[i] = NULL;
            known = YES;
        }
    for (int i = 0; i < MostQueues && runs && !known; i++)
        if (!Queues[i]) Queues[i] = queue, known = YES;
    os_unfair_lock_unlock(&Lock);
}

static OSStatus QueueStart(AudioQueueRef queue, const AudioTimeStamp *at) {
    OSStatus status = AudioQueueStart(queue, at);
    if (status == 0) Queued(queue, YES);
    return status;
}

static OSStatus QueuePause(AudioQueueRef queue) {
    Queued(queue, NO);
    return AudioQueuePause(queue);
}

static OSStatus QueueStop(AudioQueueRef queue, Boolean now) {
    Queued(queue, NO);
    return AudioQueueStop(queue, now);
}

static OSStatus QueueDispose(AudioQueueRef queue, Boolean now) {
    Queued(queue, NO);
    return AudioQueueDispose(queue, now);
}

static OSStatus UnitStop(AudioUnit unit) {
    os_unfair_lock_lock(&Lock);
    for (int i = 0; i < MostUnits; i++)
        if (Units[i] == unit) Units[i] = NULL;
    os_unfair_lock_unlock(&Lock);
    return AudioOutputUnitStop(unit);
}

static NSString *Exported(const char *name, NSString *otherwise) {
    void *symbol = dlsym(RTLD_DEFAULT, name);
    return symbol && *(void **)symbol ? (__bridge NSString *)*(void **)symbol : otherwise;
}

static void Interrupt(BOOL begins, NSDictionary *said) {
    int stopped = 0, paused = 0, halted = 0;
    if (begins) {
        AudioUnit running[MostUnits];
        AudioQueueRef queues[MostQueues];
        os_unfair_lock_lock(&Lock);
        for (int i = 0; i < MostUnits; i++)
            if (Units[i]) running[stopped++] = Units[i], Units[i] = NULL;
        for (int i = 0; i < MostQueues; i++)
            if (Queues[i]) queues[paused++] = Queues[i], Queues[i] = NULL;
        os_unfair_lock_unlock(&Lock);
        for (int i = 0; i < paused; i++) AudioQueuePause(queues[i]);
        for (int i = 0; i < stopped; i++) AudioOutputUnitStop(running[i]);
        NSArray *started = nil;
        if (Hardware) @synchronized(Hardware) { started = Hardware.allObjects; }
        for (id unit in started) [unit stopHardware];
        stopped += (int)started.count;
        NSArray *players = nil;
        if (Players) @synchronized(Players) { players = Players.allObjects; }
        for (id player in players)
            if ([player rate] != 0) SetRate(player, SetRateSelector, 0, (Time){0, 1, 1, 0}, NO, AudioSessionInterrupted, NO), halted++;
    }
    // The session is asked only where the app has one: asking for it would make one.
    Class sessions = Asked ? NSClassFromString(@"AVAudioSession") : Nil;
    id session = sessions ? [sessions sharedInstance] : nil;
    BOOL active = [session respondsToSelector:@selector(isActive)] && [session isActive];
    NSUInteger reason = [said[@"reason"] isKindOfClass:NSNumber.class] ? [said[@"reason"] unsignedIntegerValue] : 0;
    BOOL resume = [said[@"resume"] isKindOfClass:NSNumber.class] && [said[@"resume"] boolValue];
    if (begins ? !active || Interrupted : !Interrupted) {
        if (begins)
            NSLog(@"attrapp-audio: the audio is interrupted; %d audio queues paused, %d I/O units stopped, %d players paused; the session is %@, so nothing is told",
                  paused, stopped, halted, session ? (active ? @"told already" : @"not active") : @"not there");
        return;
    }
    Interrupted = begins;
    NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
    NSString *type = Exported("AVAudioSessionInterruptionTypeKey", @"AVAudioSessionInterruptionTypeKey");
    NSError *error = nil;
    BOOL inactive = NO;
    if (begins) {
        [center postNotificationName:Exported("AVAudioSessionInterruptionNotification", @"AVAudioSessionInterruptionNotification") object:session
                            userInfo:@{type: @1, Exported("AVAudioSessionInterruptionReasonKey", @"AVAudioSessionInterruptionReasonKey"): @(reason)}];
        inactive = [session setActive:NO error:&error];
        id interruption = [[NSClassFromString(@"AVAudioSessionInterruptionContext") alloc] initWithReason:reason wasSuspended:NO];
        id context = [[NSClassFromString(@"AVAudioSessionDeactivationContext") alloc] initWithSource:2 interruptionContext:interruption];
        if (context)
            [center postNotificationName:Exported("AVAudioSessionDidBecomeInactiveNotification", @"AVAudioSessionDidBecomeInactiveNotification") object:session
                                userInfo:@{Exported("AVAudioSessionDeactivationContextKey", @"AVAudioSessionDeactivationContextKey"): context}];
    } else {
        [center postNotificationName:Exported("AVAudioSessionInterruptionNotification", @"AVAudioSessionInterruptionNotification") object:session
                            userInfo:@{type: @0, Exported("AVAudioSessionInterruptionOptionKey", @"AVAudioSessionInterruptionOptionKey"): @(resume ? 1 : 0)}];
        id context = [[NSClassFromString(@"AVAudioSessionResumptionContext") alloc] initWithRecommendation:resume ? 1 : 0];
        if (context)
            [center postNotificationName:Exported("AVAudioSessionResumptionRecommendationNotification", @"AVAudioSessionResumptionRecommendationNotification")
                                  object:session userInfo:@{Exported("AVAudioSessionResumptionContextKey", @"AVAudioSessionResumptionContextKey"): context}];
    }
    if (begins)
        NSLog(@"attrapp-audio: the audio is interrupted; %d audio queues paused, %d I/O units stopped, %d players paused; the app was told, reason %lu; the session %@",
              paused, stopped, halted, (unsigned long)reason, inactive ? @"made inactive" : [NSString stringWithFormat:@"stayed active: %@", error]);
    else
        NSLog(@"attrapp-audio: the audio is no longer interrupted; the app was told, %@", resume ? @"should resume" : @"should not resume");
}

static void ReadSession(void) {
    struct stat status;
    BOOL exists = stat(SessionFile.fileSystemRepresentation, &status) == 0;
    struct timespec written = exists ? status.st_mtimespec : (struct timespec){0};
    if (written.tv_sec == SessionWritten.tv_sec && written.tv_nsec == SessionWritten.tv_nsec) return;
    SessionWritten = written;
    NSData *data = exists ? [NSData dataWithContentsOfFile:SessionFile] : nil;
    NSDictionary *said = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
    if (![said isKindOfClass:NSDictionary.class]) said = @{};
    Interrupt([said[@"interrupted"] isKindOfClass:NSNumber.class] && [said[@"interrupted"] boolValue], said);
}

// A session asked to be active while the device's audio is interrupted: refused, as a phone's server refuses an app
// while a call has the audio, with AVAudioSessionErrorCodeInsufficientPriority ('!pri') and "Session activation
// failed", as developers' reports of phones show it (a phone was not compared here), unless the session mixes with
// others: the Ambient category does, and the options MixWithOthers, DuckOthers and InterruptSpokenAudioAndMixWithOthers
// make the other categories do. The session stays as it was. It goes for an app that was told the interruption began
// and for one started during it, which was told nothing, until session.json says it has ended; the file is read at
// each asking, not at the timer's next look. Sound an app starts without asking, an audio queue or an AVAudioPlayer told
// to play, is not refused.
static BOOL (*SetActive)(id, SEL, BOOL, NSError **);
static BOOL (*SetActiveWithOptions)(id, SEL, BOOL, NSUInteger, NSError **);

static BOOL Refused(id session, NSError **error) {
    NSData *data = SessionFile ? [NSData dataWithContentsOfFile:SessionFile] : nil;
    NSDictionary *said = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
    if (![said isKindOfClass:NSDictionary.class] || ![said[@"interrupted"] isKindOfClass:NSNumber.class] || ![said[@"interrupted"] boolValue]) return NO;
    NSUInteger mixes = 0x1 | 0x2 | 0x11;    // MixWithOthers, DuckOthers, InterruptSpokenAudioAndMixWithOthers
    if ([[session category] isEqualToString:Exported("AVAudioSessionCategoryAmbient", @"AVAudioSessionCategoryAmbient")] || ([session categoryOptions] & mixes))
        return NO;
    if (error) *error = [NSError errorWithDomain:NSOSStatusErrorDomain code:561017449 userInfo:@{NSLocalizedDescriptionKey: @"Session activation failed"}];
    NSLog(@"attrapp-audio: the app asked for its session to be active during an interruption, in %@, which does not mix with others; refused, insufficient priority",
          [session category]);
    return YES;
}

static BOOL Activated(id session, SEL selector, BOOL active, NSError **error) {
    return active && Refused(session, error) ? NO : SetActive(session, selector, active, error);
}

static BOOL ActivatedWithOptions(id session, SEL selector, BOOL active, NSUInteger options, NSError **error) {
    return active && Refused(session, error) ? NO : SetActiveWithOptions(session, selector, active, options, error);
}

static void WatchActivation(void) {
    Class class = objc_getClass("AVAudioSession");
    Method plain = class ? class_getInstanceMethod(class, @selector(setActive:error:)) : NULL;
    Method optioned = class ? class_getInstanceMethod(class, sel_registerName("setActive:withOptions:error:")) : NULL;
    if (plain) SetActive = (BOOL (*)(id, SEL, BOOL, NSError **))method_setImplementation(plain, (IMP)Activated);
    if (optioned) SetActiveWithOptions = (BOOL (*)(id, SEL, BOOL, NSUInteger, NSError **))method_setImplementation(optioned, (IMP)ActivatedWithOptions);
}

// The device's volume as the app reads it, and its observers told when it changes, as a phone's session tells them:
// the runtime's session reads the new volume from the device's audio settings and changes outputVolume without telling
// anyone (measured: no key-value observing and no notification). The library looks four times a second, once the
// process has asked the hardware something. For an observer that asks for the old value, outputVolume says the old one
// until it has been told that it will change, on the thread that tells it only: read on another thread at that moment,
// a global old value had the app read the volume go back for an instant (audio-32).
// The volume it says is the settings' own percent. The runtime's session rounds it to twentieths: the device at 37, 81
// and 56 read as 0.35, 0.80 and 0.55, while what the app played was at 0.37, 0.81 and 0.56 (volumekeys-5). A phone's
// says the volume itself, 0.375 after six presses of the key, and an app that reads the volume and puts it back, as one
// that rings for a watch does, would move it here by up to 0.02.
static float (*OutputVolume)(id, SEL);
static __thread float Shown = NAN;      // what outputVolume says on this thread while the observers are told it will change
static float LastVolume = NAN;
static float DeviceVolume(void);

// The settings' volume, read again only when the file has changed since it was last read.
static float SettingsVolume(void) {
    static os_unfair_lock lock = OS_UNFAIR_LOCK_INIT;
    static struct timespec read;
    static float volume = NAN;
    const char *settings = getenv("SIMULATOR_AUDIO_SETTINGS_PATH");
    struct stat status;
    if (!settings || stat(settings, &status) != 0) return NAN;
    os_unfair_lock_lock(&lock);
    if (status.st_mtimespec.tv_sec != read.tv_sec || status.st_mtimespec.tv_nsec != read.tv_nsec) {
        read = status.st_mtimespec;
        volume = DeviceVolume();
    }
    const float now = volume;
    os_unfair_lock_unlock(&lock);
    return now;
}

static float SaidVolume(id session, SEL selector) {
    const float settings = SettingsVolume();
    return isnan(settings) ? OutputVolume(session, selector) : settings;
}

static float ShownVolume(id session, SEL selector) {
    const float shown = Shown;
    return isnan(shown) ? SaidVolume(session, selector) : shown;
}

static void WatchVolume(void) {
    Class class = objc_getClass("AVAudioSession");
    Method method = class ? class_getInstanceMethod(class, sel_registerName("outputVolume")) : NULL;
    if (method) OutputVolume = (float (*)(id, SEL))method_setImplementation(method, (IMP)ShownVolume);
}

static void TellVolume(void) {
    if (!Asked || !OutputVolume) return;
    id session = [objc_getClass("AVAudioSession") sharedInstance];
    const float now = SaidVolume(session, sel_registerName("outputVolume"));
    if (!isnan(LastVolume) && now != LastVolume) {
        Shown = LastVolume;
        [session willChangeValueForKey:@"outputVolume"];
        Shown = NAN;
        [session didChangeValueForKey:@"outputVolume"];
        NSLog(@"attrapp-audio: the device's volume is %.2f; the app's observers were told", now);
    }
    LastVolume = now;
}

// MPVolumeView's slider, as a phone's audio server makes it work. MediaPlayer's system data source
// (MPVolumeControllerSystemDataSource, behind MPVolumeView's slider and MPVolumeController) asks MediaExperience's
// AVSystemController for the volume, its category and whether it can be set, and sets it there. In a Simulator
// +[AVSystemController sharedAVSystemController] is nil, so the source has no category, its reload does nothing, and
// it says it is not available: capabilities 0, volume 0 (measured, and read: -_reload returns when it has no
// category). MPVolumeView then makes no slider, and an app that sets the volume with the view's slider, as apps do
// that turn it up themselves, finds none (measured). On a phone the server says the speaker's volume can be set. So
// the source's reload, whose work is to ask AVSystemController and hand on what it says, is the library's: it tells
// the source what the server would, through the source's own methods: capabilities 3, relative and absolute
// (absolute, 2, is what makes the source available, read: -updateVolumeControlCapabilities:; that a phone's speaker
// has both is inferred), the category Audio/Video, and the device's volume, sim_volume in the device's audio settings
// (the file SIMULATOR_AUDIO_SETTINGS_PATH names), which it reads rather than make the app a session. The source's own
// reload, given a category, went on to ask the AVSystemController that is not there and set the capabilities back to
// 0 (measured). As on a phone, where the reload asks on a queue of its own and answers on the main queue (read), the
// answer comes on the main queue a moment after the source is made: by then the controller and the slider that made
// it listen, and the slider shows the volume. Told at once instead, while the source was being made, the controller
// heard it and the slider never did, and read 0 (measured). When the app sets the volume through the source, by the slider or MPVolumeController, the source keeps
// it as before and the library sets the device's volume as SpringBoard sets it, with its notify state
// (com.apple.springboard.volumestate, a percent): CoreSimulatorBridge writes that into the device's audio settings,
// and every app's session reads it there, as every app on a phone hears the server's new volume. When the device's
// volume changes, the sources are told on the main queue, as AVSystemController's notifications reach them.
@interface NSObject (AttrappVolumeControl)
- (void)updateVolumeControlCapabilities:(unsigned)capabilities;
- (void)_setVolumeAudioCategory:(NSString *)category;
- (void)updateVolume:(float)volume silenceVolumeHUD:(BOOL)silence;
@end

enum { VolumeRelative = 1, VolumeAbsolute = 2 };  // the source's capabilities
static NSHashTable *Sources;            // MediaPlayer's system volume data sources, held weakly, used on the main queue
static void (*SetSourceVolume)(id, SEL, float);
static float SourcesVolume = NAN;       // what the sources were last told, on the timer's queue
static struct timespec VolumeWritten;   // the settings file as it was when last read for them

// The device's volume as its audio settings say, 0 to 1, or NAN where they do not say.
static float DeviceVolume(void) {
    const char *settings = getenv("SIMULATOR_AUDIO_SETTINGS_PATH");
    NSDictionary *set = settings ? [NSDictionary dictionaryWithContentsOfFile:@(settings)] : nil;
    return [set[@"sim_volume"] isKindOfClass:NSNumber.class] ? [set[@"sim_volume"] floatValue] / 100 : NAN;
}

static void Seed(id source, float volume) {
    [source updateVolumeControlCapabilities:VolumeRelative | VolumeAbsolute];
    [source _setVolumeAudioCategory:@"Audio/Video"];
    if (!isnan(volume)) [source updateVolume:volume silenceVolumeHUD:YES];
}

static void Reloaded(id source, SEL selector) {
    dispatch_async(dispatch_get_main_queue(), ^{
        [Sources addObject:source];
        Seed(source, DeviceVolume());
    });
}

static void SourceVolumeSet(id source, SEL selector, float volume) {
    SetSourceVolume(source, selector, volume);
    const uint64_t percent = (uint64_t)lroundf(fminf(fmaxf(volume, 0), 1) * 100);
    int token = 0;
    if (notify_register_check("com.apple.springboard.volumestate", &token) != NOTIFY_STATUS_OK) {
        NSLog(@"attrapp-audio: the app set the volume to %llu%%, and SpringBoard's state could not be set (notify status %u)", percent,
              notify_register_check("com.apple.springboard.volumestate", &token));
        return;
    }
    notify_set_state(token, percent);
    notify_cancel(token);
    notify_post("com.apple.springboard.volumestate");
    NSLog(@"attrapp-audio: the app set the device's volume to %llu%%, as a phone's server lets it", percent);
}

// On the timer's queue: the sources told when the device's volume changes, whoever changed it.
static void TellSources(void) {
    const char *settings = getenv("SIMULATOR_AUDIO_SETTINGS_PATH");
    struct stat status;
    if (!Sources || !settings || stat(settings, &status) != 0) return;
    if (status.st_mtimespec.tv_sec == VolumeWritten.tv_sec && status.st_mtimespec.tv_nsec == VolumeWritten.tv_nsec) return;
    VolumeWritten = status.st_mtimespec;
    const float now = DeviceVolume();
    if (isnan(now) || now == SourcesVolume) return;
    SourcesVolume = now;
    dispatch_async(dispatch_get_main_queue(), ^{
        for (id source in Sources.allObjects) [source updateVolume:now silenceVolumeHUD:NO];
    });
}

// MPVolumeControllerSystemDataSource is MediaPlayer's, there when the library starts in an app that links MediaPlayer.
static void WatchVolumeControl(void) {
    Class sources = objc_getClass("MPVolumeControllerSystemDataSource");
    Method reload = sources ? class_getInstanceMethod(sources, sel_registerName("_reload")) : NULL;
    Method set = sources ? class_getInstanceMethod(sources, sel_registerName("setVolume:")) : NULL;
    if (!sources) return;
    BOOL known = reload && set && [sources instancesRespondToSelector:@selector(updateVolumeControlCapabilities:)]
        && [sources instancesRespondToSelector:@selector(_setVolumeAudioCategory:)]
        && [sources instancesRespondToSelector:@selector(updateVolume:silenceVolumeHUD:)];
    if (!known || strcmp(method_getTypeEncoding(set), "v20@0:8f16") != 0) {
        NSLog(@"attrapp-audio: MediaPlayer's volume data source is not as the library knows it; MPVolumeView's slider stays away");
        return;
    }
    Sources = [NSHashTable weakObjectsHashTable];
    method_setImplementation(reload, (IMP)Reloaded);
    SetSourceVolume = (void (*)(id, SEL, float))method_setImplementation(set, (IMP)SourceVolumeSet);
}

// Headphones, as a phone's audio server describes them. A Simulator's session makes its route from its category alone,
// the speaker and the built-in microphone, and never says that it changed (read: -[AVAudioSession currentRoute] is
// -initWithCategory:owningSession:; measured). On a phone the server describes the route in a dictionary that the
// session turns into AVAudioSessionRouteDescription with -initWithRawDescription:owningSession:, which the runtime's
// AudioSession has too: kMXAudioRoute_Headphone becomes AVAudioSessionPortHeadphones, kMXAudioRoute_MicrophoneWired
// AVAudioSessionPortHeadsetMic, kMXAudioRoute_HeadphonesBT AVAudioSessionPortBluetoothA2DP and kMXAudioRoute_HeadsetBT
// AVAudioSessionPortBluetoothHFP (measured). route.json in the same folder says whether they are in, and which:
//     {"headphones": true, "kind": "wired"}    {"headphones": true, "kind": "bluetooth", "name": "AirPods"}
// While they are, the route the app reads is the one a phone would give its category. Wired headphones with a
// microphone take the speaker's place, and their microphone the built-in one's where the category records. Bluetooth
// headphones with a microphone, as AirPods are, are used as a phone uses them (Apple's documentation of the category
// options): hands-free (HFP), output and input, where the category records and allows it, as the chat modes do by
// themselves; otherwise in stereo (A2DP), for output only, where the category only plays or allows it; otherwise not at
// all. The app's available inputs add the headphones' microphone while the route has it. Ports are named as a phone
// names them. Headphones that are in as the app opens are read as the library starts, so that the app's route begins
// with them and nothing is told of them, as on a phone: read on the first look a quarter of a second later instead,
// they were told to an app that had asked for its session by then as a new device (flight-audio-1). When they go in
// or out and the app's route changes with it, an app that has asked the hardware something
// is told AVAudioSessionRouteChangeNotification, with the reason (a new device, or the old one gone) and the route
// before, on the library's queue, as the session tells it on a phone. When they go, an AVPlayer that plays is paused
// first, as a phone's server pauses it (PauseForRoute() above); also in an app that never asked for its session, whose
// category plays to headphones of either kind. Nothing else changes: what the app plays is still kept, and a
// category's own change is not told.
enum { Unplugged, Wired, Bluetooth };
enum { AllowBluetoothHFP = 4, AllowBluetoothA2DP = 32 };  // AVAudioSessionCategoryOptions
static NSString *RouteFile;
static struct timespec RouteWritten;
static volatile int Headphones;
static NSString *HeadphonesName;  // Bluetooth headphones' name, read and written under @synchronized (RouteFile)
static id (*CurrentRoute)(id, SEL);
static id (*AvailableInputs)(id, SEL);

static NSDictionary *Port(int identifier, NSString *type, NSString *name, NSString *uid) {
    NSString *key = @"kMXSession_RouteDetailedDescriptionKey_";
    BOOL headphones = [@[@"kMXAudioRoute_Headphone", @"kMXAudioRoute_HeadphonesBT", @"kMXAudioRoute_HeadsetBT"] containsObject:type];
    return @{[key stringByAppendingString:@"ID"]: @(identifier), [key stringByAppendingString:@"PortType"]: type,
             [key stringByAppendingString:@"Name"]: name, [key stringByAppendingString:@"UID"]: uid,
             [key stringByAppendingString:@"IsHeadphones"]: @(headphones)};
}

static id Route(id session, SEL selector) {
    id route = CurrentRoute(session, selector);
    int headphones = Headphones;
    if (!headphones || !route) return route;
    NSArray *outputs = [route outputs], *inputs = [route inputs];
    if (headphones == Wired) {
        outputs = outputs.count ? @[Port(0x6870, @"kMXAudioRoute_Headphone", @"Headphones", @"Wired Headphones")] : @[];
        inputs = inputs.count ? @[Port(0x6d77, @"kMXAudioRoute_MicrophoneWired", @"Headset Microphone", @"Wired Microphone")] : @[];
    } else {
        NSString *name;
        @synchronized (RouteFile) {
            name = HeadphonesName ?: @"Headphones";
        }
        NSString *address = @"02:00:00:00:00:01";  // a locally administered address, a phone's UIDs are the device's
        NSUInteger options = [session categoryOptions];
        BOOL chat = [@[@"AVAudioSessionModeVoiceChat", @"AVAudioSessionModeVideoChat", @"AVAudioSessionModeGameChat"] containsObject:[session mode]];
        if (inputs.count && ((options & AllowBluetoothHFP) || chat)) {
            outputs = outputs.count ? @[Port(0x6268, @"kMXAudioRoute_HeadsetBT", name, [address stringByAppendingString:@"-tsco"])] : @[];
            inputs = @[Port(0x6268, @"kMXAudioRoute_MicrophoneBluetooth", name, [address stringByAppendingString:@"-tsco"])];
        } else if (outputs.count && (!inputs.count || (options & AllowBluetoothA2DP))) {
            NSMutableArray *own = [NSMutableArray array];
            for (id input in inputs) [own addObject:Port(0x6d62, @"kMXAudioRoute_MicrophoneBuiltIn", [input portName], [input UID])];
            outputs = @[Port(0x6261, @"kMXAudioRoute_HeadphonesBT", name, [address stringByAppendingString:@"-tacl"])];
            inputs = own;
        } else {
            return route;
        }
    }
    NSString *key = @"kMXSession_RouteDetailedDescriptionKey_";
    id plugged = [[objc_getClass("AVAudioSessionRouteDescription") alloc]
        initWithRawDescription:@{[key stringByAppendingString:@"Outputs"]: outputs, [key stringByAppendingString:@"Inputs"]: inputs} owningSession:session];
    return plugged ?: route;
}

// The headphones' microphone among the inputs the app may choose, while the route has it. Choosing one is not followed.
static id Inputs(id session, SEL selector) {
    NSArray *available = AvailableInputs(session, selector);
    if (!Headphones || ![available isKindOfClass:NSArray.class]) return available;
    NSMutableArray *ports = [available mutableCopy];
    for (id input in [[session currentRoute] inputs])
        if (![[ports valueForKey:@"UID"] containsObject:[input UID]]) [ports addObject:input];
    return ports;
}

static void WatchRoute(void) {
    Class class = objc_getClass("AVAudioSession");
    Method method = class ? class_getInstanceMethod(class, sel_registerName("currentRoute")) : NULL;
    Method available = class ? class_getInstanceMethod(class, sel_registerName("availableInputs")) : NULL;
    if (!method || !class_getInstanceMethod(objc_getClass("AVAudioSessionRouteDescription"), sel_registerName("initWithRawDescription:owningSession:")))
        return;
    CurrentRoute = (id (*)(id, SEL))method_setImplementation(method, (IMP)Route);
    if (available) AvailableInputs = (id (*)(id, SEL))method_setImplementation(available, (IMP)Inputs);
}

// A route in a few words, to know whether it changed: each port's type and UID.
static NSString *Described(id route) {
    NSMutableArray *ports = [NSMutableArray array];
    for (id port in [route outputs]) [ports addObject:[NSString stringWithFormat:@"out %@ %@", [port portType], [port UID]]];
    for (id port in [route inputs]) [ports addObject:[NSString stringWithFormat:@"in %@ %@", [port portType], [port UID]]];
    return [ports componentsJoinedByString:@", "];
}

static void ReadRoute(BOOL tell) {
    struct stat status;
    BOOL exists = stat(RouteFile.fileSystemRepresentation, &status) == 0;
    struct timespec written = exists ? status.st_mtimespec : (struct timespec){0};
    if (written.tv_sec == RouteWritten.tv_sec && written.tv_nsec == RouteWritten.tv_nsec) return;
    RouteWritten = written;
    NSData *data = exists ? [NSData dataWithContentsOfFile:RouteFile] : nil;
    NSDictionary *said = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
    if (![said isKindOfClass:NSDictionary.class]) said = nil;
    BOOL in = [said[@"headphones"] isKindOfClass:NSNumber.class] && [said[@"headphones"] boolValue];
    int now = !in ? Unplugged : [said[@"kind"] isEqual:@"bluetooth"] ? Bluetooth : Wired;
    NSString *name = [said[@"name"] isKindOfClass:NSString.class] && [said[@"name"] length] ? said[@"name"] : @"Headphones";
    NSString *was;
    @synchronized (RouteFile) {
        was = HeadphonesName;
    }
    if (now == Headphones && (now != Bluetooth || [name isEqualToString:was])) return;
    NSString *what = now == Unplugged ? @"out" : now == Wired ? @"wired, in" : [NSString stringWithFormat:@"Bluetooth, %@, in", name];
    // The session is asked only where the app has one: asking for it would make one.
    id session = tell && Asked && CurrentRoute ? [objc_getClass("AVAudioSession") sharedInstance] : nil;
    id before = session ? [session currentRoute] : nil;
    @synchronized (RouteFile) {
        HeadphonesName = name;
    }
    Headphones = now;
    if (!tell) {
        NSLog(@"attrapp-audio: headphones %@ as the app opens; its route begins with them", what);
        return;
    }
    BOOL changed = session && before && ![Described(before) isEqualToString:Described([session currentRoute])];
    int paused = now == Unplugged && (!session || changed) ? PauseForRoute() : 0;
    NSString *players = paused == 1 ? @"; an AVPlayer paused" : paused ? [NSString stringWithFormat:@"; %d AVPlayers paused", paused] : @"";
    if (!session || !before) {
        NSLog(@"attrapp-audio: headphones %@; the app has no audio session, so nothing is told%@", what, players);
        return;
    }
    if (!changed) {
        NSLog(@"attrapp-audio: headphones %@; the app's category keeps its route, so nothing is told", what);
        return;
    }
    NSString *reasonKey = Exported("AVAudioSessionRouteChangeReasonKey", @"AVAudioSessionRouteChangeReasonKey");
    NSString *beforeKey = Exported("AVAudioSessionRouteChangePreviousRouteKey", @"AVAudioSessionRouteChangePreviousRouteKey");
    [NSNotificationCenter.defaultCenter postNotificationName:Exported("AVAudioSessionRouteChangeNotification", @"AVAudioSessionRouteChangeNotification")
                                                      object:session userInfo:@{reasonKey: @(now ? 1 : 2), beforeKey: before}];
    NSLog(@"attrapp-audio: headphones %@; the app was told the route changed, %@%@", what, now ? @"a new device" : @"the old device gone", players);
}

static void WatchSession(void) {
    if (!Folder) return;
    SessionFile = [Folder stringByAppendingPathComponent:@"session.json"];
    RouteFile = [Folder stringByAppendingPathComponent:@"route.json"];
    struct stat status;
    if (stat(SessionFile.fileSystemRepresentation, &status) == 0) SessionWritten = status.st_mtimespec;
    ReadRoute(NO);
    static dispatch_source_t timer;
    dispatch_queue_t queue = dispatch_queue_create("attrapp.audio.session", DISPATCH_QUEUE_SERIAL);
    timer = dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER, 0, 0, queue);
    dispatch_source_set_timer(timer, dispatch_time(DISPATCH_TIME_NOW, 250 * NSEC_PER_MSEC), 250 * NSEC_PER_MSEC, 50 * NSEC_PER_MSEC);
    dispatch_source_set_event_handler(timer, ^{ @autoreleasepool { ReadSession(); ReadRoute(YES); TellVolume(); TellSources(); } });
    dispatch_resume(timer);
}

// The older API, turned into the same questions.

static AudioObjectPropertyAddress Older(UInt32 property, Boolean isInput, UInt32 channel) {
    return (AudioObjectPropertyAddress){property, isInput ? kAudioObjectPropertyScopeInput : kAudioObjectPropertyScopeOutput, channel};
}

static OSStatus HardwareGet(UInt32 property, UInt32 *size, void *data) {
    AudioObjectPropertyAddress address = {property, kAudioObjectPropertyScopeGlobal, 0};
    return Get(__builtin_return_address(0), System, &address, 0, NULL, size, data);
}

static OSStatus HardwareInfo(UInt32 property, UInt32 *size, Boolean *writable) {
    AudioObjectPropertyAddress address = {property, kAudioObjectPropertyScopeGlobal, 0};
    if (writable) *writable = false;
    return GetSize(System, &address, 0, NULL, size);
}

static OSStatus HardwareSet(UInt32 property, UInt32 size, const void *data) { return kAudioHardwareUnsupportedOperationError; }
static OSStatus HardwareListen(UInt32 property, AudioHardwarePropertyListenerProc proc, void *client) { return 0; }
static OSStatus HardwareForget(UInt32 property, AudioHardwarePropertyListenerProc proc) { return 0; }

static OSStatus DeviceGet(AudioObjectID device, UInt32 channel, Boolean isInput, UInt32 property, UInt32 *size, void *data) {
    AudioObjectPropertyAddress address = Older(property, isInput, channel);
    return Get(__builtin_return_address(0), device, &address, 0, NULL, size, data);
}

static OSStatus DeviceInfo(AudioObjectID device, UInt32 channel, Boolean isInput, UInt32 property, UInt32 *size, Boolean *writable) {
    AudioObjectPropertyAddress address = Older(property, isInput, channel);
    if (writable) *writable = Settable(device, property);
    return GetSize(device, &address, 0, NULL, size);
}

static OSStatus DeviceSet(AudioObjectID device, const AudioTimeStamp *when, UInt32 channel, Boolean isInput, UInt32 property, UInt32 size, const void *data) {
    AudioObjectPropertyAddress address = Older(property, isInput, channel);
    return Set(__builtin_return_address(0), device, &address, size, data);
}

static OSStatus DeviceListen(AudioObjectID device, UInt32 channel, Boolean isInput, UInt32 property, AudioDevicePropertyListenerProc proc, void *client) { return 0; }
static OSStatus DeviceForget(AudioObjectID device, UInt32 channel, Boolean isInput, UInt32 property, AudioDevicePropertyListenerProc proc) { return 0; }

static OSStatus AddProc(AudioObjectID device, AudioDeviceIOProc proc, void *client) {
    Said(__builtin_return_address(0), "io-procedure-older", device, NULL, 0, 0);
    return Create(device, proc, client, nil, NULL);
}

static OSStatus RemoveProc(AudioObjectID device, AudioDeviceIOProc proc) { return Destroy(device, proc); }

__attribute__((constructor)) static void Begin(void) {
    Talks = getenv("ATTRAPP_AUDIO_LOG") != NULL;
    mach_timebase_info(&Timebase);
    const char *named = getenv("ATTRAPP_AUDIO"), *device = getenv("SIMULATOR_SHARED_RESOURCES_DIRECTORY");
    if (named) Folder = @(named);
    else if (device) Folder = [@(device) stringByAppendingPathComponent:@"Library/attrapp/audio"];
    HeardFile = [Folder stringByAppendingPathComponent:@"hear.json"];
    // The Mac devices that the device's settings name are this hardware's microphone and speaker to whoever asks by
    // those names, as AudioToolbox does when it makes its aggregate.
    const char *settings = getenv("SIMULATOR_AUDIO_SETTINGS_PATH");
    NSDictionary *set = settings ? [NSDictionary dictionaryWithContentsOfFile:@(settings)] : nil;
    SetInput = [set[@"sim_input_device_uid"] isKindOfClass:NSString.class] ? set[@"sim_input_device_uid"] : nil;
    SetOutput = [set[@"sim_output_device_uid"] isKindOfClass:NSString.class] ? set[@"sim_output_device_uid"] : nil;
    // What is heard is read when the clock starts, not here: a sound file is converted by AudioToolbox, which an app
    // that never plays or records need not be made to do at launch.
    WatchHardware();
    WatchPlayers();
    WatchVolume();
    WatchVolumeControl();
    WatchRoute();
    WatchSession();
    WatchActivation();
    if (Talks) fprintf(stderr, "attrapp-audio is the audio hardware of this process; it hears %s\n", HeardFile.UTF8String ?: "silence, with no folder named");
    // A line in the app's log, for whoever wants to know whether the library is in it.
    NSLog(@"attrapp-audio: in %@", NSBundle.mainBundle.bundleIdentifier ?: @(getprogname()));
}

#define INSTEAD(replacement, original) {(const void *)(replacement), (const void *)(original)}
__attribute__((used, section("__DATA,__interpose"))) static const struct {
    const void *replacement;
    const void *original;
} Interposed[] = {
    INSTEAD(Exists, AudioObjectExists), INSTEAD(HasProperty, AudioObjectHasProperty), INSTEAD(IsSettable, AudioObjectIsPropertySettable),
    INSTEAD(GetSize, AudioObjectGetPropertyDataSize), INSTEAD(GetData, AudioObjectGetPropertyData), INSTEAD(SetData, AudioObjectSetPropertyData),
    INSTEAD(AddListener, AudioObjectAddPropertyListener), INSTEAD(RemoveListener, AudioObjectRemovePropertyListener),
    INSTEAD(AddListenerBlock, AudioObjectAddPropertyListenerBlock), INSTEAD(RemoveListenerBlock, AudioObjectRemovePropertyListenerBlock),
    INSTEAD(CreateProc, AudioDeviceCreateIOProcID), INSTEAD(CreateBlock, AudioDeviceCreateIOProcIDWithBlock), INSTEAD(DestroyProc, AudioDeviceDestroyIOProcID),
    INSTEAD(StartDevice, AudioDeviceStart), INSTEAD(StartAtTime, AudioDeviceStartAtTime), INSTEAD(StopDevice, AudioDeviceStop),
    INSTEAD(CurrentTime, AudioDeviceGetCurrentTime), INSTEAD(TranslateTime, AudioDeviceTranslateTime), INSTEAD(NearestStartTime, AudioDeviceGetNearestStartTime),
    INSTEAD(CreateAggregate, AudioHardwareCreateAggregateDevice), INSTEAD(DestroyAggregate, AudioHardwareDestroyAggregateDevice), INSTEAD(Unload, AudioHardwareUnload),
    INSTEAD(HardwareGet, AudioHardwareGetProperty), INSTEAD(HardwareInfo, AudioHardwareGetPropertyInfo), INSTEAD(HardwareSet, AudioHardwareSetProperty),
    INSTEAD(HardwareListen, AudioHardwareAddPropertyListener), INSTEAD(HardwareForget, AudioHardwareRemovePropertyListener),
    INSTEAD(DeviceGet, AudioDeviceGetProperty), INSTEAD(DeviceInfo, AudioDeviceGetPropertyInfo), INSTEAD(DeviceSet, AudioDeviceSetProperty),
    INSTEAD(DeviceListen, AudioDeviceAddPropertyListener), INSTEAD(DeviceForget, AudioDeviceRemovePropertyListener),
    INSTEAD(AddProc, AudioDeviceAddIOProc), INSTEAD(RemoveProc, AudioDeviceRemoveIOProc),
    INSTEAD(UnitStart, AudioOutputUnitStart), INSTEAD(UnitStop, AudioOutputUnitStop),
    INSTEAD(QueueStart, AudioQueueStart), INSTEAD(QueuePause, AudioQueuePause), INSTEAD(QueueStop, AudioQueueStop), INSTEAD(QueueDispose, AudioQueueDispose),
};
