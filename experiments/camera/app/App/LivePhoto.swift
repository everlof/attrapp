import AVFoundation
import ImageIO
import Photos
import SwiftUI
import UIKit

// Live Photos, taken as Apple's AVCam takes them: the photo preset, the back camera and the microphone where there is
// one, a photo output with Live Photo capture on where it is supported, and a capture that asks for a movie file
// besides the photo. What each step gave the app goes into labels that its UI tests read: the delegate's calls in
// turn, the photo, the movie's length, the photo's time in it, its size and sound, the identifiers that pair the two
// files, whether Photos takes them as one Live Photo, and what the photo library made of the two once saved. Scanner
// starts with it on -live YES.
final class LiveCamera: NSObject, ObservableObject, AVCapturePhotoCaptureDelegate {
    let session = AVCaptureSession()
    let previewLayer = AVCaptureVideoPreviewLayer()
    private let output = AVCapturePhotoOutput()
    private var calls: [String] = []
    private var photoURL: URL?, photoIdentifier = "none", movieURL: URL?

    @Published var support = "live: starting"
    @Published var order = "order: none"
    @Published var photo = "live photo: none"
    @Published var movie = "live movie: none"
    @Published var paired = "paired: unknown"
    @Published var saved = "saved: none"

    // The microphone asked for first where there is one, as Scanner asks.
    func start() {
        guard AVCaptureDevice.default(for: .audio) != nil, AVCaptureDevice.authorizationStatus(for: .audio) == .notDetermined else { return configure() }
        AVCaptureDevice.requestAccess(for: .audio) { _ in DispatchQueue.main.async { self.configure() } }
    }

    private func configure() {
        guard let camera = AVCaptureDevice.default(.builtInWideAngleCamera, for: .video, position: .back) else {
            support = "live: no camera"
            return
        }
        // Opened as AVCam opens it, without asking first: AVFoundation asks for the app, and refuses an input where the
        // camera was refused.
        let input: AVCaptureDeviceInput
        do {
            input = try AVCaptureDeviceInput(device: camera)
        } catch {
            support = "live: no input, \((error as NSError).domain) \((error as NSError).code)"
            return
        }
        previewLayer.session = session
        session.beginConfiguration()
        session.sessionPreset = .photo
        if session.canAddInput(input) { session.addInput(input) }
        var microphone = false
        if let device = AVCaptureDevice.default(for: .audio), AVCaptureDevice.authorizationStatus(for: .audio) == .authorized,
           let sound = try? AVCaptureDeviceInput(device: device), session.canAddInput(sound) {
            session.addInput(sound)
            microphone = true
        }
        if session.canAddOutput(output) { session.addOutput(output) }
        output.isLivePhotoCaptureEnabled = output.isLivePhotoCaptureSupported
        session.commitConfiguration()
        // The photo upright, as the rotation coordinator turns it for a phone held upright.
        output.connection(with: .video)?.videoRotationAngle = AVCaptureDevice.RotationCoordinator(device: camera, previewLayer: nil)
            .videoRotationAngleForHorizonLevelCapture
        let codecs = output.availableLivePhotoVideoCodecTypes.map(\.rawValue).joined(separator: " ")
        support = "live: supported \(output.isLivePhotoCaptureSupported), enabled \(output.isLivePhotoCaptureEnabled), "
            + "trimming \(output.isLivePhotoAutoTrimmingEnabled), codecs \(codecs)\(microphone ? ", microphone" : "")"
        DispatchQueue.global(qos: .userInitiated).async { self.session.startRunning() }
    }

    // A photo with a movie for its Live Photo, in the temporary folder, as AVCam asks for one.
    func takeLivePhoto() {
        let settings = AVCapturePhotoSettings()
        if output.isLivePhotoCaptureEnabled {
            settings.livePhotoMovieFileURL = FileManager.default.temporaryDirectory.appendingPathComponent("live-\(UUID().uuidString).mov")
        }
        calls = []
        order = "order: taking"
        output.capturePhoto(with: settings, delegate: self)
    }

    private func note(_ call: String) {
        DispatchQueue.main.async {
            self.calls.append(call)
            self.order = "order: " + self.calls.joined(separator: ", ")
        }
    }

    func photoOutput(_ output: AVCapturePhotoOutput, willBeginCaptureFor resolvedSettings: AVCaptureResolvedPhotoSettings) {
        let size = resolvedSettings.livePhotoMovieDimensions
        note("begin \(size.width) x \(size.height)")
    }

    func photoOutput(_ output: AVCapturePhotoOutput, willCapturePhotoFor resolvedSettings: AVCaptureResolvedPhotoSettings) {
        note("will capture")
    }

    func photoOutput(_ output: AVCapturePhotoOutput, didCapturePhotoFor resolvedSettings: AVCaptureResolvedPhotoSettings) {
        note("captured")
    }

    // The photo kept as a file, and the identifier in its maker note that pairs it with the movie.
    func photoOutput(_ output: AVCapturePhotoOutput, didFinishProcessingPhoto photo: AVCapturePhoto, error: Error?) {
        note("photo")
        guard let data = photo.fileDataRepresentation(), let image = UIImage(data: data), let source = CGImageSourceCreateWithData(data as CFData, nil) else {
            DispatchQueue.main.async { self.photo = "live photo: failed \(error?.localizedDescription ?? "")" }
            return
        }
        let heic = (CGImageSourceGetType(source) as String?) == "public.heic"
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("live-\(photo.resolvedSettings.uniqueID).\(heic ? "heic" : "jpg")")
        try? data.write(to: url)
        let properties = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [String: Any]
        let identifier = (properties?[kCGImagePropertyMakerAppleDictionary as String] as? [String: Any])?["17"] as? String
        let text = "live photo: \(Int(image.size.width * image.scale)) x \(Int(image.size.height * image.scale)), \(identifier == nil ? "without" : "with") an identifier"
        DispatchQueue.main.async {
            self.photoURL = url
            self.photoIdentifier = identifier ?? "none"
            self.photo = text
        }
    }

    func photoOutput(_ output: AVCapturePhotoOutput, didFinishRecordingLivePhotoMovieForEventualFileAt outputFileURL: URL,
                     resolvedSettings: AVCaptureResolvedPhotoSettings) {
        note("recorded")
    }

    // The movie as read back from its file: its length and the photo's time in it as the delegate was told them, its
    // picture's size and turn, its sound, the photo's time as a track of its own, and its identifier.
    func photoOutput(_ output: AVCapturePhotoOutput, didFinishProcessingLivePhotoToMovieFileAt outputFileURL: URL, duration: CMTime,
                     photoDisplayTime: CMTime, resolvedSettings: AVCaptureResolvedPhotoSettings, error: Error?) {
        note("movie")
        if let error {
            DispatchQueue.main.async { self.movie = "live movie: failed \(error.localizedDescription)" }
            return
        }
        Task {
            let asset = AVURLAsset(url: outputFileURL)
            var said = String(format: "live movie: %.1f s, the photo at %.1f s", duration.seconds, photoDisplayTime.seconds)
            if let track = try? await asset.loadTracks(withMediaType: .video).first,
               let (size, transform) = try? await track.load(.naturalSize, .preferredTransform) {
                said += String(format: ", %d x %d, %d°", Int(size.width), Int(size.height), Int((atan2(transform.b, transform.a) * 180 / .pi).rounded()))
            }
            said += (try? await asset.loadTracks(withMediaType: .audio))?.isEmpty == false ? ", sound" : ", no sound"
            var still = false
            for track in (try? await asset.loadTracks(withMediaType: .metadata)) ?? [] {
                for description in (try? await track.load(.formatDescriptions)) ?? [] {
                    let identifiers = CMMetadataFormatDescriptionGetIdentifiers(description) as? [String] ?? []
                    still = still || identifiers.contains("mdta/com.apple.quicktime.still-image-time")
                }
            }
            said += still ? ", the photo's time" : ", no photo's time"
            let items = AVMetadataItem.metadataItems(from: (try? await asset.load(.metadata)) ?? [], filteredByIdentifier: .quickTimeMetadataContentIdentifier)
            let identifier = (try? await items.first?.load(.stringValue)) ?? nil
            await MainActor.run {
                self.movie = said
                self.movieURL = outputFileURL
                self.pair(movie: outputFileURL, identifier: identifier ?? "none")
            }
        }
    }

    func photoOutput(_ output: AVCapturePhotoOutput, didFinishCaptureFor resolvedSettings: AVCaptureResolvedPhotoSettings, error: Error?) {
        note(error == nil ? "finished" : "finished with \(error!.localizedDescription)")
    }

    // Whether the photo and the movie carry one identifier, and whether Photos makes one Live Photo of the two files.
    private func pair(movie: URL, identifier: String) {
        guard let photoURL else {
            paired = "paired: no photo"
            return
        }
        let same = identifier != "none" && identifier == photoIdentifier
        PHLivePhoto.request(withResourceFileURLs: [photoURL, movie], placeholderImage: nil, targetSize: CGSize(width: 300, height: 400),
                            contentMode: .aspectFit) { livePhoto, info in
            if info[PHLivePhotoInfoIsDegradedKey] as? Bool == true { return }
            let error = info[PHLivePhotoInfoErrorKey] as? Error
            DispatchQueue.main.async {
                self.paired = "paired: \(same ? "one identifier" : "two identifiers"), "
                    + (livePhoto != nil ? "a Live Photo" : "no Live Photo: \(error?.localizedDescription ?? "nothing said")")
            }
        }
    }

    // The photo and its movie saved to the photo library as one asset, as AVCam saves a Live Photo, and what the
    // library made of them, read back: whether the asset is a Live Photo, and its resources.
    func save() {
        guard let photoURL, let movieURL else {
            saved = "saved: nothing to save"
            return
        }
        saved = "saved: saving"
        PHPhotoLibrary.requestAuthorization(for: .readWrite) { status in
            guard status == .authorized else {
                DispatchQueue.main.async { self.saved = "saved: not allowed, \(status.rawValue)" }
                return
            }
            var identifier: String?
            PHPhotoLibrary.shared().performChanges({
                let request = PHAssetCreationRequest.forAsset()
                request.addResource(with: .photo, fileURL: photoURL, options: nil)
                request.addResource(with: .pairedVideo, fileURL: movieURL, options: nil)
                identifier = request.placeholderForCreatedAsset?.localIdentifier
            }) { _, error in
                let text: String
                if let identifier, let asset = PHAsset.fetchAssets(withLocalIdentifiers: [identifier], options: nil).firstObject {
                    let resources = PHAssetResource.assetResources(for: asset).map { resource in
                        resource.type == .photo ? "photo" : resource.type == .pairedVideo ? "paired video" : "type \(resource.type.rawValue)"
                    }
                    text = "saved: \(asset.mediaSubtypes.contains(.photoLive) ? "a Live Photo" : "no Live Photo"), \(resources.joined(separator: " and "))"
                } else {
                    text = "saved: failed, " + ((error as NSError?).map { "\($0.domain) \($0.code)" } ?? "no asset")
                }
                DispatchQueue.main.async { self.saved = text }
            }
        }
    }
}

// The camera's preview, and what the Live Photo gave the app under it.
struct LiveView: View {
    @StateObject private var camera = LiveCamera()

    var body: some View {
        VStack(spacing: 8) {
            DualPreview(layer: camera.previewLayer)
                .frame(maxWidth: .infinity)
                .frame(height: 380)
                .clipped()
            Group {
                Text(camera.support).accessibilityIdentifier("liveSupport")
                Text(camera.order).accessibilityIdentifier("liveOrder")
                Text(camera.photo).accessibilityIdentifier("livePhoto")
                Text(camera.movie).accessibilityIdentifier("liveMovie")
                Text(camera.paired).accessibilityIdentifier("livePaired")
                Text(camera.saved).accessibilityIdentifier("liveSaved")
            }
            .font(.system(.footnote, design: .monospaced))
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal)
            Button("Take Live Photo") { camera.takeLivePhoto() }
                .accessibilityIdentifier("takeLivePhoto")
            Button("Save Live Photo") { camera.save() }
                .accessibilityIdentifier("saveLivePhoto")
            Spacer()
        }
        .onAppear { camera.start() }
    }
}
