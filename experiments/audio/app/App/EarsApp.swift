import AVFAudio
import AVFoundation
import AudioToolbox
import Darwin
import MediaPlayer
import notify
import OSLog
import SwiftUI

// What an app hears and plays, written as apps do it: it asks for the microphone, records two seconds three ways
// (AVAudioRecorder into a file, a tap on AVAudioEngine's input node, an audio queue), measures the level and the strongest
// frequency of each, listens for six seconds in windows of half a second, and plays a second of a 660 Hz tone with
// AVAudioPlayer. It also plays music as a music app does: a tone round and round that pauses when the audio is
// interrupted and plays again when the interruption ends saying it should resume, in the session's category
// PlayAndRecord or, as a game's sounds are, Ambient, with AVAudioPlayer or, as a video or podcast app does, AVPlayer;
// while it plays it reads the device's volume as it changes, and is told when the route changes, pausing when the
// headphones it played to are gone, as music apps do. And it rings as an app that finds a phone from a watch does,
// turning the device's volume up with MPVolumeView's slider, in the background too (.ring), where a background task it
// begins before it goes there (.stay) keeps it running as long as a phone gives one, and the ring ends the task. Each
// step comes by button or by a Darwin notification posted in the device (dev.scratch.simulacrum.ears .listen, .long,
// .play, .music, .ambient, .stream, .quiet, .ring, .stay), or
// opened with -music YES, which plays music at once instead of listening, as a flight of it does (flight_device.py
// audio), in the category Ambient with -ambient YES as well; everything goes into Documents/audio.json, which
// experiments/audio_device.py reads, with when each line of what the music was told came, in seconds of the uptime
// clock, which a flight's lines are timed by.
//
// It listens only with attrapp's audio library in it: without the library, a recording in a Simulator is the Mac's own
// microphone, and the Mac asks on its own screen.
@main
struct EarsApp: App {
    @StateObject private var ears = Ears.shared

    var body: some Scene {
        WindowGroup {
            ContentView(ears: ears)
        }
    }
}

struct ContentView: View {
    @ObservedObject var ears: Ears

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Ears").font(.largeTitle.bold())
            Text(ears.status).accessibilityIdentifier("status")
            Text(ears.heard).font(.footnote.monospaced()).accessibilityIdentifier("heard")
            HStack {
                Button("Listen") { Task { await ears.listen() } }
                Button("Listen long") { Task { await ears.listenLong() } }
                Button("Play") { Task { await ears.play() } }
            }
            .buttonStyle(.borderedProminent)
            .disabled(!ears.ready)
            Spacer()
        }
        .padding()
    }
}

// Samples that an audio thread hands over, kept under a lock.
final class Collected: @unchecked Sendable {
    private let lock = NSLock()
    private var samples = [Float]()
    var firstAt: Double?

    func add(_ pointer: UnsafePointer<Float>, _ count: Int) {
        lock.lock()
        if firstAt == nil { firstAt = Date().timeIntervalSince1970 - Double(count) / 48000 }
        samples.append(contentsOf: UnsafeBufferPointer(start: pointer, count: count))
        lock.unlock()
    }

    var all: [Float] {
        lock.lock()
        defer { lock.unlock() }
        return samples
    }
}

// The level and the strongest frequency of a stretch: its RMS and peak in dB of full scale, and the strongest bin of a
// Hann-windowed FFT with a parabola through it and its neighbours. `tonal` is how much of the power is near that bin:
// near 1 for a tone, small for noise. The first quarter second of a longer stretch is left out, since a change of what
// is heard can be in it.
func measure(_ all: [Float], rate: Double, skipStart: Bool = true) -> [String: Any] {
    let skip = skipStart && all.count >= Int(rate / 2) ? Int(rate / 4) : 0
    let samples = Array(all.dropFirst(skip))
    guard samples.count >= 2048 else { return ["frames": samples.count, "error": "too short"] }
    var sum = 0.0, peak = 0.0
    for sample in samples {
        sum += Double(sample) * Double(sample)
        peak = max(peak, abs(Double(sample)))
    }
    let rms = (sum / Double(samples.count)).squareRoot()
    var size = 1
    while size * 2 <= min(samples.count, 16384) { size *= 2 }
    let start = (samples.count - size) / 2
    var real = [Double](repeating: 0, count: size), imaginary = [Double](repeating: 0, count: size)
    for i in 0..<size {
        real[i] = Double(samples[start + i]) * (0.5 - 0.5 * cos(2 * Double.pi * Double(i) / Double(size - 1)))
    }
    fft(&real, &imaginary)
    var power = [Double](repeating: 0, count: size / 2)
    var best = 1
    for bin in 1..<size / 2 {
        power[bin] = real[bin] * real[bin] + imaginary[bin] * imaginary[bin]
        if power[bin] > power[best] { best = bin }
    }
    var frequency = 0.0
    if best > 1 && best < size / 2 - 1 && power[best] > 0 {
        let left = log(power[best - 1] + 1e-30), middle = log(power[best] + 1e-30), right = log(power[best + 1] + 1e-30)
        let bend = left - 2 * middle + right
        frequency = (Double(best) + (bend != 0 ? 0.5 * (left - right) / bend : 0)) * rate / Double(size)
    }
    let total = power.dropFirst().reduce(0, +)
    let near = power[max(best - 2, 1)...min(best + 2, size / 2 - 1)].reduce(0, +)
    return ["frames": samples.count, "rate": rate, "level": rms > 0 ? (200 * log10(rms)).rounded() / 10 : -200,
            "peak": peak > 0 ? (200 * log10(peak)).rounded() / 10 : -200, "frequency": rms > 1e-5 ? (frequency * 10).rounded() / 10 : 0,
            "tonal": total > 0 ? (100 * near / total).rounded() / 100 : 0]
}

// Radix 2, in place; the count is a power of two.
func fft(_ real: inout [Double], _ imaginary: inout [Double]) {
    let count = real.count
    var j = 0
    for i in 1..<count {
        var bit = count >> 1
        while j & bit != 0 {
            j ^= bit
            bit >>= 1
        }
        j |= bit
        if i < j {
            real.swapAt(i, j)
            imaginary.swapAt(i, j)
        }
    }
    var size = 2
    while size <= count {
        let angle = -2 * Double.pi / Double(size)
        for start in stride(from: 0, to: count, by: size) {
            for k in 0..<size / 2 {
                let c = cos(angle * Double(k)), s = sin(angle * Double(k))
                let a = start + k, b = start + k + size / 2
                let oddReal = real[b] * c - imaginary[b] * s, oddImaginary = real[b] * s + imaginary[b] * c
                real[b] = real[a] - oddReal
                imaginary[b] = imaginary[a] - oddImaginary
                real[a] += oddReal
                imaginary[a] += oddImaginary
            }
        }
        size *= 2
    }
}

@MainActor
final class Ears: ObservableObject {
    static let shared = Ears()

    private let log = Logger(subsystem: "dev.scratch.simulacrum.ears", category: "ears")
    private var state: [String: Any] = ["rounds": 0, "longs": 0, "plays": 0]
    private var tokens = [Int32]()
    private var busy = false
    private var player: AVAudioPlayer?
    private var music: AVAudioPlayer?
    private var stream: AVQueuePlayer?
    private var looper: AVPlayerLooper?
    private var rateObserver: NSObjectProtocol?
    private var told = [String]()
    private var toldAt = [Double]()
    private var startedOut = ""
    // When Ears began, which is as the app opens, in seconds of the uptime clock.
    private let opened = ProcessInfo.processInfo.systemUptime
    private var observers = [NSObjectProtocol]()
    private var volumeRead: Float = -1
    private var volumeTimer: Timer?
    private var volumeObservation: NSKeyValueObservation?
    // Made as the app starts, as an app that sets the volume with the view's slider makes it, and never on the screen.
    private let volumeView = MPVolumeView()
    private var ringer: AVAudioPlayer?
    private var ringerDelegate: Ringer?
    private var stay: UIBackgroundTaskIdentifier = .invalid
    private var rang: [String: Any] = [:]

    @Published var status = "starting"
    @Published var heard = ""
    @Published var ready = false

    // RTLD_DEFAULT: the library says it is in the process with this symbol.
    let library = dlsym(UnsafeMutableRawPointer(bitPattern: -2), "AttrappAudioMicrophone") != nil

    private init() {
        var environment: [String: Any] = [:]
        for key in ["SIMULATOR_AUDIO_SETTINGS_PATH", "DYLD_INSERT_LIBRARIES"] {
            if let value = ProcessInfo.processInfo.environment[key] { environment[key] = value }
        }
        if let path = ProcessInfo.processInfo.environment["SIMULATOR_AUDIO_SETTINGS_PATH"],
           let settings = NSDictionary(contentsOfFile: path) as? [String: Any] {
            environment["settings"] = settings.mapValues { "\($0)" }
        }
        state["environment"] = environment
        state["library"] = library
        state["permission"] = Self.permission()
        guard library else {
            status = "no attrapp audio library: not listening"
            state["state"] = "refused"
            write()
            log.info("no attrapp audio library: not listening")
            return
        }
        state["state"] = "asking"
        write()
        for (name, step) in [("listen", 0), ("long", 1), ("play", 2), ("music", 3), ("quiet", 4), ("ambient", 5), ("stream", 6), ("ring", 7),
                             ("stay", 8)] {
            var token: Int32 = 0
            notify_register_dispatch("dev.scratch.simulacrum.ears.\(name)", &token, DispatchQueue.main) { _ in
                Task { @MainActor in
                    switch step {
                    case 0: await Ears.shared.listen()
                    case 1: await Ears.shared.listenLong()
                    case 2: await Ears.shared.play()
                    case 3: Ears.shared.playMusic()
                    case 5: Ears.shared.playMusic(ambient: true)
                    case 6: Ears.shared.playMusic(stream: true)
                    case 7: Ears.shared.ring()
                    case 8: Ears.shared.stayAwhile()
                    default: Ears.shared.quiet()
                    }
                }
            }
            tokens.append(token)
        }
        watchInterruptions()
        status = "asking for the microphone"
        AVAudioApplication.requestRecordPermission { granted in
            Task { @MainActor in await Ears.shared.answered(granted) }
        }
    }

    private static func permission() -> String {
        switch AVAudioApplication.shared.recordPermission {
        case .granted: return "granted"
        case .denied: return "denied"
        default: return "undetermined"
        }
    }

    private func answered(_ granted: Bool) async {
        state["permission"] = Self.permission()
        log.info("microphone \(granted ? "granted" : "denied", privacy: .public)")
        guard granted else {
            status = "the microphone was denied"
            state["state"] = "denied"
            write()
            return
        }
        do {
            let session = AVAudioSession.sharedInstance()
            try session.setCategory(.playAndRecord, mode: .default, options: [.defaultToSpeaker])
            try session.setActive(true)
            state["session"] = ["sampleRate": session.sampleRate, "inputAvailable": session.isInputAvailable,
                                "inputs": session.currentRoute.inputs.map(\.portName), "outputs": session.currentRoute.outputs.map(\.portName)]
        } catch {
            state["session"] = ["error": "\(error)"]
        }
        ready = true
        if UserDefaults.standard.bool(forKey: "music") {
            playMusic(ambient: UserDefaults.standard.bool(forKey: "ambient"))
            return
        }
        await listen()
    }

    private func write() {
        guard let documents = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first,
              let data = try? JSONSerialization.data(withJSONObject: state, options: [.sortedKeys]) else { return }
        try? data.write(to: documents.appendingPathComponent("audio.json"), options: .atomic)
    }

    private func pause(_ seconds: Double) async {
        try? await Task.sleep(nanoseconds: UInt64(seconds * 1e9))
    }

    // Two seconds each way, one after another.
    func listen() async {
        guard library, ready, !busy else { return }
        busy = true
        state["state"] = "listening"
        status = "listening three ways"
        write()
        var round: [String: Any] = [:]
        round["recorder"] = await recorder(2)
        round["engine"] = await engine(2)
        round["queue"] = await queue(2)
        state["round"] = round
        state["rounds"] = (state["rounds"] as? Int ?? 0) + 1
        state["state"] = "idle"
        heard = ["recorder", "engine", "queue"].map { way in
            let m = round[way] as? [String: Any] ?? [:]
            return "\(way): \(m["frequency"] ?? "-") Hz, \(m["level"] ?? "-") dB"
        }.joined(separator: "\n")
        status = "heard, round \(state["rounds"] ?? 0)"
        log.info("round \(self.state["rounds"] as? Int ?? 0): \(self.heard, privacy: .public)")
        busy = false
        write()
    }

    private func recorder(_ seconds: Double) async -> [String: Any] {
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("recorded.caf")
        try? FileManager.default.removeItem(at: url)
        let settings: [String: Any] = [AVFormatIDKey: kAudioFormatLinearPCM, AVSampleRateKey: 44100, AVNumberOfChannelsKey: 1,
                                       AVLinearPCMBitDepthKey: 16, AVLinearPCMIsFloatKey: false, AVLinearPCMIsBigEndianKey: false]
        do {
            let recorder = try AVAudioRecorder(url: url, settings: settings)
            guard recorder.record() else { return ["error": "the recorder did not start"] }
            await pause(seconds)
            let recorded = recorder.currentTime
            recorder.stop()
            let file = try AVAudioFile(forReading: url)
            guard let buffer = AVAudioPCMBuffer(pcmFormat: file.processingFormat, frameCapacity: AVAudioFrameCount(file.length)) else {
                return ["error": "no buffer"]
            }
            try file.read(into: buffer)
            guard let data = buffer.floatChannelData else { return ["error": "no samples"] }
            var said = measure(Array(UnsafeBufferPointer(start: data[0], count: Int(buffer.frameLength))), rate: file.processingFormat.sampleRate)
            said["recorded"] = recorded
            return said
        } catch {
            return ["error": "\(error)"]
        }
    }

    private func engine(_ seconds: Double) async -> [String: Any] {
        let engine = AVAudioEngine()
        let input = engine.inputNode
        let format = input.inputFormat(forBus: 0)
        guard format.sampleRate > 0, format.channelCount > 0 else { return ["error": "the input node has no format"] }
        let collected = Collected()
        input.installTap(onBus: 0, bufferSize: 4096, format: format) { buffer, _ in
            if let data = buffer.floatChannelData { collected.add(data[0], Int(buffer.frameLength)) }
        }
        do {
            try engine.start()
        } catch {
            input.removeTap(onBus: 0)
            return ["error": "\(error)"]
        }
        await pause(seconds)
        engine.stop()
        input.removeTap(onBus: 0)
        return measure(collected.all, rate: format.sampleRate)
    }

    private func queue(_ seconds: Double) async -> [String: Any] {
        var format = AudioStreamBasicDescription(mSampleRate: 44100, mFormatID: kAudioFormatLinearPCM,
                                                 mFormatFlags: kAudioFormatFlagIsFloat | kAudioFormatFlagIsPacked, mBytesPerPacket: 4,
                                                 mFramesPerPacket: 1, mBytesPerFrame: 4, mChannelsPerFrame: 1, mBitsPerChannel: 32, mReserved: 0)
        let collected = Collected()
        var made: AudioQueueRef?
        let status = AudioQueueNewInput(&format, { user, queue, buffer, _, _, _ in
            let collected = Unmanaged<Collected>.fromOpaque(user!).takeUnretainedValue()
            collected.add(buffer.pointee.mAudioData.assumingMemoryBound(to: Float.self), Int(buffer.pointee.mAudioDataByteSize) / 4)
            AudioQueueEnqueueBuffer(queue, buffer, 0, nil)
        }, Unmanaged.passUnretained(collected).toOpaque(), nil, nil, 0, &made)
        guard status == 0, let queue = made else { return ["error": "AudioQueueNewInput \(status)"] }
        for _ in 0..<3 {
            var buffer: AudioQueueBufferRef?
            AudioQueueAllocateBuffer(queue, 4096 * 4, &buffer)
            if let buffer { AudioQueueEnqueueBuffer(queue, buffer, 0, nil) }
        }
        let started = AudioQueueStart(queue, nil)
        guard started == 0 else {
            AudioQueueDispose(queue, true)
            return ["error": "AudioQueueStart \(started)"]
        }
        await pause(seconds)
        AudioQueueStop(queue, true)
        AudioQueueDispose(queue, true)
        return withExtendedLifetime(collected) { measure(collected.all, rate: 44100) }
    }

    // Six seconds with the engine, measured half a second at a time while it listens.
    func listenLong() async {
        guard library, ready, !busy else { return }
        busy = true
        let engine = AVAudioEngine()
        let input = engine.inputNode
        let format = input.inputFormat(forBus: 0)
        let collected = Collected()
        input.installTap(onBus: 0, bufferSize: 4096, format: format) { buffer, _ in
            if let data = buffer.floatChannelData { collected.add(data[0], Int(buffer.frameLength)) }
        }
        var windows = [[String: Any]]()
        state["windows"] = windows
        state["state"] = "listening long"
        status = "listening for six seconds"
        do {
            try engine.start()
            let window = Int(format.sampleRate / 2)
            for _ in 0..<40 {
                await pause(0.2)
                let all = collected.all
                while (windows.count + 1) * window <= all.count && windows.count < 12 {
                    let part = Array(all[windows.count * window..<(windows.count + 1) * window])
                    windows.append(measure(part, rate: format.sampleRate, skipStart: false))
                }
                state["windows"] = windows
                state["longStartedAt"] = collected.firstAt
                write()
                if windows.count >= 12 { break }
            }
        } catch {
            state["windows"] = [["error": "\(error)"]]
        }
        engine.stop()
        input.removeTap(onBus: 0)
        state["longs"] = (state["longs"] as? Int ?? 0) + 1
        state["state"] = "idle"
        heard = windows.map { "\($0["frequency"] ?? "-")" }.joined(separator: " ")
        status = "listened long"
        busy = false
        write()
    }

    // What a music app is told: the interruption and its end, and since iOS 27 the session's deactivation and the
    // system's recommendation to resume. It is told on the main queue, which it asks for.
    private func watchInterruptions() {
        let center = NotificationCenter.default
        observers.append(center.addObserver(forName: AVAudioSession.interruptionNotification, object: nil, queue: .main) { note in
            let info = note.userInfo ?? [:]
            let type = (info[AVAudioSessionInterruptionTypeKey] as? UInt).flatMap(AVAudioSession.InterruptionType.init(rawValue:))
            Ears.shared.interrupted(type, info)
        })
        observers.append(center.addObserver(forName: AVAudioSession.routeChangeNotification, object: nil, queue: .main) { note in
            let info = note.userInfo ?? [:]
            let reason = (info[AVAudioSessionRouteChangeReasonKey] as? UInt).flatMap(AVAudioSession.RouteChangeReason.init(rawValue:))
            Ears.shared.routeChanged(reason, info[AVAudioSessionRouteChangePreviousRouteKey] as? AVAudioSessionRouteDescription)
        })
        if #available(iOS 27.0, *) {
            observers.append(center.addObserver(forName: AVAudioSession.didBecomeInactiveNotification, object: nil, queue: .main) { note in
                let context = note.userInfo?[AVAudioSession.deactivationContextKey] as? AVAudioSession.DeactivationContext
                let reason = context?.interruptionContext.map { "\($0.reason.rawValue)" } ?? "none"
                Ears.shared.note("became inactive, source \(context?.source.rawValue ?? -1), reason \(reason)")
            })
            observers.append(center.addObserver(forName: AVAudioSession.resumptionRecommendationNotification, object: nil, queue: .main) { note in
                let context = note.userInfo?[AVAudioSession.resumptionContextKey] as? AVAudioSession.ResumptionContext
                Ears.shared.note("resumption recommended \(context?.recommendation.rawValue ?? -1)")
            })
        }
    }

    private var playsMusic: Bool { music != nil || stream != nil }

    private var musicPlays: Bool { music?.isPlaying ?? (stream.map { $0.rate != 0 } ?? false) }

    private func playAgain() -> Bool {
        if let music { return music.play() }
        stream?.play()
        return stream.map { $0.rate != 0 } ?? false
    }

    // A line of what the music was told, with when, in seconds of the uptime clock.
    private func tell(_ line: String) {
        told.append(line)
        toldAt.append((ProcessInfo.processInfo.systemUptime * 1000).rounded() / 1000)
    }

    private func note(_ line: String) {
        guard playsMusic else { return }
        tell(line)
        writeMusic()
    }

    // As a music app does: told that the route changed, and paused when the headphones it played to are gone.
    private func routeChanged(_ reason: AVAudioSession.RouteChangeReason?, _ before: AVAudioSessionRouteDescription?) {
        guard playsMusic else { return }
        let now = AVAudioSession.sharedInstance().currentRoute.outputs.map(\.portType.rawValue).joined(separator: "+")
        let was = before?.outputs.map(\.portType.rawValue).joined(separator: "+") ?? "none"
        tell("route changed, reason \(reason?.rawValue ?? 0), out \(now), was \(was)")
        let headphones: [AVAudioSession.Port] = [.headphones, .bluetoothA2DP, .bluetoothHFP, .bluetoothLE]
        if reason == .oldDeviceUnavailable, before?.outputs.contains(where: { headphones.contains($0.portType) }) == true {
            music?.pause()
            stream?.pause()
            tell("paused: the headphones went")
            status = "paused: the headphones went"
        }
        writeMusic()
    }

    private func interrupted(_ type: AVAudioSession.InterruptionType?, _ info: [AnyHashable: Any]) {
        guard playsMusic else { return }
        switch type {
        case .began:
            let reason = (info[AVAudioSessionInterruptionReasonKey] as? UInt).map { "\($0)" } ?? "none"
            tell("began, reason \(reason), playing \(musicPlays)")
            status = "interrupted"
        case .ended:
            let options = AVAudioSession.InterruptionOptions(rawValue: info[AVAudioSessionInterruptionOptionKey] as? UInt ?? 0)
            tell("ended, should resume \(options.contains(.shouldResume))")
            if options.contains(.shouldResume) {
                try? AVAudioSession.sharedInstance().setActive(true)
                tell("played again \(playAgain())")
                status = "playing music again"
            }
        default:
            tell("an interruption of no known type")
        }
        writeMusic()
    }

    private func writeMusic() {
        state["music"] = ["playing": musicPlays, "told": told, "toldAt": toldAt, "openedAt": opened, "startedOut": startedOut, "at": Date().timeIntervalSince1970,
                          "category": AVAudioSession.sharedInstance().category.rawValue, "player": stream != nil ? "AVPlayer" : "AVAudioPlayer"]
        write()
    }

    // The volume as an app reads it, and whether key-value observing tells of a change, as it does on a phone.
    private func readVolume() {
        let now = AVAudioSession.sharedInstance().outputVolume
        guard playsMusic, now != volumeRead else { return }
        volumeRead = now
        tell("volume read \(String(format: "%.2f", now))")
        writeMusic()
    }

    // 523.25 Hz at -12 dB round and round with AVAudioPlayer, until .quiet; in the category Ambient with .ambient; with
    // AVPlayer and AVPlayerLooper, and told why its rate changes, with .stream.
    func playMusic(ambient: Bool = false, stream: Bool = false) {
        guard library, ready, !playsMusic else { return }
        if ambient {
            try? AVAudioSession.sharedInstance().setCategory(.ambient)
        }
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("music.wav")
        do {
            try? FileManager.default.removeItem(at: url)
            let format = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: 44100, channels: 1, interleaved: false)!
            let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 44100)!
            buffer.frameLength = 44100
            for i in 0..<44100 { buffer.floatChannelData![0][i] = Float(0.25 * sin(2 * Double.pi * 523.25 * Double(i) / 44100)) }
            do {
                let file = try AVAudioFile(forWriting: url, settings: format.settings)
                try file.write(from: buffer)
            }
            try AVAudioSession.sharedInstance().setActive(true)
            if stream {
                let player = AVQueuePlayer()
                looper = AVPlayerLooper(player: player, templateItem: AVPlayerItem(url: url))
                self.stream = player
                rateObserver = NotificationCenter.default.addObserver(forName: AVPlayer.rateDidChangeNotification, object: player, queue: .main) { note in
                    let reason = (note.userInfo?[AVPlayer.rateDidChangeReasonKey] as? AVPlayer.RateDidChangeReason)?.rawValue ?? "none"
                    let rate = (note.object as? AVPlayer)?.rate ?? -1
                    Ears.shared.note("rate \(String(format: "%.1f", rate)), reason \(reason.replacingOccurrences(of: "AVPlayerRateDidChangeReason", with: ""))")
                }
                player.play()
                told = []
                toldAt = []
                tell("started \(player.rate != 0)")
            } else {
                let player = try AVAudioPlayer(contentsOf: url)
                player.numberOfLoops = -1
                music = player
                told = []
                toldAt = []
                tell("started \(player.play())")
            }
            takeRemoteCommands()
            startedOut = AVAudioSession.sharedInstance().currentRoute.outputs.map(\.portType.rawValue).joined(separator: "+")
            status = stream ? "playing music with AVPlayer" : ambient ? "playing music, ambient" : "playing music"
            volumeRead = -1
            readVolume()
            volumeTimer = Timer.scheduledTimer(withTimeInterval: 0.25, repeats: true) { _ in
                Task { @MainActor in Ears.shared.readVolume() }
            }
            volumeObservation = AVAudioSession.sharedInstance().observe(\.outputVolume, options: [.new]) { _, change in
                let told = "volume told \(String(format: "%.2f", change.newValue ?? -1))"
                Task { @MainActor in Ears.shared.note(told) }
            }
        } catch {
            told = []
            toldAt = []
            tell("failed: \(error)")
        }
        writeMusic()
    }

    // The remote's commands, as a music app takes them: a Bluetooth remote's or a watch's media keys, headphones'
    // presses and Control Center reach the app that plays through MediaRemote. Each is told; play and pause act on the
    // music.
    private var remoteTaken = false

    private func takeRemoteCommands() {
        guard !remoteTaken else { return }
        remoteTaken = true
        let center = MPRemoteCommandCenter.shared()
        let commands: [(String, MPRemoteCommand)] = [("togglePlayPause", center.togglePlayPauseCommand), ("play", center.playCommand),
                                                     ("pause", center.pauseCommand), ("nextTrack", center.nextTrackCommand),
                                                     ("previousTrack", center.previousTrackCommand), ("seekForward", center.seekForwardCommand),
                                                     ("seekBackward", center.seekBackwardCommand)]
        for (name, command) in commands {
            command.isEnabled = true
            command.addTarget { event in
                // A seek begins while a key is held and ends when it is let go.
                let told = (event as? MPSeekCommandEvent).map { "\(name) \($0.type == .beginSeeking ? "begin" : "end")" } ?? name
                Task { @MainActor in Ears.shared.remote(told) }
                return .success
            }
        }
        MPNowPlayingInfoCenter.default().nowPlayingInfo = [MPMediaItemPropertyTitle: "Ears", MPNowPlayingInfoPropertyPlaybackRate: 1.0]
    }

    private func remote(_ name: String) {
        guard playsMusic else { return }
        let pause = name == "pause" || (name == "togglePlayPause" && musicPlays)
        if pause {
            music?.pause()
            stream?.pause()
        } else if name == "play" || name == "togglePlayPause" {
            music?.play()
            stream?.play()
        }
        tell("remote \(name)")
        writeMusic()
    }

    func quiet() {
        guard playsMusic else { return }
        music?.stop()
        stream?.pause()
        looper?.disableLooping()
        if let rateObserver { NotificationCenter.default.removeObserver(rateObserver) }
        volumeTimer?.invalidate()
        volumeTimer = nil
        volumeObservation = nil
        tell("stopped")
        writeMusic()
        self.music = nil
        self.stream = nil
        looper = nil
        rateObserver = nil
        try? AVAudioSession.sharedInstance().setCategory(.playAndRecord, mode: .default, options: [.defaultToSpeaker])
        status = "quiet"
    }

    // A second of 660 Hz at -6 dB written to a file and played with AVAudioPlayer.
    func play() async {
        guard library, ready, !busy else { return }
        busy = true
        state["state"] = "playing"
        status = "playing a tone"
        write()
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("tone.wav")
        var played: [String: Any] = ["frequency": 660, "peak": -6]
        do {
            try? FileManager.default.removeItem(at: url)
            let format = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: 44100, channels: 1, interleaved: false)!
            let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 44100)!
            buffer.frameLength = 44100
            for i in 0..<44100 { buffer.floatChannelData![0][i] = Float(0.5 * sin(2 * Double.pi * 660 * Double(i) / 44100)) }
            let settings: [String: Any] = [AVFormatIDKey: kAudioFormatLinearPCM, AVSampleRateKey: 44100, AVNumberOfChannelsKey: 1,
                                           AVLinearPCMBitDepthKey: 16, AVLinearPCMIsFloatKey: false, AVLinearPCMIsBigEndianKey: false]
            do {
                let file = try AVAudioFile(forWriting: url, settings: settings)
                try file.write(from: buffer)
            }
            let player = try AVAudioPlayer(contentsOf: url)
            self.player = player
            played["started"] = player.play()
            played["duration"] = player.duration
            for _ in 0..<40 where player.isPlaying { await pause(0.1) }
            played["stillPlaying"] = player.isPlaying
            player.stop()
        } catch {
            played["error"] = "\(error)"
        }
        state["played"] = played
        state["plays"] = (state["plays"] as? Int ?? 0) + 1
        state["state"] = "idle"
        status = "played"
        busy = false
        write()
    }

    // As an app rings a phone that a watch asked to find: the view's slider found, the session made to play on the
    // speaker while others duck, the volume kept and turned up to full with the slider, three seconds of 1318.5 Hz at -6 dB
    // played once with AVAudioPlayer, and the volume put back with the slider and the session let go when it has played.
    // What the app read of each, and whether it was in the background, goes into audio.json as "ring".
    func ring() {
        let session = AVAudioSession.sharedInstance()
        rang = ["at": ProcessInfo.processInfo.systemUptime, "applicationState": Self.applicationState(), "volumeBefore": session.outputVolume]
        defer { writeRing() }
        guard let slider = volumeView.subviews.compactMap({ $0 as? UISlider }).first else {
            rang["slider"] = false
            return
        }
        rang["slider"] = true
        do {
            try session.setCategory(.playAndRecord, options: .duckOthers)
            try session.overrideOutputAudioPort(.speaker)
            try session.setActive(true)
            rang["activated"] = true
        } catch {
            rang["activated"] = false
            rang["error"] = "\(error)"
            return
        }
        let kept = slider.value
        rang["kept"] = kept
        slider.value = 1.0
        rang["sliderSet"] = slider.value
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("ring.wav")
        do {
            try? FileManager.default.removeItem(at: url)
            let format = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: 44100, channels: 1, interleaved: false)!
            let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 3 * 44100)!
            buffer.frameLength = 3 * 44100
            for i in 0..<Int(buffer.frameLength) { buffer.floatChannelData![0][i] = Float(0.5 * sin(2 * Double.pi * 1318.5 * Double(i) / 44100)) }
            do {
                let file = try AVAudioFile(forWriting: url, settings: format.settings)
                try file.write(from: buffer)
            }
            let player = try AVAudioPlayer(contentsOf: url)
            let delegate = Ringer { [weak self] finished in self?.rung(finished, kept: kept, slider: slider) }
            player.delegate = delegate
            ringer = player
            ringerDelegate = delegate
            rang["started"] = player.play()
        } catch {
            rang["started"] = false
            rang["error"] = "\(error)"
            slider.value = kept
        }
        Task { @MainActor in
            await self.pause(1.0)
            self.rang["volumeWhileRinging"] = session.outputVolume
            self.writeRing()
        }
    }

    private func rung(_ finished: Bool, kept: Float, slider: UISlider) {
        rang["finished"] = finished
        rang["applicationStateAtTheEnd"] = Self.applicationState()
        slider.value = kept
        rang["putBack"] = slider.value
        ringer = nil
        try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
        writeRing()
        Task { @MainActor in
            await self.pause(1.0)
            self.rang["volumeAfter"] = AVAudioSession.sharedInstance().outputVolume
            self.writeRing()
            self.endStay("rung")
        }
    }

    // A background task, begun as an app that has something to finish begins one before it goes to the background: on
    // a phone it runs on there for some 30 s, and is suspended once the task ends or its time is up.
    func stayAwhile() {
        guard stay == .invalid else { return }
        stay = UIApplication.shared.beginBackgroundTask(withName: "ears") {
            MainActor.assumeIsolated { Ears.shared.endStay("expired") }
        }
        state["stay"] = ["began": stay != .invalid, "at": ProcessInfo.processInfo.systemUptime]
        write()
    }

    func endStay(_ why: String) {
        guard stay != .invalid else { return }
        let ended = stay
        stay = .invalid
        var told = state["stay"] as? [String: Any] ?? [:]
        told["ended"] = why
        told["endedAt"] = ProcessInfo.processInfo.systemUptime
        state["stay"] = told
        write()
        UIApplication.shared.endBackgroundTask(ended)
    }

    private func writeRing() {
        state["ring"] = rang
        write()
    }

    private static func applicationState() -> String {
        switch UIApplication.shared.applicationState {
        case .active: return "active"
        case .inactive: return "inactive"
        case .background: return "background"
        @unknown default: return "unknown"
        }
    }
}

private final class Ringer: NSObject, AVAudioPlayerDelegate {
    private let done: @MainActor (Bool) -> Void

    init(_ done: @escaping @MainActor (Bool) -> Void) {
        self.done = done
    }

    func audioPlayerDidFinishPlaying(_ player: AVAudioPlayer, successfully flag: Bool) {
        Task { @MainActor in self.done(flag) }
    }
}
