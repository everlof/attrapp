import AVFoundation
import SwiftUI
import UIKit

// Both cameras at once, as an app that shows the person behind the phone and the one holding it does, set up as
// AVFoundation's multi-camera sample sets its session up: a multi-camera session, each camera put in with no
// connections and its ports connected by hand, to a preview layer of its own, a video data output whose frames it
// counts and a metadata output, the back camera's reading codes and the front's finding faces; and the microphone's port
// toward the front to an audio data output, where there is a microphone. Scanner starts with it on -dual YES.
final class DualCamera: NSObject, ObservableObject, AVCaptureVideoDataOutputSampleBufferDelegate, AVCaptureAudioDataOutputSampleBufferDelegate,
                        AVCaptureMetadataOutputObjectsDelegate {
    let session = AVCaptureMultiCamSession()
    let backLayer = AVCaptureVideoPreviewLayer(), frontLayer = AVCaptureVideoPreviewLayer()
    private let backVideo = AVCaptureVideoDataOutput(), frontVideo = AVCaptureVideoDataOutput()
    private let backMetadata = AVCaptureMetadataOutput(), frontMetadata = AVCaptureMetadataOutput()
    private let sound = AVCaptureAudioDataOutput()
    private let frames = DispatchQueue(label: "dual.frames")
    private var backCounted = 0, frontCounted = 0, heardBuffers = 0

    @Published var status = "dual: starting"
    @Published var back = "back: no frames"
    @Published var front = "front: no frames"
    @Published var code = "back code: none"
    @Published var faces = "front faces: none"
    @Published var previews = "previews: unknown"
    @Published var heard = "dual heard: nothing"

    // The microphone asked for first where there is one, as Scanner asks.
    func start() {
        guard AVCaptureDevice.default(for: .audio) != nil, AVCaptureDevice.authorizationStatus(for: .audio) == .notDetermined else { return configure() }
        AVCaptureDevice.requestAccess(for: .audio) { _ in DispatchQueue.main.async { self.configure() } }
    }

    private func configure() {
        guard AVCaptureMultiCamSession.isMultiCamSupported else {
            status = "dual: not supported"
            return
        }
        backLayer.setSessionWithNoConnection(session)
        frontLayer.setSessionWithNoConnection(session)
        session.beginConfiguration()
        let connected = connect(.back, to: backLayer, video: backVideo, metadata: backMetadata, reading: [.qr])
            && connect(.front, to: frontLayer, video: frontVideo, metadata: frontMetadata, reading: [.face])
        let microphone = connectMicrophone()
        session.commitConfiguration()
        guard connected else {
            status = "dual: the cameras could not be connected"
            return
        }
        let sets = AVCaptureDevice.DiscoverySession(deviceTypes: [.builtInWideAngleCamera], mediaType: .video, position: .unspecified)
            .supportedMultiCamDeviceSets
        status = String(format: "dual: supported, %d sets, cost %.2f, pressure %.2f%@", sets.count, session.hardwareCost, session.systemPressureCost,
                        microphone ? ", microphone" : "")
        previews = "previews: back \(describe(backLayer)), front \(describe(frontLayer))"
        DispatchQueue.global(qos: .userInitiated).async { self.session.startRunning() }
    }

    // A preview layer's connection as the app has it: the position of its port, and whether it mirrors.
    private func describe(_ layer: AVCaptureVideoPreviewLayer) -> String {
        guard let connection = layer.connection else { return "no connection" }
        return "\(name(of: connection.inputPorts.first?.sourceDevicePosition)) port, \(connection.isVideoMirrored ? "mirrored" : "not mirrored")"
    }

    private func name(of position: AVCaptureDevice.Position?) -> String {
        position == .back ? "back" : position == .front ? "front" : "no"
    }

    // A camera put in with no connections, and its ports connected by hand: its pictures to the preview layer and the
    // video data output, the objects found in them to the metadata output.
    private func connect(_ position: AVCaptureDevice.Position, to layer: AVCaptureVideoPreviewLayer, video: AVCaptureVideoDataOutput,
                         metadata: AVCaptureMetadataOutput, reading types: [AVMetadataObject.ObjectType]) -> Bool {
        guard let device = AVCaptureDevice.default(.builtInWideAngleCamera, for: .video, position: position),
              let input = try? AVCaptureDeviceInput(device: device), session.canAddInput(input) else { return false }
        session.addInputWithNoConnections(input)
        guard let pictures = input.ports(for: .video, sourceDeviceType: device.deviceType, sourceDevicePosition: position).first,
              let objects = input.ports(for: .metadataObject, sourceDeviceType: device.deviceType, sourceDevicePosition: position).first,
              session.canAddOutput(video), session.canAddOutput(metadata) else { return false }
        session.addOutputWithNoConnections(video)
        session.addOutputWithNoConnections(metadata)
        video.videoSettings = [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA]
        video.setSampleBufferDelegate(self, queue: frames)
        let connections = [AVCaptureConnection(inputPorts: [pictures], output: video), AVCaptureConnection(inputPorts: [objects], output: metadata),
                           AVCaptureConnection(inputPort: pictures, videoPreviewLayer: layer)]
        for connection in connections {
            guard session.canAddConnection(connection) else { return false }
            session.addConnection(connection)
        }
        metadata.setMetadataObjectsDelegate(self, queue: .main)
        metadata.metadataObjectTypes = types.filter { metadata.availableMetadataObjectTypes.contains($0) }
        return true
    }

    // The microphone's port toward the front, as the sample records the front camera's side, where there is a
    // microphone the app may use.
    private func connectMicrophone() -> Bool {
        guard let microphone = AVCaptureDevice.default(for: .audio), AVCaptureDevice.authorizationStatus(for: .audio) == .authorized,
              let input = try? AVCaptureDeviceInput(device: microphone), session.canAddInput(input) else { return false }
        session.addInputWithNoConnections(input)
        guard let port = input.ports(for: .audio, sourceDeviceType: microphone.deviceType, sourceDevicePosition: .front).first,
              session.canAddOutput(sound) else { return false }
        session.addOutputWithNoConnections(sound)
        sound.setSampleBufferDelegate(self, queue: frames)
        let connection = AVCaptureConnection(inputPorts: [port], output: sound)
        guard session.canAddConnection(connection) else { return false }
        session.addConnection(connection)
        return true
    }

    func captureOutput(_ output: AVCaptureOutput, didOutput sampleBuffer: CMSampleBuffer, from connection: AVCaptureConnection) {
        let port = name(of: connection.inputPorts.first?.sourceDevicePosition)
        if output === sound {
            heardBuffers += 1
            guard heardBuffers % 10 == 0 else { return }
            let text = "dual heard: \(heardBuffers) buffers from the \(port) port"
            DispatchQueue.main.async { self.heard = text }
            return
        }
        let isBack = output === backVideo
        if isBack { backCounted += 1 } else { frontCounted += 1 }
        let count = isBack ? backCounted : frontCounted
        guard count % 5 == 0, let pixels = CMSampleBufferGetImageBuffer(sampleBuffer) else { return }
        let text = "\(isBack ? "back" : "front"): frames \(count), \(CVPixelBufferGetWidth(pixels)) x \(CVPixelBufferGetHeight(pixels)) from the \(port) port"
        DispatchQueue.main.async {
            if isBack { self.back = text } else { self.front = text }
        }
    }

    func metadataOutput(_ output: AVCaptureMetadataOutput, didOutput metadataObjects: [AVMetadataObject], from connection: AVCaptureConnection) {
        if output === backMetadata, let readable = metadataObjects.first as? AVMetadataMachineReadableCodeObject, let text = readable.stringValue {
            code = "back code: \(text)"
        } else if output === frontMetadata {
            faces = "front faces: \(metadataObjects.filter { $0.type == .face }.count)"
        }
    }
}

// A preview layer in a view of its own, sized with it.
final class LayerView: UIView {
    var shown: CALayer? {
        didSet {
            oldValue?.removeFromSuperlayer()
            if let shown { layer.addSublayer(shown) }
        }
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        shown?.frame = bounds
    }
}

struct DualPreview: UIViewRepresentable {
    let layer: AVCaptureVideoPreviewLayer

    func makeUIView(context: Context) -> LayerView {
        let view = LayerView()
        view.backgroundColor = .black
        layer.videoGravity = .resizeAspectFill
        view.shown = layer
        return view
    }

    func updateUIView(_ view: LayerView, context: Context) {}
}

// The back camera filling the top, the front one in a corner of it, and what the app found under them.
struct DualView: View {
    @StateObject private var camera = DualCamera()

    var body: some View {
        VStack(spacing: 8) {
            ZStack(alignment: .topTrailing) {
                DualPreview(layer: camera.backLayer)
                DualPreview(layer: camera.frontLayer)
                    .frame(width: 120, height: 160)
                    .clipShape(RoundedRectangle(cornerRadius: 12))
                    .padding(12)
            }
            .frame(maxWidth: .infinity)
            .frame(height: 420)
            .clipped()
            Group {
                Text(camera.status).accessibilityIdentifier("dual")
                Text(camera.back).accessibilityIdentifier("back")
                Text(camera.front).accessibilityIdentifier("front")
                Text(camera.code).accessibilityIdentifier("backCode")
                Text(camera.faces).accessibilityIdentifier("frontFaces")
                Text(camera.previews).accessibilityIdentifier("previews")
                Text(camera.heard).accessibilityIdentifier("dualHeard")
            }
            .font(.system(.footnote, design: .monospaced))
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal)
            Spacer()
        }
        .onAppear { camera.start() }
    }
}
