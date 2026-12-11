// attrapp's camera host (TODO T42): what the cameras that attrapp-camera.dylib gives an app in a Simulator see, played
// on the Mac over the protocol of docs/knowledge/camera-protocol.md. Each app that starts a capture session gets
// pictures at the size and rate it asks for, with the codes, faces, bodies and salient objects that Vision finds in each
// when the app asks for them.
//
//     attrapp-camera-host [--port=5820] [--fps=15] [--front=SOURCE] [SOURCE]
//
// SOURCE is what the back camera (and the front one, unless --front says otherwise) shows until it is changed:
//     pattern              colour bars, the time and a count of pictures, so that a still picture shows (the default)
//     qr:TEXT              a QR code of TEXT on white; likewise aztec:, pdf417:, code128: and ean13: (12 or 13 digits)
//     text:TEXT            TEXT in large letters on white, for apps that read text
//     image:PATH           a picture file, filling the frame
//     video:PATH           a film, over and over
//     screen:UDID          another Simulator's screen, as a phone held up to the camera (simctl io screenshot)
//     webcam               the Mac's own camera; macOS asks the person at the Mac first
//     phone                what a phone's camera sees: the pictures that `phone_device.py serve` hands in from the page
//                          a phone on the Mac's network has open (TODO T54), as 'P' messages
// A control message changes it while apps look: {"control": "show", "source": "qr:hello", "position": "back"}, which
// `camera_device.py show` sends. Every event is a line of JSON on standard output.
import AVFoundation
import AppKit
import CoreImage
import CoreText
import Foundation
import ImageIO
import VideoToolbox
import Vision

setvbuf(stdout, nil, _IOLBF, 0)
signal(SIGPIPE, SIG_IGN)

let clock = ISO8601DateFormatter()
clock.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
let printing = NSLock()

func say(_ event: String, _ details: [String: Any] = [:]) {
    var line = details
    line["event"] = event
    line["at"] = clock.string(from: Date())
    guard let data = try? JSONSerialization.data(withJSONObject: line, options: [.sortedKeys]), let text = String(data: data, encoding: .utf8) else { return }
    printing.lock()
    print(text)
    printing.unlock()
}

let options = Dictionary(CommandLine.arguments.dropFirst().filter { $0.hasPrefix("--") && $0.contains("=") }.map { argument -> (String, String) in
    let parts = argument.dropFirst(2).split(separator: "=", maxSplits: 1)
    return (String(parts[0]), String(parts[1]))
}, uniquingKeysWith: { _, last in last })
let given = CommandLine.arguments.dropFirst().filter { !$0.hasPrefix("--") }
let port = UInt16(options["port"] ?? "5820") ?? 5820
let fastest = Double(options["fps"] ?? "15") ?? 15
let pictures = CIContext(options: [.useSoftwareRenderer: false])
let rgb = CGColorSpaceCreateDeviceRGB()

// MARK: - Drawing

func context(_ width: Int, _ height: Int) -> CGContext? {
    CGContext(data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0, space: rgb,
              bitmapInfo: CGImageAlphaInfo.premultipliedFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue)
}

func fill(_ image: CGImage, in context: CGContext, size: CGSize) {
    let width = CGFloat(image.width), height = CGFloat(image.height)
    let scale = max(size.width / width, size.height / height)
    let shown = CGSize(width: width * scale, height: height * scale)
    context.interpolationQuality = .high
    context.draw(image, in: CGRect(x: (size.width - shown.width) / 2, y: (size.height - shown.height) / 2, width: shown.width, height: shown.height))
}

func paragraph(_ text: String, size: CGFloat, weight: NSFont.Weight, color: CGColor) -> NSAttributedString {
    let style = NSMutableParagraphStyle()
    style.alignment = .center
    return NSAttributedString(string: text, attributes: [.font: NSFont.systemFont(ofSize: size, weight: weight),
                                                         NSAttributedString.Key(kCTForegroundColorAttributeName as String): color,
                                                         .paragraphStyle: style])
}

// Text centred in a rectangle, as large as fits up to `size` points.
func write(_ text: String, in context: CGContext, rect: CGRect, size: CGFloat, weight: NSFont.Weight = .semibold, color: CGColor) {
    var points = size
    var framesetter = CTFramesetterCreateWithAttributedString(paragraph(text, size: points, weight: weight, color: color))
    var needed = CTFramesetterSuggestFrameSizeWithConstraints(framesetter, CFRange(), nil, CGSize(width: rect.width, height: .greatestFiniteMagnitude), nil)
    while needed.height > rect.height && points > 8 {
        points *= 0.9
        framesetter = CTFramesetterCreateWithAttributedString(paragraph(text, size: points, weight: weight, color: color))
        needed = CTFramesetterSuggestFrameSizeWithConstraints(framesetter, CFRange(), nil, CGSize(width: rect.width, height: .greatestFiniteMagnitude), nil)
    }
    let box = CGRect(x: rect.minX, y: rect.midY - needed.height / 2, width: rect.width, height: ceil(needed.height) + 1)
    CTFrameDraw(CTFramesetterCreateFrame(framesetter, CFRange(), CGPath(rect: box, transform: nil), nil), context)
}

// EAN-13 as bars of one module each: the guards, six digits in the patterns the first digit chooses, six more.
func ean13(_ digits: String) -> CGImage? {
    var numbers = digits.compactMap { $0.wholeNumberValue }
    guard numbers.count == 12 || numbers.count == 13, numbers.count == digits.count else { return nil }
    if numbers.count == 12 {
        let sum = numbers.enumerated().reduce(0) { $0 + $1.element * ($1.offset % 2 == 0 ? 1 : 3) }
        numbers.append((10 - sum % 10) % 10)
    }
    let left = ["0001101", "0011001", "0010011", "0111101", "0100011", "0110001", "0101111", "0111011", "0110111", "0001011"]
    let even = ["0100111", "0110011", "0011011", "0100001", "0011101", "0111001", "0000101", "0010001", "0001001", "0010111"]
    let right = ["1110010", "1100110", "1101100", "1000010", "1011100", "1001110", "1010000", "1000100", "1001000", "1110100"]
    let parity = ["LLLLLL", "LLGLGG", "LLGGLG", "LLGGGL", "LGLLGG", "LGGLLG", "LGGGLL", "LGLGLG", "LGLGGL", "LGGLGL"]
    var bars = "101"
    for (index, kind) in parity[numbers[0]].enumerated() { bars += (kind == "L" ? left : even)[numbers[index + 1]] }
    bars += "01010"
    for digit in numbers[7...] { bars += right[digit] }
    bars += "101"
    let quiet = 11, modules = bars.count + 2 * quiet
    guard let drawing = context(modules, 1) else { return nil }
    drawing.setFillColor(.white)
    drawing.fill(CGRect(x: 0, y: 0, width: modules, height: 1))
    drawing.setFillColor(.black)
    for (index, bar) in bars.enumerated() where bar == "1" { drawing.fill(CGRect(x: quiet + index, y: 0, width: 1, height: 1)) }
    return drawing.makeImage()
}

func codeImage(_ kind: String, _ text: String) -> CGImage? {
    if kind == "ean13" { return ean13(text) }
    let filters = ["qr": "CIQRCodeGenerator", "aztec": "CIAztecCodeGenerator", "pdf417": "CIPDF417BarcodeGenerator", "code128": "CICode128BarcodeGenerator"]
    guard let name = filters[kind], let filter = CIFilter(name: name), let data = text.data(using: kind == "code128" ? .ascii : .utf8) else { return nil }
    filter.setValue(data, forKey: "inputMessage")
    if kind == "qr" { filter.setValue("M", forKey: "inputCorrectionLevel") }
    guard let output = filter.outputImage else { return nil }
    return pictures.createCGImage(output, from: output.extent)
}

func still(_ path: String) -> CGImage? {
    guard let source = CGImageSourceCreateWithURL(URL(fileURLWithPath: (path as NSString).expandingTildeInPath) as CFURL, nil) else { return nil }
    // As the file says it is turned, and no larger than a camera's picture needs.
    return CGImageSourceCreateThumbnailAtIndex(source, 0, [kCGImageSourceCreateThumbnailFromImageAlways: true, kCGImageSourceCreateThumbnailWithTransform: true,
                                                           kCGImageSourceThumbnailMaxPixelSize: 4096] as CFDictionary)
}

func image(of pixels: CVPixelBuffer) -> CGImage? {
    var image: CGImage?
    VTCreateCGImageFromCVPixelBuffer(pixels, options: nil, imageOut: &image)
    return image
}

// MARK: - What a camera sees

// Pictures that change on their own: a film, the webcam, another Simulator's screen. Each keeps its latest.
class Feed: NSObject {
    private let lock = NSLock()
    private var current: CGImage?
    var latest: CGImage? {
        get { lock.lock(); defer { lock.unlock() }; return current }
        set { lock.lock(); current = newValue; lock.unlock() }
    }
    func stop() {}
}

final class Film: Feed {
    private let url: URL
    private var going = true

    init(_ path: String) {
        url = URL(fileURLWithPath: (path as NSString).expandingTildeInPath)
        super.init()
        Thread.detachNewThread { [weak self] in self?.play() }
    }

    override func stop() { going = false }

    private func play() {
        while going {
            let asset = AVURLAsset(url: url)
            guard let track = asset.tracks(withMediaType: .video).first, let reader = try? AVAssetReader(asset: asset) else {
                say("problem", ["problem": "no film to read at \(url.path)"])
                return
            }
            let output = AVAssetReaderTrackOutput(track: track, outputSettings: [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA])
            reader.add(output)
            reader.startReading()
            let turn = track.preferredTransform
            let began = Date()
            while going, let sample = output.copyNextSampleBuffer() {
                guard let pixels = CMSampleBufferGetImageBuffer(sample) else { continue }
                let due = CMSampleBufferGetPresentationTimeStamp(sample).seconds
                let wait = due - Date().timeIntervalSince(began)
                if wait > 0 { Thread.sleep(forTimeInterval: wait) }
                var picture = CIImage(cvPixelBuffer: pixels).transformed(by: turn)
                picture = picture.transformed(by: CGAffineTransform(translationX: -picture.extent.minX, y: -picture.extent.minY))
                latest = pictures.createCGImage(picture, from: picture.extent)
            }
            reader.cancelReading()
        }
    }
}

final class Screen: Feed {
    private let udid: String
    private var going = true

    init(_ udid: String) {
        self.udid = udid
        super.init()
        Thread.detachNewThread { [weak self] in self?.look() }
    }

    override func stop() { going = false }

    // A picture of the Simulator's screen twice a second; simctl's own screenshot, which only reads.
    private func look() {
        let file = FileManager.default.temporaryDirectory.appendingPathComponent("attrapp-camera-\(udid)-\(getpid()).png")
        while going {
            let shot = Process()
            shot.executableURL = URL(fileURLWithPath: "/usr/bin/xcrun")
            shot.arguments = ["simctl", "io", udid, "screenshot", "--type=png", file.path]
            shot.standardOutput = FileHandle.nullDevice
            shot.standardError = FileHandle.nullDevice
            try? shot.run()
            shot.waitUntilExit()
            if shot.terminationStatus == 0, let picture = still(file.path) { latest = picture }
            Thread.sleep(forTimeInterval: 0.5)
        }
        try? FileManager.default.removeItem(at: file)
    }
}

final class Webcam: Feed, AVCaptureVideoDataOutputSampleBufferDelegate {
    private let session = AVCaptureSession()
    private let queue = DispatchQueue(label: "attrapp-camera-host.webcam")

    override init() {
        super.init()
        let start = { [weak self] in
            guard let self, let device = AVCaptureDevice.default(for: .video), let input = try? AVCaptureDeviceInput(device: device) else {
                say("problem", ["problem": "the Mac has no camera this host may use"])
                return
            }
            let output = AVCaptureVideoDataOutput()
            output.videoSettings = [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA]
            output.setSampleBufferDelegate(self, queue: self.queue)
            self.session.addInput(input)
            self.session.addOutput(output)
            self.session.startRunning()
            say("webcam", ["device": device.localizedName])
        }
        switch AVCaptureDevice.authorizationStatus(for: .video) {
        case .authorized: start()
        case .notDetermined: AVCaptureDevice.requestAccess(for: .video) { granted in granted ? start() : say("problem", ["problem": "the Mac's camera was not allowed"]) }
        default: say("problem", ["problem": "the Mac's camera is not allowed for this host (System Settings, Privacy, Camera)"])
        }
    }

    override func stop() { session.stopRunning() }

    func captureOutput(_ output: AVCaptureOutput, didOutput sampleBuffer: CMSampleBuffer, from connection: AVCaptureConnection) {
        if let pixels = CMSampleBufferGetImageBuffer(sampleBuffer) { latest = image(of: pixels) }
    }
}

// A phone's camera (TODO T54): the newest picture a client handed in, from whichever of the phone's cameras the page
// has on. One for the host, so that a change of source and back keeps it.
final class Phone: Feed {
    static let shared = Phone()
    private(set) var received = 0

    // A 'P' message: a header's length (4 bytes, big-endian), the header ({"position": "back"}) and a JPEG.
    func take(_ message: Data) {
        let body = Data(message)                // indices from 0
        guard body.count > 4 else { return }
        let size = Int(body.prefix(4).reduce(UInt32(0)) { $0 << 8 | UInt32($1) })
        guard body.count > 4 + size, let source = CGImageSourceCreateWithData(body.dropFirst(4 + size) as CFData, nil),
              let picture = CGImageSourceCreateImageAtIndex(source, 0, nil) else {
            say("problem", ["problem": "a picture from the phone that could not be read", "bytes": body.count])
            return
        }
        latest = picture
        received += 1
        if received == 1 || received % 300 == 0 {
            let header = (try? JSONSerialization.jsonObject(with: body.subdata(in: 4..<(4 + size)))) as? [String: Any] ?? [:]
            say("phone pictures", ["received": received, "width": picture.width, "height": picture.height, "position": header["position"] ?? "?"])
        }
    }

    override func stop() {}                     // the phone goes on sending whatever a camera shows
}

// What one camera shows, parsed from its SOURCE.
final class Source {
    let spec: String
    private let kind: String
    private let argument: String
    private var picture: CGImage?
    private var feed: Feed?

    init(_ spec: String) throws {
        self.spec = spec
        let parts = spec.split(separator: ":", maxSplits: 1).map(String.init)
        kind = parts.first ?? "pattern"
        argument = parts.count > 1 ? parts[1] : ""
        switch kind {
        case "pattern": break
        case "qr", "aztec", "pdf417", "code128", "ean13":
            guard let code = codeImage(kind, argument) else { throw Problem("no \(kind) code can hold \"\(argument)\"") }
            picture = code
        case "text": break
        case "image":
            guard let image = still(argument) else { throw Problem("no picture to read at \(argument)") }
            picture = image
        case "video":
            guard FileManager.default.fileExists(atPath: (argument as NSString).expandingTildeInPath) else { throw Problem("no film at \(argument)") }
            feed = Film(argument)
        case "screen": feed = Screen(argument)
        case "webcam": feed = Webcam()
        case "phone": feed = Phone.shared
        default: throw Problem("unknown source \(kind); pattern, qr:, aztec:, pdf417:, code128:, ean13:, text:, image:, video:, screen:, webcam or phone")
        }
    }

    func stop() { feed?.stop() }

    func draw(in context: CGContext, size: CGSize, number: Int, position: String) {
        let whole = CGRect(origin: .zero, size: size)
        switch kind {
        case "qr", "aztec", "pdf417", "code128", "ean13":
            context.setFillColor(.white)
            context.fill(whole)
            guard let code = picture else { return }
            let linear = kind == "code128" || kind == "ean13"
            let aspect = linear ? 2.6 : CGFloat(code.width) / CGFloat(code.height)
            let width = min(size.width * 0.8, size.height * 0.8 * aspect)
            let height = width / aspect
            context.interpolationQuality = .none
            context.draw(code, in: CGRect(x: (size.width - width) / 2, y: (size.height - height) / 2, width: width, height: height))
            if linear {
                write(argument, in: context, rect: CGRect(x: 0, y: (size.height - height) / 2 - size.width * 0.1, width: size.width, height: size.width * 0.08),
                      size: size.width * 0.05, weight: .regular, color: .black)
            }
        case "text":
            context.setFillColor(.white)
            context.fill(whole)
            write(argument, in: context, rect: whole.insetBy(dx: size.width * 0.08, dy: size.height * 0.08), size: size.width * 0.11, color: .black)
        case "image":
            if let image = picture { fill(image, in: context, size: size) }
        case "screen":
            // The screen held up to the camera: on a dark table, upright, with its corners rounded.
            context.setFillColor(CGColor(gray: 0.12, alpha: 1))
            context.fill(whole)
            guard let screen = feed?.latest else {
                write("waiting for the screen of \(argument)", in: context, rect: whole.insetBy(dx: 40, dy: 40), size: size.width * 0.05, color: .white)
                return
            }
            let height = size.height * 0.8, width = height * CGFloat(screen.width) / CGFloat(screen.height)
            let frame = CGRect(x: (size.width - width) / 2, y: (size.height - height) / 2, width: width, height: height)
            context.saveGState()
            context.addPath(CGPath(roundedRect: frame, cornerWidth: width * 0.12, cornerHeight: width * 0.12, transform: nil))
            context.clip()
            context.interpolationQuality = .high
            context.draw(screen, in: frame)
            context.restoreGState()
        case "video", "webcam":
            if let image = feed?.latest {
                fill(image, in: context, size: size)
            } else {
                context.setFillColor(.black)
                context.fill(whole)
            }
        case "phone":
            if let image = feed?.latest {
                fill(image, in: context, size: size)
            } else {
                context.setFillColor(.black)
                context.fill(whole)
                write("waiting for the phone's camera", in: context, rect: whole.insetBy(dx: 40, dy: 40), size: size.width * 0.05, color: .white)
            }
        default:
            pattern(in: context, size: size, number: number, position: position)
        }
    }

    private func pattern(in context: CGContext, size: CGSize, number: Int, position: String) {
        let bars: [(CGFloat, CGFloat, CGFloat)] = [(0.75, 0.75, 0.75), (0.75, 0.75, 0), (0, 0.75, 0.75), (0, 0.75, 0), (0.75, 0, 0.75), (0.75, 0, 0), (0, 0, 0.75)]
        let width = size.width / CGFloat(bars.count)
        for (index, bar) in bars.enumerated() {
            context.setFillColor(CGColor(red: bar.0, green: bar.1, blue: bar.2, alpha: 1))
            context.fill(CGRect(x: CGFloat(index) * width, y: 0, width: width + 1, height: size.height))
        }
        let band = CGRect(x: 0, y: size.height * 0.38, width: size.width, height: size.height * 0.24)
        context.setFillColor(CGColor(gray: 0.08, alpha: 1))
        context.fill(band)
        // A block that crosses the band once every two seconds, so that a frozen picture shows.
        let sweep = CGFloat(Date().timeIntervalSince1970.truncatingRemainder(dividingBy: 2) / 2)
        context.setFillColor(.white)
        context.fill(CGRect(x: sweep * (size.width - band.height * 0.2), y: band.minY, width: band.height * 0.2, height: band.height * 0.08))
        let time = DateFormatter.localizedString(from: Date(), dateStyle: .none, timeStyle: .medium)
        write(time, in: context, rect: band.insetBy(dx: 20, dy: band.height * 0.3).offsetBy(dx: 0, dy: band.height * 0.12), size: band.height * 0.36,
              weight: .bold, color: .white)
        write("\(position) camera · picture \(number)", in: context, rect: CGRect(x: 0, y: band.minY + band.height * 0.1, width: size.width, height: band.height * 0.2),
              size: band.height * 0.11, weight: .medium, color: CGColor(gray: 0.8, alpha: 1))
    }
}

struct Problem: Error, CustomStringConvertible {
    let description: String
    init(_ description: String) { self.description = description }
}

// MARK: - What the sources are, and who looks

final class Sources {
    private let lock = NSLock()
    private var back: Source
    private var front: Source

    init(back: Source, front: Source) {
        self.back = back
        self.front = front
    }

    func of(_ position: String) -> Source {
        lock.lock()
        defer { lock.unlock() }
        return position == "front" ? front : back
    }

    func show(_ spec: String, at position: String) throws -> [String: String] {
        let source = try Source(spec)
        lock.lock()
        var ended: [Source] = []
        if position != "front" { ended.append(back); back = source }
        if position != "back" { ended.append(front); front = position == "both" || position == "front" ? source : front }
        let now = ["back": back.spec, "front": front.spec]
        lock.unlock()
        for old in ended where old !== back && old !== front { old.stop() }
        return now
    }

    var now: [String: String] {
        lock.lock()
        defer { lock.unlock() }
        return ["back": back.spec, "front": front.spec]
    }
}

let sources: Sources
do {
    let back = try Source(given.first ?? "pattern")
    sources = Sources(back: back, front: try options["front"].map { try Source($0) } ?? back)
} catch {
    say("problem", ["problem": "\(error)"])
    exit(2)
}

// The Vision symbologies for AVFoundation's code types, which the library and the protocol use.
let symbologies: [String: VNBarcodeSymbology] = [
    "org.iso.QRCode": .qr, "org.iso.Aztec": .aztec, "org.iso.PDF417": .pdf417, "org.iso.Code128": .code128, "org.iso.Code39": .code39,
    "org.iso.Code39Mod43": .code39Checksum, "com.intermec.Code93": .code93, "org.gs1.EAN-13": .ean13, "org.gs1.EAN-8": .ean8, "org.gs1.UPC-E": .upce,
    "org.ansi.Interleaved2of5": .i2of5, "org.gs1.ITF14": .itf14, "org.iso.DataMatrix": .dataMatrix, "Codabar": .codabar, "org.gs1.GS1DataBar": .gs1DataBar,
    "org.gs1.GS1DataBarExpanded": .gs1DataBarExpanded, "org.gs1.GS1DataBarLimited": .gs1DataBarLimited, "org.iso.MicroQR": .microQR,
    "org.iso.MicroPDF417": .microPDF417]

// The codes Vision finds in a picture, each with its corners upright and normalized, the origin top left.
func codes(in image: CGImage, wanted: [String]) -> [[String: Any]] {
    let request = VNDetectBarcodesRequest()
    request.symbologies = wanted.compactMap { symbologies[$0] }
    guard !request.symbologies.isEmpty else { return [] }
    try? VNImageRequestHandler(cgImage: image, options: [:]).perform([request])
    return (request.results ?? []).compactMap { found in
        guard let text = found.payloadStringValue, let type = symbologies.first(where: { $0.value == found.symbology })?.key else { return nil }
        let corners = [found.topLeft, found.topRight, found.bottomRight, found.bottomLeft].map { [Double($0.x), Double(1 - $0.y)] }
        return ["type": type, "string": text, "corners": corners]
    }
}

// Numbers for what Vision finds in the pictures of one app's camera, as a phone's camera numbers the faces and bodies it
// finds: each keeps its number while its box overlaps where one of its kind was last seen, by more than 0.3 of their
// union, within a second, so that a look that missed it does not make it a new one. A number is never given twice,
// across kinds as well, as AVFoundation's objectIDs are not.
final class Numbers {
    private var recent: [(kind: String, id: Int, box: CGRect, seen: Date)] = []
    private var next = 1

    func of(_ boxes: [CGRect], kind: String, at now: Date) -> [Int] {
        recent.removeAll { now.timeIntervalSince($0.seen) > 1 }
        var found: [(kind: String, id: Int, box: CGRect, seen: Date)] = []
        for box in boxes {
            let earlier = recent.filter { seen in seen.kind == kind && !found.contains { $0.id == seen.id } }
                .max { overlap($0.box, box) < overlap($1.box, box) }
            let id: Int
            if let earlier, overlap(earlier.box, box) > 0.3 {
                id = earlier.id
            } else {
                id = next
                next += 1
            }
            found.append((kind, id, box, now))
        }
        recent = found + recent.filter { seen in !found.contains { $0.id == seen.id } }
        return found.map(\.id)
    }

    // How much two boxes overlap: their common area over the area of both.
    private func overlap(_ a: CGRect, _ b: CGRect) -> Double {
        let common = a.intersection(b)
        guard !common.isNull else { return 0 }
        let shared = common.width * common.height
        return shared / (a.width * a.height + b.width * b.height - shared)
    }
}

// A box of Vision's, normalized with the origin bottom left, upright with the origin top left and within the picture.
func upright(_ box: CGRect) -> CGRect {
    CGRect(x: box.minX, y: 1 - box.maxY, width: box.width, height: box.height).intersection(CGRect(x: 0, y: 0, width: 1, height: 1))
}

// The faces Vision finds in the pictures of one app's camera, as a phone's camera finds faces for an app that asks for
// them: each with its box upright and normalized, the origin top left, its roll clockwise as seen and its yaw, in
// degrees, and its number.
final class Faces {
    private let numbers: Numbers

    init(numbers: Numbers) { self.numbers = numbers }

    func look(at image: CGImage) -> [[String: Any]] {
        let request = VNDetectFaceRectanglesRequest()
        request.revision = VNDetectFaceRectanglesRequestRevision3
        try? VNImageRequestHandler(cgImage: image, options: [:]).perform([request])
        let found = request.results ?? []
        let boxes = found.map { CGRect(x: $0.boundingBox.minX, y: 1 - $0.boundingBox.maxY, width: $0.boundingBox.width, height: $0.boundingBox.height) }
        return zip(found, zip(boxes, numbers.of(boxes, kind: "face", at: Date()))).map { face, numbered in
            let (box, id) = numbered
            var entry: [String: Any] = ["id": id, "box": [box.minX, box.minY, box.width, box.height]]
            // Vision's angles are radians, and its roll goes counter-clockwise as seen (a face's picture turned clockwise
            // by 20 degrees lowers it by about as much).
            if let roll = face.roll?.doubleValue { entry["roll"] = -roll * 180 / .pi }
            if let yaw = face.yaw?.doubleValue { entry["yaw"] = yaw * 180 / .pi }
            return entry
        }
    }
}

// The human bodies, cats, dogs and salient objects Vision finds in the pictures of one app's camera, as a phone's camera
// finds them for an app that asks for them: each with its type as AVFoundation names it, its box upright and normalized,
// the origin top left, and its number. A human body is the upper body, as Vision's request finds it by default, and a
// whole one is `humanFullBody`; a cat or a dog is the animal Vision recognizes, by its likeliest label.
final class Bodies {
    static let types: Set<String> = ["humanBody", "humanFullBody", "catBody", "dogBody", "salientObject"]
    private let numbers: Numbers

    init(numbers: Numbers) { self.numbers = numbers }

    func look(at image: CGImage, wanted: Set<String>) -> [[String: Any]] {
        let upper = VNDetectHumanRectanglesRequest(), whole = VNDetectHumanRectanglesRequest()
        upper.revision = VNDetectHumanRectanglesRequestRevision2
        whole.revision = VNDetectHumanRectanglesRequestRevision2
        upper.upperBodyOnly = true
        whole.upperBodyOnly = false
        let animals = VNRecognizeAnimalsRequest(), salient = VNGenerateObjectnessBasedSaliencyImageRequest()
        var requests: [VNRequest] = []
        if wanted.contains("humanBody") { requests.append(upper) }
        if wanted.contains("humanFullBody") { requests.append(whole) }
        if wanted.contains("catBody") || wanted.contains("dogBody") { requests.append(animals) }
        if wanted.contains("salientObject") { requests.append(salient) }
        guard !requests.isEmpty else { return [] }
        try? VNImageRequestHandler(cgImage: image, options: [:]).perform(requests)
        var boxes: [String: [CGRect]] = [:]
        if wanted.contains("humanBody") { boxes["humanBody"] = (upper.results ?? []).map { upright($0.boundingBox) } }
        if wanted.contains("humanFullBody") { boxes["humanFullBody"] = (whole.results ?? []).map { upright($0.boundingBox) } }
        for animal in animals.results ?? [] {
            let label = animal.labels.first?.identifier
            let type = label == VNAnimalIdentifier.cat.rawValue ? "catBody" : label == VNAnimalIdentifier.dog.rawValue ? "dogBody" : nil
            if let type, wanted.contains(type) { boxes[type, default: []].append(upright(animal.boundingBox)) }
        }
        if wanted.contains("salientObject") { boxes["salientObject"] = (salient.results?.first?.salientObjects ?? []).map { upright($0.boundingBox) } }
        let now = Date()
        return boxes.keys.sorted().flatMap { type in
            zip(boxes[type]!, numbers.of(boxes[type]!, kind: type, at: now)).map { box, id -> [String: Any] in
                ["type": type, "id": id, "box": [box.minX, box.minY, box.width, box.height]]
            }
        }
    }
}

func jpeg(_ image: CGImage, quality: Double = 0.75) -> Data? {
    let data = NSMutableData()
    guard let destination = CGImageDestinationCreateWithData(data, "public.jpeg" as CFString, 1, nil) else { return nil }
    CGImageDestinationAddImage(destination, image, [kCGImageDestinationLossyCompressionQuality: quality] as CFDictionary)
    return CGImageDestinationFinalize(destination) ? data as Data : nil
}

// MARK: - The protocol

final class Link {
    let socket: Int32
    let name: String
    private let writing = NSLock()
    private(set) var open = true

    init(socket: Int32, name: String) {
        self.socket = socket
        self.name = name
    }

    func readExactly(_ count: Int) -> Data? {
        var data = Data(count: count)
        var got = 0
        while got < count {
            let read = data.withUnsafeMutableBytes { Darwin.read(socket, $0.baseAddress! + got, count - got) }
            if read <= 0 { return nil }
            got += read
        }
        return data
    }

    // A message: its length after the first four bytes, big-endian, its kind and its body.
    func receive() -> (UInt8, Data)? {
        guard let head = readExactly(5) else { return nil }
        let length = Int(head.prefix(4).reduce(UInt32(0)) { $0 << 8 | UInt32($1) })
        guard length >= 1, length <= 64 << 20, let body = length > 1 ? readExactly(length - 1) : Data() else { return nil }
        return (head[4], body)
    }

    @discardableResult
    func send(_ kind: UInt8, _ body: Data) -> Bool {
        var length = UInt32(body.count + 1).bigEndian
        var message = Data(bytes: &length, count: 4)
        message.append(kind)
        message.append(body)
        writing.lock()
        defer { writing.unlock() }
        guard open else { return false }
        let sent = message.withUnsafeBytes { buffer -> Bool in
            var at = 0
            while at < buffer.count {
                let wrote = Darwin.write(socket, buffer.baseAddress! + at, buffer.count - at)
                if wrote <= 0 { return false }
                at += wrote
            }
            return true
        }
        if !sent { open = false }
        return sent
    }

    func send(json: [String: Any]) {
        if let body = try? JSONSerialization.data(withJSONObject: json, options: [.sortedKeys]) { send(UInt8(ascii: "J"), body) }
    }

    func close() {
        writing.lock()
        open = false
        writing.unlock()
        Darwin.shutdown(socket, SHUT_RDWR)
        Darwin.close(socket)
    }
}

// An app that looks through one of the cameras: what it asked for, and the pictures it is sent until it stops.
final class Looker {
    let link: Link
    private let lock = NSLock()
    private var width = 1080, height = 1920, fps = 15.0, position = "back", wanted: [String] = [], looking = false
    private var app = "?"

    init(link: Link) { self.link = link }

    func handle(_ message: [String: Any]) {
        lock.lock()
        defer { lock.unlock() }
        if let hello = message["hello"] as? String {
            app = message["app"] as? String ?? app
            say("hello", ["from": link.name, "client": hello, "app": app, "version": message["version"] ?? "?"])
            link.send(json: ["hello": "attrapp-camera-host", "version": 1, "sources": sources.now])
        }
        if let start = message["start"] as? [String: Any] {
            width = max(16, min(4096, start["width"] as? Int ?? width))
            height = max(16, min(4096, start["height"] as? Int ?? height))
            fps = max(1, min(fastest, start["fps"] as? Double ?? fps))
            position = start["position"] as? String ?? position
            wanted = start["codes"] as? [String] ?? wanted
            say("start", ["app": app, "width": width, "height": height, "fps": fps, "position": position, "codes": wanted])
            if !looking {
                looking = true
                Thread.detachNewThread { [self] in pictures() }
            }
        }
        if let codes = message["codes"] as? [String] {
            wanted = codes
            say("codes", ["app": app, "codes": codes])
        }
        if message["stop"] != nil && looking {
            looking = false
            say("stop", ["app": app])
        }
    }

    private func pictures() {
        var number = 0, lastCodes: [[String: Any]] = [], lastFaces: [[String: Any]] = [], lastBodies: [[String: Any]] = [], lastLook = Date.distantPast
        var said: Set<String> = [], facesSaid = 0, bodiesSaid: [String: Int] = [:]
        let numbers = Numbers()
        let faces = Faces(numbers: numbers), bodies = Bodies(numbers: numbers)
        while true {
            lock.lock()
            let (width, height, fps, position, wanted, looking) = (self.width, self.height, self.fps, self.position, self.wanted, self.looking)
            lock.unlock()
            guard looking, link.open else { break }
            let began = Date()
            number += 1
            let source = sources.of(position)
            guard let drawing = context(width, height) else { break }
            source.draw(in: drawing, size: CGSize(width: width, height: height), number: number, position: position)
            guard let image = drawing.makeImage(), let data = jpeg(image) else { continue }
            // Vision looks ten times a second at most; the codes, faces and bodies it found go with the pictures in between.
            let wantsFaces = wanted.contains("face"), wantsBodies = Set(wanted).intersection(Bodies.types)
            if !wanted.isEmpty && began.timeIntervalSince(lastLook) >= 0.1 {
                lastCodes = codes(in: image, wanted: wanted)
                lastFaces = wantsFaces ? faces.look(at: image) : []
                lastBodies = wantsBodies.isEmpty ? [] : bodies.look(at: image, wanted: wantsBodies)
                lastLook = began
                for code in lastCodes where !said.contains("\(code["type"] ?? "")\(code["string"] ?? "")") {
                    said.insert("\(code["type"] ?? "")\(code["string"] ?? "")")
                    say("code", ["app": app, "type": code["type"] ?? "?", "string": code["string"] ?? "?"])
                }
                if wantsFaces && lastFaces.count != facesSaid {
                    facesSaid = lastFaces.count
                    say("faces", ["app": app, "count": facesSaid, "faces": lastFaces])
                }
                let counted = Dictionary(uniqueKeysWithValues: wantsBodies.map { type in (type, lastBodies.filter { $0["type"] as? String == type }.count) })
                if counted != bodiesSaid {
                    bodiesSaid = counted
                    say("bodies", ["app": app, "counts": counted, "bodies": lastBodies])
                }
            } else if wanted.isEmpty {
                lastCodes = []
                lastFaces = []
                lastBodies = []
            }
            // Where faces or bodies are wanted, every picture says which there are, none as well: a phone's camera
            // reports on them with its frames, and an app is told when they have gone.
            var header: [String: Any] = ["n": number, "width": width, "height": height, "source": source.spec, "codes": lastCodes]
            if wantsFaces { header["faces"] = lastFaces }
            if !wantsBodies.isEmpty { header["objects"] = lastBodies }
            guard let head = try? JSONSerialization.data(withJSONObject: header) else { continue }
            var length = UInt32(head.count).bigEndian
            var body = Data(bytes: &length, count: 4)
            body.append(head)
            body.append(data)
            if !link.send(UInt8(ascii: "F"), body) { break }
            if number == 1 || number % 300 == 0 { say("pictures", ["app": app, "sent": number, "source": source.spec, "bytes": data.count]) }
            let wait = 1 / fps - Date().timeIntervalSince(began)
            if wait > 0 { Thread.sleep(forTimeInterval: wait) }
        }
        say("pictures ended", ["app": app, "sent": number])
    }
}

func serve(_ link: Link) {
    let looker = Looker(link: link)
    while let (kind, body) = link.receive() {
        if kind == UInt8(ascii: "P") {
            Phone.shared.take(body)
            continue
        }
        guard kind == UInt8(ascii: "J"), let message = (try? JSONSerialization.jsonObject(with: body)) as? [String: Any] else { continue }
        if let control = message["control"] as? String {
            switch control {
            case "show":
                do {
                    let now = try sources.show(message["source"] as? String ?? "pattern", at: message["position"] as? String ?? "both")
                    say("show", ["sources": now])
                    link.send(json: ["ok": true, "sources": now])
                } catch {
                    say("problem", ["problem": "\(error)"])
                    link.send(json: ["ok": false, "problem": "\(error)"])
                }
            default:
                link.send(json: ["ok": true, "sources": sources.now])
            }
            continue
        }
        looker.handle(message)
    }
    looker.handle(["stop": true])
    link.close()
}

// MARK: - Listening

let listener = socket(AF_INET, SOCK_STREAM, 0)
var yes: Int32 = 1
setsockopt(listener, SOL_SOCKET, SO_REUSEADDR, &yes, socklen_t(MemoryLayout<Int32>.size))
var address = sockaddr_in()
address.sin_family = sa_family_t(AF_INET)
address.sin_port = port.bigEndian
address.sin_addr.s_addr = inet_addr("127.0.0.1")
let bound = withUnsafePointer(to: &address) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { bind(listener, $0, socklen_t(MemoryLayout<sockaddr_in>.size)) } }
guard bound == 0, listen(listener, 16) == 0 else {
    say("problem", ["problem": "cannot listen on 127.0.0.1:\(port): \(String(cString: strerror(errno)))"])
    exit(1)
}
say("serving", ["port": Int(port), "fps": fastest, "sources": sources.now])
while true {
    var peer = sockaddr_in()
    var size = socklen_t(MemoryLayout<sockaddr_in>.size)
    let accepted = withUnsafeMutablePointer(to: &peer) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { accept(listener, $0, &size) } }
    if accepted < 0 { continue }
    var one: Int32 = 1
    setsockopt(accepted, IPPROTO_TCP, TCP_NODELAY, &one, socklen_t(MemoryLayout<Int32>.size))
    let link = Link(socket: accepted, name: "127.0.0.1:\(UInt16(bigEndian: peer.sin_port))")
    Thread.detachNewThread { serve(link) }
}
