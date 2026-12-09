import XCTest

// What an app's UI test sees of a clock set from outside. clock_device.py sets the device's clock before the tests run
// and gives the runner the library's path in ATTRAPP_CLOCK_LIBRARY (TEST_RUNNER_ATTRAPP_CLOCK_LIBRARY for xcodebuild).
final class ClockUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    private func wait(for element: XCUIElement, _ format: String, _ value: String, timeout: TimeInterval = 30) -> Bool {
        XCTWaiter.wait(for: [expectation(for: NSPredicate(format: "label \(format) %@", value), evaluatedWith: element)], timeout: timeout) == .completed
    }

    private func keep(_ app: XCUIApplication, _ name: String) {
        let shot = XCTAttachment(screenshot: app.screenshot())
        shot.name = name
        shot.lifetime = .keepAlways
        add(shot)
    }

    // No library: the time zone of one app, given as POSIX gives it, in the app's environment.
    func testTimeZoneFromTheEnvironment() {
        let app = XCUIApplication()
        app.launchEnvironment["TZ"] = "Asia/Tokyo"
        app.launch()
        XCTAssertTrue(wait(for: app.staticTexts["zone"], "BEGINSWITH", "Asia/Tokyo"), "the app says \(app.staticTexts["zone"].label)")
        XCTAssertTrue(app.staticTexts["zone"].label.contains("+09:00"), "the app says \(app.staticTexts["zone"].label)")
        keep(app, "Tokyo")
        app.terminate()
    }

    // With the library: the clock the device holds, set to a minute before summer time begins in Stockholm, and the
    // change to summer time seen as it happens, with the significant time change UIKit posts.
    func testSummerTimeBegins() throws {
        guard let library = ProcessInfo.processInfo.environment["ATTRAPP_CLOCK_LIBRARY"] else {
            throw XCTSkip("no ATTRAPP_CLOCK_LIBRARY given")
        }
        let app = XCUIApplication()
        app.launchEnvironment["DYLD_INSERT_LIBRARIES"] = library
        app.launch()
        XCTAssertTrue(wait(for: app.staticTexts["date"], "BEGINSWITH", "2027-03-28"), "the app says \(app.staticTexts["date"].label)")
        XCTAssertTrue(wait(for: app.staticTexts["zone"], "BEGINSWITH", "Europe/Stockholm"), "the app says \(app.staticTexts["zone"].label)")
        keep(app, "before")
        XCTAssertTrue(wait(for: app.staticTexts["zone"], "CONTAINS", "+02:00 summer", timeout: 150), "the app says \(app.staticTexts["zone"].label)")
        XCTAssertTrue(wait(for: app.staticTexts["date"], "BEGINSWITH", "2027-03-28 03:"), "the app says \(app.staticTexts["date"].label)")
        // Two significant time changes: the clock started (clock_device.py sets the rate to 1 once the app shows the
        // stopped time), then summer time.
        XCTAssertTrue(wait(for: app.staticTexts["told"], "BEGINSWITH", "told: significant 2"), "the app says \(app.staticTexts["told"].label)")
        keep(app, "after")
    }
}
