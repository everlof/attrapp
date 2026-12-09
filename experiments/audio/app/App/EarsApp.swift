import AVFAudio
import AudioToolbox
import Darwin
import notify
import OSLog
import SwiftUI

// What an app hears and plays, written as apps do it: it asks for the microphone, records two seconds three ways
// (AVAudioRecorder into a file, a tap on AVAudioEngine's input node, an audio queue), measures the level and the strongest
// frequency of each, listens for six seconds in windows of half a second, and plays a second of a 660 Hz tone with
// AVAudioPlayer. Each step comes by button or by a Darwin notification posted in the device (dev.scratch.simulacrum.ears
// .listen, .long, .play); everything goes into Documents/audio.json, which experiments/audio_device.py reads.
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
        for (name, step) in [("listen", 0), ("long", 1), ("play", 2)] {
            var token: Int32 = 0
            notify_register_dispatch("dev.scratch.simulacrum.ears.\(name)", &token, DispatchQueue.main) { _ in
                Task { @MainActor in
                    switch step {
                    case 0: await Ears.shared.listen()
                    case 1: await Ears.shared.listenLong()
                    default: await Ears.shared.play()
                    }
                }
            }
            tokens.append(token)
        }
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
}
