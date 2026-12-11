import XCTest

// What an app's UI test sees of a motion set from outside before it runs: motion_device.py tilts the phone by 30
// degrees, turns it to 120 degrees from magnetic north and sets it walking in the device, then runs this. The app has
// attrapp's motion library in it only because the device's home-screen process puts it into the apps it opens. Motion &
// Fitness and the location are given to the app before the test with `simctl privacy grant`, as a test's setup gives a
// permission.
final class MovesUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    private func wait(for element: XCUIElement, _ format: String, _ argument: Any, timeout: TimeInterval = 30) -> Bool {
        XCTWaiter.wait(for: [expectation(for: NSPredicate(format: format, argumentArray: [argument]), evaluatedWith: element)], timeout: timeout) == .completed
    }

    private func steps(_ app: XCUIApplication) -> Int {
        let label = app.staticTexts["steps"].label
        guard label.hasPrefix("steps: "), let number = Int(label.dropFirst(7).prefix { $0.isNumber }) else { return -1 }
        return number
    }

    func testSeesTheMotionSetBeforehand() {
        let app = XCUIApplication()
        app.launch()
        XCTAssertTrue(wait(for: app.staticTexts["available"], "label BEGINSWITH %@", "available: accelerometer yes"), app.staticTexts["available"].label)
        XCTAssertTrue(wait(for: app.staticTexts["attitude"], "label MATCHES %@", "attitude: pitch 30 roll -?0 yaw -?[0-9]+"), app.staticTexts["attitude"].label)
        XCTAssertTrue(wait(for: app.staticTexts["gravity"], "label MATCHES %@", "gravity: -?0.00 -0.50 -0.87"), app.staticTexts["gravity"].label)
        XCTAssertTrue(wait(for: app.staticTexts["activity"], "label == %@", "activity: walking"), app.staticTexts["activity"].label)
        XCTAssertTrue(wait(for: app.staticTexts["permission"], "label == %@", "motion permission: authorized"), app.staticTexts["permission"].label)
        XCTAssertTrue(wait(for: app.staticTexts["compass"], "label BEGINSWITH %@", "compass: 120° magnetic"), app.staticTexts["compass"].label)
        XCTAssertTrue(wait(for: app.staticTexts["steps"], "label BEGINSWITH %@", "steps: "), app.staticTexts["steps"].label)
        let first = steps(app)
        let later = XCTWaiter.wait(for: [expectation(for: NSPredicate { _, _ in self.steps(app) >= max(first, 0) + 4 }, evaluatedWith: app)], timeout: 20)
        XCTAssertEqual(later, .completed, "the steps went from \(first) to \(steps(app))")
        let shot = XCTAttachment(screenshot: app.screenshot())
        shot.lifetime = .keepAlways
        add(shot)
    }
}
