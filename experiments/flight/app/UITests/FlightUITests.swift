import XCTest

// That the app opens with its controls where a flight's touches find them, and a user's session as XCTest plays it, for
// a flight recorded while a UI test runs (experiments/flight_device.py uitest).
final class FlightUITests: XCTestCase {
    func testOpens() {
        let app = XCUIApplication()
        app.launch()
        XCTAssertTrue(app.buttons["next"].waitForExistence(timeout: 30))
        XCTAssertTrue(app.switches["keep"].exists)
        XCTAssertTrue(app.sliders["level"].exists)
    }

    // Three items asked for from the journey's server, on the port the journey serves them on, the switch turned on, the
    // slider dragged and a word typed into the note, each with XCTest's own taps and keys. The app is opened with an
    // argument that the flight's own opening did not have, which its replay opens it with again.
    func testSession() {
        let app = XCUIApplication()
        app.launchArguments = ["-base", "http://127.0.0.1:5900", "-opener", "XCTest"]
        app.launch()
        let next = app.buttons["next"]
        XCTAssertTrue(next.waitForExistence(timeout: 30))
        for _ in 0..<3 {
            next.tap()
            sleep(1)
        }
        app.switches["keep"].tap()
        app.sliders["level"].adjust(toNormalizedSliderPosition: 0.7)
        let note = app.textFields["note"]
        note.tap()
        note.typeText("flight")
        XCTAssertEqual(app.switches["keep"].value as? String, "1")
        XCTAssertEqual(note.value as? String, "flight")
    }
}
