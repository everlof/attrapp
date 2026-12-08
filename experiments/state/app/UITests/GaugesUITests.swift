import XCTest

// What an app's UI test sees of a state set from outside before it runs: state_device.py turns Low Power Mode on and
// makes the phone serious about its heat in the device, then runs this. Neither needs anything in the app.
final class GaugesUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    private func wait(for element: XCUIElement, prefix: String, timeout: TimeInterval = 30) -> Bool {
        XCTWaiter.wait(for: [expectation(for: NSPredicate(format: "label BEGINSWITH %@", prefix), evaluatedWith: element)], timeout: timeout) == .completed
    }

    func testSeesTheStateSetBeforehand() {
        let app = XCUIApplication()
        app.launch()
        XCTAssertTrue(wait(for: app.staticTexts["lowPower"], prefix: "low power: on"), "the app says \(app.staticTexts["lowPower"].label)")
        XCTAssertTrue(wait(for: app.staticTexts["thermal"], prefix: "thermal: serious"), "the app says \(app.staticTexts["thermal"].label)")
        let shot = XCTAttachment(screenshot: app.screenshot())
        shot.lifetime = .keepAlways
        add(shot)
    }
}
