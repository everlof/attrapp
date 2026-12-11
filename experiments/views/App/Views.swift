import AVFoundation
import ContactsUI
import CoreImage
import ImageIO
import Photos
import PhotosUI
import SafariServices
import StoreKit
import UIKit
import UniformTypeIdentifiers
import Vision
import VisionKit

// Presents one of the system's views at launch (-autoShow NAME) and writes down, five seconds later, what is on the
// screen: whether the view is presented, which classes its view tree holds, and whether a view drawn by another
// process (_UIRemoteView) has arrived in it with a size. Documents/state.json is read from the Mac. The window is a
// scene's: on iOS 27 UIKit stops an app that has not adopted scenes (views-slim-1). The camera's two views, UIKit's
// picker and VisionKit's scanner, are presented only where their frameworks say a camera is there, as an app does,
// and what they gave the app is written down as it comes. "video" is the picker for movies alone, "video-high" for
// movies of high quality and at most 2 s, "trim" for movies with editing, "front" the picker on the front camera and
// "edit" the picker with editing; "scanner-tap" is the scanner, which writes down where it has the code, and on a tap
// on it takes a photo and zooms to 2.
final class Shower: NSObject, UIImagePickerControllerDelegate, UINavigationControllerDelegate, DataScannerViewControllerDelegate,
                    VNDocumentCameraViewControllerDelegate {
    static let shared = Shower()
    var note: [String: Any] = [:]
    var lastName = ""
    var written: [String: Any] = [:]

    func view(_ name: String) -> UIViewController? {
        switch name {
        case "share": return UIActivityViewController(activityItems: ["Shared from Views", URL(string: "https://example.com/")!], applicationActivities: nil)
        case "photos":
            var configuration = PHPickerConfiguration()
            configuration.selectionLimit = 1
            return PHPickerViewController(configuration: configuration)
        case "documents": return UIDocumentPickerViewController(forOpeningContentTypes: [.item])
        case "safari": return SFSafariViewController(url: URL(string: "https://example.com/")!)
        case "contacts": return CNContactPickerViewController()
        case "store":
            let store = SKStoreProductViewController()
            store.loadProduct(withParameters: [SKStoreProductParameterITunesItemIdentifier: 284882215]) { loaded, error in
                self.note["storeLoaded"] = loaded
                self.note["storeError"] = error.map { "\($0)" } ?? ""
            }
            return store
        case "colour": return UIColorPickerViewController()
        case "camera", "video", "video-high", "trim", "front", "edit", "live":
            note["cameraAvailable"] = UIImagePickerController.isSourceTypeAvailable(.camera)
            note["rearCamera"] = UIImagePickerController.isCameraDeviceAvailable(.rear)
            note["frontCamera"] = UIImagePickerController.isCameraDeviceAvailable(.front)
            note["cameraMediaTypes"] = UIImagePickerController.availableMediaTypes(for: .camera) ?? []
            guard UIImagePickerController.isSourceTypeAvailable(.camera) else { return nil }
            let picker = UIImagePickerController()
            picker.sourceType = .camera
            if ["video", "video-high", "trim"].contains(name) {
                guard (UIImagePickerController.availableMediaTypes(for: .camera) ?? []).contains(UTType.movie.identifier) else { return nil }
                picker.mediaTypes = [UTType.movie.identifier]
                picker.cameraCaptureMode = .video
            }
            if name == "live" {
                picker.mediaTypes = [UTType.image.identifier, UTType.livePhoto.identifier]
                note["mediaTypesTaken"] = picker.mediaTypes
            }
            if name == "video-high" {
                picker.videoQuality = .typeHigh
                picker.videoMaximumDuration = 2
            }
            if name == "front" {
                guard UIImagePickerController.isCameraDeviceAvailable(.front) else { return nil }
                picker.cameraDevice = .front
            }
            picker.allowsEditing = name == "edit" || name == "trim"
            picker.delegate = self
            return picker
        case "document":
            note["documentSupported"] = VNDocumentCameraViewController.isSupported
            guard VNDocumentCameraViewController.isSupported else { return nil }
            let camera = VNDocumentCameraViewController()
            camera.delegate = self
            segmentationCheck()
            return camera
        case "scanner", "scanner-tap":
            note["scannerSupported"] = DataScannerViewController.isSupported
            note["scannerAvailable"] = DataScannerViewController.isAvailable
            guard DataScannerViewController.isSupported, DataScannerViewController.isAvailable else { return nil }
            let scanner = DataScannerViewController(recognizedDataTypes: [.barcode(), .text()], qualityLevel: .balanced,
                                                    recognizesMultipleItems: true, isHighlightingEnabled: true)
            scanner.delegate = self
            return scanner
        default: return nil
        }
    }

    // What the camera's views give the app, written down at once: the picker's photo, or its movie as read back from the
    // file, and the scanner's items.
    func imagePickerController(_ picker: UIImagePickerController, didFinishPickingMediaWithInfo info: [UIImagePickerController.InfoKey: Any]) {
        let image = info[.originalImage] as? UIImage
        note["picked"] = image.map { "\(Int($0.size.width * $0.scale)) x \(Int($0.size.height * $0.scale))" } ?? "no image"
        note["pickedOrientation"] = image?.imageOrientation.rawValue
        note["pickedKeys"] = info.keys.map(\.rawValue).sorted()
        // The photo's metadata as a phone's camera writes it: the phone's make, name and system, and when it was taken.
        if let metadata = info[.mediaMetadata] as? [String: Any] {
            let tiff = metadata[kCGImagePropertyTIFFDictionary as String] as? [String: Any] ?? [:]
            let exif = metadata[kCGImagePropertyExifDictionary as String] as? [String: Any] ?? [:]
            note["pickedMetadata"] = [tiff[kCGImagePropertyTIFFMake as String], tiff[kCGImagePropertyTIFFModel as String],
                                      tiff[kCGImagePropertyTIFFSoftware as String], exif[kCGImagePropertyExifDateTimeOriginal as String],
                                      exif[kCGImagePropertyExifOffsetTimeOriginal as String]]
                .map { $0.map { "\($0)" } ?? "none" }.joined(separator: ", ")
        }
        note["cameraDevice"] = picker.cameraDevice == .front ? "front" : "rear"
        if let live = info[.livePhoto] as? PHLivePhoto {
            note["livePhoto"] = "\(Int(live.size.width)) x \(Int(live.size.height))"
        }
        if let edited = info[.editedImage] as? UIImage {
            note["edited"] = "\(Int(edited.size.width * edited.scale)) x \(Int(edited.size.height * edited.scale))"
            note["cropRect"] = (info[.cropRect] as? NSValue).map { NSCoder.string(for: $0.cgRectValue) }
        }
        // The range chosen in CameraUI's trimmer, which it gives as two private keys with the whole movie.
        if let start = info[UIImagePickerController.InfoKey(rawValue: "_UIImagePickerControllerVideoEditingStart")] as? Double,
           let end = info[UIImagePickerController.InfoKey(rawValue: "_UIImagePickerControllerVideoEditingEnd")] as? Double {
            note["editingRange"] = [start, end]
        }
        picker.dismiss(animated: false)
        guard let movie = info[.mediaURL] as? URL else {
            return save((["name": lastName, "state": "picked"] as [String: Any]).merging(note) { first, _ in first })
        }
        Task { @MainActor in
            let asset = AVURLAsset(url: movie)
            var said = movie.lastPathComponent
            if let duration = try? await asset.load(.duration) { said += String(format: ", %.1f s", duration.seconds) }
            if let track = try? await asset.loadTracks(withMediaType: .video).first,
               let (size, transform) = try? await track.load(.naturalSize, .preferredTransform) {
                said += String(format: ", %d x %d, %d°", Int(size.width), Int(size.height), Int((atan2(transform.b, transform.a) * 180 / .pi).rounded()))
            }
            if let tracks = try? await asset.loadTracks(withMediaType: .audio) { said += tracks.isEmpty ? ", no sound" : ", sound" }
            note["picked"] = "movie: \(said)"
            save((["name": lastName, "state": "picked"] as [String: Any]).merging(note) { first, _ in first })
        }
    }

    // VisionKit's document camera: the pages it gives the app, their sizes, and the lines Vision reads on the first, so
    // that the scan is seen to be of the sheet the camera was shown.
    func documentCameraViewController(_ controller: VNDocumentCameraViewController, didFinishWith scan: VNDocumentCameraScan) {
        let pages = (0..<scan.pageCount).map { scan.imageOfPage(at: $0) }
        note["document"] = "\(scan.pageCount) page\(scan.pageCount == 1 ? "" : "s"): "
            + pages.map { "\(Int($0.size.width * $0.scale)) x \(Int($0.size.height * $0.scale))" }.joined(separator: ", ")
        note["documentTitle"] = scan.title
        controller.dismiss(animated: false)
        let done = { self.save((["name": self.lastName, "state": "scanned"] as [String: Any]).merging(self.note) { first, _ in first }) }
        guard let first = pages.first?.cgImage else { return done() }
        let request = VNRecognizeTextRequest { request, _ in
            let lines = (request.results as? [VNRecognizedTextObservation] ?? []).compactMap { $0.topCandidates(1).first?.string }
            DispatchQueue.main.async {
                self.note["documentText"] = lines
                done()
            }
        }
        DispatchQueue.global(qos: .userInitiated).async { try? VNImageRequestHandler(cgImage: first).perform([request]) }
    }

    func documentCameraViewControllerDidCancel(_ controller: VNDocumentCameraViewController) {
        note["document"] = "cancelled"
        controller.dismiss(animated: false)
        save((["name": lastName, "state": "cancelled"] as [String: Any]).merging(note) { first, _ in first })
    }

    func documentCameraViewController(_ controller: VNDocumentCameraViewController, didFailWithError error: Error) {
        note["document"] = "failed: \((error as NSError).domain) \((error as NSError).code)"
        controller.dismiss(animated: false)
        save((["name": lastName, "state": "failed"] as [String: Any]).merging(note) { first, _ in first })
    }

    func imagePickerControllerDidCancel(_ picker: UIImagePickerController) {
        note["picked"] = "cancelled"
        picker.dismiss(animated: false)
        save((["name": lastName, "state": "cancelled"] as [String: Any]).merging(note) { first, _ in first })
    }

    func dataScanner(_ dataScanner: DataScannerViewController, didAdd addedItems: [RecognizedItem], allItems: [RecognizedItem]) {
        var seen = note["scanned"] as? [String] ?? []
        for item in addedItems {
            switch item {
            case .barcode(let code): seen.append("barcode: \(code.payloadStringValue ?? "?")")
            case .text(let text): seen.append("text: \(text.transcript)")
            @unknown default: seen.append("other")
            }
        }
        note["scanned"] = Array(seen.prefix(20))
        noteWhere(dataScanner, allItems)
        save((["name": lastName, "state": "scanned"] as [String: Any]).merging(note) { first, _ in first })
    }

    func dataScanner(_ dataScanner: DataScannerViewController, didUpdate updatedItems: [RecognizedItem], allItems: [RecognizedItem]) {
        guard lastName == "scanner-tap" else { return }
        noteWhere(dataScanner, allItems)
        save((["name": lastName, "state": "scanned"] as [String: Any]).merging(note) { first, _ in first })
    }

    // Where VisionKit has the code, for "scanner-tap": the middle of its bounds, in the scanner's view, as a fraction of
    // the window, for the journey to tap it.
    func noteWhere(_ dataScanner: DataScannerViewController, _ items: [RecognizedItem]) {
        guard lastName == "scanner-tap", let window = dataScanner.view.window else { return }
        for case .barcode(let code) in items {
            let corners = [code.bounds.topLeft, code.bounds.topRight, code.bounds.bottomRight, code.bounds.bottomLeft]
            let middle = dataScanner.view.convert(CGPoint(x: corners.map(\.x).reduce(0, +) / 4, y: corners.map(\.y).reduce(0, +) / 4), to: window)
            note["codeAt"] = [middle.x / window.bounds.width, middle.y / window.bounds.height]
        }
    }

    // A tap on an item, as VisionKit gives it to the app; then a photo from the scanner, and its zoom set to 2 and read
    // back from the scanner and from the camera.
    func dataScanner(_ dataScanner: DataScannerViewController, didTapOn item: RecognizedItem) {
        switch item {
        case .barcode(let code): note["tapped"] = "barcode: \(code.payloadStringValue ?? "?")"
        case .text(let text): note["tapped"] = "text: \(text.transcript)"
        @unknown default: note["tapped"] = "other"
        }
        save((["name": lastName, "state": "tapped"] as [String: Any]).merging(note) { first, _ in first })
        Task { @MainActor in
            do {
                let photo = try await dataScanner.capturePhoto()
                self.note["scannerPhoto"] = "\(Int(photo.size.width * photo.scale)) x \(Int(photo.size.height * photo.scale))"
            } catch {
                self.note["scannerPhoto"] = "failed: \(error)"
            }
            self.note["zoomRange"] = [dataScanner.minZoomFactor, dataScanner.maxZoomFactor]
            dataScanner.zoomFactor = 2
            self.note["zoomFactor"] = dataScanner.zoomFactor
            try? await Task.sleep(nanoseconds: 1_000_000_000)
            self.note["cameraZoom"] = AVCaptureDevice.default(for: .video)?.videoZoomFactor
            self.save((["name": self.lastName, "state": "zoomed"] as [String: Any]).merging(self.note) { first, _ in first })
        }
    }

    func dataScanner(_ dataScanner: DataScannerViewController, becameUnavailableWithError error: DataScannerViewController.ScanningUnavailable) {
        note["scannerUnavailable"] = "\(error)"
    }

    // When the camera picker can take a photo, and when CameraUI reviews one, is written down for whoever answers the
    // picker from outside: the first once CameraUI's shutter, a control, is enabled on the screen; the second when
    // UIKit's notification _UIImagePickerControllerUserDidCaptureItem comes, which apps with an overlay of their own
    // listen for (CameraUI's classes for the review are in the picker's views from the start). An alert CameraUI shows
    // over the picker is written down too.
    func watchCamera(_ picker: UIImagePickerController) {
        Timer.scheduledTimer(withTimeInterval: 0.5, repeats: true) { timer in
            func shutter(_ view: UIView) -> Bool {
                if let control = view as? UIControl, NSStringFromClass(type(of: view)).contains("Shutter"), control.isEnabled, view.window != nil { return true }
                return view.subviews.contains(where: shutter)
            }
            guard shutter(picker.view) else { return }
            timer.invalidate()
            self.noteDown("liveSupport", self.liveSupport(picker))
            self.watchLiveMode(picker)
            self.noteDown("shutterReady", true)
        }
        Timer.scheduledTimer(withTimeInterval: 0.5, repeats: true) { timer in
            var shown = picker.presentedViewController
            while let next = shown?.presentedViewController { shown = next }
            guard let alert = shown as? UIAlertController else { return }
            timer.invalidate()
            self.noteDown("alert", [alert.title ?? "", alert.message ?? ""])
        }
        NotificationCenter.default.addObserver(forName: Notification.Name("_UIImagePickerControllerUserDidCaptureItem"), object: nil, queue: .main) { _ in
            self.note["reviewing"] = true
            self.save((["name": self.lastName, "state": "reviewing"] as [String: Any]).merging(self.note) { first, _ in first })
        }
    }

    // What CameraUI says of Live Photos once its shutter is up: its capabilities (CAMCaptureCapabilities, private) for
    // the back and the front camera, its viewfinder's Live Photo mode, wanted and resolved, and what its own methods
    // say of Live Photos in the graph it runs (camera-live-photos.md, "UIKit's camera picker").
    func liveSupport(_ picker: UIImagePickerController) -> [String: Any] {
        var said: [String: Any] = [:]
        typealias Asks = @convention(c) (AnyObject, Selector, Int, Int) -> Bool
        func ask(_ object: NSObject, _ name: String, _ mode: Int, _ device: Int) -> Any {
            let selector = NSSelectorFromString(name)
            guard object.responds(to: selector) else { return "no such method" }
            return unsafeBitCast(object.method(for: selector), to: Asks.self)(object, selector, mode, device)
        }
        if let kind = NSClassFromString("CAMCaptureCapabilities") as? NSObject.Type, kind.responds(to: NSSelectorFromString("capabilities")),
           let capabilities = kind.perform(NSSelectorFromString("capabilities"))?.takeUnretainedValue() as? NSObject {
            // Only keys the class has: KVC raises at any other, which ends the app (picker-journey-33).
            for key in ["backLivePhotoSupported", "frontLivePhotoSupported", "livePhotoAutoModeSupported", "supportedLivePhotoModes"] {
                let flag = NSSelectorFromString("is" + key.prefix(1).uppercased() + key.dropFirst())
                guard capabilities.responds(to: NSSelectorFromString(key)) || capabilities.responds(to: flag)
                        || class_getInstanceVariable(type(of: capabilities), "_" + key) != nil else { continue }
                said[key] = capabilities.value(forKey: key).map { "\($0)" } ?? "nil"
            }
        }
        var controllers: [UIViewController] = [picker]
        while let controller = controllers.popLast() {
            controllers += controller.children
            let kind = NSStringFromClass(type(of: controller))
            guard kind.hasPrefix("CAM") else { continue }
            for name in ["_desiredLivePhotoMode", "_resolvedLivePhotoMode", "_handleLivePhotoButton:"] where controller.responds(to: NSSelectorFromString(name)) {
                said["\(kind) \(name)"] = name.hasSuffix(":") ? "responds" : controller.value(forKey: name).map { "\($0)" } ?? "nil"
            }
            // The graph CameraUI runs, and what its own methods say of Live Photos in it.
            guard let graph = ["_currentGraphConfiguration", "currentGraphConfiguration"].lazy
                    .filter({ controller.responds(to: NSSelectorFromString($0)) })
                    .compactMap({ controller.value(forKey: $0) as? NSObject }).first else { continue }
            said["\(kind) graph"] = graph.description
            typealias AsksOf = @convention(c) (AnyObject, Selector, AnyObject) -> Bool
            for name in ["_isLivePhotoSupportedForGraphConfiguration:", "_shouldHideLivePhotoButtonForGraphConfiguration:",
                         "shouldHideLivePhotoButtonForGraphConfiguration:", "_shouldHideLivePhotoBadgeForGraphConfiguration:"] {
                let selector = NSSelectorFromString(name)
                guard controller.responds(to: selector) else { continue }
                said["\(kind) \(name)"] = unsafeBitCast(controller.method(for: selector), to: AsksOf.self)(controller, selector, graph)
            }
            for key in ["mode", "device"] where graph.responds(to: NSSelectorFromString(key)) {
                said["graph \(key)"] = graph.value(forKey: key).map { "\($0)" } ?? "nil"
            }
            if let mode = graph.value(forKey: "mode") as? Int, let device = graph.value(forKey: "device") as? Int {
                said["\(kind) _isLivePhotoSupportedForMode:device: graph's"] = ask(controller, "_isLivePhotoSupportedForMode:device:", mode, device)
            }
        }
        return said
    }

    // CameraUI's Live Photo mode, desired and resolved, each time it changes while the picker is up, from the controller
    // that has them.
    func watchLiveMode(_ picker: UIImagePickerController) {
        var seen: [String] = [], last = ""
        Timer.scheduledTimer(withTimeInterval: 0.5, repeats: true) { timer in
            var controllers: [UIViewController] = [picker]
            while let controller = controllers.popLast() {
                controllers += controller.children
                guard controller.responds(to: NSSelectorFromString("_desiredLivePhotoMode")),
                      controller.responds(to: NSSelectorFromString("_resolvedLivePhotoMode")) else { continue }
                let now = "desired \(controller.value(forKey: "_desiredLivePhotoMode") ?? "nil"), resolved \(controller.value(forKey: "_resolvedLivePhotoMode") ?? "nil")"
                guard now != last else { return }
                last = now
                seen.append(String(format: "%.1f s: ", Date().timeIntervalSince1970.truncatingRemainder(dividingBy: 1000)) + now)
                self.noteDown("liveModes", seen)
                return
            }
            if picker.presentingViewController == nil && !seen.isEmpty { timer.invalidate() }
        }
    }

    // What VisionKit's document camera works its pages out from while it is up, each time any of it changes: its frames'
    // size and the orientation it gives Vision, the rotation coordinator's angles, its outputs' connections, where the
    // whole picture lies in its preview (the rectangle its quads are mapped into) and the quads it holds and draws
    // (camera-document.md). Only methods the controller has are asked: KVC raises at any other.
    func watchDocument(_ camera: VNDocumentCameraViewController) {
        var seen: [String] = [], last = ""
        func text(_ value: Any?) -> String {
            guard let value else { return "nil" }
            return "\(value)".replacingOccurrences(of: "\n", with: " ")
        }
        func ask(_ object: NSObject?, _ keys: [String]) -> [String] {
            guard let object else { return [] }
            return keys.filter { object.responds(to: NSSelectorFromString($0)) }.map { "\($0) \(text(object.value(forKey: $0)))" }
        }
        func angles(_ output: AVCaptureOutput?) -> String {
            guard let connection = output?.connection(with: .video) else { return "no connection" }
            return "angle \(connection.videoRotationAngle), mirrored \(connection.isVideoMirrored)"
        }
        Timer.scheduledTimer(withTimeInterval: 0.5, repeats: true) { timer in
            var controllers: [UIViewController] = [camera]
            while let controller = controllers.popLast() {
                controllers += controller.children
                guard NSStringFromClass(type(of: controller)).hasSuffix("ICDocCamViewController") else { continue }
                if seen.isEmpty { self.documentRequestCheck(controller) }
                var said = ask(controller, ["streamingImageSize", "imageOrientationFromDevice", "previewBoundsForQuadMapping",
                                            "lastHighConfidenceRectangle", "useDocumentSegmentation"])
                // The pages it has taken (-documentInfoCollection, whose docInfos it counts).
                if !ask(controller, ["documentInfoCollection"]).isEmpty, let collection = controller.value(forKey: "documentInfoCollection") as? NSObject,
                   !ask(collection, ["docInfos"]).isEmpty {
                    said.append("pages \((collection.value(forKey: "docInfos") as? NSArray)?.count ?? 0)")
                }
                if !ask(controller, ["videoDataOutput"]).isEmpty, let frames = controller.value(forKey: "videoDataOutput") as? AVCaptureVideoDataOutput {
                    said.append("frames \(text(frames.videoSettings))")
                }
                if let coordinator = ask(controller, ["rotationCoordinator"]).isEmpty ? nil : controller.value(forKey: "rotationCoordinator") as? AVCaptureDevice.RotationCoordinator {
                    said.append("coordinator preview \(coordinator.videoRotationAngleForHorizonLevelPreview), capture \(coordinator.videoRotationAngleForHorizonLevelCapture)")
                }
                if !ask(controller, ["videoPreviewLayer"]).isEmpty, let layer = controller.value(forKey: "videoPreviewLayer") as? AVCaptureVideoPreviewLayer {
                    said.append("layer \(layer.bounds), whole picture \(layer.layerRectConverted(fromMetadataOutputRect: CGRect(x: 0, y: 0, width: 1, height: 1))), "
                                + "\(layer.videoGravity.rawValue), \(layer.connection.map { "angle \($0.videoRotationAngle)" } ?? "no connection")")
                }
                for key in ["photoOutput", "videoDataOutput"] where !ask(controller, [key]).isEmpty {
                    said.append("\(key) \(angles(controller.value(forKey: key) as? AVCaptureOutput))")
                }
                if !ask(controller, ["overlayView"]).isEmpty, let overlay = controller.value(forKey: "overlayView") as? UIView {
                    said.append("overlay \(overlay.frame)")
                    said += ask(overlay, ["documentQuad"])
                }
                let now = said.joined(separator: "; ")
                guard now != last else { return }
                last = now
                seen.append(String(format: "%.1f s: ", Date().timeIntervalSince1970.truncatingRemainder(dividingBy: 1000)) + now)
                self.noteDown("documentStates", seen)
                return
            }
            if camera.presentingViewController == nil && !seen.isEmpty { timer.invalidate() }
        }
    }

    // Vision's document segmentation on a sheet drawn here, apart from the camera: what the request finds on each compute
    // device it offers, and what the rectangle detector finds, to tell Vision's own answer in a Simulator from that on
    // the camera's frames (camera-document.md). On the Mac the same request finds the sheet at about 0.16, 0.15,
    // 0.69 x 0.69.
    // A white sheet turned 4 degrees on a dark desk, 1440 x 1920, as camera_device.py's document_picture draws it
    // without the words.
    func drawnSheet() -> CGImage {
        let size = CGSize(width: 1440, height: 1920)
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        return UIGraphicsImageRenderer(size: size, format: format).image { context in
            UIColor(red: 52 / 255, green: 46 / 255, blue: 40 / 255, alpha: 1).setFill()
            context.fill(CGRect(origin: .zero, size: size))
            context.cgContext.translateBy(x: size.width / 2, y: size.height / 2)
            context.cgContext.rotate(by: -4 * .pi / 180)
            UIColor.white.setFill()
            context.fill(CGRect(x: -450, y: -636, width: 900, height: 1272))
        }.cgImage!
    }

    // What a rectangle request finds, written as the checks below note it.
    func found(_ name: String, _ request: VNImageBasedRequest, _ handler: VNImageRequestHandler) -> String {
        do {
            try handler.perform([request])
            let found = (request.results ?? []).compactMap { $0 as? VNRectangleObservation }
            return "\(name): " + (found.isEmpty ? "nothing" : found.map { "box \(NSCoder.string(for: $0.boundingBox)) confidence \($0.confidence)" }
                .joined(separator: ", "))
        } catch {
            return "\(name): \(error)"
        }
    }

    // The document camera's own rectangle request (-[ICDocCamViewController detectRectanglesRequest], a new one each
    // time it is asked), its values, and what it finds in the drawn sheet: as a picture, and as a camera's frame is
    // given, 1440 x 1080 in '420f' as the sensor lies, turned by the orientation the camera gives Vision (6).
    func documentRequestCheck(_ controller: NSObject) {
        let selector = NSSelectorFromString("detectRectanglesRequest")
        guard controller.responds(to: selector), let request = controller.perform(selector)?.takeUnretainedValue() as? VNImageBasedRequest else {
            return noteDown("documentRequest", ["no detectRectanglesRequest"])
        }
        var said = ["\(type(of: request)) revision \(request.revision), region \(NSCoder.string(for: request.regionOfInterest))"]
        if let rectangles = request as? VNDetectRectanglesRequest {
            said.append("aspect \(rectangles.minimumAspectRatio)...\(rectangles.maximumAspectRatio), size \(rectangles.minimumSize), "
                        + "confidence \(rectangles.minimumConfidence), quadrature \(rectangles.quadratureTolerance), at most \(rectangles.maximumObservations)")
        }
        DispatchQueue.global(qos: .userInitiated).async {
            let sheet = self.drawnSheet()
            said.append(self.found("on the picture", request, VNImageRequestHandler(cgImage: sheet)))
            // Each format a camera gives, lying as the sensor does with the orientation 6, and upright with 1; with the
            // mean of the first plane's bytes, to see that the sheet was drawn into it.
            let context = CIContext()
            for (format, name) in [(kCVPixelFormatType_32BGRA, "BGRA"), (kCVPixelFormatType_420YpCbCr8BiPlanarFullRange, "420f"),
                                   (kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange, "420v")] {
                for (width, height, orientation, turned) in [(1440, 1080, CGImagePropertyOrientation.right, CGImagePropertyOrientation.left),
                                                             (1080, 1440, .up, .up)] {
                    var frame: CVPixelBuffer?
                    CVPixelBufferCreate(nil, width, height, format, [kCVPixelBufferIOSurfacePropertiesKey: [:]] as CFDictionary, &frame)
                    guard let frame else { continue }
                    var image = CIImage(cgImage: sheet).oriented(turned)
                    image = image.transformed(by: CGAffineTransform(translationX: -image.extent.minX, y: -image.extent.minY))
                    image = image.transformed(by: CGAffineTransform(scaleX: CGFloat(width) / image.extent.width, y: CGFloat(height) / image.extent.height))
                    context.render(image, to: frame)
                    CVPixelBufferLockBaseAddress(frame, .readOnly)
                    let plane = CVPixelBufferIsPlanar(frame)
                    let base = (plane ? CVPixelBufferGetBaseAddressOfPlane(frame, 0) : CVPixelBufferGetBaseAddress(frame))!.assumingMemoryBound(to: UInt8.self)
                    let row = plane ? CVPixelBufferGetBytesPerRowOfPlane(frame, 0) : CVPixelBufferGetBytesPerRow(frame)
                    var sum = 0
                    for y in stride(from: 0, to: height, by: 8) { for x in stride(from: 0, to: row, by: 8) { sum += Int(base[y * row + x]) } }
                    let mean = sum / max(1, (height / 8) * (row / 8))
                    CVPixelBufferUnlockBaseAddress(frame, .readOnly)
                    said.append(self.found("on a '\(name)' frame \(width) x \(height), orientation \(orientation.rawValue), mean \(mean)", request,
                                           VNImageRequestHandler(cvPixelBuffer: frame, orientation: orientation)))
                }
            }
            DispatchQueue.main.async { self.noteDown("documentRequest", said) }
        }
    }

    func segmentationCheck() {
        DispatchQueue.global(qos: .userInitiated).async {
            let image = self.drawnSheet()
            var said: [String] = []
            func run(_ name: String, _ request: VNImageBasedRequest) {
                said.append(self.found(name, request, VNImageRequestHandler(cgImage: image)))
            }
            run("segmentation", VNDetectDocumentSegmentationRequest())
            if let offered = try? VNDetectDocumentSegmentationRequest().supportedComputeStageDevices {
                for (stage, devices) in offered {
                    for device in devices {
                        let request = VNDetectDocumentSegmentationRequest()
                        for (other, otherDevices) in offered where other != stage {
                            if let first = otherDevices.first { request.setComputeDevice(first, for: other) }
                        }
                        request.setComputeDevice(device, for: stage)
                        run("segmentation, \(stage.rawValue) on \(device)", request)
                    }
                }
            }
            let rectangles = VNDetectRectanglesRequest()
            rectangles.minimumSize = 0.2
            run("rectangles", rectangles)
            DispatchQueue.main.async { self.noteDown("segmentation", said) }
        }
    }

    func show(_ name: String, from root: UIViewController) {
        lastName = name
        guard let shown = view(name) else { return save((["name": name, "state": "not presented"] as [String: Any]).merging(note) { first, _ in first }) }
        if let picker = shown as? UIImagePickerController, picker.sourceType == .camera { watchCamera(picker) }
        if let camera = shown as? VNDocumentCameraViewController { watchDocument(camera) }
        root.present(shown, animated: false) {
            self.note["presentCompleted"] = true
            if let scanner = shown as? DataScannerViewController {
                do {
                    try scanner.startScanning()
                    self.note["scanning"] = true
                } catch {
                    self.note["scanning"] = "\(error)"
                }
            }
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 5) {
            var classes = Set<String>()
            var remote: [[String: Any]] = []
            func walk(_ view: UIView) {
                let kind = NSStringFromClass(type(of: view))
                classes.insert(kind)
                if kind.contains("RemoteView") { remote.append(["class": kind, "width": view.bounds.width, "height": view.bounds.height]) }
                view.subviews.forEach(walk)
            }
            if let presented = root.presentedViewController { walk(presented.view) }
            // Kept in the notes too, so that what is written down later, as the scanner's items, still has it: the
            // scanner writes with each update of an item, and the look alone was gone at once (scanner-journey-8).
            self.note.merge(["looked": true, "presented": root.presentedViewController.map { NSStringFromClass(type(of: $0)) } ?? "nothing",
                             "remoteViews": remote, "classes": classes.sorted().prefix(40).joined(separator: " ")]) { _, new in new }
            var state: [String: Any] = ["name": name, "state": "looked"]
            state.merge(self.note) { first, _ in first }
            self.save(state)
        }
    }

    // A note written down at once, with what was last written.
    func noteDown(_ key: String, _ value: Any) {
        note[key] = value
        save(written.merging([key: value]) { _, new in new })
    }

    func save(_ state: [String: Any]) {
        written = state
        guard let folder = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first,
              let data = try? JSONSerialization.data(withJSONObject: state, options: [.prettyPrinted, .sortedKeys]) else { return }
        try? data.write(to: folder.appendingPathComponent("state.json"), options: .atomic)
    }
}

final class SceneDelegate: UIResponder, UIWindowSceneDelegate {
    var window: UIWindow?

    func scene(_ scene: UIScene, willConnectTo session: UISceneSession, options: UIScene.ConnectionOptions) {
        guard let windowScene = scene as? UIWindowScene else { return }
        let root = UIViewController()
        root.view.backgroundColor = .systemBackground
        let window = UIWindow(windowScene: windowScene)
        window.rootViewController = root
        window.makeKeyAndVisible()
        self.window = window
        let name = UserDefaults.standard.string(forKey: "autoShow") ?? ""
        Shower.shared.save(["name": name, "state": "launched"])
        DispatchQueue.main.asyncAfter(deadline: .now() + 1) { Shower.shared.show(name, from: root) }
    }
}

final class AppDelegate: UIResponder, UIApplicationDelegate {
    func application(_ application: UIApplication, configurationForConnecting session: UISceneSession,
                     options: UIScene.ConnectionOptions) -> UISceneConfiguration {
        let configuration = UISceneConfiguration(name: "Default", sessionRole: session.role)
        configuration.delegateClass = SceneDelegate.self
        return configuration
    }
}

@main
enum Main {
    static func main() {
        UIApplicationMain(CommandLine.argc, CommandLine.unsafeArgv, nil, NSStringFromClass(AppDelegate.self))
    }
}
