import AVFoundation
import ImageIO
import SwiftUI
import UIKit
import Vision

// A QR and barcode reader written as any is: the back camera in a capture session, a preview layer, a metadata output
// for the codes, a video data output whose frames it counts, a photo output and a movie file output, and the microphone
// where there is one. What it sees goes into the labels that its UI tests read. With -recorder writer it records as
// apps that write their own movies do instead: the video and audio data outputs' buffers into an AVAssetWriter. With
// -soundAlone YES its session has the microphone and the movie output only. With -metadata face its metadata output
// asks for faces instead of codes, as apps that mark faces do, with -metadata bodies for people, cats, dogs and
// salient objects, and -camera front starts it on the front camera. With -dual YES it runs both cameras at once instead,
// in a multi-camera session (DualCamera.swift), and with -live YES it takes Live Photos (LivePhoto.swift).
@main
struct ScannerApp: App {
    @StateObject private var camera = Camera()

    var body: some Scene {
        WindowGroup {
            if UserDefaults.standard.bool(forKey: "dual") {
                DualView()
            } else if UserDefaults.standard.bool(forKey: "live") {
                LiveView()
            } else {
                ContentView(camera: camera)
            }
        }
    }
}

final class Camera: NSObject, ObservableObject, AVCaptureMetadataOutputObjectsDelegate, AVCaptureVideoDataOutputSampleBufferDelegate,
                    AVCaptureAudioDataOutputSampleBufferDelegate, AVCapturePhotoCaptureDelegate, AVCaptureFileOutputRecordingDelegate {
    let session = AVCaptureSession()
    private let metadataOutput = AVCaptureMetadataOutput()
    private let videoOutput = AVCaptureVideoDataOutput()
    private let photoOutput = AVCapturePhotoOutput()
    private let movieOutput = AVCaptureMovieFileOutput()
    private let audioOutput = AVCaptureAudioDataOutput()
    private let frames = DispatchQueue(label: "scanner.frames")      // the data outputs' buffers, and the writer's work
    private let writes = UserDefaults.standard.string(forKey: "recorder") == "writer"
    private var device: AVCaptureDevice?
    private var counted = 0, heardBuffers = 0
    private var writer: AVAssetWriter?, writerVideo: AVAssetWriterInput?, writerSound: AVAssetWriterInput?, writerStarted = false
    private let facesWanted = UserDefaults.standard.string(forKey: "metadata") == "face"
    private let bodiesWanted = UserDefaults.standard.string(forKey: "metadata") == "bodies"
    private var firstFaceID: Int?, faceLooks = 0, faceIDChanged = false
    private var firstBody: (type: AVMetadataObject.ObjectType, id: Int)?, bodyLooks = 0, bodyIDChanged = false
    weak var previewLayer: AVCaptureVideoPreviewLayer?

    @Published var status = "camera: starting"
    @Published var code = "code: none"
    @Published var box = "box: none"
    @Published var frameCount = "frames: 0"
    @Published var photo = "photo: none"
    @Published var photoFile = "photo file: none"
    @Published var movie = "movie: none"
    @Published var sound = "sound: none"
    @Published var microphone = "microphone: none"
    @Published var heard = "heard: nothing"
    @Published var faces = "faces: none"
    @Published var face = "face: none"
    @Published var frameFace = "frame face: none"
    @Published var preview = "preview: unknown"
    @Published var bodies = "bodies: none"
    @Published var body = "body: none"
    @Published var torch = "torch: off"
    @Published var recording = false

    func start() {
        switch AVCaptureDevice.authorizationStatus(for: .video) {
        case .authorized:
            askForTheMicrophone()
        case .notDetermined:
            AVCaptureDevice.requestAccess(for: .video) { granted in
                DispatchQueue.main.async { granted ? self.askForTheMicrophone() : (self.status = "camera: not allowed") }
            }
        default:
            status = "camera: not allowed"
        }
    }

    // The microphone where there is one, asked for as the camera is, before the session is made.
    private func askForTheMicrophone() {
        guard AVCaptureDevice.default(for: .audio) != nil, AVCaptureDevice.authorizationStatus(for: .audio) == .notDetermined else { return configure() }
        AVCaptureDevice.requestAccess(for: .audio) { _ in DispatchQueue.main.async { self.configure() } }
    }

    private func configure() {
        if UserDefaults.standard.bool(forKey: "soundAlone") { return configureSoundAlone() }
        let position: AVCaptureDevice.Position = UserDefaults.standard.string(forKey: "camera") == "front" ? .front : .back
        guard let device = AVCaptureDevice.default(.builtInWideAngleCamera, for: .video, position: position),
              let input = try? AVCaptureDeviceInput(device: device) else {
            status = "camera: none"
            return
        }
        session.beginConfiguration()
        session.sessionPreset = .high
        if session.canAddInput(input) { session.addInput(input) }
        if let microphone = AVCaptureDevice.default(for: .audio), AVCaptureDevice.authorizationStatus(for: .audio) == .authorized,
           let sound = try? AVCaptureDeviceInput(device: microphone), session.canAddInput(sound) {
            session.addInput(sound)
            self.microphone = "microphone: \(microphone.localizedName.isEmpty ? "unnamed" : microphone.localizedName)"
        }
        if session.canAddOutput(metadataOutput) {
            session.addOutput(metadataOutput)
            metadataOutput.setMetadataObjectsDelegate(self, queue: .main)
            let wanted: [AVMetadataObject.ObjectType] = facesWanted ? [.face]
                : bodiesWanted ? [.humanBody, .humanFullBody, .catBody, .dogBody, .salientObject] : [.qr, .ean13, .code128]
            metadataOutput.metadataObjectTypes = wanted.filter { metadataOutput.availableMetadataObjectTypes.contains($0) }
        }
        if session.canAddOutput(videoOutput) {
            videoOutput.videoSettings = [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA]
            videoOutput.setSampleBufferDelegate(self, queue: frames)
            session.addOutput(videoOutput)
        }
        if session.canAddOutput(photoOutput) { session.addOutput(photoOutput) }
        if writes {
            // Upright frames for the writer, as the rotation coordinator turns them for a phone held upright.
            videoOutput.connection(with: .video)?.videoRotationAngle = AVCaptureDevice.RotationCoordinator(device: device, previewLayer: nil)
                .videoRotationAngleForHorizonLevelCapture
            if microphone != "microphone: none", session.canAddOutput(audioOutput) {
                audioOutput.setSampleBufferDelegate(self, queue: frames)
                session.addOutput(audioOutput)
            }
        } else if session.canAddOutput(movieOutput) {
            session.addOutput(movieOutput)
            // The longest a movie may be, where the launch says (-maxSeconds N).
            let longest = UserDefaults.standard.double(forKey: "maxSeconds")
            if longest > 0 { movieOutput.maxRecordedDuration = CMTime(seconds: longest, preferredTimescale: 600) }
        }
        session.commitConfiguration()
        self.device = device
        status = "camera: \(device.localizedName)"
        DispatchQueue.global(qos: .userInitiated).async { self.session.startRunning() }
    }

    // The microphone alone and a movie output, as an app that records sound through a capture session has them. Only
    // where attrapp's audio library is in the app (AttrappAudioMicrophone): without it AVFoundation's own session would
    // run and record the Mac's microphone, and the Mac would ask.
    private func configureSoundAlone() {
        guard dlsym(UnsafeMutableRawPointer(bitPattern: -2), "AttrappAudioMicrophone") != nil,
              let microphone = AVCaptureDevice.default(for: .audio), AVCaptureDevice.authorizationStatus(for: .audio) == .authorized,
              let input = try? AVCaptureDeviceInput(device: microphone) else {
            status = "camera: not used, no microphone"
            return
        }
        session.beginConfiguration()
        if session.canAddInput(input) { session.addInput(input) }
        if session.canAddOutput(movieOutput) { session.addOutput(movieOutput) }
        session.commitConfiguration()
        self.microphone = "microphone: \(microphone.localizedName)"
        status = "camera: not used"
        DispatchQueue.global(qos: .userInitiated).async { self.session.startRunning() }
    }

    // A photo as the settings ask for it: HEIC where the app was told to ask for HEVC (-photoFormat hevc) and the output
    // offers it, as AVCam asks, and AVFoundation's default otherwise.
    func takePhoto() {
        let hevc = UserDefaults.standard.string(forKey: "photoFormat") == "hevc" && photoOutput.availablePhotoCodecTypes.contains(.hevc)
        photoOutput.capturePhoto(with: hevc ? AVCapturePhotoSettings(format: [AVVideoCodecKey: AVVideoCodecType.hevc]) : AVCapturePhotoSettings(),
                                 delegate: self)
    }

    // The torch dimmed to half, as an app that lights a scene softly asks, or off again; with the level and state the
    // camera then reports.
    func toggleTorch() {
        guard let device, device.hasTorch else {
            torch = "torch: none"
            return
        }
        do {
            try device.lockForConfiguration()
            if device.torchMode == .on {
                device.torchMode = .off
            } else {
                try device.setTorchModeOn(level: 0.5)
            }
            device.unlockForConfiguration()
            torch = "torch: \(device.torchMode == .on ? "on" : "off"), level \(device.torchLevel), active \(device.isTorchActive)"
        } catch {
            torch = "torch: failed, \(error.localizedDescription)"
        }
    }

    // A movie as AVCam records one: turned level with the horizon by the rotation coordinator, into a new file.
    func toggleRecording() {
        if writes { return toggleWriting() }
        if movieOutput.isRecording {
            movieOutput.stopRecording()
            return
        }
        if let device, let connection = movieOutput.connection(with: .video) {
            connection.videoRotationAngle = AVCaptureDevice.RotationCoordinator(device: device, previewLayer: previewLayer).videoRotationAngleForHorizonLevelCapture
        }
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("movie-\(UUID().uuidString).mov")
        movieOutput.startRecording(to: url, recordingDelegate: self)
        movie = "movie: starting"
    }

    func fileOutput(_ output: AVCaptureFileOutput, didStartRecordingTo fileURL: URL, from connections: [AVCaptureConnection]) {
        DispatchQueue.main.async {
            self.recording = true
            self.movie = "movie: recording"
        }
    }

    func fileOutput(_ output: AVCaptureFileOutput, didFinishRecordingTo outputFileURL: URL, from connections: [AVCaptureConnection], error: Error?) {
        readBack(outputFileURL, error: error)
    }

    // A movie as apps that write their own record one: the frames and the sound as the data outputs deliver them, into
    // an AVAssetWriter with the settings AVFoundation recommends for each.
    private func toggleWriting() {
        frames.async {
            if let writer = self.writer {
                self.writer = nil
                self.writerVideo?.markAsFinished()
                self.writerSound?.markAsFinished()
                writer.finishWriting { self.readBack(writer.outputURL, error: writer.error) }
                return
            }
            let url = FileManager.default.temporaryDirectory.appendingPathComponent("written-\(UUID().uuidString).mov")
            guard let writer = try? AVAssetWriter(outputURL: url, fileType: .mov) else { return }
            let video = AVAssetWriterInput(mediaType: .video, outputSettings: self.videoOutput.recommendedVideoSettingsForAssetWriter(writingTo: .mov))
            video.expectsMediaDataInRealTime = true
            writer.add(video)
            self.writerSound = nil
            if self.session.outputs.contains(self.audioOutput), let settings = self.audioOutput.recommendedAudioSettingsForAssetWriter(writingTo: .mov) {
                let sound = AVAssetWriterInput(mediaType: .audio, outputSettings: settings)
                sound.expectsMediaDataInRealTime = true
                writer.add(sound)
                self.writerSound = sound
            }
            writer.startWriting()
            self.writer = writer
            self.writerVideo = video
            self.writerStarted = false
            DispatchQueue.main.async { self.movie = "movie: starting" }
        }
    }

    private func write(_ sample: CMSampleBuffer, video: Bool) {
        guard let writer, writer.status == .writing else { return }
        if !writerStarted {
            guard video else { return }                                  // a movie begins with a picture
            writer.startSession(atSourceTime: sample.presentationTimeStamp)
            writerStarted = true
            DispatchQueue.main.async {
                self.recording = true
                self.movie = "movie: recording"
            }
        }
        if let input = video ? writerVideo : writerSound, input.isReadyForMoreMediaData { input.append(sample) }
    }

    // What the finished file holds, read back from it: the video track's size and turn, its codec and the duration, and
    // the sound track's format.
    private func readBack(_ url: URL, error: Error?) {
        Task {
            var text: String, sound = "sound: none"
            do {
                let asset = AVURLAsset(url: url)
                let duration = try await asset.load(.duration)
                if let track = try await asset.loadTracks(withMediaType: .video).first {
                    let (size, transform, formats) = try await track.load(.naturalSize, .preferredTransform, .formatDescriptions)
                    let turned = Int((atan2(transform.b, transform.a) * 180 / .pi).rounded())
                    let codec = formats.first.map { String(fourCC: CMFormatDescriptionGetMediaSubType($0)) } ?? "?"
                    text = String(format: "movie: %d x %d, %d°, %@, %.1f s", Int(size.width), Int(size.height), turned, codec, duration.seconds)
                } else {
                    text = String(format: "movie: sound alone, %.1f s", duration.seconds)
                }
                if let track = try await asset.loadTracks(withMediaType: .audio).first,
                   let format = try await track.load(.formatDescriptions).first,
                   let basic = CMAudioFormatDescriptionGetStreamBasicDescription(format)?.pointee {
                    sound = String(format: "sound: %@, %.0f Hz, %d channel%@", String(fourCC: basic.mFormatID).trimmingCharacters(in: .whitespaces),
                                   basic.mSampleRate, Int(basic.mChannelsPerFrame), basic.mChannelsPerFrame == 1 ? "" : "s")
                }
            } catch {
                text = "movie: unreadable, \(error.localizedDescription)"
            }
            if let error { text += ", \((error as NSError).code)" }
            await MainActor.run {
                self.recording = false
                self.movie = text
                self.sound = sound
            }
        }
    }

    // The other camera in the running session, as a camera app's switch turns it.
    func switchCamera() {
        guard let current = session.inputs.compactMap({ $0 as? AVCaptureDeviceInput }).first(where: { $0.device.hasMediaType(.video) }),
              let device = AVCaptureDevice.default(.builtInWideAngleCamera, for: .video, position: current.device.position == .front ? .back : .front),
              let input = try? AVCaptureDeviceInput(device: device) else { return }
        session.beginConfiguration()
        session.removeInput(current)
        session.addInput(session.canAddInput(input) ? input : current)
        session.commitConfiguration()
        self.device = device
        status = "camera: \(device.localizedName)"
    }

    func metadataOutput(_ output: AVCaptureMetadataOutput, didOutput metadataObjects: [AVMetadataObject], from connection: AVCaptureConnection) {
        if facesWanted { return noteFaces(metadataObjects.compactMap { $0 as? AVMetadataFaceObject }) }
        if bodiesWanted { return noteBodies(metadataObjects) }
        guard let readable = metadataObjects.first as? AVMetadataMachineReadableCodeObject, let text = readable.stringValue else { return }
        code = "code: \(text)"
        if let layer = previewLayer, let shown = layer.transformedMetadataObject(for: readable) {
            box = layer.bounds.contains(shown.bounds) ? "box: inside" : "box: outside \(shown.bounds)"
        }
    }

    // The faces as an app that marks them has them: how many, on which camera, and the first as the preview shows it,
    // whose roll is about 0 where it is upright, and whether it kept its number from one look to the next.
    private func noteFaces(_ found: [AVMetadataFaceObject]) {
        faces = "faces: \(found.count) on \(device?.position == .front ? "front" : "back")"
        preview = "preview: \(previewLayer?.connection?.isVideoMirrored == true ? "mirrored" : "not mirrored")"
        guard let first = found.first, let layer = previewLayer,
              let shown = layer.transformedMetadataObject(for: first) as? AVMetadataFaceObject else { return }
        faceLooks += 1
        if firstFaceID == nil { firstFaceID = first.faceID }
        faceIDChanged = faceIDChanged || first.faceID != firstFaceID
        let roll = shown.hasRollAngle ? String(format: "%.0f", shown.rollAngle) : "none"
        let yaw = shown.hasYawAngle ? String(format: "%.0f", shown.yawAngle) : "none"
        let middle = layer.bounds.contains(CGPoint(x: shown.bounds.midX, y: shown.bounds.midY))
        face = "face: id \(faceIDChanged ? "changed" : "kept") over \(faceLooks), roll \(roll), yaw \(yaw), \(objectID(of: first, as: first.faceID)), "
            + "middle \(middle ? "inside" : "outside")"
    }

    // Whether an object's objectID, which iOS 26 gave every metadata object, is the number it has as a face or body.
    private func objectID(of object: AVMetadataObject, as number: Int) -> String {
        guard #available(iOS 26, *) else { return "object id unknown" }
        return object.objectID == number ? "object id same" : "object id \(object.objectID)"
    }

    // People, cats, dogs and salient objects as an app that marks them has them: how many of each kind, on which camera,
    // and the first cat, or else the first person, as the preview shows it: its kind and class, whether it kept its
    // number from one look to the next, and whether its objectID is that number.
    private func noteBodies(_ found: [AVMetadataObject]) {
        func count(_ type: AVMetadataObject.ObjectType) -> Int { found.filter { $0.type == type }.count }
        bodies = "bodies: human \(count(.humanBody)), whole \(count(.humanFullBody)), cat \(count(.catBody)), dog \(count(.dogBody)), "
            + "salient \(count(.salientObject)) on \(device?.position == .front ? "front" : "back")"
        guard let first = (found.first { $0.type == .catBody } ?? found.first { $0.type == .humanBody }) as? AVMetadataBodyObject,
              let layer = previewLayer, let shown = layer.transformedMetadataObject(for: first) else { return }
        if firstBody?.type != first.type {
            firstBody = (first.type, first.bodyID)
            bodyLooks = 0
            bodyIDChanged = false
        }
        bodyLooks += 1
        bodyIDChanged = bodyIDChanged || first.bodyID != firstBody?.id
        let middle = layer.bounds.contains(CGPoint(x: shown.bounds.midX, y: shown.bounds.midY))
        body = "body: \(first.type.rawValue) \(String(describing: Swift.type(of: shown))) id \(bodyIDChanged ? "changed" : "kept") over \(bodyLooks), "
            + "\(objectID(of: first, as: first.bodyID)), middle \(middle ? "inside" : "outside")"
    }

    func captureOutput(_ output: AVCaptureOutput, didOutput sampleBuffer: CMSampleBuffer, from connection: AVCaptureConnection) {
        if output === audioOutput {
            heardBuffers += 1
            write(sampleBuffer, video: false)
            guard heardBuffers % 10 == 0 else { return }
            // How loud, as the connection's channel says, and the sound's format.
            let level = connection.audioChannels.first?.averagePowerLevel ?? -160
            let rate = sampleBuffer.formatDescription?.audioStreamBasicDescription?.mSampleRate ?? 0
            let text = String(format: "heard: %d buffers, %.0f Hz, %.0f dB", heardBuffers, rate, level)
            DispatchQueue.main.async { self.heard = text }
            return
        }
        write(sampleBuffer, video: true)
        counted += 1
        guard counted % 5 == 0, let pixels = CMSampleBufferGetImageBuffer(sampleBuffer) else { return }
        let text = "frames: \(counted), \(CVPixelBufferGetWidth(pixels)) x \(CVPixelBufferGetHeight(pixels))"
        DispatchQueue.main.async { self.frameCount = text }
        if facesWanted && counted % 15 == 0 { findFace(in: pixels) }
    }

    // A face in a frame as it comes, read upright as a phone's frames held upright are, by `.right` (either camera's
    // sensor lies turned a quarter to the left): where it is across the picture, as the person at the camera sees it.
    private func findFace(in pixels: CVPixelBuffer) {
        let request = VNDetectFaceRectanglesRequest()
        try? VNImageRequestHandler(cvPixelBuffer: pixels, orientation: .right).perform([request])
        guard let found = request.results?.first else { return }
        let text = String(format: "frame face: across %.2f to %.2f", found.boundingBox.minX, found.boundingBox.maxX)
        DispatchQueue.main.async { self.frameFace = text }
    }

    func photoOutput(_ output: AVCapturePhotoOutput, didFinishProcessingPhoto photo: AVCapturePhoto, error: Error?) {
        let text: String
        var file = "photo file: none"
        if let data = photo.fileDataRepresentation(), let image = UIImage(data: data) {
            text = "photo: \(Int(image.size.width * image.scale)) x \(Int(image.size.height * image.scale))"
            file = "photo file: \(CGImageSourceCreateWithData(data as CFData, nil).flatMap { CGImageSourceGetType($0) as String? } ?? "unknown")"
        } else {
            text = "photo: failed \(error?.localizedDescription ?? "")"
        }
        DispatchQueue.main.async {
            self.photo = text
            self.photoFile = file
        }
    }
}

extension String {
    init(fourCC code: FourCharCode) {
        self = String([24, 16, 8, 0].map { Character(UnicodeScalar(UInt8((code >> $0) & 0xff))) })
    }
}

final class PreviewView: UIView {
    override class var layerClass: AnyClass { AVCaptureVideoPreviewLayer.self }
    var previewLayer: AVCaptureVideoPreviewLayer { layer as! AVCaptureVideoPreviewLayer }
}

struct Preview: UIViewRepresentable {
    let camera: Camera

    func makeUIView(context: Context) -> PreviewView {
        let view = PreviewView()
        view.backgroundColor = .black
        view.previewLayer.session = camera.session
        view.previewLayer.videoGravity = .resizeAspectFill
        camera.previewLayer = view.previewLayer
        return view
    }

    func updateUIView(_ view: PreviewView, context: Context) {}
}

struct ContentView: View {
    @ObservedObject var camera: Camera

    var body: some View {
        VStack(spacing: 8) {
            Preview(camera: camera)
                .frame(maxWidth: .infinity)
                .frame(height: 420)
                .clipped()
            Group {
                Text(camera.status).accessibilityIdentifier("camera")
                Text(camera.code).accessibilityIdentifier("code")
                Text(camera.box).accessibilityIdentifier("box")
                Text(camera.frameCount).accessibilityIdentifier("frames")
                Text(camera.photo).accessibilityIdentifier("photo")
                Text(camera.photoFile).accessibilityIdentifier("photoFile")
                Text(camera.movie).accessibilityIdentifier("movie")
                Text(camera.sound).accessibilityIdentifier("sound")
                Text(camera.microphone).accessibilityIdentifier("microphone")
                Text(camera.heard).accessibilityIdentifier("heard")
            }
            .font(.system(.footnote, design: .monospaced))
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal)
            Group {
                Text(camera.faces).accessibilityIdentifier("faces")
                Text(camera.face).accessibilityIdentifier("face")
                Text(camera.frameFace).accessibilityIdentifier("frameFace")
                Text(camera.preview).accessibilityIdentifier("preview")
                Text(camera.bodies).accessibilityIdentifier("bodies")
                Text(camera.body).accessibilityIdentifier("body")
                Text(camera.torch).accessibilityIdentifier("torch")
            }
            .font(.system(.footnote, design: .monospaced))
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal)
            HStack {
                Button("Take photo") { camera.takePhoto() }
                    .buttonStyle(.borderedProminent)
                    .accessibilityIdentifier("take")
                Button(camera.recording ? "Stop" : "Record") { camera.toggleRecording() }
                    .buttonStyle(.bordered)
                    .accessibilityIdentifier("record")
                Button("Switch") { camera.switchCamera() }
                    .buttonStyle(.bordered)
                    .accessibilityIdentifier("switch")
                Button("Torch") { camera.toggleTorch() }
                    .buttonStyle(.bordered)
                    .accessibilityIdentifier("torch")
            }
            Spacer()
        }
        .onAppear { camera.start() }
    }
}
