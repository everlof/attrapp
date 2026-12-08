import XCTest

// What a camera app's UI tests ask of the camera: a code read, frames delivered and a photo taken. camera_device.py
// has the host show a QR code of "attrapp camera test" while they run.
final class ScannerUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    private func wait(for element: XCUIElement, label: String, timeout: TimeInterval = 30) -> Bool {
        XCTWaiter.wait(for: [expectation(for: NSPredicate(format: "label == %@", label), evaluatedWith: element)], timeout: timeout) == .completed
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
        let shot = XCTAttachment(screenshot: app.screenshot())
        shot.lifetime = .keepAlways
        add(shot)
    }
}
