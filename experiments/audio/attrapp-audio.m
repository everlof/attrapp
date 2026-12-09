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
// has a microphone (one channel) and a speaker (two channels), both 48 kHz 32-bit float, and it makes the aggregate of
// the two that AudioToolbox asks for. A thread of the library's is the hardware's clock: every 512 frames it calls the
// I/O procedures with what the microphone hears and a buffer for what is played. Nothing is handed on to the real
// CoreAudio, so the process opens no connection to the Mac's coreaudiod.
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
//     {"hear": {"kind": "silence"}}                                   and what is heard with no file
// A sentence spoken is a file: audio_device.py has the Mac's `say` write it (say writes a file and plays nothing).
//
// What the app plays is kept: once the speaker's buffer has sound, it is written as it comes, 16-bit stereo WAV at
// 48 kHz, to played-PROCESS-TIME-PID-N.wav in the same folder, until a second of silence or the clock's stop closes the
// file; at most five minutes a file. The header is brought up to date every 16 buffers, so a file read while it grows
// is whole to within a fifth of a second.
//
// Not here: sample rates other than 48 kHz, the volume, mute and the route's changes, AudioServicesPlaySystemSound (see
// above). The microphone question is the device's own: tccd in the device asks it, and nothing here answers it.
#import <AudioToolbox/ExtendedAudioFile.h>
#import <CoreAudio/AudioHardwareBase.h>
#import <CoreAudio/CoreAudioTypes.h>
#import <Foundation/Foundation.h>
#include <dlfcn.h>
#include <fcntl.h>
#include <mach/mach_time.h>
#include <os/lock.h>
#include <pthread.h>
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

// The hardware: a microphone and a speaker, the aggregate of the two that AudioToolbox makes, and a stream for each
// direction of each. The numbers are the objects' identifiers, as the Mac's audio server would hand them out.
enum { System = 1, Microphone = 0x61, Speaker = 0x62, Aggregate = 0x63, MicrophoneStream = 0x71, SpeakerStream = 0x72, AggregateInput = 0x73, AggregateOutput = 0x74 };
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

static BOOL Talks;                      // ATTRAPP_AUDIO_LOG: every call written to stderr, with who made it
static os_unfair_lock Lock = OS_UNFAIR_LOCK_INIT;
static CFDictionaryRef Described;       // what the aggregate was made from, while it exists
static UInt32 Frames = 512;             // the hardware's buffer
static NSString *SetInput, *SetOutput;  // the Mac devices that the device's audio settings name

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

enum { Silence, Tone, Noise, Sound };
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
    BOOL sound = [kind isEqualToString:@"file"];
    double level = [hear[@"level"] isKindOfClass:NSNumber.class] ? [hear[@"level"] doubleValue] : sound ? 0 : -12;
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
    Heard.kind = sound ? Sound : [kind isEqualToString:@"tone"] ? Tone : [kind isEqualToString:@"noise"] ? Noise : Silence;
    Heard.frequency = MIN(MAX(frequency, 1), Rate / 2 - 1);
    Heard.amplitude = sound ? MIN(pow(10, MIN(level, 40) / 20), 100) : MIN(pow(10, MIN(level, 0) / 20), 1);
    os_unfair_lock_unlock(&Lock);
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

static BOOL IsDevice(AudioObjectID object) { return object == Microphone || object == Speaker || (object == Aggregate && Described); }
static BOOL HasInput(AudioObjectID device) { return device == Microphone || device == Aggregate; }
static BOOL HasOutput(AudioObjectID device) { return device == Speaker || device == Aggregate; }

static void *Clock(void *unused) {
    pthread_setname_np("attrapp audio hardware");
    static float input[MostFrames * InputChannels], output[MostFrames * OutputChannels], mixed[MostFrames * OutputChannels];
    uint64_t cycle = 0;
    for (;;) {
        os_unfair_lock_lock(&Lock);
        UInt32 frames = Frames;
        Procedure now[MostProcedures];
        int count = 0;
        for (int i = 0; i < MostProcedures; i++)
            if (Procedures[i].used && Procedures[i].running) now[count++] = Procedures[i];
        if (!count) {
            Running = NO;
            os_unfair_lock_unlock(&Lock);
            break;
        }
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
        if (speaks) Keep(mixed, frames);
        os_unfair_lock_lock(&Lock);
        SampleNow = sample + frames;
        os_unfair_lock_unlock(&Lock);
    }
    KeepClosed();
    for (AudioObjectID device = Microphone; device <= Aggregate; device++) Tell(device, kAudioDevicePropertyDeviceIsRunning);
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
        for (AudioObjectID each = Microphone; each <= Aggregate; each++) Tell(each, kAudioDevicePropertyDeviceIsRunning);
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
    if (Described && [uid isEqualToString:((__bridge NSDictionary *)Described)[@"uid"]]) return Aggregate;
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
                AudioObjectID devices[] = {Microphone, Speaker, Aggregate};
                return [NSData dataWithBytes:devices length:(Described ? 3 : 2) * sizeof(AudioObjectID)];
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
        BOOL aggregate = asked == Aggregate;
        NSDictionary *described = aggregate ? (__bridge NSDictionary *)Described : nil;
        BOOL input = scope == kAudioObjectPropertyScopeInput, output = scope == kAudioObjectPropertyScopeOutput;
        AudioObjectID heard = aggregate ? AggregateInput : MicrophoneStream, played = aggregate ? AggregateOutput : SpeakerStream;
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
            case FullSubDevices: if (aggregate) return TEXT((@[@"attrapp-microphone", @"attrapp-speaker"])); break;
            case ActiveSubDevices: if (aggregate) return [NSData dataWithBytes:(AudioObjectID[]){Microphone, Speaker} length:2 * sizeof(AudioObjectID)]; break;
            case MainSubDevice: case ClockDevice: if (aggregate) return TEXT(@"attrapp-speaker"); break;
            case Composition: if (aggregate) return TEXT(described); break;
        }
    } else if (asked >= MicrophoneStream && asked <= AggregateOutput && (asked < AggregateInput || Described)) {
        BOOL input = asked == MicrophoneStream || asked == AggregateInput;
        AudioStreamBasicDescription format = Format(input);
        switch (selector) {
            case kAudioObjectPropertyBaseClass: return NUMBER(UInt32, kAudioObjectClassID);
            case kAudioObjectPropertyClass: return NUMBER(UInt32, kAudioStreamClassID);
            case kAudioObjectPropertyOwner: return NUMBER(AudioObjectID, asked == MicrophoneStream ? Microphone : asked == SpeakerStream ? Speaker : Aggregate);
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
    Boolean exists = object == System || IsDevice(object) || (object >= MicrophoneStream && object <= (Described ? AggregateOutput : SpeakerStream));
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
                                selector == kAudioDevicePropertyPreferredChannelLayout || selector == kAudioDevicePropertyPreferredChannelsForStereo);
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
        }
    } else if (address && data && object >= MicrophoneStream && object <= AggregateOutput &&
               (address->mSelector == kAudioStreamPropertyVirtualFormat || address->mSelector == kAudioStreamPropertyPhysicalFormat)) {
        AudioStreamBasicDescription format = Format(object == MicrophoneStream || object == AggregateInput);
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
    os_unfair_lock_lock(&Lock);
    CFDictionaryRef before = Described;
    Described = CFDictionaryCreateCopy(NULL, description);
    os_unfair_lock_unlock(&Lock);
    if (before) CFRelease(before);
    *device = Aggregate;
    if (Talks) fprintf(stderr, "attrapp-audio aggregate %s\n", ((__bridge NSDictionary *)description).description.UTF8String);
    Said(__builtin_return_address(0), "aggregate", Aggregate, NULL, 0, 0);
    Tell(System, Devices);
    return 0;
}

static OSStatus DestroyAggregate(AudioObjectID device) {
    Said(__builtin_return_address(0), "aggregate-gone", device, NULL, device == Aggregate ? 0 : kAudioHardwareBadDeviceError, 0);
    if (device != Aggregate) return kAudioHardwareBadDeviceError;
    os_unfair_lock_lock(&Lock);
    for (int i = 0; i < MostProcedures; i++)
        if (Procedures[i].used && Procedures[i].device == Aggregate) Procedures[i].running = NO;
    CFDictionaryRef before = Described;
    Described = NULL;
    os_unfair_lock_unlock(&Lock);
    if (before) CFRelease(before);
    Tell(System, Devices);
    return 0;
}

static OSStatus Unload(void) { return 0; }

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
};
