import XCTest

// What an app's UI test sees of NFC with attrapp's library in the app: nfc_device.py puts a tag in the device's field
// while the test waits, and the session reads it as on a phone. No sheet is drawn; the test reads the app's own labels.
final class TagsUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    private func wait(for element: XCUIElement, containing text: String, timeout: TimeInterval = 60) -> Bool {
        XCTWaiter.wait(for: [expectation(for: NSPredicate(format: "label CONTAINS %@", text), evaluatedWith: element)], timeout: timeout) == .completed
    }

    func testReadsAPoster() {
        let app = XCUIApplication()
        app.launch()
        XCTAssertTrue(wait(for: app.staticTexts["available"], containing: "ndef yes"), app.staticTexts["available"].label)
        app.buttons["messages"].tap()
        XCTAssertTrue(wait(for: app.staticTexts["messages-said"], containing: "url https://example.com/poster"), app.staticTexts["messages-said"].label)
        XCTAssertTrue(wait(for: app.staticTexts["messages-ended"], containing: "ended 204"), app.staticTexts["messages-ended"].label)
    }
}
