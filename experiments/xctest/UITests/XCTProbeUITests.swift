import XCTest

// Runs in a runner app of its own: it starts the app, asks what is on its screen and sends touches and keys.
final class XCTProbeUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    func testTappingCounts() {
        let app = XCUIApplication()
        app.launch()
        let counter = app.staticTexts["counter"]
        XCTAssertTrue(counter.waitForExistence(timeout: 60), "the app's screen never showed its counter")
        XCTAssertEqual(counter.label, "0")
        app.buttons["increment"].tap()
        app.buttons["increment"].tap()
        XCTAssertEqual(counter.label, "2")
        let picture = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        picture.name = "after two taps"
        picture.lifetime = .keepAlways
        add(picture)
    }

    func testTyping() {
        let app = XCUIApplication()
        app.launch()
        let field = app.textFields["field"]
        XCTAssertTrue(field.waitForExistence(timeout: 60), "the app's screen never showed its field")
        field.tap()
        // What the screen shows with the keyboard asked for, before a key is typed: whether the keyboard is on it.
        _ = app.keyboards.firstMatch.waitForExistence(timeout: 5)
        let picture = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        picture.name = "after the tap in the field, keyboards: \(app.keyboards.count)"
        picture.lifetime = .keepAlways
        add(picture)
        field.typeText("hej")
        XCTAssertEqual(app.staticTexts["echo"].label, "hej")
    }
}
