import AVFoundation
import SwiftUI
import UIKit

// A QR and barcode reader written as any is: the back camera in a capture session, a preview layer, a metadata output
// for the codes, a video data output whose frames it counts, and a photo output. What it sees goes into the labels
// that its UI tests read.
@main
struct ScannerApp: App {
    @StateObject private var camera = Camera()

    var body: some Scene {
        WindowGroup {
            ContentView(camera: camera)
        }
    }
}

final class Camera: NSObject, ObservableObject, AVCaptureMetadataOutputObjectsDelegate, AVCaptureVideoDataOutputSampleBufferDelegate,
                    AVCapturePhotoCaptureDelegate {
    let session = AVCaptureSession()
    private let metadataOutput = AVCaptureMetadataOutput()
    private let videoOutput = AVCaptureVideoDataOutput()
    private let photoOutput = AVCapturePhotoOutput()
    private let frames = DispatchQueue(label: "scanner.frames")
    private var counted = 0
    weak var previewLayer: AVCaptureVideoPreviewLayer?

    @Published var status = "camera: starting"
    @Published var code = "code: none"
    @Published var box = "box: none"
    @Published var frameCount = "frames: 0"
    @Published var photo = "photo: none"

    func start() {
        switch AVCaptureDevice.authorizationStatus(for: .video) {
        case .authorized:
            configure()
        case .notDetermined:
            AVCaptureDevice.requestAccess(for: .video) { granted in
                DispatchQueue.main.async { granted ? self.configure() : (self.status = "camera: not allowed") }
            }
        default:
            status = "camera: not allowed"
        }
    }

    private func configure() {
        guard let device = AVCaptureDevice.default(.builtInWideAngleCamera, for: .video, position: .back),
              let input = try? AVCaptureDeviceInput(device: device) else {
            status = "camera: none"
            return
        }
        session.beginConfiguration()
        session.sessionPreset = .high
        if session.canAddInput(input) { session.addInput(input) }
        if session.canAddOutput(metadataOutput) {
            session.addOutput(metadataOutput)
            metadataOutput.setMetadataObjectsDelegate(self, queue: .main)
            metadataOutput.metadataObjectTypes = [.qr, .ean13, .code128].filter { metadataOutput.availableMetadataObjectTypes.contains($0) }
        }
        if session.canAddOutput(videoOutput) {
            videoOutput.videoSettings = [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA]
            videoOutput.setSampleBufferDelegate(self, queue: frames)
            session.addOutput(videoOutput)
        }
        if session.canAddOutput(photoOutput) { session.addOutput(photoOutput) }
        session.commitConfiguration()
        status = "camera: \(device.localizedName)"
        DispatchQueue.global(qos: .userInitiated).async { self.session.startRunning() }
    }

    func takePhoto() {
        photoOutput.capturePhoto(with: AVCapturePhotoSettings(), delegate: self)
    }

    func metadataOutput(_ output: AVCaptureMetadataOutput, didOutput metadataObjects: [AVMetadataObject], from connection: AVCaptureConnection) {
        guard let readable = metadataObjects.first as? AVMetadataMachineReadableCodeObject, let text = readable.stringValue else { return }
        code = "code: \(text)"
        if let layer = previewLayer, let shown = layer.transformedMetadataObject(for: readable) {
            box = layer.bounds.contains(shown.bounds) ? "box: inside" : "box: outside \(shown.bounds)"
        }
    }

    func captureOutput(_ output: AVCaptureOutput, didOutput sampleBuffer: CMSampleBuffer, from connection: AVCaptureConnection) {
        counted += 1
        guard counted % 5 == 0, let pixels = CMSampleBufferGetImageBuffer(sampleBuffer) else { return }
        let text = "frames: \(counted), \(CVPixelBufferGetWidth(pixels)) x \(CVPixelBufferGetHeight(pixels))"
        DispatchQueue.main.async { self.frameCount = text }
    }

    func photoOutput(_ output: AVCapturePhotoOutput, didFinishProcessingPhoto photo: AVCapturePhoto, error: Error?) {
        let text: String
        if let data = photo.fileDataRepresentation(), let image = UIImage(data: data) {
            text = "photo: \(Int(image.size.width * image.scale)) x \(Int(image.size.height * image.scale))"
        } else {
            text = "photo: failed \(error?.localizedDescription ?? "")"
        }
        DispatchQueue.main.async { self.photo = text }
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
            }
            .font(.system(.footnote, design: .monospaced))
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal)
            Button("Take photo") { camera.takePhoto() }
                .buttonStyle(.borderedProminent)
                .accessibilityIdentifier("take")
            Spacer()
        }
        .onAppear { camera.start() }
    }
}
