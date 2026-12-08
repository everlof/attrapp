import XCTest

// Passes only where the app has Bluetooth and a strap to find: in the lab, attrapp's Bluetooth library in the app and
// a strap played by bluetooth/peripherals.py on the Mac. A Simulator by itself has no Bluetooth.
final class PulseUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    func testTheStrapsHeartRateShows() {
        let app = XCUIApplication()
        app.launch()
        let bpm = app.staticTexts["bpm"]
        XCTAssertTrue(bpm.waitForExistence(timeout: 60), "the app's screen never showed")
        expectation(for: NSPredicate(format: "label MATCHES '[0-9]+'"), evaluatedWith: bpm)
        waitForExpectations(timeout: 30)
        // A row of LabeledContent reads as one: "Sensor on, Chest".
        XCTAssertTrue(app.staticTexts["location"].label.hasSuffix("Chest"), app.staticTexts["location"].label)
        let picture = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        picture.name = "the strap's heart rate"
        picture.lifetime = .keepAlways
        add(picture)
        app.buttons["reset"].tap()
        let status = app.staticTexts["resetStatus"]
        expectation(for: NSPredicate(format: "label == 'Energy reset'"), evaluatedWith: status)
        waitForExpectations(timeout: 15)
    }
}
