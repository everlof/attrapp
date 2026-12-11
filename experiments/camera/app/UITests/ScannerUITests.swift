import Foundation
import XCTest

// What a camera app's UI tests ask of the camera: a code read, frames delivered, a photo taken, a movie recorded, a
// face found, people and pets told apart, both cameras at once, a Live Photo, and the camera question. camera_device.py
// has the host show a QR code of "attrapp camera test" on the back camera while they run, and a picture with a face on
// the front one; the test of bodies changes what the back camera sees itself.
final class ScannerUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    private func wait(for element: XCUIElement, label: String, timeout: TimeInterval = 30) -> Bool {
        XCTWaiter.wait(for: [expectation(for: NSPredicate(format: "label == %@", label), evaluatedWith: element)], timeout: timeout) == .completed
    }

    private func matches(_ element: XCUIElement, _ pattern: String, timeout: TimeInterval = 30) -> Bool {
        XCTWaiter.wait(for: [expectation(for: NSPredicate(format: "label MATCHES %@", pattern), evaluatedWith: element)], timeout: timeout) == .completed
    }

    // A control message to attrapp's camera host, as `attrapp camera show` sends one (docs/knowledge/camera-protocol.md),
    // over the address that camera_device.py hands the test as ATTRAPP_CAMERA: so a test changes what the camera sees.
    // The host's answer; nil where there is none.
    private func control(_ message: [String: Any]) -> [String: Any]? {
        guard let address = ProcessInfo.processInfo.environment["ATTRAPP_CAMERA"], let colon = address.lastIndex(of: ":"),
              let port = UInt16(address[address.index(after: colon)...]), let body = try? JSONSerialization.data(withJSONObject: message) else { return nil }
        let link = socket(AF_INET, SOCK_STREAM, 0)
        guard link >= 0 else { return nil }
        defer { close(link) }
        var limit = timeval(tv_sec: 10, tv_usec: 0)
        setsockopt(link, SOL_SOCKET, SO_RCVTIMEO, &limit, socklen_t(MemoryLayout<timeval>.size))
        var host = sockaddr_in()
        host.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        host.sin_family = sa_family_t(AF_INET)
        host.sin_port = port.bigEndian
        host.sin_addr.s_addr = inet_addr(String(address[..<colon]))
        let connected = withUnsafePointer(to: &host) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { connect(link, $0, socklen_t(MemoryLayout<sockaddr_in>.size)) }
        }
        guard connected == 0 else { return nil }
        // A message is its length after these four bytes, big-endian, then its kind, `J`, and the JSON; so is the answer.
        var sent = withUnsafeBytes(of: UInt32(body.count + 1).bigEndian) { Data($0) }
        sent.append(UInt8(ascii: "J"))
        sent.append(body)
        guard sent.withUnsafeBytes({ send(link, $0.baseAddress, sent.count, 0) }) == sent.count else { return nil }
        var head = [UInt8](repeating: 0, count: 5)
        guard recv(link, &head, 5, MSG_WAITALL) == 5, head[4] == UInt8(ascii: "J") else { return nil }
        let length = Int(head[0]) << 24 | Int(head[1]) << 16 | Int(head[2]) << 8 | Int(head[3])
        var answer = [UInt8](repeating: 0, count: max(length - 1, 0))
        guard !answer.isEmpty, recv(link, &answer, answer.count, MSG_WAITALL) == answer.count else { return nil }
        return try? JSONSerialization.jsonObject(with: Data(answer)) as? [String: Any]
    }

    private func show(_ source: String, on position: String) -> Bool {
        control(["control": "show", "source": source, "position": position])?["ok"] as? Bool == true
    }

    // The camera question, as a phone asks it: the journey gives the camera's answer before the tests, and this test
    // takes it away. The device's tccd asks through SpringBoard's alert, which the almost-empty device's home-screen
    // process shows, with the app's usage text. Refused, the app is told so, and a camera's input is refused too
    // (AVFoundation's -11852); asked again and allowed, the camera gives its pictures.
    func testAsksForTheCamera() {
        let app = XCUIApplication()
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        app.resetAuthorizationStatus(for: .camera)
        app.launch()
        let refuse = springboard.buttons["Don’t Allow"].firstMatch
        XCTAssertTrue(refuse.waitForExistence(timeout: 20), "SpringBoard showed no camera question")
        XCTAssertTrue(springboard.staticTexts["Allow “Scanner” to access your camera?"].exists, "the question was not the camera's")
        XCTAssertTrue(springboard.staticTexts["Scanner reads codes with the camera."].exists, "the question had no usage text")
        refuse.tap()
        XCTAssertTrue(wait(for: app.staticTexts["camera"], label: "camera: not allowed"), "the app says \(app.staticTexts["camera"].label)")
        app.terminate()
        app.launchArguments = ["-live", "YES"]
        app.launch()
        XCTAssertTrue(wait(for: app.staticTexts["liveSupport"], label: "live: no input, AVFoundationErrorDomain -11852"),
                      "the app says \(app.staticTexts["liveSupport"].label)")
        app.terminate()
        app.resetAuthorizationStatus(for: .camera)
        app.launchArguments = []
        app.launch()
        let allow = springboard.buttons["Allow"].firstMatch
        XCTAssertTrue(allow.waitForExistence(timeout: 20), "SpringBoard did not ask again")
        allow.tap()
        XCTAssertTrue(wait(for: app.staticTexts["camera"], label: "camera: Back Camera"), "the app says \(app.staticTexts["camera"].label)")
        XCTAssertTrue(matches(app.staticTexts["frames"], "frames: [1-9][0-9]*, .*"), "the app counted \(app.staticTexts["frames"].label)")
    }

    func testReadsTheCode() {
        let app = XCUIApplication()
        app.launch()
        XCTAssertTrue(wait(for: app.staticTexts["code"], label: "code: attrapp camera test"), "the app read \(app.staticTexts["code"].label)")
        // Where the preview layer puts the code: inside the preview.
        XCTAssertTrue(wait(for: app.staticTexts["box"], label: "box: inside"), "the code's box was \(app.staticTexts["box"].label)")
    }

    func testCountsFrames() {
        let app = XCUIApplication()
        app.launch()
        let frames = app.staticTexts["frames"]
        let counted = XCTWaiter.wait(for: [expectation(for: NSPredicate(format: "label BEGINSWITH 'frames: ' AND NOT (label BEGINSWITH 'frames: 0')"),
                                                       evaluatedWith: frames)], timeout: 30)
        XCTAssertEqual(counted, .completed, "the app counted \(frames.label)")
        // A video data output's buffers lie as the sensor does, on their side, unless the app turns them.
        XCTAssertTrue(frames.label.hasSuffix("1920 x 1080"), "the buffers were \(frames.label)")
    }

    func testTakesAPhoto() {
        let app = XCUIApplication()
        app.launch()
        XCTAssertTrue(wait(for: app.staticTexts["camera"], label: "camera: Back Camera"), "the app says \(app.staticTexts["camera"].label)")
        app.buttons["take"].tap()
        XCTAssertTrue(wait(for: app.staticTexts["photo"], label: "photo: 1080 x 1920"), "the photo was \(app.staticTexts["photo"].label)")
        // AVFoundation's default settings ask for JPEG.
        XCTAssertEqual(app.staticTexts["photoFile"].label, "photo file: public.jpeg")
        let shot = XCTAttachment(screenshot: app.screenshot())
        shot.lifetime = .keepAlways
        add(shot)
    }

    // The torch dimmed to half and turned off again: the camera keeps the level asked for, as AVFoundation keeps it.
    func testDimsTheTorch() {
        let app = XCUIApplication()
        app.launch()
        XCTAssertTrue(wait(for: app.staticTexts["camera"], label: "camera: Back Camera"), "the app says \(app.staticTexts["camera"].label)")
        app.buttons["torch"].tap()
        XCTAssertTrue(wait(for: app.staticTexts["torch"], label: "torch: on, level 0.5, active true"), "the torch was \(app.staticTexts["torch"].label)")
        app.buttons["torch"].tap()
        XCTAssertTrue(wait(for: app.staticTexts["torch"], label: "torch: off, level 0.0, active false"), "the torch was \(app.staticTexts["torch"].label)")
    }

    // A photo asked for in HEVC is a HEIC file, as a phone's photo output writes it.
    func testTakesAPhotoInHEIC() {
        let app = XCUIApplication()
        app.launchArguments = ["-photoFormat", "hevc"]
        app.launch()
        XCTAssertTrue(wait(for: app.staticTexts["camera"], label: "camera: Back Camera"), "the app says \(app.staticTexts["camera"].label)")
        app.buttons["take"].tap()
        XCTAssertTrue(wait(for: app.staticTexts["photo"], label: "photo: 1080 x 1920"), "the photo was \(app.staticTexts["photo"].label)")
        XCTAssertEqual(app.staticTexts["photoFile"].label, "photo file: public.heic")
    }

    func testRecordsAMovie() {
        let app = XCUIApplication()
        app.launch()
        XCTAssertTrue(wait(for: app.staticTexts["camera"], label: "camera: Back Camera"), "the app says \(app.staticTexts["camera"].label)")
        app.buttons["record"].tap()
        XCTAssertTrue(wait(for: app.staticTexts["movie"], label: "movie: recording"), "the movie is \(app.staticTexts["movie"].label)")
        Thread.sleep(forTimeInterval: 3)
        app.buttons["record"].tap()
        // As a phone records it held upright: the sensor's 1920 x 1080, turned 90 degrees by the track's transform.
        let movie = app.staticTexts["movie"]
        let finished = XCTWaiter.wait(for: [expectation(for: NSPredicate(format: "label BEGINSWITH 'movie: 1920 x 1080, 90°, '"), evaluatedWith: movie)], timeout: 30)
        XCTAssertEqual(finished, .completed, "the movie was \(movie.label)")
        XCTContext.runActivity(named: "the app read back \(movie.label)") { activity in
            let shot = XCTAttachment(screenshot: app.screenshot())
            shot.lifetime = .keepAlways
            activity.add(shot)
        }
        let seconds = Double(movie.label.components(separatedBy: ", ").last?.replacingOccurrences(of: " s", with: "") ?? "") ?? 0
        XCTAssertGreaterThan(seconds, 2, "the movie was \(movie.label)")
        hasSoundWhereThereIsAMicrophone(app)
    }

    // A movie written by the app itself from its data outputs, with the settings AVFoundation recommends: upright frames,
    // and the microphone's sound where there is one.
    func testWritesAMovie() {
        let app = XCUIApplication()
        app.launchArguments = ["-recorder", "writer"]
        app.launch()
        XCTAssertTrue(wait(for: app.staticTexts["camera"], label: "camera: Back Camera"), "the app says \(app.staticTexts["camera"].label)")
        app.buttons["record"].tap()
        XCTAssertTrue(wait(for: app.staticTexts["movie"], label: "movie: recording"), "the movie is \(app.staticTexts["movie"].label)")
        Thread.sleep(forTimeInterval: 3)
        app.buttons["record"].tap()
        let movie = app.staticTexts["movie"]
        let finished = XCTWaiter.wait(for: [expectation(for: NSPredicate(format: "label BEGINSWITH 'movie: 1080 x 1920, 0°, '"), evaluatedWith: movie)], timeout: 30)
        XCTAssertEqual(finished, .completed, "the movie was \(movie.label)")
        XCTContext.runActivity(named: "the app read back \(movie.label); \(app.staticTexts["sound"].label); \(app.staticTexts["heard"].label)") { _ in }
        hasSoundWhereThereIsAMicrophone(app)
        if app.staticTexts["microphone"].label == "microphone: iPhone Microphone" {
            // The audio data output's buffers, at the microphone's rate, and not silent.
            let heard = app.staticTexts["heard"].label
            XCTAssertTrue(heard.hasPrefix("heard: ") && heard.contains(" buffers, 48000 Hz, "), "the app heard \(heard)")
            let level = Double(heard.components(separatedBy: ", ").last?.replacingOccurrences(of: " dB", with: "") ?? "") ?? -160
            XCTAssertGreaterThan(level, -60, "the app heard \(heard)")
        }
    }

    // A session with the microphone and no camera records a movie of sound alone, where the app has a phone's microphone.
    func testRecordsSoundAlone() throws {
        let app = XCUIApplication()
        app.launchArguments = ["-soundAlone", "YES"]
        app.launch()
        let camera = app.staticTexts["camera"]
        let ready = XCTWaiter.wait(for: [expectation(for: NSPredicate(format: "label BEGINSWITH 'camera: not used'"), evaluatedWith: camera)], timeout: 30)
        XCTAssertEqual(ready, .completed, "the app says \(camera.label)")
        if camera.label != "camera: not used" { throw XCTSkip("the app has no phone's microphone: \(camera.label)") }
        app.buttons["record"].tap()
        XCTAssertTrue(wait(for: app.staticTexts["movie"], label: "movie: recording"), "the movie is \(app.staticTexts["movie"].label)")
        Thread.sleep(forTimeInterval: 2)
        app.buttons["record"].tap()
        let movie = app.staticTexts["movie"]
        let finished = XCTWaiter.wait(for: [expectation(for: NSPredicate(format: "label BEGINSWITH 'movie: sound alone, '"), evaluatedWith: movie)], timeout: 30)
        XCTAssertEqual(finished, .completed, "the movie was \(movie.label)")
        XCTContext.runActivity(named: "the app read back \(movie.label); \(app.staticTexts["sound"].label)") { _ in }
        let seconds = Double(movie.label.components(separatedBy: ", ").last?.replacingOccurrences(of: " s", with: "") ?? "") ?? 0
        XCTAssertGreaterThan(seconds, 1.5, "the movie was \(movie.label)")
        XCTAssertTrue(wait(for: app.staticTexts["sound"], label: "sound: aac, 48000 Hz, 1 channel"), "the sound was \(app.staticTexts["sound"].label)")
    }

    // Sound with a phone's microphone, as attrapp's is where its audio library is in the app; none with the Simulator's
    // own, which has no name and is never heard in a session with attrapp's camera, or with none.
    private func hasSoundWhereThereIsAMicrophone(_ app: XCUIApplication) {
        let microphone = app.staticTexts["microphone"].label, sound = app.staticTexts["sound"]
        if microphone == "microphone: iPhone Microphone" {
            XCTAssertTrue(wait(for: sound, label: "sound: aac, 48000 Hz, 1 channel"), "with \(microphone), the sound was \(sound.label)")
        } else {
            XCTAssertEqual(sound.label, "sound: none", "with \(microphone)")
        }
    }

    // A movie with a longest duration ends there by itself, finished, with AVFoundation's error for it (-11810).
    func testStopsAtTheLongestDuration() {
        let app = XCUIApplication()
        app.launchArguments = ["-maxSeconds", "2"]
        app.launch()
        XCTAssertTrue(wait(for: app.staticTexts["camera"], label: "camera: Back Camera"), "the app says \(app.staticTexts["camera"].label)")
        app.buttons["record"].tap()
        let movie = app.staticTexts["movie"]
        let ended = XCTWaiter.wait(for: [expectation(for: NSPredicate(format: "label BEGINSWITH 'movie: 1920 x 1080, 90°, ' AND label ENDSWITH ', 2.0 s, -11810'"),
                                                     evaluatedWith: movie)], timeout: 30)
        XCTAssertEqual(ended, .completed, "the movie was \(movie.label)")
    }

    // A face on the front camera, which camera_device.py has the host show: found, upright where the preview shows it,
    // with one number while it stays, and gone with an empty array once the app turns to the back camera's code. The
    // front camera's frames are not mirrored, so that the face is where the host has it, left of the middle, and the
    // preview mirrors for the front camera only.
    func testFindsAFace() {
        let app = XCUIApplication()
        app.launchArguments = ["-camera", "front", "-metadata", "face"]
        app.launch()
        let faces = app.staticTexts["faces"], face = app.staticTexts["face"], frameFace = app.staticTexts["frameFace"]
        let preview = app.staticTexts["preview"]
        XCTAssertTrue(wait(for: faces, label: "faces: 1 on front"), "the app found \(faces.label)")
        let kept = XCTWaiter.wait(for: [expectation(for: NSPredicate(format: "label MATCHES 'face: id kept over ([2-9][0-9]|[0-9]{3,}), .*'"),
                                                    evaluatedWith: face)], timeout: 30)
        XCTAssertEqual(kept, .completed, "the face was \(face.label)")
        XCTAssertTrue(face.label.hasSuffix("middle inside"), "the face was \(face.label)")
        // Its number is its objectID as well, as AVFoundation makes a phone's face's.
        XCTAssertTrue(face.label.contains("object id same"), "the face was \(face.label)")
        let roll = face.label.firstMatch(of: /roll (\d+)/).flatMap { Double($0.1) }
        XCTAssertNotNil(roll, "the face was \(face.label)")
        if let roll { XCTAssertLessThan(min(roll, 360 - roll), 25, "an upright face shown upright, \(face.label)") }
        XCTAssertEqual(preview.label, "preview: mirrored")
        let framed = XCTWaiter.wait(for: [expectation(for: NSPredicate(format: "label BEGINSWITH 'frame face: across '"), evaluatedWith: frameFace)],
                                    timeout: 30)
        XCTAssertEqual(framed, .completed, "in the frames \(frameFace.label)")
        let middle = frameFace.label.firstMatch(of: /across ([0-9.]+) to ([0-9.]+)/).flatMap { match -> Double? in
            guard let left = Double(match.1), let right = Double(match.2) else { return nil }
            return (left + right) / 2
        }
        XCTAssertLessThan(middle ?? 1, 0.5, "the face in the frames, \(frameFace.label)")
        let seen = XCTAttachment(string: [faces.label, face.label, frameFace.label, preview.label].joined(separator: "\n"))
        seen.lifetime = .keepAlways
        add(seen)
        app.buttons["switch"].tap()
        XCTAssertTrue(wait(for: faces, label: "faces: 0 on back"), "after the switch the app found \(faces.label)")
        sleep(2)
        XCTAssertEqual(faces.label, "faces: 0 on back", "the face came back")
        XCTAssertEqual(preview.label, "preview: not mirrored")
    }

    // A person and then a cat on the back camera, which the test shows itself: each found as AVFoundation's object of
    // its kind, with a number it keeps, which is its objectID as well, inside the preview, and the person reported
    // gone with none of its kinds once the cat has come. A dog where camera_device.py was given one. What the back
    // camera showed before is put back for the tests that read its code.
    func testFindsBodies() throws {
        let environment = ProcessInfo.processInfo.environment
        guard let person = environment["ATTRAPP_PERSON"], let cat = environment["ATTRAPP_CAT"] else {
            throw XCTSkip("no pictures to show: camera_device.py hands them over")
        }
        let before = try XCTUnwrap((control(["control": "status"])?["sources"] as? [String: String])?["back"], "the host did not answer")
        addTeardownBlock { _ = self.show(before, on: "back") }
        XCTAssertTrue(show("image:\(person)", on: "back"), "the host would not show the person")
        let app = XCUIApplication()
        app.launchArguments = ["-metadata", "bodies"]
        app.launch()
        let bodies = app.staticTexts["bodies"], body = app.staticTexts["body"]
        let kept = "kept over ([2-9][0-9]|[0-9]{3,}), object id same, middle inside"
        XCTAssertTrue(matches(bodies, "bodies: human 1, whole 1, cat 0, dog 0, salient [0-9]+ on back"), "the app found \(bodies.label)")
        XCTAssertTrue(matches(body, "body: humanBody AVMetadataHumanBodyObject id \(kept)"), "the person was \(body.label)")
        var seen = [bodies.label, body.label]
        XCTAssertTrue(show("image:\(cat)", on: "back"), "the host would not show the cat")
        XCTAssertTrue(matches(bodies, "bodies: human 0, whole 0, cat 1, dog 0, salient [0-9]+ on back"), "with the cat the app found \(bodies.label)")
        XCTAssertTrue(matches(body, "body: catBody AVMetadataCatBodyObject id \(kept)"), "the cat was \(body.label)")
        seen += [bodies.label, body.label]
        if let dog = environment["ATTRAPP_DOG"] {
            XCTAssertTrue(show("image:\(dog)", on: "back"), "the host would not show the dog")
            XCTAssertTrue(matches(bodies, "bodies: human 0, whole 0, cat 0, dog 1, salient [0-9]+ on back"), "with the dog the app found \(bodies.label)")
            seen.append(bodies.label)
        }
        let attachment = XCTAttachment(string: seen.joined(separator: "\n"))
        attachment.lifetime = .keepAlways
        add(attachment)
    }

    // A Live Photo, taken as AVCam takes one: the photo, and a movie of the 1.5 s before it and the 1.5 s after it, with
    // the photo's time in it and the identifier that pairs the two files in both; the delegate told in AVFoundation's
    // order, and Photos makes one Live Photo of the two files.
    func testTakesALivePhoto() {
        let app = XCUIApplication()
        app.launchArguments = ["-live", "YES"]
        app.launch()
        let support = app.staticTexts["liveSupport"], order = app.staticTexts["liveOrder"], photo = app.staticTexts["livePhoto"]
        let movie = app.staticTexts["liveMovie"], paired = app.staticTexts["livePaired"]
        XCTAssertTrue(matches(support, "live: supported true, enabled true, trimming true, codecs .*avc1.*"), "the app says \(support.label)")
        sleep(3)                                     // the camera's pictures of the 1.5 s before the photo
        app.buttons["takeLivePhoto"].tap()
        XCTAssertTrue(wait(for: order, label: "order: begin 1440 x 1080, will capture, captured, photo, recorded, movie, finished"),
                      "the delegate was told \(order.label)")
        XCTAssertEqual(photo.label, "live photo: 1080 x 1440, with an identifier")
        XCTAssertTrue(matches(movie, "live movie: (2\\.[89]|3\\.[01]) s, the photo at 1\\.[45] s, 1440 x 1080, 90°, (no )?sound, the photo's time"),
                      "the movie is \(movie.label)")
        if support.label.hasSuffix(", microphone") { XCTAssertTrue(movie.label.contains(", sound,"), "the movie is \(movie.label)") }
        XCTAssertTrue(wait(for: paired, label: "paired: one identifier, a Live Photo"), "the two files: \(paired.label)")
        // Saved as AVCam saves one: the photo library is to make one Live Photo of the two files.
        let saved = app.staticTexts["liveSaved"]
        app.buttons["saveLivePhoto"].tap()
        XCTAssertTrue(wait(for: saved, label: "saved: a Live Photo, photo and paired video", timeout: 60), "the library made \(saved.label)")
        let seen = XCTAttachment(string: [support, order, photo, movie, paired, saved].map(\.label).joined(separator: "\n"))
        seen.lifetime = .keepAlways
        add(seen)
    }

    // Both cameras at once in a multi-camera session, set up as AVFoundation's sample sets one up: each camera's ports
    // connected by hand to a preview layer and outputs of its own. Each output is given its own camera's frames, on
    // their side as a sensor's are: the back camera's reads the code and the front camera's finds the face. The
    // microphone's port toward the front is heard where the app has a phone's microphone.
    func testRunsBothCameras() {
        let app = XCUIApplication()
        app.launchArguments = ["-dual", "YES"]
        app.launch()
        let dual = app.staticTexts["dual"], back = app.staticTexts["back"], front = app.staticTexts["front"]
        let code = app.staticTexts["backCode"], faces = app.staticTexts["frontFaces"], previews = app.staticTexts["previews"]
        let heard = app.staticTexts["dualHeard"]
        XCTAssertTrue(matches(dual, "dual: supported, 1 sets, cost [0-9.]+, pressure [0-9.]+(, microphone)?"), "the app says \(dual.label)")
        XCTAssertTrue(matches(back, "back: frames [0-9]+, 1920 x 1080 from the back port"), "the back camera's output was given \(back.label)")
        XCTAssertTrue(matches(front, "front: frames [0-9]+, 1920 x 1080 from the front port"), "the front camera's output was given \(front.label)")
        XCTAssertTrue(wait(for: code, label: "back code: attrapp camera test"), "the back camera read \(code.label)")
        XCTAssertTrue(wait(for: faces, label: "front faces: 1"), "the front camera found \(faces.label)")
        XCTAssertEqual(previews.label, "previews: back back port, not mirrored, front front port, mirrored")
        if dual.label.hasSuffix(", microphone") {
            XCTAssertTrue(matches(heard, "dual heard: [0-9]+ buffers from the front port"), "the app heard \(heard.label)")
        }
        // Both counts still going up: neither camera stops the other.
        let counts = { [back.label, front.label].map { Int($0.firstMatch(of: /frames (\d+)/)?.1 ?? "") ?? 0 } }
        let first = counts()
        sleep(2)
        XCTAssertTrue(zip(counts(), first).allSatisfy { $0 > $1 }, "the counts went from \(first) to \(counts())")
        let seen = XCTAttachment(string: [dual, back, front, code, faces, previews, heard].map(\.label).joined(separator: "\n"))
        seen.lifetime = .keepAlways
        add(seen)
        let shot = XCTAttachment(screenshot: app.screenshot())
        shot.lifetime = .keepAlways
        add(shot)
    }
}
